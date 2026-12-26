"""Unit tests for `amt_refused`: listing refused scrobbler entries safely.

Entry point assumptions: imported by `test_menubar.py` or run directly; uses a temporary
home folder and never touches the user's real Application Support directory.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import _amt_fixtures  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_refused


def _scrobbler_dirs(home: Path) -> tuple[Path, Path]:
    """Create and return `(refused_dir, queue_dir)` under `home`."""
    base = home / "Library" / "Application Support" / "listensmith" / "scrobbler"
    refused = base / "refused"
    queue = base / "queue"
    refused.mkdir(parents=True, exist_ok=True)
    queue.mkdir(parents=True, exist_ok=True)
    return refused, queue


def _sample_record(
    *,
    artist: str = "Example Artist",
    track: str = "Example Track",
    release: str = "Example Album",
    listened_at: int = 1700000000,
) -> dict[str, object]:
    """Build a minimal listensmith single-listen payload."""
    return {
        "listen_type": "single",
        "payload": [
            {
                "listened_at": listened_at,
                "track_metadata": {
                    "artist_name": artist,
                    "track_name": track,
                    "release_name": release,
                },
            }
        ],
    }


class ListRefusedTest(unittest.TestCase):
    """`list_refused` inspects `refused/` safely and extracts metadata and findings."""

    def test_missing_refused_dir_returns_empty_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = amt_refused.list_refused(Path(tmp))
            self.assertEqual(result["entries"], [])
            self.assertIn("refused", str(result["refused_dir"]))

    def test_lists_entries_with_sidecar_findings_in_name_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            first = refused / "1700000001-playA-001.json"
            first.write_text(
                json.dumps(_sample_record(artist="Alpha", track="One")),
                encoding="utf-8",
                newline="\n",
            )
            (refused / "1700000001-playA-001.why.json").write_text(
                json.dumps({"findings": ["bad duration", "missing field"]}),
                encoding="utf-8",
                newline="\n",
            )
            second = refused / "1700000002-playB-001.json"
            second.write_text(
                json.dumps(_sample_record(artist="Beta", track="Two", release="")),
                encoding="utf-8",
                newline="\n",
            )
            # Non-json, dotfiles, and directories are ignored.
            (refused / "notes.txt").write_text("ignore", encoding="utf-8", newline="\n")
            (refused / ".tmp-123.json").write_text("{}", encoding="utf-8", newline="\n")
            (refused / "subdir.json").mkdir()

            result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["filename"], "1700000001-playA-001.json")
            self.assertEqual(entries[0]["artist_name"], "Alpha")
            self.assertEqual(entries[0]["track_name"], "One")
            self.assertEqual(entries[0]["release_name"], "Example Album")
            self.assertEqual(entries[0]["findings"], ["bad duration", "missing field"])
            self.assertEqual(entries[1]["filename"], "1700000002-playB-001.json")
            self.assertEqual(entries[1]["findings"], [])

    def test_malformed_record_and_sidecar_are_reported_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            (refused / "1700000003-bad-001.json").write_text(
                "{not-json", encoding="utf-8", newline="\n"
            )
            (refused / "1700000003-bad-001.why.json").write_text(
                "not-json", encoding="utf-8", newline="\n"
            )
            result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["artist_name"], "")
            self.assertEqual(entries[0]["findings"], ["sidecar unreadable"])

    def test_non_dict_record_or_empty_payload_handled_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            (refused / "a.json").write_text("[]", encoding="utf-8", newline="\n")
            (refused / "a.why.json").write_text("[]", encoding="utf-8", newline="\n")
            (refused / "b.json").write_text(
                json.dumps({"payload": [123]}), encoding="utf-8", newline="\n"
            )
            (refused / "b.why.json").write_text(
                json.dumps({"findings": "not-a-list"}), encoding="utf-8", newline="\n"
            )
            result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["track_name"], "")
            self.assertEqual(entries[1]["findings"], [])

    def test_recursion_error_in_entry_and_sidecar_is_handled(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            (refused / "a.json").write_text("{}", encoding="utf-8", newline="\n")
            (refused / "a.why.json").write_text("{}", encoding="utf-8", newline="\n")
            with mock.patch.object(
                amt_refused.json, "loads", side_effect=RecursionError("deep")
            ):
                result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(entries[0]["findings"], ["sidecar unreadable"])

    def test_http_400_dict_findings_and_http_413_error_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            (refused / "400.json").write_text(
                json.dumps(_sample_record()), encoding="utf-8", newline="\n"
            )
            (refused / "400.why.json").write_text(
                json.dumps(
                    {
                        "findings": [
                            {"path": "payload[0].listened_at", "message": "too old"},
                            {"path": "", "message": "schema mismatch"},
                            {"path": "ignored", "message": ""},
                            123,
                        ]
                    }
                ),
                encoding="utf-8",
                newline="\n",
            )
            (refused / "413.json").write_text(
                json.dumps(_sample_record()), encoding="utf-8", newline="\n"
            )
            (refused / "413.why.json").write_text(
                json.dumps({"code": 413, "findings": [], "error": "body too large"}),
                encoding="utf-8",
                newline="\n",
            )
            result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(
                entries[0]["findings"],
                ["payload[0].listened_at: too old", "schema mismatch"],
            )
            self.assertEqual(entries[1]["findings"], ["body too large"])

    @unittest.skipIf(sys.platform == "win32", "POSIX symlinks")
    def test_symlink_refused_dir_or_entry_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            target = home / "outside.json"
            target.write_text("{}", encoding="utf-8", newline="\n")
            os.symlink(target, refused / "link.json")
            result = amt_refused.list_refused(home)
            entries = result["entries"]
            assert isinstance(entries, list)
            self.assertEqual(entries[0]["findings"], ["entry unreadable"])

    def test_set_aside_count_and_dir_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            refused, _ = _scrobbler_dirs(home)
            aside = refused.parent / amt_refused.SET_ASIDE_NAME
            aside.mkdir()
            (aside / "1700000009-aside-001.json").write_text(
                "{}", encoding="utf-8", newline="\n"
            )
            result = amt_refused.list_refused(home)
            self.assertEqual(result["set_aside_count"], 1)
            self.assertEqual(result["set_aside_dir"], str(aside))
            aside_entries = result["set_aside_entries"]
            assert isinstance(aside_entries, list)
            self.assertEqual(len(aside_entries), 1)
            self.assertEqual(aside_entries[0]["filename"], "1700000009-aside-001.json")

    def test_module_has_no_unlocked_retry_implementation(self) -> None:
        self.assertFalse(hasattr(amt_refused, "retry_refused"))


if __name__ == "__main__":
    unittest.main()
