"""curation_export: export Music.app track curation and user playlists to JSON. Read-only.

The CLI entry point for ``curation_export``. Importing it places the tool's private
modules under ``src/``, tag_refresh's ``src/`` (shared Music.app call and report-file
seams), and the shared libraries, each at one fixed place directly under the project
root.

Supported modes:
- ``export``: read Music.app track ratings, favorites, dislikes, and non-special user
  playlists into a single file (``--output``) or a dated snapshot in ``--output-dir``.
- ``install``: verify ``Apple Music Toolbox Runner.app`` via ``runner.py locate``,
  persist schedule config (mode 0600), and install the daily LaunchAgent.
- ``uninstall``: remove the daily LaunchAgent while keeping snapshots intact.
- ``status``: print a single-line health summary.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final, TextIO

#: Private modules folder beside this entry point.
SRC_DIR: Final = Path(__file__).resolve().parent / "src"
#: Sibling ``tag_refresh/src/`` folder holding the shared Music.app and file seams.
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
    for name in (
        "stdio_utf8",
        "help_formatter",
        "bounded_run",
        "atomic_write",
        "launchd_agent",
    )
]

import curation_calls  # noqa: E402 - import follows the sys.path bootstrap above
import curation_map  # noqa: E402 - import follows the sys.path bootstrap above
import curation_rows  # noqa: E402 - import follows the sys.path bootstrap above
import curation_schedule  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store  # noqa: E402 - import follows the sys.path bootstrap above
import help_formatter  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - import follows the sys.path bootstrap above
import report_file  # noqa: E402 - import follows the sys.path bootstrap above
import stdio_utf8  # noqa: E402 - import follows the sys.path bootstrap above

#: The one platform where Music.app, osascript, and launchd exist.
_DARWIN: Final = "darwin"
#: Supported CLI modes.
MODES: Final = ("export", "install", "uninstall", "status")
#: Exit codes: ok, refused/attention, cannot start/run, interrupted.
EXIT_OK: Final = 0
EXIT_REFUSED: Final = 1
EXIT_CANNOT: Final = 2
EXIT_INTERRUPTED: Final = 130


@dataclass(frozen=True)
class Wiring:
    """External seams reached by a run: runners, clocks, streams, paths, and platform."""

    run: music_calls.Runner
    now: Callable[[], datetime]
    today: Callable[[], date]
    stdout: TextIO
    stderr: TextIO
    platform: str
    config_path: Path
    agents_dir: Path
    runner_script: Path
    python_exe: Path
    script_path: Path
    launchctl_factory: Callable[[], launchd_agent.Launchctl]


def _utc_now() -> datetime:  # pragma: no cover - real clock seam
    return datetime.now(UTC)


def _local_today() -> date:  # pragma: no cover - real clock seam
    return date.today()


def real_wiring() -> Wiring:
    """Return the real host seams for CLI execution."""
    return Wiring(
        run=music_calls.real_run,
        now=_utc_now,
        today=_local_today,
        stdout=sys.stdout,
        stderr=sys.stderr,
        platform=sys.platform,
        config_path=curation_schedule.default_config_path(),
        agents_dir=Path.home() / "Library" / "LaunchAgents",
        runner_script=RUNNER_SCRIPT,
        python_exe=Path(sys.executable),
        script_path=Path(__file__).resolve(),
        launchctl_factory=launchd_agent.real_launchctl,
    )


_EPILOG = """\
Prerequisites:
  macOS with Music.app already running for --mode export (this tool never launches
  Music.app and never modifies library state). Grant Automation permission to your
  terminal or to Apple Music Toolbox Runner.app for scheduled runs. Before running
  --mode install, add "curation_export/curation_export.py" to the "scripts" array in
  runner/allowlist.json (if not already present) and run runner/runner.py install once
  so Apple Music Toolbox Runner.app seals curation_export.py in its allowlist.

