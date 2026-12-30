"""Regression tests for tag_refresh report_file carriage-return skip and duplicate output-list refusal."""

from __future__ import annotations

import argparse
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import report_file  # noqa: E402


class ReportHardeningTest(unittest.TestCase):
    def test_write_path_list_skips_carriage_return_paths(self) -> None:
        notices: list[str] = []
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "out.txt"
            ok = report_file.write_path_list(
                target,
                [Path("/good.mp3"), Path("/bad\rname.mp3")],
                flag="--missing-list",
                label="missing list",
                notice=notices.append,
            )
            self.assertTrue(ok)
            self.assertEqual(target.read_bytes(), b"/good.mp3\n")
        self.assertTrue(any("carriage return" in line for line in notices))

    def test_refuse_output_lists_rejects_identical_targets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            same = Path(td) / "same.txt"
            parser = argparse.ArgumentParser(prog="tag_refresh.py")
            with self.assertRaises(SystemExit) as ctx:
                report_file.refuse_output_lists(
                    parser,
                    (("--missing-list", same), ("--remaining-list", same)),
                    whole_library=False,
                )
            self.assertEqual(ctx.exception.code, 2)
