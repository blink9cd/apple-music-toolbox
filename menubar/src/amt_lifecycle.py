"""Allowlisted in-app lifecycle, settings repair, token-permission fix, and schedule sync.

Keeps every install, reinstall, uninstall, legacy retirement, `settings.json` repair, and
token `fchmod(0o600)` operation inside the app with strict allowlists and bounded runs.
Never reads secret token bytes.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit`,
`signed_app`, and `atomic_write` on `sys.path`.
"""

from __future__ import annotations

import errno
import json
import os
import plistlib
import stat
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final
from xml.parsers.expat import ExpatError

import amt_config
import amt_install
import amt_layout
import app_bundle
import app_install
import app_location
import atomic_write
import mk_layout
from app_host import Host

#: Allowlisted components that the GUI may install, reinstall, or uninstall.
LIFECYCLE_TARGETS: Final = (
    "runner",
    "scrobbler",
    "curation_export",
    "backup_check",
    "play_count_baseline",
    "menubar",
)
#: Allowlisted lifecycle actions for `--mode manage-component`.
LIFECYCLE_ACTIONS: Final = ("install", "reinstall", "uninstall", "retire-legacy")
#: Components that may have a legacy bundle in their data directory.
_LEGACY_TARGETS: Final = frozenset({"runner", "scrobbler", "menubar"})
#: Scheduled jobs managed with `--mode install|uninstall`.
_SCHEDULED_TARGETS: Final = ("curation_export", "backup_check", "play_count_baseline")
#: Bound for interactive install/uninstall runs (5 minutes).
LIFECYCLE_TIMEOUT_S: Final = 300.0
#: Byte cap for reading sibling layout JSON files or LaunchAgent plists.
_LAYOUT_MAX_BYTES: Final = 64 * 1024
_PLIST_MAX_BYTES: Final = 1024 * 1024
#: Home-relative path parts to the scrobbler write token (metadata/fchmod only).
_TOKEN_REL: Final = (".config", "listensmith", "token")
#: Maximum characters retained in stdout/stderr snippets.
_OUTPUT_LIMIT: Final = 16_384


class LifecycleError(Exception):
    """Raised when a lifecycle request is refused or cannot run."""


def _clip(text: str) -> str:
    """Trim output text to `_OUTPUT_LIMIT` characters."""
    return (
        text
        if len(text) <= _OUTPUT_LIMIT
        else text[:_OUTPUT_LIMIT] + "\n... (truncated)"
    )


def _first_line(text: str) -> str:
    """Return the first non-empty stripped line of `text`, or an empty string."""
    for raw in text.splitlines():
        if stripped := raw.strip():
            return stripped
    return ""


def _result(
    *,
    ok: bool,
    component: str,
    action: str,
    exit_code: int,
    summary: str,
    stdout: str = "",
    stderr: str = "",
) -> dict[str, object]:
    """Build a uniform JSON result dict for lifecycle actions."""
    return {
        "ok": ok,
        "component": component,
        "action": action,
        "exit_code": exit_code,
        "summary": summary,
        "stdout": _clip(stdout),
        "stderr": _clip(stderr),
    }


