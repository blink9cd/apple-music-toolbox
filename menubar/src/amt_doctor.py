"""Read-only preflight doctor checks for the toolbox GUI.

Inspects runtime prerequisites, Runner, LaunchAgents, and scrobbler token metadata
without ever opening or reading secret token bytes. Emits optional `action_id` hints so
the GUI can offer in-app Install or Fix Permissions buttons instead of CLI instructions.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit` on
`sys.path`.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import amt_collect
import amt_layout
import mk_layout
from app_host import Host

#: Home-relative path parts to the scrobbler write token (metadata-checked only).
_TOKEN_REL = (".config", "listensmith", "token")
#: Injectable binary locator matching `shutil.which`.
Which = Callable[[str], str | None]


def _check_token_metadata(home: Path) -> dict[str, str]:
    """Inspect scrobbler token file permissions without ever opening or reading bytes."""
    token_path = home.joinpath(*_TOKEN_REL)
    try:
        st = os.lstat(token_path)
    except FileNotFoundError:
        return {
            "id": "scrobbler_token",
            "title": "Scrobbler Write Token",
            "status": "warn",
            "detail": "Not found at ~/.config/listensmith/token",
        }
    except OSError as error:
        return {
            "id": "scrobbler_token",
            "title": "Scrobbler Write Token",
            "status": "error",
            "detail": f"Cannot stat token file: {error.strerror or error}",
        }
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return {
            "id": "scrobbler_token",
            "title": "Scrobbler Write Token",
            "status": "error",
            "detail": "Token path is not a regular file",
        }
    getuid: Callable[[], int] | None = getattr(os, "getuid", None)
    if getuid is not None and st.st_uid != getuid():
        return {
            "id": "scrobbler_token",
            "title": "Scrobbler Write Token",
            "status": "error",
            "detail": "Token file belongs to another user",
        }
    mode = stat.S_IMODE(st.st_mode)
    if sys.platform != "win32" and (mode & 0o077):
        return {
            "id": "scrobbler_token",
            "title": "Scrobbler Write Token",
            "status": "error",
            "detail": f"Permissions too open (mode {mode:04o}; expected 0600)",
            "action_id": "fix_token_permissions",
        }
    return {
        "id": "scrobbler_token",
        "title": "Scrobbler Write Token",
        "status": "ok",
        "detail": "Present with private permissions (contents never read by GUI)",
    }


def run_doctor(
    host: Host,
    layout: mk_layout.Layout,
    *,
    toolbox_root: Path,
    which: Which = shutil.which,
) -> dict[str, object]:
    """Run read-only preflight checks for the toolbox without reading any secrets."""
    checks: list[dict[str, str]] = [
        {
            "id": "python",
            "title": "Python Runtime",
            "status": "ok",
            "detail": (
                f"Python {sys.version_info.major}.{sys.version_info.minor}"
                f".{sys.version_info.micro}"
            ),
        }
    ]
    runner_app = host.home.joinpath(*amt_collect.RUNNER_APP_REL)
    runner_entry: dict[str, str] = {
        "id": "runner",
        "title": "Signed Runner App",
        "status": "ok" if runner_app.is_dir() else "warn",
        "detail": (
            "Installed in ~/Applications"
            if runner_app.is_dir()
            else "Not installed: use Install Runner"
        ),
        "action_id": "reinstall_runner" if runner_app.is_dir() else "install_runner",
    }
    checks.append(runner_entry)
    agents_dir = layout.paths(host.home).launch_agents_dir
    for key, comp, title in (
        (amt_layout.SCROBBLER_LABEL_KEY, "scrobbler", "Scrobbler LaunchAgent"),
        (
            amt_layout.CURATION_LABEL_KEY,
            "curation_export",
            "Curation Export LaunchAgent",
        ),
        (amt_layout.BACKUP_LABEL_KEY, "backup_check", "Backup Check LaunchAgent"),
        (
            amt_layout.BASELINE_LABEL_KEY,
            "play_count_baseline",
            "Play Count Baseline LaunchAgent",
        ),
    ):
        label = layout.extras[key]
        installed = (agents_dir / f"{label}.plist").is_file()
        item: dict[str, str] = {
            "id": key,
            "title": title,
            "status": "ok" if installed else "warn",
            "detail": f"{label} installed" if installed else f"{label} not installed",
            "action_id": f"reinstall_{comp}" if installed else f"install_{comp}",
        }
        checks.append(item)
    checks.append(_check_token_metadata(host.home))
    afc = which("afcclient")
    checks.append(
        {
            "id": "afcclient",
            "title": "Phone Audit (afcclient)",
            "status": "ok" if afc is not None else "warn",
            "detail": (
                afc
                if afc is not None
                else "Not found: install libimobiledevice (Homebrew) to enable Phone Audit"
            ),
        }
    )
    ls_exe = which("listensmith")
    ls_sibling = toolbox_root.parent / "listensmith" / "listensmith.py"
    ls_found = ls_exe is not None or ls_sibling.is_file()
    checks.append(
        {
            "id": "listensmith",
            "title": "Listensmith CLI",
            "status": "ok" if ls_found else "warn",
            "detail": (
                ls_exe
                if ls_exe is not None
                else (
                    str(ls_sibling)
                    if ls_sibling.is_file()
                    else "Not found on PATH or sibling project"
                )
            ),
        }
    )
    for mod, title, extra in (
        ("jsonschema", "Baseline Schema Validator (jsonschema)", "contract"),
        ("mutagen", "Audio Tag Reader (mutagen)", "refresh_tags"),
    ):
        present = importlib.util.find_spec(mod) is not None
        checks.append(
            {
                "id": f"pkg_{mod}",
                "title": title,
                "status": "ok" if present else "warn",
                "detail": (
                    "Installed"
                    if present
                    else f"Optional extra '{extra}' not installed"
                ),
            }
        )
    overall_ok = all(item["status"] != "error" for item in checks)
    return {"ok": overall_ok, "checks": checks}
