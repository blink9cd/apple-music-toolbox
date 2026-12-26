"""Guided read, validation, and atomic write for scheduled job and scrobbler configs.

Uses the same schema, validation bounds, 0700 directory mode, and 0600 atomic write
guarantees as `backup_schedule.py`, `curation_schedule.py`, `baseline_schedule.py`, and
`ScrobblerConfig.swift`. Reuses `report_file.working_tree_of` and directory checks on
save so invalid paths cannot be stored and fail later.

Entry point assumptions: imported after `amt_libs.install` has placed `atomic_write` on
`sys.path`.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import app_bundle
import app_install
import atomic_write

#: Sibling `tag_refresh/src/` holding `report_file.working_tree_of`.
_TAG_REFRESH_SRC: Final = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
if str(_TAG_REFRESH_SRC) not in sys.path:  # pragma: no cover - import-order bootstrap
    sys.path.append(str(_TAG_REFRESH_SRC))

import report_file  # noqa: E402 - import follows the sys.path bootstrap above

#: Supported config target names.
TARGETS: Final = (
    "backup_check",
    "curation_export",
    "play_count_baseline",
    "scrobbler",
)
#: Maximum accepted byte size when reading a config file without following symlinks.
CONFIG_MAX_BYTES: Final = 64 * 1024
#: Private file and directory modes for saved configs.
CONFIG_FILE_MODE: Final = 0o600
CONFIG_DIR_MODE: Final = 0o700
#: Valid port bounds matching `ScrobblerConfig.allowedPorts`.
MIN_PORT: Final = 1024
MAX_PORT: Final = 65535
#: Allowed keys in `scrobbler.json`.
_SCROBBLER_KEYS: Final = frozenset({"store_port", "relay_port"})
#: Home-relative path parts to toolbox and scrobbler config folders.
_AMT_SUPPORT: Final = ("Library", "Application Support", "apple_music_toolbox")
_SCROBBLER_CONFIG_REL: Final = (".config", "listensmith", "scrobbler.json")

#: Default `backup_check` configuration matching `backup_schedule.py`.
DEFAULT_BACKUP_CONFIG: Final[dict[str, object]] = {
    "paths": [],
    "max_backup_age_days": 7,
    "max_status_age_days": 2,
    "hour": 7,
    "minute": 30,
}
#: Default `curation_export` configuration matching `curation_schedule.py`.
DEFAULT_CURATION_CONFIG: Final[dict[str, object]] = {
    "output_dir": "",
    "keep": 30,
    "max_age_days": 7,
    "hour": 7,
    "minute": 0,
}
#: Default `play_count_baseline` configuration matching `baseline_schedule.py`.
DEFAULT_BASELINE_CONFIG: Final[dict[str, object]] = {
    "max_age_days": 7,
    "hour": 7,
    "minute": 15,
}
#: Default `scrobbler` configuration matching `ScrobblerConfig.swift`.
DEFAULT_SCROBBLER_CONFIG: Final[dict[str, object]] = {
    "store_port": 47831,
    "relay_port": 47832,
}


class ConfigError(Exception):
    """Raised when a target name, config file, or config payload is invalid."""


def config_path(home: Path, target: str) -> Path:
    """Return the config JSON path under `home` for `target`."""
    if target not in TARGETS:
        raise ConfigError(f"unsupported config target: {target}")
    if target == "scrobbler":
        return home.joinpath(*_SCROBBLER_CONFIG_REL)
    return home.joinpath(*_AMT_SUPPORT, target, "config.json")


def _require_int(
    value: object, *, name: str, minimum: int, maximum: int | None = None
) -> int:
    """Return `value` as a plain `int` within bounds, rejecting `bool`."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        raise ConfigError(f"{name} is out of range: {value}")
    return value


def _validate_abs_path(raw: object, *, name: str, forbid_leading_dash: bool) -> str:
    """Validate that `raw` is a non-empty absolute path without control characters."""
    if not isinstance(raw, str) or not raw.strip() or raw == ".":
        raise ConfigError(f"{name} must be a non-empty path")
    if forbid_leading_dash and raw.startswith("-"):
        raise ConfigError(f"{name} must not start with '-'")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ConfigError(f"{name} must not contain control characters")
    if not Path(raw).is_absolute():
        raise ConfigError(f"{name} must be an absolute path")
    return raw


def _require_real_directory(raw: str, *, name: str, forbid_git_tree: bool) -> None:
    """Refuse missing, non-directory, symlinked, or (when requested) git-tree paths."""
    candidate = Path(raw)
    try:
        mode = candidate.lstat().st_mode
    except OSError as error:
        raise ConfigError(f"{name} does not exist: {raw}") from error
    if stat.S_ISLNK(mode):
        raise ConfigError(f"{name} must not be a symbolic link: {raw}")
    if not stat.S_ISDIR(mode):
        raise ConfigError(f"{name} is not a directory: {raw}")
    if forbid_git_tree:
        # Pass a child path because `working_tree_of` inspects the target's parent dir.
        tree = report_file.working_tree_of(candidate / ".probe")
        if tree is not None:
            raise ConfigError(
                f"{name} {raw} is inside git working tree {tree}; choose a folder "
                "outside every repository"
            )