def _run_argv(
    host: Host,
    argv: list[str],
    *,
    cwd: Path,
    component: str,
    action: str,
) -> dict[str, object]:
    """Execute one bounded lifecycle command and return a structured outcome."""
    try:
        done = host.run(argv, cwd=cwd, timeout=LIFECYCLE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return _result(
            ok=False,
            component=component,
            action=action,
            exit_code=124,
            summary=f"{component} {action} timed out after {int(LIFECYCLE_TIMEOUT_S)} s",
        )
    except OSError as error:
        return _result(
            ok=False,
            component=component,
            action=action,
            exit_code=1,
            summary=f"{component} {action} could not start: {error}",
        )
    ok = done.returncode == 0
    summary = (
        _first_line(done.stdout)
        or _first_line(done.stderr)
        or (f"{component} {action} completed" if ok else f"exit {done.returncode}")
    )
    return _result(
        ok=ok,
        component=component,
        action=action,
        exit_code=done.returncode,
        summary=summary,
        stdout=done.stdout,
        stderr=done.stderr,
    )


def _scheduled_install_argv(
    home: Path, python: str, toolbox_root: Path, component: str
) -> list[str]:
    """Build `--mode install` argv for a scheduled job from its saved `config.json`."""
    script = amt_layout.sibling_tool(toolbox_root, component, f"{component}.py")
    try:
        loaded = amt_config.get_config(home, component)
    except amt_config.ConfigError as error:
        raise LifecycleError(str(error)) from error
    cfg = loaded["config"]
    assert isinstance(cfg, dict)
    argv = [python, str(script), "--mode", "install"]
    if component == "backup_check":
        paths = cfg.get("paths")
        if not isinstance(paths, list) or not paths:
            raise LifecycleError(
                "Configure at least one watched directory in Config before installing "
                "Backup Check"
            )
        for item in paths:
            argv.extend(["--path", str(item)])
        argv.extend(
            [
                "--max-backup-age-days",
                str(cfg["max_backup_age_days"]),
                "--max-status-age-days",
                str(cfg["max_status_age_days"]),
            ]
        )
    elif component == "curation_export":
        out_dir = cfg.get("output_dir")
        if not isinstance(out_dir, str) or not out_dir:
            raise LifecycleError(
                "Configure an output directory in Config before installing "
                "Curation Export"
            )
        argv.extend(
            [
                f"--output-dir={out_dir}",
                "--keep",
                str(cfg["keep"]),
                "--max-age-days",
                str(cfg["max_age_days"]),
            ]
        )
    else:
        argv.extend(["--max-age-days", str(cfg["max_age_days"])])
    argv.extend(["--hour", str(cfg["hour"]), "--minute", str(cfg["minute"])])
    return argv


def _component_legacy_info(
    host: Host, layout: mk_layout.Layout, toolbox_root: Path, component: str
) -> tuple[Path, str, Path]:
    """Return `(legacy_bundle, bundle_id, launch_agents_dir)` for `component`."""
    if component == "menubar":
        paths = layout.paths(host.home)
        return paths.legacy_bundle, layout.bundle_id, paths.launch_agents_dir
    layout_file = toolbox_root / component / "layout.json"
    try:
        raw = atomic_write.read_bytes_nofollow(
            layout_file, max_bytes=_LAYOUT_MAX_BYTES
        ).data
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise LifecycleError(f"cannot read {component} layout: {error}") from error
    if not isinstance(doc, dict):
        raise LifecycleError(f"{component} layout must be a JSON object")
    data_dir = doc.get("data_dir")
    app_name = doc.get("app_name")
    bundle_id = doc.get("bundle_id")
    agents_rel = doc.get("launch_agents_dir")
    if not all(
        isinstance(v, str) and v for v in (data_dir, app_name, bundle_id, agents_rel)
    ):
        raise LifecycleError(f"{component} layout is missing required bundle fields")
    data_s, name_s, agents_s = str(data_dir), str(app_name), str(agents_rel)
    for rel_val in (data_s, agents_s):
        if "\x00" in rel_val or rel_val.startswith(("/", "\\")):
            raise LifecycleError(f"{component} layout path must be relative")
        rel_path = Path(rel_val)
        if rel_path.is_absolute() or ".." in rel_path.parts or not rel_path.parts:
            raise LifecycleError(f"{component} layout path escapes home")
    if "\x00" in name_s or "/" in name_s or "\\" in name_s or name_s in (".", ".."):
        raise LifecycleError(f"{component} layout app_name must be a single name")
    return host.home / data_s / name_s, str(bundle_id), host.home / agents_s


def _retire_legacy(
    host: Host, layout: mk_layout.Layout, toolbox_root: Path, component: str
) -> dict[str, object]:
    """Retire an unused legacy app bundle copy for `runner`, `scrobbler`, or `menubar`."""
    if component not in _LEGACY_TARGETS:
        raise LifecycleError(f"retire-legacy is not supported for {component}")
    legacy, bundle_id, agents_dir = _component_legacy_info(
        host, layout, toolbox_root, component
    )
    plists = app_location.agent_plists(agents_dir)
    outcome = app_location.retire_legacy(host, legacy, bundle_id, plists)
    if outcome.outcome == app_location.ABSENT:
        return _result(
            ok=True,
            component=component,
            action="retire-legacy",
            exit_code=0,
            summary="No earlier copy found",
        )
    if outcome.outcome == app_location.RETIRED:
        return _result(
            ok=True,
            component=component,
            action="retire-legacy",
            exit_code=0,
            summary=f"Retired earlier copy at {legacy}",
        )
    return _result(
        ok=False,
        component=component,
        action="retire-legacy",
        exit_code=1,
        summary=outcome.reason or f"Kept earlier copy at {legacy}",
    )


def manage_component(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    component: str,
    action: str,
) -> dict[str, object]:
    """Execute one allowlisted lifecycle action on `component`."""
    if component not in LIFECYCLE_TARGETS:
        raise LifecycleError(f"unsupported component: {component}")
    if action not in LIFECYCLE_ACTIONS:
        raise LifecycleError(f"unsupported lifecycle action: {action}")
    if action == "retire-legacy":
        return _retire_legacy(host, layout, toolbox_root, component)
    if component == "menubar":
        code = (
            amt_install.uninstall(host, layout)
            if action == "uninstall"
            else amt_install.install(host, layout, python)
        )
        ok = code == 0
        return _result(
            ok=ok,
            component=component,
            action=action,
            exit_code=code,
            summary=f"menubar {action} completed" if ok else f"menubar {action} failed",
        )
    if component in ("runner", "scrobbler"):
        verb = "uninstall" if action == "uninstall" else "install"
        script = amt_layout.sibling_tool(toolbox_root, component, f"{component}.py")
        return _run_argv(
            host,
            [python, str(script), verb],
            cwd=toolbox_root,
            component=component,
            action=action,
        )
    if action == "uninstall":
        script = amt_layout.sibling_tool(toolbox_root, component, f"{component}.py")
        argv = [python, str(script), "--mode", "uninstall"]
    else:
        argv = _scheduled_install_argv(host.home, python, toolbox_root, component)
    return _run_argv(host, argv, cwd=toolbox_root, component=component, action=action)


def repair_settings(
    host: Host, layout: mk_layout.Layout, *, python: str
) -> dict[str, object]:
    """Rewrite format-1 `settings.json` atomically at mode 0600, refusing symlinks."""
    if (
        not python
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in python)
        or not Path(python).is_absolute()
    ):
        raise LifecycleError("python must be an absolute path without control chars")
    try:
        app_install.refuse_linked_worktree(host)
    except app_bundle.Refused as error:
        raise LifecycleError(str(error)) from error
    settings_file = layout.paths(host.home).settings_file
    if settings_file.is_symlink():
        raise LifecycleError(f"refusing to overwrite symlinked {settings_file}")
    try:
        amt_config.ensure_private_dir(settings_file.parent)
    except (OSError, app_bundle.Refused) as error:
        raise LifecycleError(f"cannot prepare settings directory: {error}") from error
    document = amt_install.build_settings(host, layout, python, host.script.resolve())
    atomic_write.replace_text(
        settings_file,
        amt_install.document_bytes(document).decode("utf-8"),
        mode=0o600,
    )
    raw = atomic_write.read_bytes_nofollow(settings_file, max_bytes=64 * 1024).data
    try:
        repaired_doc = json.loads(raw.decode("utf-8"))
    except ValueError as error:
        # UnicodeDecodeError is a ValueError subclass.
        raise LifecycleError(f"repaired settings.json unreadable: {error}") from error
    if (
        not isinstance(repaired_doc, dict)
        or repaired_doc.get("format") != amt_install.SETTINGS_FORMAT
    ):
        raise LifecycleError("repaired settings.json failed read-back check")
    return {
        "ok": True,
        "path": str(settings_file),
        "summary": "Repaired settings.json atomically (mode 0600)",
    }


