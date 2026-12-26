"""Tests for `amt_status`: health checks, settings validation, and legacy detection."""

from __future__ import annotations

import dataclasses
import plistlib
import unittest

import _amt_fixtures as fx
import amt_status


class StatusTest(unittest.TestCase):
    """Verify `gather_status` and `check_settings` across all report outcomes."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_healthy_report(self) -> None:
        self.kit.put_app()
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 0, report.reasons)
        self.assertEqual(report.tool, amt_status.TOOL)
        self.assertIn(("settings", "readable"), report.rows)
        self.assertIn(("menubar_script", "present"), report.rows)

    def test_switched_off_returns_off_report(self) -> None:
        self.kit.put_app()
        self.kit.disabled.add(self.kit.layout.launchd_label)
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.rows, (amt_status.OFF_ROW,))

    def test_a_late_switch_read_alone_exits_75(self) -> None:
        self.kit.put_app()
        self.kit.hanging.add("print-disabled")
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 75, report.reasons)

    def test_an_absent_agent_whose_switch_read_was_late_exits_75(self) -> None:
        self.kit.put_app()
        self.kit.launchd.loaded.clear()
        self.kit.hanging.add("print-disabled")
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 75, report.reasons)

    def test_an_absent_agent_whose_switch_is_on_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.launchd.loaded.clear()
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)

    def test_not_installed_cannot_judge(self) -> None:
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 2)
        self.assertIn(("agent", "not installed"), report.rows)

    def test_symlink_settings_needs_attention(self) -> None:
        self.kit.put_app()
        target = self.kit.home / "real-settings.json"
        target.write_text("{}", encoding="utf-8", newline="\n")
        self.kit.paths.settings_file.unlink()
        self.kit.paths.settings_file.symlink_to(target)
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("settings", "unreadable"), report.rows)
        self.assertIn("Repair Settings", report.reasons[0].text)

    def test_missing_settings_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.paths.settings_file.unlink()
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("settings", "unreadable"), report.rows)
        self.assertIn("Repair Settings", report.reasons[0].text)

    def test_non_object_settings_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.write_settings([1, 2])
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("settings", "unreadable"), report.rows)
        self.assertIn("Repair Settings", report.reasons[0].text)

    def test_unsupported_settings_format_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.write_settings(
            {
                "format": 99,
                "python": str(self.kit.python),
                "menubar_script": str(self.kit.host.script.resolve()),
            }
        )
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("settings", "unsupported format"), report.rows)

    def test_bool_format_in_settings_is_unsupported_and_recursion_error_unreadable(
        self,
    ) -> None:
        from unittest import mock

        self.kit.put_app()
        self.kit.write_settings(
            {
                "format": True,
                "python": str(self.kit.python),
                "menubar_script": str(self.kit.host.script.resolve()),
            }
        )
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("settings", "unsupported format"), report.rows)
        with mock.patch.object(
            amt_status.json, "loads", side_effect=RecursionError("deep")
        ):
            report_deep = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report_deep.exit_code, 1)
        self.assertIn(("settings", "unreadable"), report_deep.rows)

    def test_missing_menubar_script_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.write_settings(
            {
                "format": 1,
                "python": str(self.kit.python),
                "menubar_script": str(self.kit.home / "gone.py"),
            }
        )
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("menubar_script", "missing"), report.rows)

    def test_non_absolute_python_in_settings_needs_attention(self) -> None:
        self.kit.put_app()
        self.kit.write_settings(
            {
                "format": 1,
                "python": "python3",
                "menubar_script": str(self.kit.host.script.resolve()),
            }
        )
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertIn(("python", "invalid"), report.rows)

    def test_legacy_bundle_in_data_dir_needs_attention(self) -> None:
        self.kit.put_app()
        legacy = self.kit.paths.legacy_bundle
        (legacy / "Contents").mkdir(parents=True)
        (legacy / "Contents" / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": self.kit.layout.bundle_id})
        )
        report = amt_status.gather_status(self.kit.host, self.kit.layout)
        self.assertEqual(report.exit_code, 1)
        self.assertTrue(
            any(str(legacy) in reason.text for reason in report.reasons),
            report.reasons,
        )

    def test_no_app_dir_skips_legacy_check(self) -> None:
        layout = dataclasses.replace(self.kit.layout, app_dir=None)
        self.kit.layout = layout
        self.kit.paths = layout.paths(self.kit.home)
        self.kit.put_app()
        report = amt_status.gather_status(self.kit.host, layout)
        self.assertEqual(report.exit_code, 0, report.reasons)


if __name__ == "__main__":
    unittest.main()
