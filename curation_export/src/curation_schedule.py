"""Schedule config persistence, runner lookup, and LaunchAgent wiring.

Every host operation goes through an injected runner or `launchd_agent.Launchctl` so
tests exercise all branches without invoking real ``launchctl`` or ``runner.py``.
Configuration files are written atomically with mode 0600 inside a 0700 directory and
read back without following symbolic links.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: Sibling ``tag_refresh/src/`` folder holding the shared git-tree guard.
_SEAM_DIR: Final = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
#: Shared libraries at fixed sibling folders directly under the project root.
_LIBRARIES: Final = (
    "atomic_write",
    "launchd_agent",
    "os_schedule_gen",
    "status_report",
)

sys.path += [
    str(_SEAM_DIR),
    *(str(Path(__file__).resolve().parents[2] / name) for name in _LIBRARIES),
]

import atomic_write  # noqa: E402 - import follows the sys.path bootstrap above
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

#: Seconds for one ``runner.py locate``, and for the codesign check inside it: the rest
#: is its allowlist check's, which a slow codesign must not starve.
LOCATE_TIMEOUT_SECONDS: Final[float] = 60.0
CODESIGN_SECONDS: Final[str] = "50"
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


class ScheduleError(Exception):
    """Raised when configuration, runner lookup, or LaunchAgent setup fails."""


class RunnerTimeout(ScheduleError):
    """The runner lookup ran out of time, so it says nothing about the runner."""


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
    """Create *folder* and missing parents at 0700 without following links."""
    if sys.platform == "win32":  # pragma: only-on win32
        target = Path(os.path.abspath(folder))
        candidate = target
        while candidate != candidate.parent:
            try:
                info = candidate.lstat()
            except FileNotFoundError:
                candidate = candidate.parent
                continue
            if atomic_write.is_link_like(
                info.st_mode, getattr(info, "st_file_attributes", 0)
            ):
                raise OSError(errno.ELOOP, "symbolic link refused", str(candidate))
            candidate = candidate.parent
        target.mkdir(mode=CONFIG_DIR_MODE, parents=True, exist_ok=True)
        return
    else:  # pragma: only-on posix
        target = Path(os.path.abspath(folder))
        if target == target.parent:  # pragma: no cover - filesystem root
            return
        base = target.parent
        names = [target.name]
        while not os.path.lexists(base) and base != base.parent:
            names.insert(0, base.name)
            base = base.parent
        parent_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        current = base
        try:
            for name in names:
                current = current / name
                try:
                    os.mkdir(name, CONFIG_DIR_MODE, dir_fd=parent_fd)
                except FileExistsError:
                    pass
                child_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC,
                    dir_fd=parent_fd,
                )
                os.close(parent_fd)
                parent_fd = child_fd
                info = os.fstat(parent_fd)
                if info.st_uid != os.getuid():
                    raise PermissionError(
                        errno.EPERM, "directory is owned by another user", str(current)
                    )
                if stat.S_IMODE(info.st_mode) & ~CONFIG_DIR_MODE:
                    os.fchmod(parent_fd, CONFIG_DIR_MODE)
        finally:
            os.close(parent_fd)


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
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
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


def single_line(text: str) -> str:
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
        "--codesign-timeout",
        CODESIGN_SECONDS,
    ]
    try:
        completed = run(argv, LOCATE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise RunnerTimeout("runner locate timed out") from error
    except OSError as error:
        raise ScheduleError(
            f"cannot run runner locate: {error.strerror or error}"
        ) from error
    if completed.returncode == launchd_agent.EXIT_TIMED_OUT:
        raise RunnerTimeout("runner locate timed out")
    if completed.returncode != 0:
        err_lines = [
            line.strip()
            for line in (completed.stderr or completed.stdout).splitlines()
            if line.strip()
        ]
        last = err_lines[-1] if err_lines else ""
        detail = single_line(last.removeprefix(_RUNNER_ERROR_PREFIX))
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
        "--use-config",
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


def resolve_export_target(
    *,
    use_config: bool,
    output: Path | None,
    output_dir: Path | None,
    keep: int,
    config_path: Path,
) -> tuple[Path | None, Path | None, int]:
    """Resolve `(single_file, dated_dir, keep)` for export mode, refusing invalid paths."""
    if use_config:
        if output is not None or output_dir is not None:
            raise ScheduleError(
                "--use-config cannot be combined with --output or --output-dir"
            )
        config = load_config(config_path)
        output_dir = config.output_dir
        keep = config.keep
    elif (output is None) == (output_dir is None):
        raise ScheduleError(
            "export mode requires --use-config or exactly one of --output or --output-dir"
        )
    if output is not None:
        target = Path(os.path.abspath(output))
        if os.path.lexists(target):
            raise ScheduleError(f"--output {target} already exists")
        reason = report_file.refusal(target)
        if reason is not None:
            raise ScheduleError(f"--output: {reason}")
        return target, None, keep
    if keep < 0:
        raise ScheduleError(f"--keep must be non-negative, got {keep}")
    assert output_dir is not None
    resolved_dir = Path(os.path.abspath(output_dir))
    try:
        info = resolved_dir.lstat()
    except OSError as error:
        raise ScheduleError(
            f"--output-dir {resolved_dir} is not a directory"
        ) from error
    if atomic_write.is_link_like(info.st_mode, getattr(info, "st_file_attributes", 0)):
        raise ScheduleError(f"--output-dir {resolved_dir} must not be a symbolic link")
    if not stat.S_ISDIR(info.st_mode):
        raise ScheduleError(f"--output-dir {resolved_dir} is not a directory")
    tree = report_file.working_tree_of(resolved_dir / ".probe")
    if tree is not None:
        raise ScheduleError(
            f"--output-dir {resolved_dir} is inside git working tree {tree}"
        )
    return None, resolved_dir, keep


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
