"""backup_check: check watched music folders for iCloud offloads and Time Machine health.

CLI entry point for ``backup_check``. Importing it places ``src/`` and the shared
libraries, each at one fixed place directly under the project root, on ``sys.path``.

Modes: ``check`` (read-only offload + Time Machine check), ``install`` (runner verify +
config + daily LaunchAgent), ``uninstall`` (remove LaunchAgent), and ``status`` (single-line
health summary).
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, TextIO

#: Private modules folder beside this entry point.
SRC_DIR: Final = Path(__file__).resolve().parent / "src"
#: Sibling ``runner/runner.py`` CLI used to verify the signed LaunchAgent runner.
RUNNER_SCRIPT: Final = Path(__file__).resolve().parents[1] / "runner" / "runner.py"

sys.path[:0] = [str(SRC_DIR)]
# The shared libraries, each at one fixed place: directly under the project root, which
# is this file's grandparent. Deliberately not a search up the ancestors: that would
# also put any same-named folder above the checkout on sys.path, and whatever it holds
# would be imported in place of the real module. See stdio_utf8/stdio_utf8.md, "How this
# project's tools import it".
sys.path += [
    str(Path(__file__).resolve().parents[1] / name)
    for name in (
        "stdio_utf8",
        "help_formatter",
        "bounded_run",
        "atomic_write",
        "launchd_agent",
        "os_schedule_gen",
    )
]

import backup_scan  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule  # noqa: E402 - import follows the sys.path bootstrap above
import backup_tm  # noqa: E402 - import follows the sys.path bootstrap above
import bounded_run  # noqa: E402 - import follows the sys.path bootstrap above
import help_formatter  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above
import stdio_utf8  # noqa: E402 - import follows the sys.path bootstrap above

_DARWIN: Final = "darwin"
MODES: Final = ("check", "install", "uninstall", "status")
FORMATS: Final = ("text", "json")
EXIT_OK: Final = 0
EXIT_ATTENTION: Final = 1
EXIT_CANNOT: Final = 2
EXIT_INTERRUPTED: Final = 130

_FDA_GUIDANCE: Final = (
    "tmutil latestbackup requires Full Disk Access "
    "(grant Full Disk Access to your terminal or Apple Music Toolbox Runner.app, "
    "or pass --max-backup-age-days 0)"
)


@dataclass(frozen=True)
class Wiring:
    """External seams reached by a run: runners, stat, clock, streams, paths, and host."""

    run: backup_tm.Runner
    lstat: Callable[[Path], os.stat_result]
    now: Callable[[], datetime]
    stdout: TextIO
    stderr: TextIO
    platform: str
    config_path: Path
    status_path: Path
    agents_dir: Path
    runner_script: Path
    python_exe: Path
    script_path: Path
    launchctl_factory: Callable[[], launchd_agent.Launchctl]


@dataclass(frozen=True)
class _CheckOutcome:
    """Aggregated counts, verdict, and privacy-safe summary for ``--mode check``."""

    checked_at: str
    exit_code: int
    status: str
    summary: str
    reasons: list[str]
    folders_checked: int
    files_scanned: int
    dataless_count: int
    icloud_placeholder_count: int
    unreadable_entries: int
    excluded_folders: int
    destinations_count: int
    latest_backup_at: str | None
    latest_backup_age_days: int | None
    max_backup_age_days: int


def _real_run(
    argv: list[str], timeout: float
) -> subprocess.CompletedProcess[str]:  # pragma: no cover - real subprocess seam
    """Run *argv* via ``bounded_run`` without resolving ``tmutil`` from ``PATH``."""
    return bounded_run.run_bounded(argv, timeout=timeout)


def _local_now() -> datetime:  # pragma: no cover - real clock seam
    """Return the current timezone-aware local timestamp."""
    return datetime.now().astimezone()


def real_wiring() -> Wiring:
    """Return the real host seams for CLI execution."""
    return Wiring(
        run=_real_run,
        lstat=os.lstat,
        now=_local_now,
        stdout=sys.stdout,
        stderr=sys.stderr,
        platform=sys.platform,
        config_path=backup_schedule.default_config_path(),
        status_path=backup_schedule.default_status_path(),
        agents_dir=Path.home() / "Library" / "LaunchAgents",
        runner_script=RUNNER_SCRIPT,
        python_exe=Path(sys.executable),
        script_path=Path(__file__).resolve(),
        launchctl_factory=launchd_agent.real_launchctl,
    )


_EPILOG = """\
Prerequisites:
  macOS with Python 3.12 or later (never launches Music.app and never opens watched
  files). When --max-backup-age-days > 0, tmutil latestbackup requires Full Disk Access
  for your terminal or Apple Music Toolbox Runner.app; pass --max-backup-age-days 0 to
  skip it. Before --mode install, add "backup_check/backup_check.py" to the "scripts"
  array in runner/allowlist.json (if not already present) and run runner/runner.py
  install once.

