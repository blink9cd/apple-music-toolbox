"""Opt-in live read-only test against the real Music.app.

Skipped by default. Runs only when ``CURATION_EXPORT_LIVE=1``,
``APPLE_MUSIC_TOOLBOX_OFFLINE`` is unset, the host is macOS, and Music.app is already
running. Writes to a temporary directory outside any git checkout and validates JSON
structure only, without printing track names, playlist names, paths, or counts.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE.parent / "src")]

import curation_export as ce  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - import follows the sys.path bootstrap above

#: Opt-in environment switch enabling the live Music.app read-only check.
_SWITCH = "CURATION_EXPORT_LIVE"
_ON = "1"
#: Project-wide offline switch that disables every live boundary test.
_OFFLINE = "APPLE_MUSIC_TOOLBOX_OFFLINE"


@unittest.skipUnless(sys.platform == "darwin", "Music.app is macOS-only")
@unittest.skipIf(_OFFLINE in os.environ, f"{_OFFLINE} is set - live run skipped")
@unittest.skipUnless(
    os.environ.get(_SWITCH) == _ON, f"set {_SWITCH}=1 to read the real library"
)
class LiveTest(unittest.TestCase):  # pragma: no cover - runs only against Music.app
    """Read-only export against the real Music.app, checking exit code and structure."""

    def setUp(self) -> None:
        """Skip unless Music.app is already running; never launches Music.app."""
        try:
            running = music_calls.is_running(run=music_calls.real_run)
        except music_calls.MusicCallError as exc:
            self.skipTest(
                f"cannot ask whether Music.app is running: {type(exc).__name__}"
            )
        if not running:
            self.skipTest("Music.app is not running")

    def test_real_library_writes_valid_snapshot(self) -> None:
        with TemporaryDirectory() as folder:
            target = Path(folder).resolve() / "curation.json"
            code = ce.main(
                ["--mode", "export", "--output", str(target)],
                wiring=ce.real_wiring(),
            )
            self.assertEqual(code, ce.EXIT_OK, "the live run did not exit 0")
            self.assertTrue(
                curation_store.validate_snapshot_bytes(target.read_bytes()),
                "the live snapshot failed v1 structural validation",
            )


def _live_class_under(environ: dict[str, str], platform: str) -> type:
    """Reload this module under *environ* and *platform* and return its ``LiveTest``."""
    location = importlib.util.spec_from_file_location(
        "_curation_live_reloaded", Path(__file__)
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