Exit codes:
  0    exported, skipped cleanly under --if-running, installed, uninstalled, or healthy
  1    refused or needs attention (library changed mid-run, short batch, unparsed row,
       failed read-back, stale or missing snapshot in status, or runner mismatch)
  2    cannot start or run (non-macOS, invalid arguments, target inside a git tree,
       Music.app not running without --if-running, AppleScript failure or timeout,
       missing config, or write/launchd error)
  130  interrupted (Ctrl-C)"""


def build_parser() -> argparse.ArgumentParser:
    """Build the named-option CLI parser with self-documenting defaults."""
    parser = stdio_utf8.EscapingArgumentParser(
        description="Export Music.app track ratings, favorites, dislikes, and user "
        "playlists to a dated JSON snapshot. Read-only.",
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
        "--output",
        type=Path,
        default=None,
        metavar="FILE",
        help="Write one snapshot to FILE (export mode; no-clobber; mutually exclusive "
        "with --output-dir).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        metavar="DIR",
        help="Directory for dated music-curation-YYYY-MM-DD.json snapshots (export or "
        "install mode; refused inside a git working tree).",
    )
    parser.add_argument(
        "--if-running",
        action="store_true",
        default=False,
        help=(
            "In export mode, print a one-line notice to stderr and exit 0 "
            "when Music.app is not running."
        ),
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=curation_schedule.DEFAULT_KEEP,
        metavar="N",
        help="Newest dated snapshots to retain in --output-dir (0 disables pruning).",
    )
    parser.add_argument(
        "--hour",
        type=int,
        default=curation_schedule.DEFAULT_HOUR,
        metavar="H",
        help="Local hour (0-23) for the daily LaunchAgent in install mode.",
    )
    parser.add_argument(
        "--minute",
        type=int,
        default=curation_schedule.DEFAULT_MINUTE,
        metavar="M",
        help="Local minute (0-59) for the daily LaunchAgent in install mode.",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=curation_schedule.DEFAULT_MAX_AGE_DAYS,
        metavar="D",
        help="Maximum snapshot age in days before status reports attention.",
    )
    parser.add_argument(
        "--remove-config",
        action="store_true",
        default=False,
        help="In uninstall mode, also remove the saved schedule config file.",
    )
    return parser


class _CannotStart(Exception):
    """Raised when a run cannot start or complete due to host/arg/call errors (exit 2)."""


class _Refused(Exception):
    """Raised when library data or read-back validation is refused (exit 1)."""


def _notice(stream: TextIO, text: str) -> None:
    """Write one escaped line to *stream*."""
    stdio_utf8.print_escaped(stdio_utf8.spell_unsafe(text), stream)


def _failed_call(stage: str, error: music_calls.MusicCallError) -> _CannotStart:
    """Format a Music.app call failure without leaking raw osascript stderr text."""
    kind = "timed out" if isinstance(error, music_calls.CallTimedOut) else "failed"
    number = music_calls.error_number(error.reason)
    told = "no error number" if number is None else f"error {number}"
    return _CannotStart(f"Music.app {kind} at {stage} ({told})")


@contextlib.contextmanager
def _asking(stage: str) -> Iterator[None]:
    """Translate `MusicCallError` inside the block into a privacy-safe `_CannotStart`."""
    try:
        yield
    except music_calls.MusicCallError as error:
        raise _failed_call(stage, error) from None


def _validate_export_target(
    args: argparse.Namespace,
) -> tuple[Path | None, Path | None]:
    """Validate ``--output`` / ``--output-dir`` before contacting Music.app."""
    if (args.output is None) == (args.output_dir is None):
        raise _CannotStart(
            "export mode requires exactly one of --output or --output-dir"
        )
    if args.output is not None:
        target = Path(os.path.abspath(args.output))
        if os.path.lexists(target):
            raise _CannotStart(f"--output {target} already exists")
        reason = report_file.refusal(target)
        if reason is not None:
            raise _CannotStart(f"--output: {reason}")
        return target, None
    if args.keep < 0:
        raise _CannotStart(f"--keep must be non-negative, got {args.keep}")
    output_dir = Path(os.path.abspath(args.output_dir))
    if not output_dir.is_dir():
        raise _CannotStart(f"--output-dir {output_dir} is not a directory")
    tree = report_file.working_tree_of(output_dir / ".probe")
    if tree is not None:
        raise _CannotStart(
            f"--output-dir {output_dir} is inside git working tree {tree}"
        )
    return None, output_dir


def _read_tracks(wiring: Wiring) -> tuple[curation_rows.RawTrack, ...]:
    """Count, scan in batches, and recount library tracks; refuse any inconsistency."""
    with _asking("the track count"):
        total = music_calls.count_tracks(run=wiring.run)
    rows: list[curation_rows.RawTrack] = []
    unparsed = 0
    for first in range(1, total + 1, curation_calls.BATCH_TRACKS):
        last = min(first + curation_calls.BATCH_TRACKS - 1, total)
        _notice(wiring.stderr, f"tracks {first}-{last} of {total}")
        with _asking(f"the list of tracks {first}-{last}"):
            reply = curation_calls.list_curation_tracks(first, last, run=wiring.run)
        parsed = curation_rows.parse_track_rows(reply)
        answered = len(parsed.rows) + parsed.unparsed
        asked = last - first + 1
        if answered != asked:
            raise _Refused(
                f"tracks {first}-{last} answered {answered} row(s) for {asked} tracks"
            )
        rows.extend(parsed.rows)
        unparsed += parsed.unparsed
    with _asking("the track recount"):
        recount = music_calls.count_tracks(run=wiring.run)
    if recount != total:
        raise _Refused(
            f"Music.app library changed during the read ({total} track(s), then {recount})"
        )
    if unparsed:
        raise _Refused(f"{unparsed} track row(s) could not be read")
    return tuple(rows)


def _read_playlists(
    wiring: Wiring,
) -> tuple[tuple[curation_rows.RawPlaylist, ...], dict[str, tuple[str, ...]]]:
    """Read all non-special user playlists and track IDs for each non-folder playlist."""
    with _asking("the playlist list"):
        reply = curation_calls.list_playlists(run=wiring.run)
    parsed_playlists = curation_rows.parse_playlist_rows(reply)
    if parsed_playlists.unparsed:
        raise _Refused(f"{parsed_playlists.unparsed} playlist row(s) could not be read")
    playlist_tracks: dict[str, tuple[str, ...]] = {}
    for playlist in parsed_playlists.rows:
        if playlist.kind == "folder":
            continue
        with _asking(f"playlist tracks ({playlist.persistent_id})"):
            pt_reply = curation_calls.list_playlist_tracks(
                playlist.playlist_id, playlist.persistent_id, run=wiring.run
            )
        parsed_ids = curation_rows.parse_playlist_track_ids(pt_reply)
        if parsed_ids.unparsed:
            raise _Refused(
                f"{parsed_ids.unparsed} playlist track row(s) could not be read"
            )
        playlist_tracks[playlist.persistent_id] = parsed_ids.persistent_ids
    return parsed_playlists.rows, playlist_tracks


def _report_summary(stream: TextIO, summary: curation_map.ExportSummary) -> None:
    """Write aggregate counts only to *stream* (never track or playlist names)."""
    _notice(stream, f"library tracks scanned: {summary.library_tracks_scanned}")
    _notice(stream, f"tracks exported: {summary.tracks_exported}")
    _notice(stream, f"tracks rated: {summary.tracks_rated}")
    _notice(stream, f"tracks favorited: {summary.tracks_favorited}")
    _notice(stream, f"tracks disliked: {summary.tracks_disliked}")
    _notice(stream, f"playlists exported: {summary.playlists_exported}")
    _notice(stream, f"folders exported: {summary.folders_exported}")
    _notice(stream, f"smart playlists exported: {summary.smart_playlists_exported}")


def _run_export(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    """Execute ``--mode export`` and return the process exit code."""
    target, output_dir = _validate_export_target(args)
    with _asking("the probe"):
        running = music_calls.is_running(run=wiring.run)
    if not running:
        if args.if_running:
            _notice(wiring.stderr, f"{prog}: Music.app is not running; skipped")
            return EXIT_OK
        raise _CannotStart("start Music.app first; this tool never launches it")

    exported_at = wiring.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    tracks = _read_tracks(wiring)
    playlists, playlist_tracks = _read_playlists(wiring)
    document, summary = curation_map.build_document(
        tracks, playlists, playlist_tracks, exported_at=exported_at
    )
    try:
        if target is not None:
            curation_store.write_single_file(target, document)
        else:
            assert output_dir is not None
            curation_store.write_dated_snapshot(
                output_dir, document, on_date=wiring.today(), keep=args.keep
            )
    except curation_store.StoreError as error:
        message = str(error)
        if "read-back" in message or "read back" in message:
            raise _Refused(message) from None
        raise _CannotStart(message) from None
    _report_summary(wiring.stderr, summary)
    return EXIT_OK


def _run_install(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    """Execute ``--mode install`` and return the process exit code."""
    if args.output_dir is None:
        raise _CannotStart("install mode requires --output-dir")
    config = curation_schedule.ScheduleConfig(
        output_dir=Path(os.path.abspath(args.output_dir)),
        keep=args.keep,
        max_age_days=args.max_age_days,
        hour=args.hour,
        minute=args.minute,
    )
    try:
        runner_exe = curation_schedule.locate_runner(
            wiring.runner_script,
            wiring.python_exe,
            wiring.script_path,
            run=wiring.run,
        )
        plist_path = curation_schedule.install_schedule(
            config,
            config_path=wiring.config_path,
            runner_exe=runner_exe,
            python_exe=wiring.python_exe,
            script_path=wiring.script_path,
            agents_dir=wiring.agents_dir,
            run_launchctl=wiring.launchctl_factory(),
        )
    except curation_schedule.ScheduleError as error:
        raise _CannotStart(str(error)) from None
    _notice(wiring.stderr, f"{prog}: installed {plist_path.name}")
    return EXIT_OK


def _run_uninstall(args: argparse.Namespace, wiring: Wiring, prog: str) -> int:
    """Execute ``--mode uninstall`` and return the process exit code."""
    try:
        curation_schedule.uninstall_schedule(
            config_path=wiring.config_path,
            agents_dir=wiring.agents_dir,
            remove_config=args.remove_config,
            run_launchctl=wiring.launchctl_factory(),
        )
    except curation_schedule.ScheduleError as error:
        raise _CannotStart(str(error)) from None
    _notice(wiring.stderr, f"{prog}: uninstalled {curation_schedule.AGENT_LABEL}")
    return EXIT_OK


def _run_status(wiring: Wiring) -> int:
    """Execute ``--mode status``, print one stdout line, and return its exit code."""

    def _check_runner() -> str | None:
        try:
            curation_schedule.locate_runner(
                wiring.runner_script,
                wiring.python_exe,
                wiring.script_path,
                run=wiring.run,
            )
        except curation_schedule.ScheduleError as error:
            return str(error)
        return None

    result = curation_schedule.evaluate_status(
        config_path=wiring.config_path,
        today=wiring.today(),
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
            f"{prog}: requires macOS, where Music.app and launchd run; "
            f"this is {active.platform}",
        )
        return EXIT_CANNOT
    try:
        if args.mode == "export":
            return _run_export(args, active, prog)
        if args.mode == "install":
            return _run_install(args, active, prog)
        if args.mode == "uninstall":
            return _run_uninstall(args, active, prog)
        return _run_status(active)
    except _CannotStart as refusal:
        _notice(active.stderr, f"{prog}: {refusal}")
        return EXIT_CANNOT
    except _Refused as refusal:
        _notice(active.stderr, f"{prog}: {refusal}")
        return EXIT_REFUSED
    except report_file.InterruptedAfterPublish:
        _notice(
            active.stderr,
            f"{prog}: interrupted; snapshot was written but not confirmed",
        )
        return EXIT_INTERRUPTED
    except KeyboardInterrupt:
        _notice(active.stderr, f"{prog}: interrupted")
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover - CLI entry point; main() is tested
    sys.exit(main())