def _validate_backup_payload(payload: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize a `backup_check` config dictionary."""
    raw_paths = payload.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ConfigError("paths must contain at least one directory")
    paths = [
        _validate_abs_path(item, name="watched path", forbid_leading_dash=True)
        for item in raw_paths
    ]
    return {
        "paths": paths,
        "max_backup_age_days": _require_int(
            payload.get("max_backup_age_days"), name="max_backup_age_days", minimum=0
        ),
        "max_status_age_days": _require_int(
            payload.get("max_status_age_days"), name="max_status_age_days", minimum=1
        ),
        "hour": _require_int(payload.get("hour"), name="hour", minimum=0, maximum=23),
        "minute": _require_int(
            payload.get("minute"), name="minute", minimum=0, maximum=59
        ),
    }


def _validate_curation_payload(payload: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize a `curation_export` config dictionary."""
    output_dir = _validate_abs_path(
        payload.get("output_dir"), name="output_dir", forbid_leading_dash=False
    )
    return {
        "output_dir": output_dir,
        "keep": _require_int(payload.get("keep"), name="keep", minimum=0),
        "max_age_days": _require_int(
            payload.get("max_age_days"), name="max_age_days", minimum=1
        ),
        "hour": _require_int(payload.get("hour"), name="hour", minimum=0, maximum=23),
        "minute": _require_int(
            payload.get("minute"), name="minute", minimum=0, maximum=59
        ),
    }


def _validate_baseline_payload(payload: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize a `play_count_baseline` config dictionary."""
    return {
        "max_age_days": _require_int(
            payload.get("max_age_days"), name="max_age_days", minimum=1
        ),
        "hour": _require_int(payload.get("hour"), name="hour", minimum=0, maximum=23),
        "minute": _require_int(
            payload.get("minute"), name="minute", minimum=0, maximum=59
        ),
    }


def _validate_scrobbler_payload(payload: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize `scrobbler.json` loopback port settings."""
    unknown = sorted(set(payload) - _SCROBBLER_KEYS)
    if unknown:
        raise ConfigError(f"unsupported scrobbler config key: {unknown[0]}")
    store_port = _require_int(
        payload.get("store_port", DEFAULT_SCROBBLER_CONFIG["store_port"]),
        name="store_port",
        minimum=MIN_PORT,
        maximum=MAX_PORT,
    )
    relay_port = _require_int(
        payload.get("relay_port", DEFAULT_SCROBBLER_CONFIG["relay_port"]),
        name="relay_port",
        minimum=MIN_PORT,
        maximum=MAX_PORT,
    )
    if store_port == relay_port:
        raise ConfigError("store_port and relay_port must be different ports")
    return {"store_port": store_port, "relay_port": relay_port}


_DEFAULTS: Final[dict[str, dict[str, object]]] = {
    "backup_check": DEFAULT_BACKUP_CONFIG,
    "curation_export": DEFAULT_CURATION_CONFIG,
    "play_count_baseline": DEFAULT_BASELINE_CONFIG,
    "scrobbler": DEFAULT_SCROBBLER_CONFIG,
}
_VALIDATORS: Final[dict[str, Callable[[Mapping[str, object]], dict[str, object]]]] = {
    "backup_check": _validate_backup_payload,
    "curation_export": _validate_curation_payload,
    "play_count_baseline": _validate_baseline_payload,
    "scrobbler": _validate_scrobbler_payload,
}


def ensure_private_dir(folder: Path) -> None:
    """Create `folder` and missing parents at 0700 without following links."""
    target = Path(os.path.abspath(folder))
    if sys.platform == "win32":  # pragma: only-on win32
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
    app_install.make_private(target)  # pragma: only-on posix


# Keep private alias for callers/tests referencing `_ensure_private_dir`.
_ensure_private_dir = ensure_private_dir


def _check_target_directories(target: str, validated: Mapping[str, object]) -> None:
    """Verify configured folders exist, are non-symlinks, and respect git-tree rules."""
    if target == "backup_check":
        paths = validated["paths"]
        assert isinstance(paths, list)
        for item in paths:
            _require_real_directory(
                str(item), name="watched directory", forbid_git_tree=False
            )
    elif target == "curation_export":
        _require_real_directory(
            str(validated["output_dir"]), name="output_dir", forbid_git_tree=True
        )


def get_config(home: Path, target: str) -> dict[str, object]:
    """Read and validate `target`'s config JSON, or return defaults when absent."""
    path = config_path(home, target)
    if not path.exists() and not path.is_symlink():
        return {
            "target": target,
            "exists": False,
            "path": str(path),
            "config": dict(_DEFAULTS[target]),
        }
    try:
        raw = atomic_write.read_bytes_nofollow(path, max_bytes=CONFIG_MAX_BYTES).data
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise ConfigError(f"cannot read {target} config: {error}") from error
    if not isinstance(parsed, dict):
        raise ConfigError(f"{target} config must be a JSON object")
    validated = _VALIDATORS[target](parsed)
    return {"target": target, "exists": True, "path": str(path), "config": validated}


def set_config(
    home: Path, target: str, payload: Mapping[str, object]
) -> dict[str, object]:
    """Validate `payload` and write `target`'s config atomically at mode 0600."""
    path = config_path(home, target)
    validated = _VALIDATORS[target](payload)
    _check_target_directories(target, validated)
    try:
        ensure_private_dir(path.parent)
    except (OSError, app_bundle.Refused) as error:
        raise ConfigError(
            f"cannot prepare {target} config directory: {error}"
        ) from error
    text = json.dumps(validated, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    atomic_write.replace_text(path, text, mode=CONFIG_FILE_MODE)
    return {"target": target, "saved": True, "path": str(path), "config": validated}
