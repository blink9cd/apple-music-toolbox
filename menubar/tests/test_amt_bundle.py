"""Tests for `amt_bundle`: bundle options, AppIcon.icns generation, and build delegation."""

from __future__ import annotations

import plistlib
import sys
import unittest
from pathlib import Path

import _amt_fixtures as fx
import amt_bundle
import mk_bundle


class BundleTest(unittest.TestCase):
    """Verify `amt_bundle` configures `AppIcon.icns` and delegates to `mk_bundle`."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.out_dir = self.kit.home / "built"

    def test_options_configure_app_icon_and_resources(self) -> None:
        self.assertFalse(amt_bundle.OPTIONS.hardened_runtime)
        self.assertEqual(
            amt_bundle.OPTIONS.plist_extra, {"CFBundleIconFile": "AppIcon"}
        )
        self.assertIsNotNone(amt_bundle.OPTIONS.resources)

    def test_info_plist_sets_ls_ui_element_and_app_icon(self) -> None:
        info = plistlib.loads(mk_bundle.info_plist(self.kit.layout, amt_bundle.OPTIONS))
        self.assertTrue(info["LSUIElement"])
        self.assertEqual(info["CFBundleIconFile"], "AppIcon")

    def test_package_dir_is_app_beside_entry_script(self) -> None:
        self.assertEqual(
            amt_bundle.package_dir(self.kit.host),
            self.kit.host.script.parent / "app",
        )

    @unittest.skipIf(
        sys.platform == "win32", "building a macOS .app bundle needs POSIX"
    )
    def test_run_build_assembles_bundle_with_app_icon(self) -> None:
        code = amt_bundle.run_build(
            self.kit.host, self.kit.layout, self.out_dir, sign=False
        )
        self.assertEqual(code, 0)
        bundle = self.out_dir / self.kit.layout.app_name
        self.assertTrue(mk_bundle.bundle_executable(bundle, self.kit.layout).is_file())
        self.assertTrue((bundle / "Contents" / "Resources" / "AppIcon.icns").is_file())
        tools_called = {Path(argv[0]).name for argv in self.kit.icon_tools.calls}
        self.assertEqual(tools_called, set())

    @unittest.skipIf(
        sys.platform == "win32", "building a macOS .app bundle needs POSIX"
    )
    def test_run_build_defaults_to_unsigned_when_sign_is_none(self) -> None:
        code = amt_bundle.run_build(self.kit.host, self.kit.layout, self.out_dir)
        self.assertEqual(code, 0)
        codesign_calls = [c for c in self.kit.tools.calls if c[0] == "codesign"]
        self.assertEqual(codesign_calls, [])

    @unittest.skipIf(
        sys.platform == "win32", "building a macOS .app bundle needs POSIX"
    )
    def test_run_build_signs_when_requested(self) -> None:
        self.kit.write_identity()
        code = amt_bundle.run_build(
            self.kit.host, self.kit.layout, self.out_dir, sign=True
        )
        self.assertEqual(code, 0)
        codesign_calls = [c for c in self.kit.tools.calls if c[0] == "codesign"]
        self.assertTrue(codesign_calls)


if __name__ == "__main__":
    unittest.main()
