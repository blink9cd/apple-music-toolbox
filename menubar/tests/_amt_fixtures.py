"""Shared fakes for the Apple Music Toolbox tray's suites.

Nothing here reaches a real agent, `launchctl`, git, swift, codesign, Inkscape, sips,
iconutil, or the real home folder: `make_kit` builds the menu-bar kit's fake host
(`_mk_fixtures`, over signed_app's fakes) on a temporary home, adds `IconTools` to answer
icon-rendering commands, and creates an invented checkout holding the tray's entry script
and `app/` package folder.

Entry point assumptions: imported by the suites in this folder; puts the tray's folder,
its `src/`, and the shared libraries on `sys.path` so any suite can also run alone.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

_FOLDER = Path(__file__).resolve().parents[1]
if str(_FOLDER) not in sys.path:
    sys.path.insert(0, str(_FOLDER))
if str(_FOLDER / "src") not in sys.path:
    sys.path.insert(0, str(_FOLDER / "src"))

import amt_libs  # noqa: E402 - after the path lines above

amt_libs.install()

import amt_layout  # noqa: E402 - on sys.path once amt_libs.install has run
import mk_libs  # noqa: E402 - as above

_KIT_TESTS = str(
    mk_libs.library_dirs(Path(__file__).resolve(), ("menubar_kit",))[0] / "tests"
)
if _KIT_TESTS not in sys.path:
    sys.path.insert(0, _KIT_TESTS)

import _mk_fixtures as mkfx  # noqa: E402 - after the kit tests path insert
from _app_fixtures import IconTools  # noqa: E402 - on sys.path via _mk_fixtures

#: The entry script's place in the invented checkout, as it sits in this tree.
SCRIPT = "projects/apple_music_toolbox/menubar/menubar.py"
#: The invented interpreter's place beside the checkout; nothing ever runs it.
PYTHON = "venv/bin/python3"


@dataclass
class Kit(mkfx.Kit):
    """The kit's fake host over the tray's real layout, with icon and kickstart fakes."""

    python: Path = Path()
    icon_tools: IconTools = field(
        default_factory=lambda: IconTools(lambda *a, **kw: mkfx.done([], 0))
    )
    kickstart_rc: int = 0
    kickstart_err: str = ""
    kickstart_timeouts: list[float] = field(default_factory=list)

    def settings_text(self) -> str:
        """Return the settings file's UTF-8 text."""
        return self.paths.settings_file.read_text(encoding="utf-8")

    def write_settings(self, document: object) -> None:
        """Write `document` as the settings file's JSON."""
        self.paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
        self.paths.settings_file.write_text(
            json.dumps(document), encoding="utf-8", newline="\n"
        )

    def put_app(self) -> None:
        """Put an installed app, loaded agent, and valid settings in place."""
        self.install_app()
        self.write_settings(
            {
                "format": 1,
                "python": str(self.python),
                "menubar_script": str(self.host.script.resolve()),
                "state_file": str(self.paths.data_dir / "state.json"),
                "status_html": str(self.paths.data_dir / "status.html"),
                "scrobbler_log": str(
                    self.home
                    / "Library"
                    / "Application Support"
                    / "listensmith"
                    / "scrobbler"
                    / "logs"
                    / "err.log"
                ),
                "watch_paths": [],
            }
        )

    def put_plist(self, label: str) -> Path:
        """Write an installed plist for `label` in the fake LaunchAgents folder."""
        plist = self.paths.launch_agents_dir / f"{label}.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(b"invented plist")
        return plist


def _wrap_kickstart(kit: Kit) -> None:
    """Wrap `kit.host.launchctl.run` to capture kickstart timeouts and custom exits."""
    base_run = kit.host.launchctl.run

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        args = list(argv)
        if len(args) > 1 and args[1] == "kickstart":
            kit.kickstarts.append(args)
            kit.kickstart_timeouts.append(timeout)
            if isinstance(kit.kickstart_answer, BaseException):
                raise kit.kickstart_answer
            if kit.kickstart_rc != 0:
                return mkfx.done(args, kit.kickstart_rc, err=kit.kickstart_err)
            kit.print_text = kit.kickstart_answer
            return mkfx.done(args, 0)
        return base_run(argv, timeout)

    launchctl = dataclasses.replace(kit.host.launchctl, run=run)
    kit.host = dataclasses.replace(kit.host, launchctl=launchctl)


def make_kit(test: unittest.TestCase) -> Kit:
    """Build a fake host on a temporary home with the tray's layout; removed with `test`."""
    layout = amt_layout.load_layout()
    base = mkfx.make_host_kit(test, script=SCRIPT, product=layout.executable)
    shared = {
        field_.name: getattr(base, field_.name) for field_ in dataclasses.fields(base)
    }
    package = base.host.script.parent / "app"
    package.mkdir(parents=True)
    icon_tools = IconTools(base.host.run)
    kit = Kit(
        **shared,
        layout=layout,
        paths=layout.paths(base.home),
        package=package,
        python=mkfx.touch(base.checkout.parent / PYTHON),
        icon_tools=icon_tools,
    )
    mkfx.touch(base.host.script)
    mkfx._answer_print_with_text(kit)  # noqa: SLF001 - the kit's own seam, shared on purpose
    _wrap_kickstart(kit)
    kit.host = dataclasses.replace(
        kit.host, uid=base.home.lstat().st_uid, run=icon_tools.run
    )
    return kit
