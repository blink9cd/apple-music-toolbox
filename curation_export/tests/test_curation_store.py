"""curation_store: snapshot naming, validation, atomic/no-clobber writes, and pruning.

Every test operates inside a temporary directory outside any git repository (except
the explicit git-tree refusal tests, which create a synthetic ``.git`` marker in a
temporary directory). No test touches Music.app or any real library path.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import curation_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import curation_map as cm  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store as cs  # noqa: E402 - import follows the sys.path bootstrap above
import report_file  # noqa: E402 - curation_store put tag_refresh's src/ on sys.path

_EXPORTED_AT = "2026-12-12T12:00:00Z"


def _sample_document(exported_at: str = _EXPORTED_AT) -> dict[str, object]:
    """Return a valid v1 curation snapshot document built from invented fixtures."""
    doc, _ = cm.build_document(
        [fx.INVENTED_TRACK],
        [fx.INVENTED_PLAYLIST],
        {fx.INVENTED_PLAYLIST.persistent_id: [fx.INVENTED_TRACK.persistent_id]},
        exported_at=exported_at,
    )
    return doc


class SnapshotNamingTest(unittest.TestCase):
    """`snapshot_filename` and `parse_snapshot_date` format and parse dated names."""

    def test_snapshot_filename_formats_iso_date(self) -> None:
        self.assertEqual(
            cs.snapshot_filename(date(2026, 12, 5)),
            "music-curation-2026-12-05.json",
        )

    def test_parse_snapshot_date_valid(self) -> None:
        self.assertEqual(
            cs.parse_snapshot_date("music-curation-2026-01-09.json"),
            date(2026, 1, 9),
        )

    def test_parse_snapshot_date_rejects_invalid_calendar_dates(self) -> None:
        for bad_name in (
            "music-curation-2026-02-30.json",
            "music-curation-2026-13-01.json",
            "music-curation-2026-00-10.json",
        ):
            with self.subTest(name=bad_name):
                self.assertIsNone(cs.parse_snapshot_date(bad_name))

    def test_parse_snapshot_date_ignores_unrelated_names(self) -> None:
        for other_name in (
            "",
            "notes.json",
            "music-curation-20261212.json",
            "music-curation-2026-12-12.txt",
            "prefix-music-curation-2026-12-12.json",
            "music-curation-2026-12-12-extra.json",
            "music-curation-2026-W01-1.json",
            "music-curation-\u0662\u0660\u0662\u0666-12-12.json",
        ):
            with self.subTest(name=other_name):
                self.assertIsNone(cs.parse_snapshot_date(other_name))


class ValidateSnapshotBytesTest(unittest.TestCase):
    """`validate_snapshot_bytes` accepts v1 JSON documents and rejects malformed input."""

    def test_valid_document_returns_true(self) -> None:
        raw = (json.dumps(_sample_document(), indent=2, sort_keys=True) + "\n").encode(
            "utf-8"
        )
        self.assertTrue(cs.validate_snapshot_bytes(raw))

    def test_invalid_utf8_returns_false(self) -> None:
        self.assertFalse(cs.validate_snapshot_bytes(b"\xff\xfe"))

    def test_malformed_json_returns_false(self) -> None:
        self.assertFalse(cs.validate_snapshot_bytes(b"{not json"))

    def test_non_object_json_returns_false(self) -> None:
        for payload in (b"[]", b'"text"', b"123", b"null"):
            with self.subTest(payload=payload):
                self.assertFalse(cs.validate_snapshot_bytes(payload))

    def test_wrong_or_boolean_schema_version_returns_false(self) -> None:
        for bad_version in (0, 2, "1", True, None):
            doc = _sample_document()
            doc["schema_version"] = bad_version
            with self.subTest(schema_version=bad_version):
                self.assertFalse(
                    cs.validate_snapshot_bytes(json.dumps(doc).encode("utf-8"))
                )

    def test_missing_or_wrong_type_required_fields_returns_false(self) -> None:
        bad_overrides: tuple[tuple[str, object], ...] = (
            ("exported_at", 12345),
            ("summary", []),
            ("tracks", {}),
            ("playlists", "none"),
        )
        for key, bad_value in bad_overrides:
            with self.subTest(case=f"wrong_type_{key}"):
                doc = _sample_document()
                doc[key] = bad_value
                self.assertFalse(
                    cs.validate_snapshot_bytes(json.dumps(doc).encode("utf-8"))
                )
            with self.subTest(case=f"missing_{key}"):
                doc = _sample_document()
                del doc[key]
                self.assertFalse(
                    cs.validate_snapshot_bytes(json.dumps(doc).encode("utf-8"))
                )


class WriteSingleFileTest(unittest.TestCase):
    """`write_single_file` enforces no-clobber, git refusal, and O_NOFOLLOW read-back."""

    def test_writes_sorted_indented_utf8_json_with_trailing_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "snapshot.json"
            doc = _sample_document()
            cs.write_single_file(target, doc)

            raw = target.read_bytes()
            text = raw.decode("utf-8")
            self.assertTrue(text.endswith("\n"))
            self.assertEqual(
                text,
                json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            )
            mode = stat.S_IMODE(target.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_refuses_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing.json"
            target.write_text("keep", encoding="utf-8", newline="\n")
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, _sample_document())
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_refuses_dangling_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "dangling.json"
            target.symlink_to(Path(tmp) / "nowhere.json")
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, _sample_document())
            self.assertTrue(target.is_symlink())

    def test_refuses_missing_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "missing" / "snapshot.json"
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, _sample_document())

    def test_refuses_directory_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "subdir"
            target.mkdir()
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, _sample_document())

    def test_refuses_path_inside_git_working_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            nested = repo / "sub"
            nested.mkdir()
            for target in (repo / "out.json", nested / "out.json"):
                with self.subTest(target=target):
                    with self.assertRaises(cs.StoreError):
                        cs.write_single_file(target, _sample_document())
                    self.assertFalse(os.path.lexists(target))

    def test_non_serializable_document_raises_store_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad.json"
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, {"bad": object()})
            self.assertFalse(os.path.lexists(target))

    def test_invalid_schema_fails_read_back_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "wrong-schema.json"
            with self.assertRaises(cs.StoreError):
                cs.write_single_file(target, {"schema_version": 999})

    def test_oserror_during_write_new_raises_store_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "fail.json"
            with (
                mock.patch.object(
                    report_file, "write_new", side_effect=OSError("disk full")
                ),
                self.assertRaises(cs.StoreError),
            ):
                cs.write_single_file(target, _sample_document())

    def test_oserror_during_read_back_raises_store_error(self) -> None:
        real_open = os.open

        def fail_nofollow(
            path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            flags: int,
            mode: int = 0o777,
        ) -> int:
            if flags & getattr(os, "O_NOFOLLOW", 0) and not (flags & os.O_CREAT):
                raise OSError("cannot read back")
            return real_open(path, flags, mode)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "unreadable.json"
            with (
                mock.patch.object(os, "open", side_effect=fail_nofollow),
                self.assertRaises(cs.StoreError) as ctx,
            ):
                cs.write_single_file(target, _sample_document())
            self.assertIn("cannot read back snapshot", str(ctx.exception))


class WriteDatedSnapshotTest(unittest.TestCase):
    """`write_dated_snapshot` writes atomically, validates read-back, and prunes."""

    def test_writes_and_replaces_same_date_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            day = date(2026, 12, 12)
            first_doc = _sample_document("2026-12-12T07:00:00Z")
            second_doc = _sample_document("2026-12-12T19:00:00Z")

            path1, pruned1 = cs.write_dated_snapshot(
                out_dir, first_doc, on_date=day, keep=30
            )
            self.assertEqual(path1, out_dir / "music-curation-2026-12-12.json")
            self.assertEqual(pruned1, ())

            path2, pruned2 = cs.write_dated_snapshot(
                out_dir, second_doc, on_date=day, keep=30
            )
            self.assertEqual(path2, path1)
            self.assertEqual(pruned2, ())
            loaded = json.loads(path2.read_text(encoding="utf-8"))
            self.assertEqual(loaded["exported_at"], "2026-12-12T19:00:00Z")

    def test_validate_snapshot_bytes_rejects_deeply_nested_json(self) -> None:
        with mock.patch.object(cs.json, "loads", side_effect=RecursionError("deep")):
            self.assertFalse(cs.validate_snapshot_bytes(b"{}"))

    def test_write_dated_snapshot_refuses_symlinked_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            link = root / "link"
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(cs.StoreError):
                cs.write_dated_snapshot(
                    link, _sample_document(), on_date=date(2026, 12, 12), keep=5
                )

    def test_refuses_negative_keep(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(cs.StoreError):
                cs.write_dated_snapshot(
                    Path(tmp),
                    _sample_document(),
                    on_date=date(2026, 12, 12),
                    keep=-1,
                )

    def test_refuses_missing_or_file_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            regular = Path(tmp) / "plain-file"
            regular.write_text("x", encoding="utf-8", newline="\n")
            for bad_dir in (missing, regular):
                with self.subTest(output_dir=bad_dir):
                    with self.assertRaises(cs.StoreError):
                        cs.write_dated_snapshot(
                            bad_dir,
                            _sample_document(),
                            on_date=date(2026, 12, 12),
                            keep=5,
                        )

    def test_refuses_output_dir_at_or_inside_git_working_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            nested = repo / "backups"
            nested.mkdir()
            for bad_dir in (repo, nested):
                with self.subTest(output_dir=bad_dir):
                    with self.assertRaises(cs.StoreError):
                        cs.write_dated_snapshot(
                            bad_dir,
                            _sample_document(),
                            on_date=date(2026, 12, 12),
                            keep=5,
                        )

    def test_prunes_oldest_matching_snapshots_and_leaves_other_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            prior_days = (
                date(2026, 12, 1),
                date(2026, 12, 2),
                date(2026, 12, 3),
                date(2026, 12, 4),
            )
            for day in prior_days:
                (out_dir / cs.snapshot_filename(day)).write_text(
                    "{}\n", encoding="utf-8", newline="\n"
                )
            unrelated = out_dir / "notes.json"
            unrelated.write_text("keep\n", encoding="utf-8", newline="\n")
            subdir_like = out_dir / "music-curation-2020-01-01.json"
            subdir_like.mkdir()
            symlink_like = out_dir / "music-curation-2021-01-01.json"
            symlink_like.symlink_to(unrelated)

            written, pruned = cs.write_dated_snapshot(
                out_dir,
                _sample_document(),
                on_date=date(2026, 12, 5),
                keep=3,
            )

            self.assertEqual(written, out_dir / "music-curation-2026-12-05.json")
            self.assertEqual(
                pruned,
                (
                    out_dir / "music-curation-2026-12-01.json",
                    out_dir / "music-curation-2026-12-02.json",
                ),
            )
            remaining = [info.snapshot_date for info in cs.list_snapshots(out_dir)]
            self.assertEqual(
                remaining,
                [date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5)],
            )
            self.assertTrue(unrelated.exists())
            self.assertTrue(subdir_like.is_dir())
            self.assertTrue(symlink_like.is_symlink())

    def test_keep_zero_disables_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            older = out_dir / cs.snapshot_filename(date(2026, 12, 1))
            older.write_text("{}\n", encoding="utf-8", newline="\n")

            _, pruned = cs.write_dated_snapshot(
                out_dir,
                _sample_document(),
                on_date=date(2026, 12, 2),
                keep=0,
            )
            self.assertEqual(pruned, ())
            self.assertTrue(older.exists())

    def test_does_not_prune_when_read_back_validation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            older = out_dir / cs.snapshot_filename(date(2026, 12, 1))
            older.write_text("{}\n", encoding="utf-8", newline="\n")

            with self.assertRaises(cs.StoreError):
                cs.write_dated_snapshot(
                    out_dir,
                    {"schema_version": 999},
                    on_date=date(2026, 12, 2),
                    keep=1,
                )
            self.assertTrue(older.exists())

    def test_oserror_during_write_atomically_raises_store_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(
                    report_file,
                    "write_atomically",
                    side_effect=OSError("disk full"),
                ),
                self.assertRaises(cs.StoreError),
            ):
                cs.write_dated_snapshot(
                    Path(tmp),
                    _sample_document(),
                    on_date=date(2026, 12, 12),
                    keep=5,
                )

    def test_oserror_during_prune_raises_store_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            older = out_dir / cs.snapshot_filename(date(2026, 12, 1))
            older.write_text("{}\n", encoding="utf-8", newline="\n")
            with (
                mock.patch.object(Path, "unlink", side_effect=OSError("cannot unlink")),
                self.assertRaises(cs.StoreError),
            ):
                cs.write_dated_snapshot(
                    out_dir,
                    _sample_document(),
                    on_date=date(2026, 12, 2),
                    keep=1,
                )


class ListAndLatestSnapshotsTest(unittest.TestCase):
    """`list_snapshots` and `latest_snapshot` scan and order matching snapshot files."""

    def test_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cs.list_snapshots(Path(tmp)), ())
            self.assertIsNone(cs.latest_snapshot(Path(tmp)))

    def test_sorted_oldest_to_newest_and_latest_returns_newest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for day in (date(2026, 12, 10), date(2026, 12, 3), date(2026, 12, 7)):
                (out_dir / cs.snapshot_filename(day)).write_text(
                    "{}\n", encoding="utf-8", newline="\n"
                )
            (out_dir / "other.json").write_text("{}\n", encoding="utf-8", newline="\n")
            (out_dir / "music-curation-2026-12-99.json").write_text(
                "{}\n", encoding="utf-8", newline="\n"
            )
            (out_dir / "music-curation-2026-12-20.json").mkdir()

            listed = cs.list_snapshots(out_dir)
            self.assertEqual(
                [info.snapshot_date for info in listed],
                [date(2026, 12, 3), date(2026, 12, 7), date(2026, 12, 10)],
            )
            latest = cs.latest_snapshot(out_dir)
            self.assertEqual(
                latest,
                cs.SnapshotInfo(
                    path=out_dir / "music-curation-2026-12-10.json",
                    snapshot_date=date(2026, 12, 10),
                ),
            )

    def test_missing_directory_raises_store_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing"
            with self.assertRaises(cs.StoreError):
                cs.list_snapshots(missing)


if __name__ == "__main__":
    unittest.main()
