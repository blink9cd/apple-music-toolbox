"""Regression tests for phone_audit hardening (UDID, option-like get args, ValueError, bool rejection)."""

from __future__ import annotations

import argparse
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import phone_audit  # noqa: E402 - puts src/ and shared libraries on sys.path
import afc_calls  # noqa: E402 - import follows the sys.path bootstrap above
import phone_db  # noqa: E402 - import follows the sys.path bootstrap above


class PhoneHardeningTest(unittest.TestCase):
    def test_udid_rejects_leading_dash_and_control_chars(self) -> None:
        for bad in ("", "-u", "--help", "abc\x00def", "abc\ndef", "abc\x7f"):
            with self.subTest(bad=bad):
                with self.assertRaises(argparse.ArgumentTypeError):
                    phone_audit._udid(bad)
                with self.assertRaises(ValueError):
                    afc_calls.command_argv("afcclient", "ls", ["/"], udid=bad)

    def test_command_argv_rejects_option_like_get_args(self) -> None:
        with self.assertRaises(afc_calls.ForbiddenCommand):
            afc_calls.command_argv("afcclient", "get", ["--force", "a", "b"])

    def test_afc_run_catches_value_error_and_splits_on_newline_only(self) -> None:
        def raise_val(
            _argv: list[str], _timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise ValueError("embedded null byte")

        afc = afc_calls.Afc("afcclient", None, raise_val)
        with self.assertRaises(afc_calls.Unreachable):
            afc.run("ls", ["/"], 5.0)

        # Unicode line separator U+2028 must NOT split a line into DISCONNECTED_LINE.
        def fake_u2028(
            _argv: list[str], _timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=["afcclient"],
                returncode=0,
                stdout=f"ok\u2028{afc_calls.DISCONNECTED_LINE}\n",
                stderr="",
            )

        afc2 = afc_calls.Afc("afcclient", None, fake_u2028)
        self.assertIn(afc_calls.DISCONNECTED_LINE, afc2.run("ls", ["/"], 5.0))

        # Bare CR before DISCONNECTED_LINE (progress overwrite) must still raise Unreachable.
        def fake_cr(
            _argv: list[str], _timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=["afcclient"],
                returncode=0,
                stdout=f"50%\r{afc_calls.DISCONNECTED_LINE}\n",
                stderr="",
            )

        afc3 = afc_calls.Afc("afcclient", None, fake_cr)
        with self.assertRaises(afc_calls.Unreachable):
            afc3.run("ls", ["/"], 5.0)

    def test_phone_db_rejects_bool_as_int(self) -> None:
        self.assertEqual(phone_db._number(True), 0)
        self.assertEqual(phone_db._number(False), 0)
        self.assertIsNone(phone_db._size(True))
        self.assertIsNone(phone_db._size(False))
