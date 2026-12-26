"""Tests for `amt_bundle`: bundle options, AppIcon.icns generation, and build delegation."""

from __future__ import annotations

import json
import plistlib
import sys
import unittest
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_bundle
import mk_bundle
import sa_notarize


class BundleTest(unittest.TestCase):
    """Verify `amt_bundle` configures `AppIcon.icns` and delegates to `mk_bundle`."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.out_dir = self.kit.home / "built"

    def test_options_configure_app_icon_and_resources(self) -> None:
        self.assertTrue(amt_bundle.OPTIONS.hardened_runtime)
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
        self.assertIn("runtime", codesign_calls[0])

    @unittest.skipIf(
        sys.platform == "win32", "building a macOS .app bundle needs POSIX"
    )
    def test_portable_build_writes_homebrew_runtime_and_notarizes(self) -> None:
        self.kit.write_identity()
        fake_result = sa_notarize.NotarizeResult(
            zip_path=self.out_dir / f"{self.kit.layout.app_name}.zip",
            sha256="a" * 64,
            submission_id="sub-123",
        )
        with mock.patch.object(
            sa_notarize, "notarize_bundle", return_value=fake_result
        ) as mocked:
            code = amt_bundle.run_build(
                self.kit.host,
                self.kit.layout,
                self.out_dir,
                sign=True,
                portable_formula="apple-music-toolbox",
                secure_timestamp=True,
                notarize_profile="release-profile",
            )
        self.assertEqual(code, 0)
        bundle = self.out_dir / self.kit.layout.app_name
        runtime_path = (
            bundle / "Contents" / "Resources" / mk_bundle.HOMEBREW_RUNTIME_RESOURCE
        )
        self.assertEqual(
            json.loads(runtime_path.read_text(encoding="utf-8")),
            {
                "formula": "apple-music-toolbox",
                "python_rel": amt_bundle.PORTABLE_PYTHON_REL,
                "script_rel": amt_bundle.PORTABLE_SCRIPT_REL,
            },
        )
        (sign_call,) = [c for c in self.kit.tools.calls if "--sign" in c]
        self.assertIn("--timestamp", sign_call)
        mocked.assert_called_once()
        self.assertIn("notarized", self.kit.out.getvalue())

    @unittest.skipIf(
        sys.platform == "win32", "building a macOS .app bundle needs POSIX"
    )
    def test_notarize_requires_sign_and_secure_timestamp(self) -> None:
        with self.assertRaises(mk_bundle.Refused):
            amt_bundle.run_build(
                self.kit.host,
                self.kit.layout,
                self.out_dir,
                sign=False,
                secure_timestamp=True,
                notarize_profile="release-profile",
            )
        with self.assertRaises(mk_bundle.Refused):
            amt_bundle.run_build(
                self.kit.host,
                self.kit.layout,
                self.out_dir,
                sign=True,
                secure_timestamp=False,
                notarize_profile="release-profile",
            )
        with self.assertRaises(mk_bundle.Refused):
            amt_bundle.run_build(
                self.kit.host,
                self.kit.layout,
                self.out_dir,
                sign=True,
                secure_timestamp=True,
                notarize_profile="-bad-profile",
            )
        self.assertEqual(self.kit.tools.calls, [])


if __name__ == "__main__":
    unittest.main()
