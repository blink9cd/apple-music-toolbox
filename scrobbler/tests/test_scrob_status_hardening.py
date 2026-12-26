"""Hardening regression tests for `scrob_status_file` (bool format and short os.read)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if sys.platform == "win32":  # pragma: only-on win32
    raise unittest.SkipTest("the scrobbler needs macOS")

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import scrob_status_file  # noqa: E402 - follows sys.path bootstrap


class StatusFileHardeningTest(unittest.TestCase):
    """Strict integer format check and full-loop os.read reassembly."""

    def test_bool_format_is_refused(self) -> None:
        with self.assertRaisesRegex(
            scrob_status_file.StatusFileError, "format is not 1"
        ):
            scrob_status_file.parse_app_status(
                {"format": True, "automation_denied": False}
            )

    def test_partial_os_read_is_reassembled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            path.write_text(
                json.dumps(
                    {
                        "format": 1,
                        "automation_denied": False,
                        "queue_backlog": 0,
                        "refused_count": 0,
                    }
                ),
                encoding="utf-8",
                newline="\n",
            )
            real_read = os.read

            def short_read(fd: int, size: int) -> bytes:
                return real_read(fd, min(size, 8))

            with mock.patch.object(
                scrob_status_file.os, "read", side_effect=short_read
            ):
                parsed = scrob_status_file.read_app_status(path)
            self.assertFalse(parsed.automation_denied)

    def test_file_growing_past_cap_during_read_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            path.write_text("{}", encoding="utf-8", newline="\n")
            oversized = b"x" * (scrob_status_file.STATUS_MAX_BYTES + 1)
            with (
                mock.patch.object(
                    scrob_status_file.os, "read", side_effect=[oversized, b""]
                ),
                self.assertRaisesRegex(scrob_status_file.StatusFileError, "too large"),
            ):
                scrob_status_file.read_app_status(path)


if __name__ == "__main__":
    unittest.main()
