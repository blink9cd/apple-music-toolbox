"""Unit tests for `amt_workflows.run_doctor`: preflight checks and token privacy.

Entry point assumptions: imported by `test_menubar.py` or run directly; uses fake hosts
and never invokes real Music.app, `afcclient`, or `listensmith`.
"""

from __future__ import annotations

import dataclasses
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_workflows


class DoctorTest(unittest.TestCase):
    """`run_doctor` reports preflight checks without reading secret token contents."""

    def test_doctor_reports_checks_and_never_reads_token_contents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            token_path = home / ".config" / "listensmith" / "token"
            token_path.parent.mkdir(parents=True, exist_ok=True)
            secret_sentinel = "deadbeef" * 8
            token_path.write_text(
                secret_sentinel + "\n", encoding="utf-8", newline="\n"
            )
            token_path.chmod(0o600)

            kit = fx.make_kit(self)
            host = dataclasses.replace(kit.host, home=home)
            toolbox_root = host.script.resolve().parents[1]
            report = amt_workflows.run_doctor(
                host,
                kit.layout,
                toolbox_root=toolbox_root,
                which=lambda name: f"/usr/local/bin/{name}",
            )
            self.assertTrue(report["ok"])
            self.assertNotIn(secret_sentinel, str(report))
            checks = report["checks"]
            assert isinstance(checks, list)
            ids = {c["id"] for c in checks if isinstance(c, dict)}
            self.assertTrue(
                {
                    "python",
                    "runner",
                    "curation_label",
                    "backup_label",
                    "baseline_label",
                    "listensmith_token",
                    "afcclient",
                    "listensmith",
                }
                <= ids
            )
            self.assertNotIn("Claude", str(report))
            by_id = {c["id"]: c for c in checks}
            self.assertEqual(by_id["runner"]["action_id"], "install_runner")
            self.assertEqual(
                by_id["curation_label"]["action_id"], "install_curation_export"
            )

    def test_doctor_token_error_branches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            kit = fx.make_kit(self)
            host = dataclasses.replace(kit.host, home=home)
            toolbox_root = host.script.resolve().parents[1]

            # Missing token -> warn, still ok=True
            r_missing = amt_workflows.run_doctor(
                host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
            )
            self.assertTrue(r_missing["ok"])

            # Non-regular file (directory) -> error
            token_path = home / ".config" / "listensmith" / "token"
            token_path.mkdir(parents=True, exist_ok=True)
            r_dir = amt_workflows.run_doctor(
                host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
            )
            self.assertFalse(r_dir["ok"])
            token_path.rmdir()

            # Overly open permissions on POSIX -> error
            token_path.write_text("0" * 64 + "\n", encoding="utf-8", newline="\n")
            if sys.platform != "win32":
                token_path.chmod(0o644)
                r_open = amt_workflows.run_doctor(
                    host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
                )
                self.assertFalse(r_open["ok"])
                open_checks = r_open["checks"]
                assert isinstance(open_checks, list)
                tok_open = next(
                    c for c in open_checks if c["id"] == "listensmith_token"
                )
                self.assertEqual(tok_open["action_id"], "fix_token_permissions")

            # OSError during lstat -> error
            with mock.patch.object(os, "lstat", side_effect=OSError("perm denied")):
                r_err = amt_workflows.run_doctor(
                    host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
                )
            self.assertFalse(r_err["ok"])

    def test_doctor_token_wrong_uid_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            kit = fx.make_kit(self)
            host = dataclasses.replace(kit.host, home=home)
            toolbox_root = host.script.resolve().parents[1]

            wrong_stat = os.stat_result((0o100600, 0, 0, 1, 999, 999, 65, 0, 0, 0))
            with (
                mock.patch.object(os, "lstat", return_value=wrong_stat),
                mock.patch.object(os, "getuid", return_value=1000, create=True),
            ):
                report = amt_workflows.run_doctor(
                    host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
                )
            self.assertFalse(report["ok"])
            checks = report["checks"]
            assert isinstance(checks, list)
            token_check = next(c for c in checks if c["id"] == "listensmith_token")
            self.assertEqual(token_check["status"], "error")
            self.assertIn("another user", token_check["detail"])

            right_stat = os.stat_result((0o100600, 0, 0, 1, 1000, 1000, 65, 0, 0, 0))
            with (
                mock.patch.object(os, "lstat", return_value=right_stat),
                mock.patch.object(os, "getuid", return_value=1000, create=True),
            ):
                ok_report = amt_workflows.run_doctor(
                    host, kit.layout, toolbox_root=toolbox_root, which=lambda _: None
                )
            self.assertTrue(ok_report["ok"])
            ok_checks = ok_report["checks"]
            assert isinstance(ok_checks, list)
            ok_token = next(c for c in ok_checks if c["id"] == "listensmith_token")
            self.assertEqual(ok_token["status"], "ok")


if __name__ == "__main__":
    unittest.main()
