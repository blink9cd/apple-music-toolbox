"""`install`, `uninstall`, and the format-1 settings contract for the toolbox tray.

Installs one launchd agent (`local.apple-music-toolbox.menubar`) through
`mk_agent.install_app`, running the signed bundle executable directly with
`agent_environment`'s variables beside PATH. Refuses before any write: a
linked git worktree, a non-absolute Python interpreter path, or a symlink in the settings
file's place. Writes format-1 `settings.json` atomically at mode 0600.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit` and
`signed_app` on `sys.path`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

import signed_app  # noqa: F401 - puts signed_app's src/ and its libraries on sys.path

import amt_bundle
import mk_agent
import mk_layout
from app_host import Host
from app_install import refuse_linked_worktree
from mk_bundle import Refused

#: The settings document's format number.
SETTINGS_FORMAT: Final = 1
#: The settings key naming `menubar.py`, which status also checks.
MENUBAR_SCRIPT_KEY: Final = "menubar_script"
#: The settings key naming the configured Python interpreter.
PYTHON_KEY: Final = "python"
#: Files written inside the tray's data directory.
STATE_FILE_NAME: Final = "state.json"
STATUS_HTML_NAME: Final = "status.html"
#: Home-relative path parts to the scrobbler's error log.
SCROBBLER_LOG_PARTS: Final = (
    "Library",
    "Application Support",
    "listensmith",
    "scrobbler",
    "logs",
    "err.log",
)
#: Home-relative path parts to upstream files watched by the tray app.
_WATCH_PATH_PARTS: Final = (
    (
        "Library",
        "Application Support",
        "listensmith",
        "scrobbler",
        "state",
        "status.json",
    ),
    (
        "Library",
        "Application Support",
        "apple_music_toolbox",
        "backup_check",
        "status.json",
    ),
    (
        "Library",
        "Application Support",
        "apple_music_toolbox",
        "curation_export",
        "config.json",
    ),
    (
        "Library",
        "Application Support",
        "apple_music_toolbox",
        "play_count_baseline",
        "state.json",
    ),
)
#: Added to any error raised after the old app was stopped.
STOPPED_NOTE: Final = "the Apple Music Toolbox tray is stopped until the next login or a re-run of install"
#: The fstab the real host hands `agent_environment`: none, as nothing is routed here.
LIVE_FSTAB: Path | None = None


def agent_environment(home: Path, fstab: Path | None) -> dict[str, str]:
    """Return extra plist environment variables beside PATH: none."""
    del home, fstab
    return {}


def build_settings(
    host: Host, layout: mk_layout.Layout, python: str, entry_script: Path
) -> dict[str, object]:
    """Build the format-1 settings document for an install of `entry_script`."""
    paths = layout.paths(host.home)
    return {
        "format": SETTINGS_FORMAT,
        PYTHON_KEY: python,
        MENUBAR_SCRIPT_KEY: str(entry_script),
        "state_file": str(paths.data_dir / STATE_FILE_NAME),
        "status_html": str(paths.data_dir / STATUS_HTML_NAME),
        "scrobbler_log": str(host.home.joinpath(*SCROBBLER_LOG_PARTS)),
        "watch_paths": [str(host.home.joinpath(*parts)) for parts in _WATCH_PATH_PARTS],
    }


def document_bytes(document: dict[str, object]) -> bytes:
    """Serialize a settings document as sorted, indented UTF-8 JSON with a newline."""
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8")


def install(
    host: Host,
    layout: mk_layout.Layout,
    python: str,
    entry_script: Path | None = None,
) -> int:  # pragma: only-on posix
    """Install the app, format-1 settings, and agent; return 0 once confirmed running."""
    refuse_linked_worktree(host)
    if not Path(python).is_absolute():
        raise Refused(
            f"the interpreter {python} is not an absolute path; run install with one"
        )
    script = (host.script if entry_script is None else entry_script).resolve()
    document = build_settings(host, layout, python, script)
    install_plan = mk_agent.AppInstall(
        settings=document_bytes(document),
        environment=agent_environment(host.home, host.fstab),
        stopped_note=STOPPED_NOTE,
        bundle=amt_bundle.OPTIONS,
    )
    return mk_agent.install_app(
        host, layout, amt_bundle.package_dir(host), install_plan
    )


def uninstall(host: Host, layout: mk_layout.Layout) -> int:
    """Unload the tray agent and remove its plist; keep the app and its settings."""
    mk_agent.uninstall_app(host, layout)
    return 0
