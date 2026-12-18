"""scrob_agent: the app bundle's location, LaunchServices, legacy retirement, and plist."""

from __future__ import annotations

import dataclasses
import plistlib
import stat
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402 - the suite's bootstrap, before the imports below
import scrob_agent  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_bundle  # noqa: E402 - on sys.path once _scrob_fixtures is imported
from test_scrob_agent import AgentCase  # noqa: E402 - the suite's install helpers

if sys.platform == "win32":
    # POSIX only, as the scrobbler is; also lets the win32 type-check skip os.getuid.
    raise unittest.SkipTest("the scrobbler runs on macOS only")  # pragma: only-on win32


def _write_legacy(bundle: Path, bundle_id: str) -> None:
    """An invented earlier copy at `bundle` whose Info.plist names `bundle_id`."""
    contents = bundle / "Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleIdentifier": bundle_id})
    )


class AgentAppTest(AgentCase):
    """The installed plist, app-folder placement, registration, and legacy retirement."""

    def test_the_agent_names_its_app(self) -> None:
        self.app_starts()
        self.install()
        plist = plistlib.loads(self.kit.paths.launch_agent_plist.read_bytes())
        self.assertEqual(
            plist["AssociatedBundleIdentifiers"], [self.kit.layout.bundle_id]
        )

    def test_the_bundle_lands_in_applications_and_never_chmods_it(self) -> None:
        self.kit.paths.app_dir.mkdir(parents=True)
        self.kit.paths.app_dir.chmod(0o755)
        self.app_starts()
        self.assertEqual(self.install(), 0)
        self.assertEqual(
            self.kit.paths.app_bundle,
            self.kit.home / "Applications" / self.kit.layout.app_name,
        )
        self.assertEqual(self.executable().read_bytes(), fx.BUILT_BYTES)
        # make_private must never be called on the app folder.
        self.assertEqual(stat.S_IMODE(self.kit.paths.app_dir.stat().st_mode), 0o755)
        swap_at = self.kit.log.index("swap")
        self.assertEqual(
            self.kit.log[swap_at + 1],
            f"lsregister -f {self.kit.layout.app_name}",
        )

    def test_a_free_legacy_copy_is_retired_and_reported(self) -> None:
        _write_legacy(self.kit.paths.legacy_bundle, self.kit.layout.bundle_id)
        self.app_starts()
        self.assertEqual(self.install(), 0)
        self.assertFalse(self.kit.paths.legacy_bundle.exists())
        self.assertIn("retired the earlier copy", self.kit.out.getvalue())
        self.assertIn(f"lsregister -u {self.kit.layout.app_name}", self.kit.log)

    def test_a_legacy_copy_named_by_another_plist_is_kept_and_reported(self) -> None:
        legacy = self.kit.paths.legacy_bundle
        _write_legacy(legacy, self.kit.layout.bundle_id)
        launch_dir = self.kit.paths.launch_agents_dir
        launch_dir.mkdir(parents=True, exist_ok=True)
        other = launch_dir / "local.example.other.plist"
        other.write_bytes(
            plistlib.dumps(
                {
                    "Label": "local.example.other",
                    "ProgramArguments": [
                        str(legacy / "Contents" / "MacOS" / "scrobbler")
                    ],
                }
            )
        )
        self.app_starts()
        self.assertEqual(self.install(), 0)
        self.assertTrue(legacy.is_dir())
        said = self.kit.out.getvalue()
        self.assertIn("kept the earlier copy", said)
        self.assertIn("local.example.other", said)

    def test_an_unsafe_app_folder_refuses_before_building_and_keeps_old_install(
        self,
    ) -> None:
        target = self.kit.home.parent / "elsewhere"
        target.mkdir()
        self.kit.paths.app_dir.symlink_to(target)
        # An existing plist stays untouched when require_app_folder refuses.
        self.kit.paths.launch_agent_plist.parent.mkdir(parents=True, exist_ok=True)
        self.kit.paths.launch_agent_plist.write_bytes(b"invented plist")
        with self.assertRaises(scrob_bundle.Refused) as caught:
            self.install()
        self.assertIn("is not a folder", str(caught.exception))
        self.assertNotIn("build", self.kit.log)
        self.assertEqual(
            self.kit.paths.launch_agent_plist.read_bytes(), b"invented plist"
        )

    def test_without_app_dir_install_keeps_the_bundle_in_the_data_folder(self) -> None:
        layout = dataclasses.replace(self.kit.layout, app_dir=None)
        paths = layout.paths(self.kit.home)
        self.app_starts()
        self.assertEqual(scrob_agent.install(self.kit.host, layout), 0)
        self.assertEqual(
            (paths.app_bundle / "Contents" / "MacOS" / "scrobbler").read_bytes(),
            fx.BUILT_BYTES,
        )
        self.assertNotIn("retired", self.kit.out.getvalue())


if __name__ == "__main__":  # pragma: no cover - script entry
    unittest.main()
