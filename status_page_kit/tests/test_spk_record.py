"""Grouped suite: the atomic private write, and the build record's write and read.

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory. Every write lands in a
temporary folder; nothing touches the real tree.
"""

from __future__ import annotations

import json
import stat
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

FIRST = datetime(2026, 11, 24, 3, 0, tzinfo=UTC)
LATER = FIRST + timedelta(minutes=10)
#: A time whose conversion to UTC falls before year 1: astimezone raises OverflowError.
OVERFLOWING = "0001-01-01T00:00:00+01:00"
POSIX_MODES = sys.platform != "win32"


class FolderCase(unittest.TestCase):
    """A fresh temporary folder per test, not yet created; nothing is written outside it."""

    def setUp(self) -> None:
        """Pick the folder under a temporary directory that is removed afterward."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name) / "state" / "store"

    def put(self, data: bytes) -> None:
        """Write *data* as the build record, by hand."""
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / kit.BUILD_NAME).write_bytes(data)

    def mode(self, name: str) -> int:
        """The permission bits of `folder/name`."""
        return stat.S_IMODE((self.folder / name).stat().st_mode)


class ReplacePrivateTest(FolderCase):
    """A replace makes the folder, lands the text whole, and leaves it 0600."""

    def test_creates_the_folder_and_writes_the_text(self) -> None:
        kit.replace_private(self.folder, "page.html", "<p>page</p>\n")
        self.assertEqual((self.folder / "page.html").read_bytes(), b"<p>page</p>\n")

    def test_replaces_an_existing_file(self) -> None:
        kit.replace_private(self.folder, "page.html", "old, and longer\n")
        kit.replace_private(self.folder, "page.html", "new\n")
        self.assertEqual((self.folder / "page.html").read_bytes(), b"new\n")
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["page.html"])

    @unittest.skipUnless(POSIX_MODES, "Windows has no POSIX mode bits")
    def test_the_file_is_0600(self) -> None:
        kit.replace_private(self.folder, "page.html", "x")
        self.assertEqual(self.mode("page.html"), 0o600)
        self.assertEqual(kit.FILE_MODE, 0o600)

    def test_unsafe_names_are_refused(self) -> None:
        for bad in (
            "",
            ".",
            "..",
            "../escape.txt",
            "sub/page.html",
            "sub\\page.html",
            "/etc/passwd",
            "page\x00.html",
            "C:page.html",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kit.replace_private(self.folder, bad, "x")


class BuildRecordTest(FolderCase):
    """The record round-trips, and a failure keeps the last success."""

    def test_the_name(self) -> None:
        self.assertEqual(kit.BUILD_NAME, "status-build.json")

    def test_a_success_round_trips(self) -> None:
        kit.write_build_record(self.folder, FIRST, ok=True, error=None)
        self.assertEqual(
            kit.read_build_record(self.folder),
            kit.BuildRecord(built=FIRST, ok=True, last_ok=FIRST, error=None),
        )

    def test_a_failure_keeps_the_last_success(self) -> None:
        kit.write_build_record(self.folder, FIRST, ok=True, error=None)
        kit.write_build_record(self.folder, LATER, ok=False, error="disk full")
        self.assertEqual(
            kit.read_build_record(self.folder),
            kit.BuildRecord(built=LATER, ok=False, last_ok=FIRST, error="disk full"),
        )

    def test_a_first_failure_has_no_last_success(self) -> None:
        kit.write_build_record(self.folder, FIRST, ok=False, error="boom")
        self.assertEqual(
            kit.read_build_record(self.folder),
            kit.BuildRecord(built=FIRST, ok=False, last_ok=None, error="boom"),
        )

    def test_the_record_is_utc_iso_json(self) -> None:
        kit.write_build_record(
            self.folder, FIRST.astimezone(tz=None), ok=True, error=None
        )
        data = json.loads((self.folder / kit.BUILD_NAME).read_bytes())
        self.assertEqual(
            data,
            {
                "format": 1,
                "built": "2026-11-24T03:00:00+00:00",
                "ok": True,
                "last_ok": "2026-11-24T03:00:00+00:00",
                "error": None,
            },
        )

    @unittest.skipUnless(POSIX_MODES, "Windows has no POSIX mode bits")
    def test_a_new_record_folder_is_0700(self) -> None:
        kit.write_build_record(self.folder, FIRST, ok=True, error=None)
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)

    @unittest.skipUnless(POSIX_MODES, "Windows has no POSIX mode bits")
    def test_the_record_is_0600(self) -> None:
        kit.write_build_record(self.folder, FIRST, ok=True, error=None)
        self.assertEqual(self.mode(kit.BUILD_NAME), 0o600)

    def test_a_failure_over_a_malformed_record_is_recorded(self) -> None:
        self.put(b"{not json")
        kit.write_build_record(self.folder, LATER, ok=False, error="boom")
        self.assertEqual(
            kit.read_build_record(self.folder),
            kit.BuildRecord(built=LATER, ok=False, last_ok=None, error="boom"),
        )

    def test_oversized_error_is_truncated_within_max_record_bytes(self) -> None:
        for huge in ("x" * (kit.MAX_RECORD_BYTES * 2), "\u00e9" * kit.MAX_RECORD_BYTES):
            with self.subTest(prefix=huge[:1]):
                kit.write_build_record(self.folder, FIRST, ok=False, error=huge)
                raw = (self.folder / kit.BUILD_NAME).read_bytes()
                self.assertLessEqual(len(raw), kit.MAX_RECORD_BYTES)
                record = kit.read_build_record(self.folder)
                self.assertIsNotNone(record)
                assert record is not None
                self.assertIsNotNone(record.error)
                assert record.error is not None
                self.assertTrue(record.error.endswith("..."))


class BadRecordTest(FolderCase):
    """Every unreadable or misshapen record reads as no record."""

    def test_absent_unparsable_undecodable_or_oversized(self) -> None:
        self.assertIsNone(kit.read_build_record(self.folder))
        for data in (b"{not json", b"\xff\xfe\x00", b" " * (kit.MAX_RECORD_BYTES + 1)):
            with self.subTest(data=data[:8]):
                self.put(data)
                self.assertIsNone(kit.read_build_record(self.folder))

    def test_deeply_nested_json_returns_none(self) -> None:
        depth = 5000
        self.put((b"[" * depth) + (b"]" * depth))
        self.assertIsNone(kit.read_build_record(self.folder))

    def test_a_folder_in_the_record_place(self) -> None:
        (self.folder / kit.BUILD_NAME).mkdir(parents=True)
        self.assertIsNone(kit.read_build_record(self.folder))

    def test_misshapen_records(self) -> None:
        good = {
            "format": 1,
            "built": "2026-11-24T03:00:00+00:00",
            "ok": True,
            "last_ok": None,
            "error": None,
        }
        cases: list[object] = [
            [good],
            {**good, "format": 2},
            {**good, "format": True},
            {**good, "built": 5},
            {**good, "built": "yesterday"},
            {**good, "built": "2026-11-24T03:00:00"},
            {**good, "built": OVERFLOWING},
            {**good, "ok": "yes"},
            {**good, "last_ok": "garbage"},
            {**good, "last_ok": OVERFLOWING},
            {**good, "error": 7},
            {k: v for k, v in good.items() if k != "ok"},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.put(json.dumps(case).encode("utf-8"))
                self.assertIsNone(kit.read_build_record(self.folder))
        self.put(json.dumps(good).encode("utf-8"))
        self.assertEqual(
            kit.read_build_record(self.folder),
            kit.BuildRecord(built=FIRST, ok=True, last_ok=None, error=None),
        )


if __name__ == "__main__":
    unittest.main()
