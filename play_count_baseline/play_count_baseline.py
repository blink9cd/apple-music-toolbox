"""play_count_baseline: export or submit Music.app per-track play counts. Read-only.

The CLI entry point of the tool folder. Importing it puts the folder's private modules
under ``src/``, tag_refresh's ``src/`` (shared Music.app and report-file seams), and
shared utilities, each at one fixed place directly under the project root.

Supported modes:
- ``export`` (default): read Music.app track play counts and write a baseline JSON file
  (``--output``) or submit to the local listensmith store (``--submit``).
- ``install``: verify ``Apple Music Toolbox Runner.app`` via ``runner.py locate``,
  persist schedule config (mode 0600), and install the daily LaunchAgent.
- ``uninstall``: remove the daily LaunchAgent while keeping state (and config unless
  ``--remove-config`` is given).
- ``status``: print a health summary as one line (``--format text``) or structured JSON
  (``--format json``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TextIO

#: The private modules' folder, beside this file.
SRC_DIR: Final = Path(__file__).resolve().parent / "src"
#: tag_refresh's private modules, the Music.app seam this tool shares.
SEAM_DIR: Final = Path(__file__).resolve().parents[1] / "tag_refresh" / "src"
#: Sibling ``runner/runner.py`` CLI used to verify the signed LaunchAgent runner.
RUNNER_SCRIPT: Final = Path(__file__).resolve().parents[1] / "runner" / "runner.py"

sys.path[:0] = [str(SRC_DIR), str(SEAM_DIR)]
# The shared libraries, each at one fixed place: directly under the project root, which
# is this file's grandparent. Deliberately not a search up the ancestors: that would
# also put any same-named folder above the checkout on sys.path, and whatever it holds
# would be imported in place of the real module. See stdio_utf8/stdio_utf8.md, "How this
# project's tools import it".
sys.path += [
    str(Path(__file__).resolve().parents[1] / name)
    for name in ("stdio_utf8", "help_formatter", "atomic_write", "launchd_agent")
]

import baseline_export  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_schedule  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_schema  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_status  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_submit  # noqa: E402 - import follows the sys.path bootstrap above
import help_formatter  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - import follows the sys.path bootstrap above
import stdio_utf8  # noqa: E402 - import follows the sys.path bootstrap above

#: The version every baseline names as its ``submission_client_version``.
VERSION: Final = "0.1.0"
#: The one platform Music.app, ``osascript``, and ``launchd`` exist on.
_DARWIN: Final = "darwin"
#: Supported CLI modes and status output formats.
MODES: Final = ("export", "install", "uninstall", "status")
FORMATS: Final = ("text", "json")
#: Tracks listed per AppleScript call.
BATCH_TRACKS: Final = 1000
#: Exit codes: written/ok, refused/attention, cannot start/run, interrupted.
EXIT_WRITTEN, EXIT_REFUSED, EXIT_CANNOT, EXIT_INTERRUPTED = 0, 1, 2, 130


@dataclass(frozen=True)
class Wiring:
    """External seams reached by a run: runner, clock, streams, platform, and host paths."""

    run: music_calls.Runner
    now: Callable[[], float]
    stderr: TextIO
    platform: str
    post: baseline_submit.PostFn = baseline_submit.real_post
    home: Path | None = None
    stdout: TextIO | None = None
    config_path: Path | None = None
    agents_dir: Path | None = None
    runner_script: Path | None = None
    python_exe: Path | None = None
    script_path: Path | None = None
    launchctl_factory: Callable[[], launchd_agent.Launchctl] | None = None
    environment: Mapping[str, str] | None = None


def real_wiring() -> Wiring:
    """The real seams: ``osascript``, the clock, and this process's stderr and platform."""
    return Wiring(music_calls.real_run, time.time, sys.stderr, sys.platform)


