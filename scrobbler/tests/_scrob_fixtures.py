"""The scrobbler's kit for the build, agent and status suites, on signed_app's fake seams.

`make_kit` builds signed_app's fake host (`_app_fixtures.make_host_kit`: a temporary
home, a `FakeClock`, a scripted `FakeLaunchd` and `FakeTools`, so no test reaches the
real HOME, `~/Library`, launchd, a real repository, swift or codesign) for the
scrobbler's entry script, and adds what only the scrobbler has: its layout, its paths,
and helpers that write its signing setting, its status.json and an installed app.

The fakes and constants the suites use are re-exported from `_app_fixtures` under their
own names, so a suite reads them all from this module.

Entry point assumptions: imported only, by the suites in this folder; importing it puts
the scrobbler's modules and its shared libraries on `sys.path` through `scrobbler.py`,
and signed_app's fixtures through the folder that bootstrap found signed_app in.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path

_TOOL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_TOOL_ROOT))

import scrobbler  # noqa: E402, F401 - puts src/ and the shared libraries on sys.path
import signed_app  # noqa: E402 - on sys.path once scrobbler is imported

# signed_app's fixtures, in the tests/ folder of the signed_app scrobbler.py found.
sys.path.insert(0, str(Path(signed_app.__file__).resolve().parent / "tests"))

from _app_fixtures import (  # noqa: E402 - import follows the sys.path bootstrap above
    ABSENT_RC,
    BUILT_BYTES,
    CASE_INSENSITIVE_TMP,
    CASE_SENSITIVE_REASON,
    DEAD_PID,
    FAKE_IDENTITY,
    FAKE_NAME,
    FAKE_TEAM,
    PID,
    FakeClock,
    FakeLaunchd,
    FakeTools,
    HostKit,
    IconTools,
    done,
    make_host_kit,
)
import scrob_bundle  # noqa: E402 - on sys.path once scrobbler is imported
import scrob_host  # noqa: E402 - on sys.path once scrobbler is imported
import scrob_layout  # noqa: E402 - on sys.path once scrobbler is imported

__all__ = [
    "ABSENT_RC",
    "BUILT_BYTES",
    "CASE_INSENSITIVE_TMP",
    "CASE_SENSITIVE_REASON",
    "DEAD_PID",
    "FAKE_IDENTITY",
    "FAKE_NAME",
    "FAKE_TEAM",
    "PID",
    "FakeClock",
    "FakeLaunchd",
    "FakeTools",
    "IconTools",
    "Kit",
    "done",
    "make_kit",
    "scrob_host",
    "subprocess",
]


@dataclass
class Kit(HostKit):
    """A fake host and the fakes behind it, with the scrobbler's layout and paths."""

    layout: scrob_layout.Layout
    paths: scrob_layout.ScrobPaths
    #: The icon tools' fake, which sits in front of the kit's other tools.
    icon_tools: IconTools = field(init=False)

    def write_identity(self, identity: str = FAKE_IDENTITY) -> None:
        """Write the signing setting under the fake home."""
        self.paths.signing_config.parent.mkdir(parents=True, exist_ok=True)
        self.paths.signing_config.write_text(
            f'identity = "{identity}"\n', encoding="utf-8", newline="\n"
        )

    def write_status(self, **fields: object) -> None:
        """Write a healthy status.json, as of the fake clock, with `fields` changed."""
        now = self.clock.wall
        document: dict[str, object] = {
            "format": 1,
            "version": self.layout.version,
            "pid": 4243,
            "started_at": now - 600,
            "heartbeat_at": now - 5,
            "music_running": True,
            "playing": True,
            "queue_backlog": 0,
            "oldest_queued_at": None,
            "refused_count": 0,
            "last_queued_at": None,
            "last_sent_at": None,
            "last_send_error": None,
            "unrecordable_count": 0,
            "automation_denied": False,
            "automation_asked_at": None,
            "now_playing": None,
            **fields,
        }
        self.paths.status_file.parent.mkdir(parents=True, exist_ok=True)
        self.paths.status_file.write_text(
            json.dumps(document), encoding="utf-8", newline="\n"
        )

    def refuse(self, count: int) -> None:
        """Put `count` invented records, with their findings, in the refused folder."""
        self.paths.refused_dir.mkdir(parents=True, exist_ok=True)
        for number in range(count):
            for suffix in (".why.json", ".json"):
                name = f"170000000{number}{suffix}"
                (self.paths.refused_dir / name).write_text(
                    "{}", encoding="utf-8", newline="\n"
                )

    def install_app(self) -> None:
        """Put an installed app bundle and the agent's plist in place, agent loaded."""
        executable = self.paths.app_bundle / "Contents" / "MacOS" / "scrobbler"
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_bytes(BUILT_BYTES)
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        self.paths.launch_agent_plist.parent.mkdir(parents=True, exist_ok=True)
        self.paths.launch_agent_plist.write_bytes(b"invented plist")
        self.launchd.loaded.add(self.layout.launchd_label)


def make_kit(test: unittest.TestCase) -> Kit:
    """A host on a temporary home, removed when `test` ends, with fresh fakes.

    The checkout is a repository's main checkout by default: one fake repository whose
    git folder and common folder are the same.
    """
    layout = scrob_layout.load_layout()
    base = make_host_kit(
        test, script="scrobbler/scrobbler.py", product=layout.executable
    )
    # Signing refuses an entitlements file that is missing, so the checkout holds the
    # committed one beside the entry script.
    base.host.script.parent.mkdir(parents=True, exist_ok=True)
    (base.host.script.parent / scrob_bundle.ENTITLEMENTS_FILENAME).write_bytes(
        (_TOOL_ROOT / scrob_bundle.ENTITLEMENTS_FILENAME).read_bytes()
    )
    shared = {
        field.name: getattr(base, field.name) for field in dataclasses.fields(base)
    }
    kit = Kit(**shared, layout=layout, paths=layout.paths(base.home))
    # inkscape, sips and iconutil are answered here, so no test renders anything real.
    kit.icon_tools = IconTools(kit.host.run)
    kit.host = dataclasses.replace(
        kit.host, uid=base.home.lstat().st_uid, run=kit.icon_tools.run
    )
    return kit
