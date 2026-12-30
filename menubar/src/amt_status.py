"""`status`: health report for the Apple Music Toolbox menu-bar tray.

`gather_status` composes the kit's checks in the prescribed order: the tray's own switch
first (a tray switched off on purpose returns the `off` report ahead of every other
check), then a missing LaunchAgent plist returns "not installed" (cannot judge), then
`check_agent`, which is handed the switch's reasons so that an absent agent whose switch was
read late counts as a timeout, `check_app` (including legacy-bundle detection), and the tray's own
`settings.json` validation.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit` and
`signed_app` on `sys.path`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

import amt_config
import amt_install
import app_location
import atomic_write
import mk_layout
import mk_status
from app_host import Host

#: The tool's name in a status report.
TOOL: Final = "apple music toolbox tray"
#: The single row an off report carries.
OFF_ROW: Final = ("agent", "switched off")
#: Maximum accepted size (64 KiB) when reading `settings.json`.
_SETTINGS_MAX_BYTES: Final = 64 * 1024

Checked = tuple[list[mk_status.Row], list[mk_status.Reason]]


def _attention(text: str) -> mk_status.Reason:
    """Build a needs-attention reason."""
    return mk_status.Reason(mk_status.NEEDS_ATTENTION, text)


def _read_settings(settings_file: Path) -> dict[str, object] | None:
    """Read the settings document, or None when absent, unreadable, or not an object."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            settings_file, max_bytes=_SETTINGS_MAX_BYTES
        ).data
        document = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return document if isinstance(document, dict) else None


def check_settings(settings_file: Path) -> Checked:
    """Validate that `settings_file` is format 1 with valid `python` and `menubar_script`."""
    document = _read_settings(settings_file)
    if document is None:
        return [("settings", "unreadable")], [
            _attention(
                f"the settings file is missing or unreadable: {settings_file}; "
                "use Repair Settings in the Toolbox app"
            )
        ]
    fmt = document.get("format")
    if type(fmt) is not int or fmt != amt_install.SETTINGS_FORMAT:
        return [("settings", "unsupported format")], [
            _attention(
                f"the settings format is unsupported in {settings_file}; "
                "use Repair Settings in the Toolbox app"
            )
        ]
    rows: list[mk_status.Row] = [("settings", "readable")]
    reasons: list[mk_status.Reason] = []
    python = document.get(amt_install.PYTHON_KEY)
    if not isinstance(python, str) or not Path(python).is_absolute():
        rows.append(("python", "invalid"))
        reasons.append(
            _attention(
                "the settings name no absolute Python interpreter; "
                "use Repair Settings in the Toolbox app"
            )
        )
    script = document.get(amt_install.MENUBAR_SCRIPT_KEY)
    if not isinstance(script, str) or not Path(script).is_file():
        rows.append(("menubar_script", "missing"))
        reasons.append(
            _attention(
                "the settings name no menubar.py that exists, so refresh cannot run; "
                "use Repair Settings in the Toolbox app"
            )
        )
    else:
        rows.append(("menubar_script", "present"))
    return rows, reasons


def gather_status(host: Host, layout: mk_layout.Layout) -> mk_status.StatusReport:
    """Run all tray health checks and return the combined `StatusReport`."""
    label = layout.launchd_label
    is_off, rows, reasons = mk_status.check_switch(host, label)
    if is_off:
        return mk_status.off_report(TOOL, (OFF_ROW,))
    paths = layout.paths(host.home)
    if not amt_config.is_real_file(paths.launch_agent_plist):
        cannot = mk_status.Reason(
            mk_status.CANNOT_JUDGE, "the app agent is not installed"
        )
        return mk_status.StatusReport(
            TOOL, (*rows, ("agent", "not installed")), (*reasons, cannot)
        )
    legacy = (
        (
            paths.legacy_bundle,
            layout.bundle_id,
            app_location.agent_plists(paths.launch_agents_dir),
        )
        if paths.legacy_bundle != paths.app_bundle
        else None
    )
    for found_rows, found_reasons in (
        mk_status.check_agent(host, label, switch=tuple(reasons)),
        mk_status.check_app(host, paths.app_bundle, legacy=legacy),
        check_settings(paths.settings_file),
    ):
        rows += found_rows
        reasons += found_reasons
    return mk_status.StatusReport(TOOL, tuple(rows), tuple(reasons))
