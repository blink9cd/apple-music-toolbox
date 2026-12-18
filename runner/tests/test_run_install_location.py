"""run_install: app-folder validation, LaunchServices registration and legacy retirement.

Every tool and launchd
are fakes from `_run_fixtures`, under a temporary home.
"""

from __future__ import annotations

import dataclasses
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _run_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import app_bundle  # noqa: E402 - on sys.path once _run_fixtures is imported
import run_install  # noqa: E402 - on sys.path once _run_fixtures is imported

if sys.platform == "win32":
    # POSIX only, as the runner is; also lets a win32 type-check skip the mode checks.
    raise unittest.SkipTest("the runner runs on macOS only")  # pragma: only-on win32

_OLD_BYTES = b"the earlier install\n"
_APP = "Apple Music Toolbox Runner.app"


class InstallLocationTest(unittest.TestCase):
    """App-folder checks and legacy-bundle retirement during `install`."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.write_identity()

    def install(self) -> int:
        """Run install against the kit."""
        return run_install.install(self.kit.host, self.kit.layout)

    def test_the_app_folder_s_permissions_are_never_changed(self) -> None:
        self.kit.paths.app_dir.mkdir()
        self.kit.paths.app_dir.chmod(0o755)
        self.kit.probe_reports("granted")
        self.assertEqual(self.install(), 0)
        self.assertEqual(stat.S_IMODE(self.kit.paths.app_dir.stat().st_mode), 0o755)

    def test_an_untrusted_app_folder_refuses_before_building_and_keeps_old_install(
        self,
    ) -> None:
        self.kit.install_app()
        self.kit.executable.write_bytes(_OLD_BYTES)
        self.kit.paths.app_dir.chmod(0o775)
        with self.assertRaises(app_bundle.Refused) as caught:
            self.install()
        self.assertIn("others can write", str(caught.exception))
        self.assertNotIn("build", self.kit.log)
        self.assertEqual(self.kit.executable.read_bytes(), _OLD_BYTES)

    def test_a_free_legacy_copy_is_retired_after_a_granted_install(self) -> None:
        legacy = self.kit.install_legacy()
        self.kit.probe_reports("granted")
        self.assertEqual(self.install(), 0)
        self.assertFalse(legacy.exists())
        self.assertIn(f"lsregister -u {_APP}", self.kit.log)
        self.assertIn(f"retired the earlier copy at {legacy}", self.kit.out.getvalue())

    def test_a_legacy_copy_named_by_an_agent_is_kept_and_reported(self) -> None:
        legacy = self.kit.install_legacy()
        self.kit.write_agent_plist(
            "local.example.job", legacy / "Contents" / "MacOS" / "runner"
        )
        self.kit.probe_reports("granted")
        self.assertEqual(self.install(), 0)
        self.assertTrue(legacy.exists())
        self.assertNotIn(f"lsregister -u {_APP}", self.kit.log)
        out = self.kit.out.getvalue()
        self.assertIn("NOTE: kept the earlier copy:", out)
        self.assertIn("local.example.job", out)

    def test_a_failed_grant_check_keeps_a_legacy_copy_until_confirm_succeeds(
        self,
    ) -> None:
        legacy = self.kit.install_legacy()
        self.kit.probe_reports("not-running")
        self.assertEqual(self.install(), 1)
        self.assertTrue(legacy.exists())
        self.assertNotIn(f"lsregister -u {_APP}", self.kit.log)

    def test_a_layout_without_app_dir_skips_legacy_retirement(self) -> None:
        layout = dataclasses.replace(self.kit.layout, app_dir=None)
        self.kit.probe_reports("granted")
        self.assertEqual(run_install.install(self.kit.host, layout), 0)
        self.assertTrue((self.kit.paths.data_dir / _APP).exists())
        self.assertNotIn(f"lsregister -u {_APP}", self.kit.log)


if __name__ == "__main__":
    unittest.main()
