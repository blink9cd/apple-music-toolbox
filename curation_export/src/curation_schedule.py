"""Schedule config persistence, runner lookup, LaunchAgent wiring, and status checks.

Every host operation goes through an injected runner or `launchd_agent.Launchctl` so
tests exercise all branches without invoking real ``launchctl`` or ``runner.py``.
Configuration files are written atomically with mode 0600 inside a 0700 directory and
read back without following symbolic links.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

#: Sibling ``tag_refresh/src/`` folder holding the shared git-tree guard.
_SEAM_DIR: Final = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
#: Shared libraries at fixed sibling folders directly under the project root.
_LIBRARIES: Final = ("atomic_write", "launchd_agent", "os_schedule_gen")

sys.path += [
    str(_SEAM_DIR),
    *(str(Path(__file__).resolve().parents[2] / name) for name in _LIBRARIES),
]

import atomic_write  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store  # noqa: E402 - sibling src/ module
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above
import os_schedule_gen  # noqa: E402 - import follows the sys.path bootstrap above
import report_file  # noqa: E402 - import follows the sys.path bootstrap above

#: LaunchAgent label and plist stem for the daily curation export.
AGENT_LABEL: Final[str] = "local.music-curation-export.daily"
#: Bundle identifier of Apple Music Toolbox Runner for macOS Login Items grouping.
RUNNER_BUNDLE_ID: Final[str] = "local.apple-music-toolbox.runner"
#: Default daily schedule clock hour (local time, 24-hour clock).
DEFAULT_HOUR: Final[int] = 7
#: Default daily schedule clock minute (local time).
DEFAULT_MINUTE: Final[int] = 0
#: Default number of dated snapshots retained by pruning.
DEFAULT_KEEP: Final[int] = 30
#: Default maximum age in days before ``--mode status`` flags a snapshot as stale.
DEFAULT_MAX_AGE_DAYS: Final[int] = 7

#: Timeout in seconds for one ``runner.py locate`` subprocess invocation.
LOCATE_TIMEOUT_SECONDS: Final[float] = 15.0
#: Maximum accepted byte size of ``config.json`` when reading with ``O_NOFOLLOW``.
CONFIG_MAX_BYTES: Final[int] = 64 * 1024
#: File mode for persisted schedule configuration (private to the running account).
CONFIG_FILE_MODE: Final[int] = 0o600
#: Directory mode for the configuration folder (private to the running account).
CONFIG_DIR_MODE: Final[int] = 0o700
#: Maximum character length of a single-line status summary.
STATUS_LINE_LIMIT: Final[int] = 199
#: Prefix stripped from ``runner.py`` refusal lines.
_RUNNER_ERROR_PREFIX: Final[str] = "ERROR:"

#: Subprocess runner callable matching ``music_calls.Runner``.
Runner = Callable[[list[str], float], subprocess.CompletedProcess[str]]
#: Launchd host handle passed straight through to ``launchd_agent``.
LaunchctlRunner = launchd_agent.Launchctl
#: The fstab the real host hands `agent_environment`: none, as nothing is routed here.
LIVE_FSTAB: Path | None = None


def agent_environment(home: Path, fstab: Path | None) -> dict[str, str]:
    """Return environment variables beside PATH for the LaunchAgent plist."""
    del home, fstab
    return {}


@dataclass(frozen=True)
class ScheduleConfig:
    """Persisted configuration for the scheduled daily curation export."""

    output_dir: Path
    keep: int = DEFAULT_KEEP
    max_age_days: int = DEFAULT_MAX_AGE_DAYS
    hour: int = DEFAULT_HOUR
    minute: int = DEFAULT_MINUTE


@dataclass(frozen=True)
class StatusResult:
    """Exit code and single-line summary returned by :func:`evaluate_status`."""

    exit_code: int
    line: str


class ScheduleError(Exception):
    """Raised when configuration, runner lookup, or LaunchAgent setup fails."""


def default_config_path() -> Path:
    """Return the default per-user schedule configuration file path."""
    return (
        Path.home()
        / "Library"
        / "Application Support"
        / "apple_music_toolbox"
        / "curation_export"
        / "config.json"
    )


def _require_int(
    value: object,
    *,
    name: str,
    minimum: int,
    maximum: int | None = None,
) -> int:
    """Return *value* as a plain ``int`` within bounds, strictly rejecting ``bool``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScheduleError(f"{name} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise ScheduleError(f"{name} is out of range: {value}")
    return value


def _validate_output_dir(raw: str) -> None:
    """Validate that *raw* is an absolute path with no NUL or control characters."""
    if not raw.strip() or raw == ".":
        raise ScheduleError("output_dir must be a non-empty path")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ScheduleError("output_dir must not contain control characters")
    if not Path(raw).is_absolute():
        raise ScheduleError("output_dir must be an absolute path")


def _ensure_private_dir(folder: Path) -> None:
    """Create *folder* if needed and tighten its mode to 0700 without following links."""
    folder.mkdir(mode=CONFIG_DIR_MODE, parents=True, exist_ok=True)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    fd = os.open(folder, flags)
    try:
        if (
            sys.platform != "win32"
            and stat.S_IMODE(os.fstat(fd).st_mode) & ~CONFIG_DIR_MODE
        ):
            os.fchmod(fd, CONFIG_DIR_MODE)
    finally:
        os.close(fd)


def _validate_config(config: ScheduleConfig) -> None:
    """Validate every field of *config*, raising :class:`ScheduleError` if invalid."""
    _validate_output_dir(str(config.output_dir))
    _require_int(config.keep, name="keep", minimum=0)
    _require_int(config.max_age_days, name="max_age_days", minimum=1)
    _require_int(config.hour, name="hour", minimum=0, maximum=23)
    _require_int(config.minute, name="minute", minimum=0, maximum=59)


def save_config(path: Path, config: ScheduleConfig) -> None:
    """Persist *config* atomically at *path* with mode 0600 inside a 0700 directory."""
    _validate_config(config)
    try:
        _ensure_private_dir(path.parent)
    except OSError as error:
        raise ScheduleError(
            f"cannot prepare config directory: {error.strerror or error}"
        ) from error
    payload = (
        json.dumps(
            {
                "hour": config.hour,
                "keep": config.keep,
                "max_age_days": config.max_age_days,
                "minute": config.minute,
                "output_dir": str(config.output_dir),
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )
    try:
        atomic_write.replace_text(path, payload, mode=CONFIG_FILE_MODE)
    except OSError as error:
        raise ScheduleError(
            f"cannot write config file: {error.strerror or error}"
        ) from error


def load_config(path: Path) -> ScheduleConfig:
    """Read and validate a :class:`ScheduleConfig` from *path* without following links."""
    try:
        raw = atomic_write.read_bytes_nofollow(path, max_bytes=CONFIG_MAX_BYTES).data
    except OSError as error:
        raise ScheduleError(
            f"cannot read config file: {error.strerror or error}"
        ) from error
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ScheduleError(f"config file is not valid JSON: {error}") from error
    if not isinstance(parsed, dict):
        raise ScheduleError("config file must contain a JSON object")
    raw_dir = parsed.get("output_dir")
    if not isinstance(raw_dir, str):
        raise ScheduleError("output_dir must be a non-empty string")
    _validate_output_dir(raw_dir)
    return ScheduleConfig(
        output_dir=Path(raw_dir),
        keep=_require_int(parsed.get("keep"), name="keep", minimum=0),
        max_age_days=_require_int(
            parsed.get("max_age_days"), name="max_age_days", minimum=1
        ),
        hour=_require_int(parsed.get("hour"), name="hour", minimum=0, maximum=23),
        minute=_require_int(parsed.get("minute"), name="minute", minimum=0, maximum=59),
    )


def _sanitize_single_line(text: str) -> str:
    """Collapse control characters and newlines into single spaces and trim length."""
    cleaned = " ".join(
        "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text).split()
    )
    if len(cleaned) > STATUS_LINE_LIMIT:
        return cleaned[: STATUS_LINE_LIMIT - 3].rstrip() + "..."
    return cleaned


def locate_runner(
    runner_script: Path,
    python_exe: Path,
    script_path: Path,
    *,
    run: Runner,
) -> Path:
    """Ask ``runner.py locate`` for the installed runner executable and verify it exists."""
    argv = [
        str(python_exe),
        str(runner_script),
        "locate",
        "--python",
        str(python_exe),
        "--script",
        str(script_path),
    ]
    try:
        completed = run(argv, LOCATE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise ScheduleError("runner locate timed out") from error
    except OSError as error:
        raise ScheduleError(
            f"cannot run runner locate: {error.strerror or error}"
        ) from error
    if completed.returncode != 0:
        err_lines = [
            line.strip()
            for line in (completed.stderr or completed.stdout).splitlines()
            if line.strip()
        ]
        detail = (
            _sanitize_single_line(
                err_lines[-1].removeprefix(_RUNNER_ERROR_PREFIX).strip()
            )
            if err_lines
            else ""
        )
        suffix = f": {detail}" if detail else ""
        raise ScheduleError(
            f"runner locate failed (exit {completed.returncode}){suffix}"
        )
    out_lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if len(out_lines) != 1:
        raise ScheduleError(
            f"runner locate returned {len(out_lines)} lines, expected 1"
        )
    candidate = Path(out_lines[0])
    if not candidate.is_file():
        raise ScheduleError(f"located runner executable does not exist: {candidate}")
    return candidate


def _render_plist(
    config: ScheduleConfig,
    *,
    runner_exe: Path,
    python_exe: Path,
    script_path: Path,
    environment: Mapping[str, str],
) -> bytes:
    """Build the LaunchAgent plist bytes for the daily curation export."""
    schedule = os_schedule_gen.DailySchedule(hour=config.hour, minute=config.minute)
    args = (
        "--python",
        str(python_exe),
        "--script",
        str(script_path),
        "--",
        "--mode",
        "export",
        "--output-dir",
        str(config.output_dir),
        "--keep",
        str(config.keep),
        "--if-running",
    )
    return os_schedule_gen.build_launchd_plist(
        schedule,
        str(runner_exe),
        None,
        None,
        "",
        label=AGENT_LABEL,
        args=args,
        run_at_load=False,
        working_directory=str(script_path.parent),
        environment=environment,
        apps=(RUNNER_BUNDLE_ID,),
    )


def install_schedule(
    config: ScheduleConfig,
    *,
    config_path: Path,
    runner_exe: Path,
    python_exe: Path,
    script_path: Path,
    agents_dir: Path,
    run_launchctl: LaunchctlRunner,
    environment: Mapping[str, str] | None = None,
) -> Path:
    """Validate *config*, save it, and install the daily LaunchAgent via ``launchd_agent``."""
    _validate_config(config)
    if not config.output_dir.is_dir():
        raise ScheduleError(f"output directory does not exist: {config.output_dir}")
    # Pass a child path because `working_tree_of` inspects the target's parent directory.
    tree = report_file.working_tree_of(config.output_dir / ".probe")
    if tree is not None:
        raise ScheduleError(
            f"output directory {config.output_dir} is inside git working tree {tree}"
        )
    save_config(config_path, config)
    resolved_env = (
        agent_environment(Path.home(), LIVE_FSTAB)
        if environment is None
        else environment
    )
    plist_bytes = _render_plist(
        config,
        runner_exe=runner_exe,
        python_exe=python_exe,
        script_path=script_path,
        environment=resolved_env,
    )
    plist_path = agents_dir / f"{AGENT_LABEL}.plist"
    try:
        launchd_agent.install_agent(
            run_launchctl,
            label=AGENT_LABEL,
            plist_path=plist_path,
            plist=plist_bytes,
        )
    except (launchd_agent.LaunchdError, OSError) as error:
        raise ScheduleError(f"cannot install launchd agent: {error}") from error
    return plist_path


def uninstall_schedule(
    *,
    config_path: Path,
    agents_dir: Path,
    remove_config: bool,
    run_launchctl: LaunchctlRunner,
) -> None:
    """Uninstall the daily LaunchAgent, keeping snapshots and optionally removing config."""
    plist_path = agents_dir / f"{AGENT_LABEL}.plist"
    try:
        launchd_agent.uninstall_agent(
            run_launchctl,
            label=AGENT_LABEL,
            plist_path=plist_path,
        )
    except (launchd_agent.LaunchdError, OSError) as error:
        raise ScheduleError(f"cannot uninstall launchd agent: {error}") from error
    if remove_config:
        try:
            config_path.unlink(missing_ok=True)
        except OSError as error:
            raise ScheduleError(
                f"cannot remove config file: {error.strerror or error}"
            ) from error


def _read_snapshot_nofollow(path: Path) -> bytes | None:
    """Read *path* without following symbolic links, returning None on any OSError."""
    try:
        return atomic_write.read_bytes_nofollow(
            path, max_bytes=curation_store.SNAPSHOT_MAX_BYTES
        ).data
    except OSError:
        return None


def evaluate_status(
    *,
    config_path: Path,
    today: date,
    check_runner: Callable[[], str | None],
) -> StatusResult:
    """Evaluate schedule health and return a single-line :class:`StatusResult`.

    Exit codes: ``0`` healthy, ``1`` needs attention, ``2``
    configuration or storage directory error.
    """
    try:
        config = load_config(config_path)
    except ScheduleError as error:
        return StatusResult(2, _sanitize_single_line(f"config error: {error}"))
    try:
        dir_stat = config.output_dir.lstat()
    except OSError:
        return StatusResult(2, "output directory is missing")
    if stat.S_ISLNK(dir_stat.st_mode):
        return StatusResult(2, "output directory is a symbolic link")
    if not stat.S_ISDIR(dir_stat.st_mode):
        return StatusResult(2, "output directory is missing")
    runner_problem = check_runner()
    if runner_problem is not None:
        return StatusResult(
            1, _sanitize_single_line(f"runner check failed: {runner_problem}")
        )
    try:
        latest = curation_store.latest_snapshot(config.output_dir)
    except curation_store.StoreError as error:
        return StatusResult(2, _sanitize_single_line(f"cannot scan snapshots: {error}"))
    if latest is None:
        return StatusResult(1, "no snapshots found")
    raw = _read_snapshot_nofollow(latest.path)
    if raw is None:
        return StatusResult(
            1,
            f"latest snapshot {latest.snapshot_date.isoformat()} is unreadable or symlinked",
        )
    if not curation_store.validate_snapshot_bytes(raw):
        return StatusResult(
            1,
            f"latest snapshot {latest.snapshot_date.isoformat()} failed validation",
        )
    age_days = (today - latest.snapshot_date).days
    if age_days > config.max_age_days:
        return StatusResult(
            1,
            f"latest snapshot {latest.snapshot_date.isoformat()} is {age_days}d old "
            f"(max {config.max_age_days}d)",
        )
    return StatusResult(
        0,
        f"ok: latest snapshot {latest.snapshot_date.isoformat()} "
        f"({age_days}d old, max {config.max_age_days}d)",
    )