def _fix_token_posix(home: Path) -> dict[str, object]:  # pragma: only-on posix
    """Open token with `O_NOFOLLOW`, verify regular file and current uid, `fchmod(0o600)`."""
    if sys.platform == "win32":  # pragma: no cover - guarded by outer pragma on posix
        return {
            "ok": False,
            "summary": "Token permission repair requires macOS or POSIX",
        }
    token_path = home.joinpath(*_TOKEN_REL)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        fd = os.open(token_path, flags)
    except OSError as error:
        return {
            "ok": False,
            "path": str(token_path),
            "summary": f"Cannot open token file safely: {error.strerror or error}",
        }
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return {
                "ok": False,
                "path": str(token_path),
                "summary": "Token path is not a regular file",
            }
        getuid = getattr(os, "getuid", None)
        if getuid is not None and info.st_uid != getuid():
            return {
                "ok": False,
                "path": str(token_path),
                "summary": "Token file belongs to another user",
            }
        os.fchmod(fd, 0o600)
        updated = stat.S_IMODE(os.fstat(fd).st_mode)
    except OSError as error:
        return {
            "ok": False,
            "path": str(token_path),
            "summary": f"Cannot update token permissions: {error.strerror or error}",
        }
    finally:
        os.close(fd)
    ok = updated == 0o600
    return {
        "ok": ok,
        "path": str(token_path),
        "mode": f"{updated:04o}",
        "summary": (
            "Updated token permissions to 0600"
            if ok
            else f"Token mode remained {updated:04o} after fchmod"
        ),
    }


