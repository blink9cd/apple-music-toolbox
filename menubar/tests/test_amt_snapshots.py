"""Tests for `amt_snapshots` and `amt_answers.unix_to_iso` edge cases."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_answers
import amt_snapshots

_NOW = datetime(2026, 12, 13, 16, 0, 0, tzinfo=timezone.utc)


def _write_json(path: Path, data: object) -> None:
    """Write `data` as UTF-8 JSON to `path`, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")


class SnapshotsTest(unittest.TestCase):
    """Verify bounded snapshot and baseline state scanning."""

    def test_snapshot_scan_skips_symlinks_invalid_dates_and_oserrors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            curation_dir = root / "curation-guard"
            curation_dir.mkdir(parents=True)
            outside = root / "outside.json"
            _write_json(outside, {"schema_version": 1})
            (curation_dir / "music-curation-2026-12-14.json").symlink_to(outside)
            (curation_dir / "music-curation-2026-02-30.json").write_text(
                "{}", encoding="utf-8", newline="\n"
            )
            good = curation_dir / "music-curation-2026-12-13.json"
            _write_json(good, {"schema_version": 1})
            vanished = curation_dir / "music-curation-2026-12-12.json"
            _write_json(vanished, {"schema_version": 1})

            info, _ = amt_snapshots.scan_curation_snapshots(curation_dir, _NOW)
            recent = info["recent_snapshots"]
            assert isinstance(recent, list)
            self.assertEqual(
                [row["filename"] for row in recent],
                ["music-curation-2026-12-13.json", "music-curation-2026-12-12.json"],
            )

            real_scandir = os.scandir

            class _VanishingEntry:
                def __init__(self, inner: os.DirEntry[str]) -> None:
                    self._inner, self.name, self.path = inner, inner.name, inner.path

                def is_file(self, *, follow_symlinks: bool = True) -> bool:
                    return self._inner.is_file(follow_symlinks=follow_symlinks)

                def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
                    if self.name == vanished.name:
                        raise FileNotFoundError(self.path)
                    return self._inner.stat(follow_symlinks=follow_symlinks)

            class _ScanCtx:
                def __init__(self, path: Path) -> None:
                    self._ctx = real_scandir(path)

                def __enter__(self) -> list[_VanishingEntry]:
                    return [_VanishingEntry(e) for e in self._ctx.__enter__()]

                def __exit__(self, *args: object) -> None:
                    self._ctx.__exit__(None, None, None)

            with mock.patch.object(os, "scandir", side_effect=_ScanCtx):
                info2, _ = amt_snapshots.scan_curation_snapshots(curation_dir, _NOW)
            self.assertEqual(info2["recent_snapshots"], [recent[0]])
            with mock.patch.object(
                os, "scandir", side_effect=PermissionError("denied")
            ):
                self.assertEqual(
                    amt_snapshots.scan_curation_snapshots(curation_dir, _NOW),
                    ({}, None),
                )

    def test_scan_baseline_state_handles_missing_invalid_and_pending_files(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "state.json"
            pending_dir = root / "pending"
            details, last = amt_snapshots.scan_baseline_state(state_path, pending_dir)
            self.assertEqual(details, {"pending_count": 0})
            self.assertIsNone(last)

            _write_json(state_path, {"last_success_at": True})
            details2, last2 = amt_snapshots.scan_baseline_state(state_path, pending_dir)
            self.assertEqual(details2, {"pending_count": 0})
            self.assertIsNone(last2)

            _write_json(state_path, {"last_success_at": 10**400})
            details3, last3 = amt_snapshots.scan_baseline_state(state_path, pending_dir)
            self.assertEqual(details3, {"pending_count": 0})
            self.assertIsNone(last3)

            _write_json(state_path, {"last_success_at": 1797146110})
            pending_dir.mkdir(parents=True)
            _write_json(pending_dir / "001.json", {})
            outside = root / "outside.json"
            _write_json(outside, {})
            (pending_dir / "002.json").symlink_to(outside)
            (pending_dir / "note.txt").write_text("x", encoding="utf-8", newline="\n")
            details4, last4 = amt_snapshots.scan_baseline_state(state_path, pending_dir)
            self.assertEqual(
                details4,
                {"last_success_at": "2026-12-13T07:15:10Z", "pending_count": 1},
            )
            self.assertEqual(last4, "2026-12-13T07:15:10Z")

    def test_unix_to_iso_returns_none_for_non_finite_and_out_of_range(self) -> None:
        for bad in (
            None,
            True,
            "123",
            float("nan"),
            float("inf"),
            float("-inf"),
            1e20,
            -1e20,
            10**400,
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(amt_answers.unix_to_iso(bad))


if __name__ == "__main__":
    unittest.main()
