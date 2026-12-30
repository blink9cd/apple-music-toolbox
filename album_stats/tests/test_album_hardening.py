"""Regression tests for album_stats deadline, type-error, and stderr escaping."""

from __future__ import annotations

import argparse
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import album_stats  # noqa: E402 - import follows the sys.path bootstrap above
import recently_added  # noqa: E402 - on sys.path once album_stats is imported
from album_stats import album_facts  # noqa: E402 - import follows the sys.path bootstrap above


def _completed(returncode: int, stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["/usr/bin/osascript"],
        returncode=returncode,
        stdout=stdout,
        stderr="",
    )


class HardeningTest(unittest.TestCase):
    def test_expired_deadline_after_probe_returns_none(self) -> None:
        seen: list[float] = []

        def run(args: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
            seen.append(timeout)
            if args[-1] == recently_added.IS_RUNNING_SCRIPT:
                return _completed(0, "true\n")
            return _completed(0, "1\t1\t1999\n")

        ticks = iter([100.0, 120.0])
        with mock.patch.object(album_stats.time, "monotonic", side_effect=ticks):
            self.assertIsNone(album_facts(artist="A", album="B", run=run, timeout=5.0))
        self.assertEqual(len(seen), 1)

    def test_non_numeric_timeout_raises_argument_type_error(self) -> None:
        with self.assertRaises(argparse.ArgumentTypeError):
            album_stats.positive_float("not-a-number")

    def test_no_counts_stderr_escapes_control_chars(self) -> None:
        stderr = io.StringIO()

        def run(args: list[str], _timeout: float) -> subprocess.CompletedProcess[str]:
            if args[-1] == recently_added.IS_RUNNING_SCRIPT:
                return _completed(0, "true\n")
            return _completed(0, "")

        with (
            mock.patch("sys.stdout", io.StringIO()),
            mock.patch("sys.stderr", stderr),
        ):
            code = album_stats.main(
                ["--artist", "Bad\x1b[31mArt", "--album", "Alb\r\nName"],
                run=run,
            )
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", stderr.getvalue())
        self.assertIn("\\x1b", stderr.getvalue())