Exit codes:
  0    healthy, installed, or uninstalled
  1    needs attention (offloaded files, excluded folder, no destination, stale backup,
       or runner allowlist mismatch in status)
  2    cannot judge or start (non-macOS, invalid args, missing/unreadable folder, Full
       Disk Access required, tmutil failure/timeout, or missing/stale status.json)
  130  interrupted (Ctrl-C)"""


def build_parser() -> argparse.ArgumentParser:
    """Build the named-option CLI parser with self-documenting defaults."""
    parser = stdio_utf8.EscapingArgumentParser(
        description="Check watched music folders for iCloud Drive offloads and Time "
        "Machine backup health. Read-only.",
        formatter_class=help_formatter.RawNoneHidingFormatter,
        epilog=_EPILOG,
    )
    parser.add_argument(
        "--mode", choices=MODES, default="check", help="Operation to perform."
    )
    parser.add_argument(
        "--path", action="append", type=Path, default=None, metavar="DIR",
        help="Watched directory (repeatable; check or install mode).",
    )  # fmt: skip
    parser.add_argument(
        "--use-config", action="store_true", default=False,
        help="In check mode, read paths and --max-backup-age-days from config.json "
        "(mutually exclusive with --path).",
    )  # fmt: skip
    parser.add_argument(
        "--max-backup-age-days", type=int,
        default=backup_schedule.DEFAULT_MAX_BACKUP_AGE_DAYS, metavar="N",
        help="Max latest Time Machine backup age in days (0 skips latestbackup).",
    )  # fmt: skip
    parser.add_argument(
        "--format", choices=FORMATS, default="text",
        help="Output format for check mode.",
    )  # fmt: skip
    parser.add_argument(
        "--record-status", action="store_true", default=False,
        help="In check mode, write verdict atomically (mode 0600) to status.json.",
    )  # fmt: skip
    parser.add_argument(
        "--max-status-age-days", type=int,
        default=backup_schedule.DEFAULT_MAX_STATUS_AGE_DAYS, metavar="D",
        help="Max status.json age in days before status reports stale (install mode).",
    )  # fmt: skip
    parser.add_argument(
        "--hour", type=int, default=backup_schedule.DEFAULT_HOUR, metavar="H",
        help="Local hour (0-23) for the daily LaunchAgent (install mode).",
    )  # fmt: skip
    parser.add_argument(
        "--minute", type=int, default=backup_schedule.DEFAULT_MINUTE, metavar="M",
        help="Local minute (0-59) for the daily LaunchAgent (install mode).",
    )  # fmt: skip
    parser.add_argument(
        "--remove-config", action="store_true", default=False,
        help="In uninstall mode, also remove saved config.json and status.json.",
    )  # fmt: skip
    return parser


class _CannotStart(Exception):
    """Raised when a run cannot start or complete due to host, arg, or setup errors."""


def _notice(stream: TextIO, text: str) -> None:
    """Write one escaped line to *stream*."""
    stdio_utf8.print_escaped(stdio_utf8.spell_unsafe(text), stream)


def _one_line(text: str) -> str:
    """Collapse whitespace and control chars into one line within ``STATUS_LINE_LIMIT``."""
    cleaned = " ".join(
        "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text).split()
    )
    limit = backup_schedule.STATUS_LINE_LIMIT
    return cleaned[: limit - 3].rstrip() + "..." if len(cleaned) > limit else cleaned


def _resolve_check_inputs(
    args: argparse.Namespace, wiring: Wiring
) -> tuple[tuple[Path, ...], int]:
    """Resolve watched paths and ``max_backup_age_days`` for ``--mode check``."""
    if args.use_config:
        if args.path is not None:
            raise _CannotStart("--use-config cannot be combined with --path")
        try:
            config = backup_schedule.load_config(wiring.config_path)
        except backup_schedule.ScheduleError as error:
            raise _CannotStart(str(error)) from None
        return config.paths, config.max_backup_age_days
    if not args.path:
        raise _CannotStart("check mode requires --path or --use-config")
    if args.max_backup_age_days < 0:
        raise _CannotStart(
            f"--max-backup-age-days must be non-negative, got {args.max_backup_age_days}"
        )
    return tuple(Path(os.path.abspath(p)) for p in args.path), args.max_backup_age_days


def _evaluate_checks(
    paths: tuple[Path, ...], max_backup_age_days: int, checked_at: str, wiring: Wiring
) -> _CheckOutcome:
    """Run folder scans and Time Machine queries, returning a privacy-safe outcome."""
    cannot_reasons: list[str] = []
    attention_reasons: list[str] = []
    files_scanned = dataless = placeholders = unreadable = excluded = destinations = 0
    latest: backup_tm.LatestBackup | None = None

    missing = 0
    symlinked = 0
    for folder in paths:
        try:
            info = wiring.lstat(folder)
        except OSError:
            missing += 1
            continue
        if stat.S_ISLNK(info.st_mode):
            symlinked += 1
        elif not stat.S_ISDIR(info.st_mode):
            missing += 1
    if symlinked:
        word = "directory" if symlinked == 1 else "directories"
        cannot_reasons.append(f"{symlinked} watched {word} is a symbolic link")
    if missing:
        word = "directory" if missing == 1 else "directories"
        cannot_reasons.append(f"{missing} watched {word} not found")
    if not cannot_reasons:
        for folder in paths:
            try:
                scan = backup_scan.scan_folder(folder, lstat=wiring.lstat)
            except OSError:
                cannot_reasons.append("folder scan failed")
                continue
            files_scanned += scan.files_scanned
            dataless += scan.dataless_count
            placeholders += scan.icloud_placeholder_count
            unreadable += scan.unreadable_entries
            try:
                if backup_tm.check_excluded(folder, run=wiring.run):
                    excluded += 1
            except backup_tm.TmError as error:
                cannot_reasons.append(f"Time Machine exclusion check failed: {error}")

        try:
            destinations = len(backup_tm.list_destinations(run=wiring.run))
            if destinations == 0:
                attention_reasons.append("no Time Machine destination configured")
        except backup_tm.TmError as error:
            cannot_reasons.append(f"Time Machine destination check failed: {error}")

        if max_backup_age_days > 0:
            try:
                latest = backup_tm.latest_backup(now=wiring.now(), run=wiring.run)
            except backup_tm.FdaRequiredError:
                cannot_reasons.append(_FDA_GUIDANCE)
            except backup_tm.TmError as error:
                cannot_reasons.append(
                    f"Time Machine latest backup check failed: {error}"
                )
            else:
                if latest.age_days > max_backup_age_days:
                    attention_reasons.append(
                        f"latest Time Machine backup is {latest.age_days}d old "
                        f"(max {max_backup_age_days}d)"
                    )

        if unreadable > 0:
            word = "entry" if unreadable == 1 else "entries"
            cannot_reasons.append(f"{unreadable} unreadable {word}")
        if dataless + placeholders > 0:
            attention_reasons.append(f"{dataless + placeholders} offloaded file(s)")
        if excluded > 0:
            attention_reasons.append(
                f"{excluded} watched folder(s) excluded from Time Machine"
            )

    if cannot_reasons:
        code, status, reasons = EXIT_CANNOT, "cannot_judge", cannot_reasons
        summary = _one_line(f"cannot judge: {'; '.join(cannot_reasons)}")
    elif attention_reasons:
        code, status, reasons = EXIT_ATTENTION, "attention", attention_reasons
        summary = _one_line(f"attention: {'; '.join(attention_reasons)}")
    else:
        code, status, reasons = EXIT_OK, "ok", []
        tail = (
            f"last backup {latest.age_days}d ago"
            if latest is not None
            else "latest backup check disabled"
        )
        summary = _one_line(
            f"ok: {len(paths)} folder(s), {files_scanned} file(s), 0 offloaded, {tail}"
        )

    return _CheckOutcome(
        checked_at=checked_at, exit_code=code, status=status, summary=summary,
        reasons=reasons, folders_checked=len(paths), files_scanned=files_scanned,
        dataless_count=dataless, icloud_placeholder_count=placeholders,
        unreadable_entries=unreadable, excluded_folders=excluded,
        destinations_count=destinations,
        latest_backup_at=latest.timestamp.isoformat() if latest is not None else None,
        latest_backup_age_days=latest.age_days if latest is not None else None,
        max_backup_age_days=max_backup_age_days,
    )  # fmt: skip


def _run_check(args: argparse.Namespace, wiring: Wiring) -> int:
    """Execute ``--mode check``, emit text or JSON, optionally record status, and exit."""
    paths, max_backup_age_days = _resolve_check_inputs(args, wiring)
    checked_at = wiring.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    outcome = _evaluate_checks(paths, max_backup_age_days, checked_at, wiring)

    if args.record_status:
        try:
            backup_schedule.save_status(
                wiring.status_path,
                backup_schedule.RecordedStatus(
                    checked_at=checked_at,
                    exit_code=outcome.exit_code,
                    line=outcome.summary,
                ),
            )
        except backup_schedule.ScheduleError as error:
            raise _CannotStart(str(error)) from None

    if args.format == "json":
        wiring.stdout.write(
            json.dumps(asdict(outcome), indent=2, sort_keys=True, ensure_ascii=False)
            + "\n"
        )
    else:
        _notice(wiring.stdout, outcome.summary)
    return outcome.exit_code


def _run_install(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    """Execute ``--mode install`` and return the process exit code."""
    if not args.path:
        raise _CannotStart("install mode requires at least one --path")
    config = backup_schedule.ScheduleConfig(
        paths=tuple(Path(os.path.abspath(item)) for item in args.path),
        max_backup_age_days=args.max_backup_age_days,
        max_status_age_days=args.max_status_age_days,
        hour=args.hour,
        minute=args.minute,
    )
    try:
        runner_exe = backup_schedule.locate_runner(
            wiring.runner_script, wiring.python_exe, wiring.script_path, run=wiring.run
        )
        plist_path = backup_schedule.install_schedule(
            config, config_path=wiring.config_path, runner_exe=runner_exe,
            python_exe=wiring.python_exe, script_path=wiring.script_path,
            agents_dir=wiring.agents_dir, run_launchctl=wiring.launchctl_factory(),
        )  # fmt: skip
    except backup_schedule.ScheduleError as error:
        raise _CannotStart(str(error)) from None
    _notice(wiring.stderr, f"{prog}: installed {plist_path.name}")
    return EXIT_OK


def _run_uninstall(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    """Execute ``--mode uninstall`` and return the process exit code."""
    try:
        backup_schedule.uninstall_schedule(
            config_path=wiring.config_path, status_path=wiring.status_path,
            agents_dir=wiring.agents_dir, remove_config=args.remove_config,
            run_launchctl=wiring.launchctl_factory(),
        )  # fmt: skip
    except backup_schedule.ScheduleError as error:
        raise _CannotStart(str(error)) from None
    _notice(wiring.stderr, f"{prog}: uninstalled {backup_schedule.AGENT_LABEL}")
    return EXIT_OK


def _run_status(wiring: Wiring) -> int:
    """Execute ``--mode status``, print one stdout line, and return its exit code."""

    def _check_runner() -> str | None:
        try:
            backup_schedule.locate_runner(
                wiring.runner_script, wiring.python_exe, wiring.script_path,
                run=wiring.run,
            )  # fmt: skip
        except backup_schedule.ScheduleError as error:
            return str(error)
        return None

    result = backup_schedule.evaluate_status(
        config_path=wiring.config_path,
        status_path=wiring.status_path,
        now=wiring.now(),
        check_runner=_check_runner,
    )
    _notice(wiring.stdout, result.line)
    return result.exit_code


def main(argv: Sequence[str] | None = None, *, wiring: Wiring | None = None) -> int:
    """Parse CLI options, dispatch the requested mode, and return the exit code."""
    stdio_utf8.force_utf8_streams(sys.stdout, sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    active = wiring or real_wiring()
    prog = parser.prog
    if active.platform != _DARWIN:
        _notice(
            active.stderr,
            f"{prog}: requires macOS, where Time Machine and launchd run; "
            f"this is {active.platform}",
        )
        return EXIT_CANNOT
    try:
        if args.mode == "check":
            return _run_check(args, active)
        if args.mode == "install":
            return _run_install(args, active, prog)
        if args.mode == "uninstall":
            return _run_uninstall(args, active, prog)
        return _run_status(active)
    except _CannotStart as refusal:
        _notice(active.stderr, f"{prog}: {refusal}")
        return EXIT_CANNOT
    except KeyboardInterrupt:
        _notice(active.stderr, f"{prog}: interrupted")
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover - CLI entry point; main() is tested
    sys.exit(main())
