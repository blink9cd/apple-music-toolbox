"""Hardening regression tests for `amt_cli` (bool format, RecursionError, NUL args)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent)]

import _amt_fixtures as fx  # noqa: E402 - follows sys.path bootstrap
import menubar  # noqa: E402 - follows sys.path bootstrap

import amt_cli  # noqa: E402 - follows menubar's sys.path bootstrap
import amt_snapshots  # noqa: E402 - follows menubar's sys.path bootstrap


class CliHardeningTest(unittest.TestCase):
    """Strict format checks, RecursionError handling, and NUL-byte CLI refusal."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_state_summary_row_rejects_bool_format_and_recursion_error(self) -> None:
        target = self.kit.home / "bool-state.json"
        target.write_text(json.dumps({"format": True}), encoding="utf-8", newline="\n")
        self.assertEqual(
            amt_cli._state_summary_row(target), ("state", "unsupported format")
        )
        with mock.patch.object(
            amt_cli.json, "loads", side_effect=RecursionError("deep")
        ):
            self.assertEqual(
                amt_cli._state_summary_row(target), ("state", "unreadable")
            )

    def test_nul_byte_in_cli_option_and_deep_json_return_exit_2(self) -> None:
        rc = menubar.main(
            ["--mode", "kickstart", "--agent", "com.example\x00bad"],
            host=self.kit.host,
        )
        self.assertEqual(rc, 2)
        real_loads = json.loads

        def fail_deep(text: str) -> object:
            if text == '{"deep":1}':
                raise RecursionError("deep")
            return real_loads(text)

        with mock.patch.object(amt_cli.json, "loads", side_effect=fail_deep):
            rc_deep = menubar.main(
                [
                    "--mode",
                    "config-set",
                    "--target",
                    "curation_export",
                    "--config-json",
                    '{"deep":1}',
                ],
                host=self.kit.host,
            )
        self.assertEqual(rc_deep, 2)

    def test_read_json_dict_catches_recursion_error(self) -> None:
        target = self.kit.home / "deep.json"
        target.write_text("{}", encoding="utf-8", newline="\n")
        with mock.patch.object(
            amt_snapshots.json, "loads", side_effect=RecursionError("deep")
        ):
            self.assertIsNone(amt_snapshots.read_json_dict(target))


if __name__ == "__main__":
    unittest.main()
