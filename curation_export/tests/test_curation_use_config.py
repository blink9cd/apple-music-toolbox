"""Tests for `curation_export --mode export --use-config`."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import curation_export as ce  # noqa: E402 - import follows sys.path bootstrap
import curation_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import test_curation_cli as cli  # noqa: E402 - import follows sys.path bootstrap


class UseConfigExportTest(cli.CliCase):
    """`--use-config` reads `output_dir` and `keep` from `config.json`."""

    def test_use_config_exports_using_saved_output_dir_and_keep(self) -> None:
        out_dir = self.root / "cfg-backups"
        out_dir.mkdir()
        sched.save_config(
            self.config_path, sched.ScheduleConfig(output_dir=out_dir, keep=1)
        )
        code, _out, err, _calls = self.run_cli(["--mode", "export", "--use-config"])
        self.assertEqual(code, ce.EXIT_OK, err)
        snaps = sorted(out_dir.glob("music-curation-*.json"))
        self.assertEqual(len(snaps), 1)
        doc = json.loads(snaps[0].read_text(encoding="utf-8"))
        self.assertEqual(doc["schema_version"], 1)

    def test_use_config_rejects_output_or_output_dir_and_missing_config(self) -> None:
        for flag, value in (
            ("--output", str(self.root / "one.json")),
            ("--output-dir", str(self.root)),
        ):
            code, _out, _err, _calls = self.run_cli(
                ["--mode", "export", "--use-config", flag, value]
            )
            self.assertEqual(code, ce.EXIT_CANNOT)
        code_missing, _out, err_missing, _calls = self.run_cli(
            ["--mode", "export", "--use-config"]
        )
        self.assertEqual(code_missing, ce.EXIT_CANNOT)
        self.assertIn("config", err_missing.lower())


if __name__ == "__main__":
    unittest.main()
