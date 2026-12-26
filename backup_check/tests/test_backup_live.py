"""Opt-in live read-only test for ``backup_check`` on macOS.

Skipped by default. Runs only when ``BACKUP_CHECK_LIVE=1``,
``APPLE_MUSIC_TOOLBOX_OFFLINE`` is unset, and the host is macOS. Checks a fresh temporary
directory with ``--max-backup-age-days 0`` so it never requires Full Disk Access and never
touches the user's real music library or iCloud Drive.
"""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE.parent / "src")]

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above

#: Opt-in environment switch enabling the live read-only check.
_SWITCH = "BACKUP_CHECK_LIVE"
_ON = "1"
#: Project-wide offline switch that disables every live boundary test.
_OFFLINE = "APPLE_MUSIC_TOOLBOX_OFFLINE"


@unittest.skipUnless(sys.platform == "darwin", "tmutil is macOS-only")
@unittest.skipIf(_OFFLINE in os.environ, f"{_OFFLINE} is set - live run skipped")
@unittest.skipUnless(
    os.environ.get(_SWITCH) == _ON, f"set {_SWITCH}=1 to run the live tmutil check"
)
class LiveTest(unittest.TestCase):  # pragma: no cover - runs only against real tmutil
    """Read-only check against a fresh temp directory with ``--max-backup-age-days 0``."""

    def test_temp_dir_runs_through_real_tmutil(self) -> None:
        with TemporaryDirectory() as folder:
            target = Path(folder).resolve()
            (target / "sample.txt").write_text("probe", encoding="utf-8", newline="\n")
            stdout = io.StringIO()
            stderr = io.StringIO()
            base = bc.real_wiring()
            wiring = bc.Wiring(
                run=base.run,
                lstat=base.lstat,
                now=base.now,
                to_local=base.to_local,
                stdout=stdout,
                stderr=stderr,
                platform=base.platform,
                config_path=base.config_path,
                status_path=base.status_path,
                tm_prefs_path=base.tm_prefs_path,
                agents_dir=base.agents_dir,
                runner_script=base.runner_script,
                python_exe=base.python_exe,
                script_path=base.script_path,
                launchctl_factory=base.launchctl_factory,
            )
            code = bc.main(
                [
                    "--mode",
                    "check",
                    "--path",
                    str(target),
                    "--max-backup-age-days",
                    "0",
                ],
                wiring=wiring,
            )
            self.assertIn(code, (bc.EXIT_OK, bc.EXIT_ATTENTION), stderr.getvalue())
            self.assertTrue(stdout.getvalue().strip())


def _live_class_under(environ: dict[str, str], platform: str) -> type:
    """Reload this module under *environ* and *platform* and return its ``LiveTest``."""
    location = importlib.util.spec_from_file_location(
        "_backup_check_live_reloaded", Path(__file__)
    )
    assert location is not None and location.loader is not None
    module = importlib.util.module_from_spec(location)
    sys.modules[location.name] = module
    try:
        with (
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch.object(sys, "platform", platform),
        ):
            location.loader.exec_module(module)
    finally:
        del sys.modules[location.name]
    return module.LiveTest


class SkipTest(unittest.TestCase):
    """Verify the skip guards activate under every non-live condition."""

    def assert_skipped(self, environ: dict[str, str], platform: str) -> None:
        live = _live_class_under(environ, platform)
        self.assertTrue(getattr(live, "__unittest_skip__", False))

    def test_runs_with_switch_on_macos(self) -> None:
        live = _live_class_under({_SWITCH: _ON}, "darwin")
        self.assertFalse(getattr(live, "__unittest_skip__", False))

    def test_skips_without_switch(self) -> None:
        self.assert_skipped({}, "darwin")

    def test_skips_with_non_one_switch(self) -> None:
        self.assert_skipped({_SWITCH: "0"}, "darwin")

    def test_offline_switch_overrides_live_switch(self) -> None:
        self.assert_skipped({_SWITCH: _ON, _OFFLINE: "1"}, "darwin")

    def test_skips_off_macos(self) -> None:
        self.assert_skipped({_SWITCH: _ON}, "linux")


if __name__ == "__main__":
    unittest.main()