_EPILOG = """\
Prerequisites:
  macOS, with Music.app already running for --mode export: it is asked whether it is
  running and is never launched by this tool, and it is only ever read from. The
  terminal or Apple Music Toolbox Runner.app needs Automation permission for Music.
  The toolbox's contract extra, pip install '.[contract]', checks the baseline against
  the listensmith contract before it is written or submitted; without it the run exits
  2 before reading anything.

Loading a file manually:
  listensmith store import --path FILE

Exit codes:
  0    baseline written/submitted, skipped cleanly under --if-running, installed,
       uninstalled, or status healthy
  1    refused or needs attention (library changed, short batch, unparsed row, schema
       or read-back failure, store 4xx rejection, stale submission, pending backlog,
       or runner mismatch)
  2    cannot start or run (non-macOS, invalid options, target exists or lies inside a
       git tree, missing contract extra, Music.app not running, AppleScript error,
       missing config, or write/launchd error)
  75   status only: runner lookup timed out and nothing else is wrong
  130  interrupted (Ctrl-C)"""


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser for export, install, uninstall, and status modes."""
    parser = stdio_utf8.EscapingArgumentParser(
        description="Write Music.app's per-track play counts as a listensmith baseline "
        "file, submit them to the local store, or manage its daily schedule. Read-only.",
        formatter_class=help_formatter.RawNoneHidingFormatter,
        epilog=_EPILOG,
    )
    parser.add_argument(
        "--mode",
        choices=MODES,
        default="export",
        help="Operation to perform.",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default="text",
        help="Output format for status mode.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        metavar="FILE",
        help="The baseline file to write, at mode 0600 (export mode; refused when it "
        "exists already, its folder does not, or it lies inside a git working tree).",
    )
    parser.add_argument(
        "--submit",
        action="store_true",
        default=None,
        help="Submit the baseline to the local listensmith store over loopback HTTP, "
        "skipping unchanged snapshots and spooling offline when the store is down.",
    )
    parser.add_argument(
        "--if-running",
        action="store_true",
        default=None,
        help="Exit 0 cleanly with a notice when Music.app is not running.",
    )
    parser.add_argument(
        "--hour",
        type=int,
        default=baseline_schedule.DEFAULT_HOUR,
        metavar="H",
        help="Local hour (0-23) for the daily LaunchAgent in install mode.",
    )
    parser.add_argument(
        "--minute",
        type=int,
        default=baseline_schedule.DEFAULT_MINUTE,
        metavar="M",
        help="Local minute (0-59) for the daily LaunchAgent in install mode.",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=baseline_schedule.DEFAULT_MAX_AGE_DAYS,
        metavar="D",
        help="Maximum days since last successful submission before status flags attention.",
    )
    parser.add_argument(
        "--remove-config",
        action="store_true",
        default=None,
        help="In uninstall mode, also remove the saved schedule config file.",
    )
    return parser


def _resolved_home(wiring: Wiring) -> Path:
    return wiring.home if wiring.home is not None else Path.home()


def _resolved_config_path(wiring: Wiring, home: Path) -> Path:
    return (
        wiring.config_path
        if wiring.config_path is not None
        else baseline_schedule.config_path(home)
    )


def _resolved_agents_dir(wiring: Wiring, home: Path) -> Path:
    return (
        wiring.agents_dir
        if wiring.agents_dir is not None
        else home / "Library" / "LaunchAgents"
    )


def _resolved_runner_paths(wiring: Wiring) -> tuple[Path, Path, Path]:
    runner_script = (
        wiring.runner_script if wiring.runner_script is not None else RUNNER_SCRIPT
    )
    python_exe = (
        wiring.python_exe if wiring.python_exe is not None else Path(sys.executable)
    )
    script_path = (
        wiring.script_path
        if wiring.script_path is not None
        else Path(__file__).resolve()
    )
    return runner_script, python_exe, script_path


def _run_install(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    home = _resolved_home(wiring)
    config = baseline_schedule.ScheduleConfig(
        hour=args.hour,
        minute=args.minute,
        max_age_days=args.max_age_days,
    )
    runner_script, python_exe, script_path = _resolved_runner_paths(wiring)
    launchctl = (
        wiring.launchctl_factory()
        if wiring.launchctl_factory is not None
        else launchd_agent.real_launchctl()
    )
    try:
        baseline_schedule.validate_config(config)
        runner_exe = baseline_schedule.locate_runner(
            runner_script, python_exe, script_path, run=wiring.run
        )
        plist_path = baseline_schedule.install_schedule(
            config,
            config_path=_resolved_config_path(wiring, home),
            runner_exe=runner_exe,
            python_exe=python_exe,
            script_path=script_path,
            agents_dir=_resolved_agents_dir(wiring, home),
            run_launchctl=launchctl,
            environment=wiring.environment,
            home=home,
        )
    except baseline_schedule.ScheduleError as error:
        raise baseline_export.CannotStart(str(error)) from None
    baseline_export.notice(wiring.stderr, f"{prog}: installed {plist_path.name}")
    return EXIT_WRITTEN


def _run_uninstall(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    home = _resolved_home(wiring)
    launchctl = (
        wiring.launchctl_factory()
        if wiring.launchctl_factory is not None
        else launchd_agent.real_launchctl()
    )
    try:
        baseline_schedule.uninstall_schedule(
            config_path=_resolved_config_path(wiring, home),
            agents_dir=_resolved_agents_dir(wiring, home),
            remove_config=bool(args.remove_config),
            run_launchctl=launchctl,
        )
    except baseline_schedule.ScheduleError as error:
        raise baseline_export.CannotStart(str(error)) from None
    baseline_export.notice(
        wiring.stderr, f"{prog}: uninstalled {baseline_schedule.AGENT_LABEL}"
    )
    return EXIT_WRITTEN


def _run_status(args: argparse.Namespace, wiring: Wiring) -> int:
    home = _resolved_home(wiring)
    stdout = wiring.stdout if wiring.stdout is not None else sys.stdout
    runner_script, python_exe, script_path = _resolved_runner_paths(wiring)
    result = baseline_status.check_status(
        config_path=_resolved_config_path(wiring, home),
        state_dir=baseline_submit.default_state_dir(home),
        now=wiring.now(),
        check_runner=baseline_status.runner_check(
            runner_script, python_exe, script_path, wiring.run
        ),
    )
    if args.format == "json":
        stdout.write(json.dumps(result.as_json()) + "\n")
    else:
        baseline_export.notice(stdout, result.line)
    return result.exit_code


def main(argv: Sequence[str] | None = None, *, wiring: Wiring | None = None) -> int:
    """Parse CLI options, dispatch the requested mode, and return the exit code."""
    stdio_utf8.force_utf8_streams(sys.stdout, sys.stderr)
    parser = build_parser()
    args = parser.parse_args(argv)
    wiring = wiring or real_wiring()
    stream, prog = wiring.stderr, parser.prog
    if wiring.platform != _DARWIN:
        baseline_export.notice(
            stream,
            f"{prog}: needs macOS, where Music.app runs; this is {wiring.platform}",
        )
        return EXIT_CANNOT
    try:
        if args.mode == "install":
            return _run_install(args, wiring, prog)
        if args.mode == "uninstall":
            return _run_uninstall(args, wiring, prog)
        if args.mode == "status":
            return _run_status(args, wiring)
        output = Path(os.path.abspath(args.output)) if args.output is not None else None
        summary, submit_result = baseline_export.run_export(
            output,
            submit=bool(args.submit),
            if_running=bool(args.if_running),
            run=wiring.run,
            now=wiring.now,
            stderr=wiring.stderr,
            post=wiring.post,
            home=_resolved_home(wiring),
            prog=prog,
            version=VERSION,
            batch_tracks=BATCH_TRACKS,
        )
    except baseline_export.MusicNotRunning as skipped:
        baseline_export.notice(stream, f"{prog}: {skipped}")
        return EXIT_WRITTEN
    except (baseline_export.CannotStart, baseline_schema.ContractMissing) as refusal:
        baseline_export.notice(stream, f"{prog}: {refusal}")
        return EXIT_CANNOT
    except baseline_export.Refused as refusal:
        baseline_export.notice(stream, f"{prog}: {refusal}")
        for detail in refusal.details:
            baseline_export.notice(stream, f"  {detail}")
        return EXIT_REFUSED
    except KeyboardInterrupt:
        detail = (
            "interrupted; nothing written"
            if args.mode == "export" and not args.submit
            else "interrupted; state may be incomplete"
        )
        baseline_export.notice(stream, f"{prog}: {detail}")
        return EXIT_INTERRUPTED
    except baseline_export.InterruptedUnconfirmed:
        baseline_export.notice(
            stream, f"{prog}: interrupted; --output was written but not confirmed"
        )
        return EXIT_INTERRUPTED
    baseline_export.report_summary(stream, summary)
    if submit_result is not None:
        baseline_export.report_submit(stream, submit_result)
    return EXIT_WRITTEN


if __name__ == "__main__":  # pragma: no cover - the CLI entry point; main() is tested
    sys.exit(main())
