"""Schedule config and status persistence, runner lookup, LaunchAgent wiring, and status.

Every host operation goes through an injected runner or ``launchd_agent.Launchctl`` so
tests exercise all branches without invoking real ``launchctl`` or ``runner.py``.
Configuration and status files are written atomically with mode 0600 inside a 0700
directory and read back without following symbolic links.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Final

#: Shared libraries at fixed sibling folders directly under the project root.
_LIBRARIES: Final = ("atomic_write", "launchd_agent", "os_schedule_gen")

sys.path += [str(Path(__file__).resolve().parents[2] / name) for name in _LIBRARIES]

import atomic_write  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above
import os_schedule_gen  # noqa: E402 - import follows the sys.path bootstrap above

#: LaunchAgent label and plist stem for the daily backup check.
AGENT_LABEL: Final[str] = "local.music-backup-check.daily"
#: Bundle identifier of Apple Music Toolbox Runner for macOS Login Items grouping.
RUNNER_BUNDLE_ID: Final[str] = "local.apple-music-toolbox.runner"
#: Default daily schedule clock hour (local time, 24-hour clock).
DEFAULT_HOUR: Final[int] = 7
#: Default daily schedule clock minute (local time).
DEFAULT_MINUTE: Final[int] = 30
#: Default maximum age in days for the latest Time Machine backup (0 disables the check).
DEFAULT_MAX_BACKUP_AGE_DAYS: Final[int] = 7
#: Default maximum age in days before ``--mode status`` flags ``status.json`` as stale.
DEFAULT_MAX_STATUS_AGE_DAYS: Final[int] = 2
#: Timeout in seconds for one ``runner.py locate`` subprocess invocation.
LOCATE_TIMEOUT_SECONDS: Final[float] = 15.0
#: Maximum character length of a single-line status summary.
STATUS_LINE_LIMIT: Final[int] = 199

CONFIG_MAX_BYTES: Final[int] = 64 * 1024
CONFIG_FILE_MODE: Final[int] = 0o600
CONFIG_DIR_MODE: Final[int] = 0o700
_RUNNER_ERROR_PREFIX: Final[str] = "ERROR:"
_STATE_PARTS: Final = (
    "Library",
    "Application Support",
    "apple_music_toolbox",
    "backup_check",
)

#: Subprocess runner callable matching ``bounded_run.run_bounded``.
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
    """Persisted configuration for the scheduled daily backup check."""

    paths: tuple[Path, ...]
    max_backup_age_days: int = DEFAULT_MAX_BACKUP_AGE_DAYS
    max_status_age_days: int = DEFAULT_MAX_STATUS_AGE_DAYS
    hour: int = DEFAULT_HOUR
    minute: int = DEFAULT_MINUTE


@dataclass(frozen=True)
class RecordedStatus:
    """Persisted verdict written by ``--mode check --record-status``."""

    checked_at: str
    exit_code: int
    line: str


@dataclass(frozen=True)
class StatusResult:
    """Exit code and single-line summary returned by :func:`evaluate_status`."""

    exit_code: int
    line: str


class ScheduleError(Exception):
    """Raised when configuration, status, runner lookup, or LaunchAgent setup fails."""


def default_config_path() -> Path:
    """Return the default per-user schedule configuration file path."""
    return Path.home().joinpath(*_STATE_PARTS, "config.json")


def default_status_path() -> Path:
    """Return the default per-user recorded status file path."""
    return Path.home().joinpath(*_STATE_PARTS, "status.json")


def _require_int(
    value: object, *, name: str, minimum: int, maximum: int | None = None
) -> int:
    """Return *value* as a plain ``int`` within bounds, strictly rejecting ``bool``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScheduleError(f"{name} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise ScheduleError(f"{name} is out of range: {value}")
    return value


def _sanitize_single_line(text: str) -> str:
    """Collapse control characters and newlines into single spaces and trim length."""
    cleaned = " ".join(
        "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in text).split()
    )
    if len(cleaned) > STATUS_LINE_LIMIT:
        return cleaned[: STATUS_LINE_LIMIT - 3].rstrip() + "..."
    return cleaned


def _require_line(value: object) -> str:
    """Validate *value* as a non-empty string and return its sanitized single line."""
    if not isinstance(value, str):
        raise ScheduleError("line must be a string")
    cleaned = _sanitize_single_line(value)
    if not cleaned:
        raise ScheduleError("line must be a non-empty string")
    return cleaned


def _parse_timestamp(value: object) -> datetime:
    """Parse *value* as a timezone-aware ISO-8601 timestamp normalized to UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ScheduleError("checked_at must be a non-empty ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ScheduleError(f"checked_at is not valid ISO-8601: {error}") from error
    if parsed.tzinfo is None:
        raise ScheduleError("checked_at must include a timezone offset")
    return parsed.astimezone(timezone.utc)


def _validate_watched_path(raw: str) -> None:
    """Validate that *raw* is an absolute path with no leading dash or control chars."""
    if not raw.strip() or raw == ".":
        raise ScheduleError("each watched path must be a non-empty path")
    if raw.startswith("-"):
        raise ScheduleError("watched path must not start with '-'")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ScheduleError("watched path must not contain control characters")
    if not Path(raw).is_absolute():
        raise ScheduleError("watched path must be an absolute path")


def _ensure_private_dir(folder: Path) -> None:
    """Create *folder* if needed and tighten its mode to 0700 without following links."""
    folder.mkdir(mode=CONFIG_DIR_MODE, parents=True, exist_ok=True)
    names = ("O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC")
    flags = os.O_RDONLY | sum(getattr(os, n, 0) for n in names)
    fd = os.open(folder, flags)
    try:
        mode = stat.S_IMODE(os.fstat(fd).st_mode)
        if sys.platform != "win32" and mode & ~CONFIG_DIR_MODE:
            os.fchmod(fd, CONFIG_DIR_MODE)
    finally:
        os.close(fd)


def _validate_config(config: ScheduleConfig) -> None:
    """Validate every field of *config*, raising :class:`ScheduleError` if invalid."""
    if not config.paths:
        raise ScheduleError("paths must contain at least one directory")
    for item in config.paths:
        _validate_watched_path(str(item))
    _require_int(config.max_backup_age_days, name="max_backup_age_days", minimum=0)
    _require_int(config.max_status_age_days, name="max_status_age_days", minimum=1)
    _require_int(config.hour, name="hour", minimum=0, maximum=23)
    _require_int(config.minute, name="minute", minimum=0, maximum=59)


def _write_private_json(
    path: Path, payload: Mapping[str, object], *, label: str
) -> None:
    """Write *payload* atomically at *path* (0600) inside a private (0700) folder."""
    try:
        _ensure_private_dir(path.parent)
    except OSError as error:
        raise ScheduleError(
            f"cannot prepare {label} directory: {error.strerror or error}"
        ) from error
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    try:
        atomic_write.replace_text(path, text, mode=CONFIG_FILE_MODE)
    except OSError as error:
        raise ScheduleError(
            f"cannot write {label} file: {error.strerror or error}"
        ) from error


def _read_json_object(path: Path, *, label: str) -> dict[str, object]:
    """Read *path* without following symbolic links and return its JSON object."""
    try:
        raw = atomic_write.read_bytes_nofollow(path, max_bytes=CONFIG_MAX_BYTES).data
    except OSError as error:
        raise ScheduleError(
            f"cannot read {label} file: {error.strerror or error}"
        ) from error
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ScheduleError(f"{label} file is not valid JSON: {error}") from error
    if not isinstance(parsed, dict):
        raise ScheduleError(f"{label} file must contain a JSON object")
    return parsed


def save_config(path: Path, config: ScheduleConfig) -> None:
    """Persist *config* atomically at *path* with mode 0600 inside a 0700 directory."""
    _validate_config(config)
    payload = {
        "hour": config.hour,
        "max_backup_age_days": config.max_backup_age_days,
        "max_status_age_days": config.max_status_age_days,
        "minute": config.minute,
        "paths": [str(item) for item in config.paths],
    }
    _write_private_json(path, payload, label="config")


def load_config(path: Path) -> ScheduleConfig:
    """Read and validate a :class:`ScheduleConfig` from *path* without following links."""
    parsed = _read_json_object(path, label="config")
    raw_paths = parsed.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ScheduleError("paths must be a non-empty list of strings")
    paths: list[Path] = []
    for item in raw_paths:
        if not isinstance(item, str):
            raise ScheduleError("each watched path must be a non-empty string")
        _validate_watched_path(item)
        paths.append(Path(item))
    return ScheduleConfig(
        paths=tuple(paths),
        max_backup_age_days=_require_int(
            parsed.get("max_backup_age_days"), name="max_backup_age_days", minimum=0
        ),
        max_status_age_days=_require_int(
            parsed.get("max_status_age_days"), name="max_status_age_days", minimum=1
        ),
        hour=_require_int(parsed.get("hour"), name="hour", minimum=0, maximum=23),
        minute=_require_int(parsed.get("minute"), name="minute", minimum=0, maximum=59),
    )


def save_status(path: Path, status: RecordedStatus) -> None:
    """Persist *status* atomically at *path* with mode 0600 inside a 0700 directory."""
    _parse_timestamp(status.checked_at)
    exit_code = _require_int(status.exit_code, name="exit_code", minimum=0, maximum=2)
    cleaned_line = _require_line(status.line)
    payload = {
        "checked_at": status.checked_at,
        "exit_code": exit_code,
        "line": cleaned_line,
    }
    _write_private_json(path, payload, label="status")


def load_status(path: Path) -> RecordedStatus:
    """Read and validate a :class:`RecordedStatus` from *path* without following links."""
    parsed = _read_json_object(path, label="status")
    raw_checked = parsed.get("checked_at")
    _parse_timestamp(raw_checked)
    assert isinstance(raw_checked, str)
    exit_code = _require_int(
        parsed.get("exit_code"), name="exit_code", minimum=0, maximum=2
    )
    return RecordedStatus(
        checked_at=raw_checked,
        exit_code=exit_code,
        line=_require_line(parsed.get("line")),
    )


def locate_runner(
    runner_script: Path, python_exe: Path, script_path: Path, *, run: Runner
) -> Path:
    """Ask ``runner.py locate`` for the installed runner executable and verify it exists."""
    argv = [
        str(python_exe), str(runner_script), "locate",
        "--python", str(python_exe), "--script", str(script_path),
    ]  # fmt: skip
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
    """Build the LaunchAgent plist bytes for the daily backup check."""
    schedule = os_schedule_gen.DailySchedule(hour=config.hour, minute=config.minute)
    args = (
        "--python", str(python_exe), "--script", str(script_path),
        "--", "--mode", "check", "--use-config", "--record-status",
    )  # fmt: skip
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
    for folder in config.paths:
        if not folder.is_dir():
            raise ScheduleError(f"watched directory does not exist: {folder}")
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
            run_launchctl, label=AGENT_LABEL, plist_path=plist_path, plist=plist_bytes
        )
    except (launchd_agent.LaunchdError, OSError) as error:
        raise ScheduleError(f"cannot install launchd agent: {error}") from error
    return plist_path


def uninstall_schedule(
    *,
    config_path: Path,
    status_path: Path,
    agents_dir: Path,
    remove_config: bool,
    run_launchctl: LaunchctlRunner,
) -> None:
    """Uninstall the daily LaunchAgent and optionally remove config and status files."""
    plist_path = agents_dir / f"{AGENT_LABEL}.plist"
    try:
        launchd_agent.uninstall_agent(
            run_launchctl, label=AGENT_LABEL, plist_path=plist_path
        )
    except (launchd_agent.LaunchdError, OSError) as error:
        raise ScheduleError(f"cannot uninstall launchd agent: {error}") from error
    if remove_config:
        for target in (config_path, status_path):
            try:
                target.unlink(missing_ok=True)
            except OSError as error:
                raise ScheduleError(
                    f"cannot remove state file: {error.strerror or error}"
                ) from error


def evaluate_status(
    *,
    config_path: Path,
    status_path: Path,
    now: datetime,
    check_runner: Callable[[], str | None],
) -> StatusResult:
    """Evaluate schedule health and return a single-line :class:`StatusResult`.

    Exit codes: ``0`` healthy, ``1`` needs attention, ``2``
    configuration, missing status, stale status, or cannot-judge error.
    """
    try:
        config = load_config(config_path)
    except ScheduleError as error:
        return StatusResult(2, _sanitize_single_line(f"config error: {error}"))
    runner_problem = check_runner()
    if runner_problem is not None:
        return StatusResult(
            1, _sanitize_single_line(f"runner check failed: {runner_problem}")
        )
    try:
        recorded = load_status(status_path)
    except ScheduleError as error:
        return StatusResult(2, _sanitize_single_line(f"status unavailable: {error}"))
    checked_utc = _parse_timestamp(recorded.checked_at)
    now_utc = (
        now.replace(tzinfo=timezone.utc)
        if now.tzinfo is None
        else now.astimezone(timezone.utc)
    )
    age = now_utc - checked_utc
    if age > timedelta(days=config.max_status_age_days):
        return StatusResult(
            2,
            _sanitize_single_line(
                f"last check is {age.days}d old (max {config.max_status_age_days}d)"
            ),
        )
    return StatusResult(recorded.exit_code, _sanitize_single_line(recorded.line))