def fix_token_permissions(home: Path) -> dict[str, object]:
    """Tighten `~/.config/listensmith/token` to mode 0600 via `O_NOFOLLOW` + `fchmod`."""
    if sys.platform == "win32":  # pragma: only-on win32
        return {
            "ok": False,
            "summary": "Token permission repair requires macOS or POSIX",
        }
    return _fix_token_posix(home)  # pragma: only-on posix


def _plist_needs_use_config(plist_path: Path) -> bool:
    """Return True if an installed `curation_export` plist lacks `--use-config`."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            plist_path, max_bytes=_PLIST_MAX_BYTES
        ).data
    except atomic_write.ReadRefused:
        return True
    except OSError as error:
        return error.errno == errno.ELOOP
    try:
        parsed = plistlib.loads(raw)
    except (plistlib.InvalidFileException, ValueError, ExpatError):
        return True
    if not isinstance(parsed, dict):
        return True
    prog_args = parsed.get("ProgramArguments")
    return not isinstance(prog_args, list) or "--use-config" not in prog_args


def maybe_reapply_schedule(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    target: str,
    previous: Mapping[str, object] | None,
    updated: Mapping[str, object],
) -> dict[str, object]:
    """Reinstall an installed scheduled job when time changed or legacy args remain."""
    if target not in _SCHEDULED_TARGETS:
        return {"agent_updated": False, "agent_error": None}
    label_key = {
        "curation_export": amt_layout.CURATION_LABEL_KEY,
        "backup_check": amt_layout.BACKUP_LABEL_KEY,
        "play_count_baseline": amt_layout.BASELINE_LABEL_KEY,
    }[target]
    plist = (
        layout.paths(host.home).launch_agents_dir / f"{layout.extras[label_key]}.plist"
    )
    if not plist.is_file():
        return {"agent_updated": False, "agent_error": None}
    schedule_changed = previous is None or (
        previous.get("hour") != updated.get("hour")
        or previous.get("minute") != updated.get("minute")
    )
    legacy_curation = target == "curation_export" and _plist_needs_use_config(plist)
    if not schedule_changed and not legacy_curation:
        return {"agent_updated": False, "agent_error": None}
    try:
        outcome = manage_component(
            host,
            layout,
            python=python,
            toolbox_root=toolbox_root,
            component=target,
            action="reinstall",
        )
    except LifecycleError as error:
        return {"agent_updated": False, "agent_error": str(error)}
    if outcome["ok"] is True:
        return {"agent_updated": True, "agent_error": None}
    return {"agent_updated": False, "agent_error": str(outcome["summary"])}
