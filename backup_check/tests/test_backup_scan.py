"""Unit tests for ``backup_scan``: read-only offload detection without opening files."""

from __future__ import annotations

import builtins
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import backup_scan as bs  # noqa: E402 - import follows the sys.path bootstrap above


def _fake_stat(real: os.stat_result, *, st_flags: int = 0) -> os.stat_result:
    """Wrap *real* stat attributes with a controlled ``st_flags`` value."""
    return cast(
        os.stat_result,
        SimpleNamespace(
            st_mode=real.st_mode,
            st_ino=real.st_ino,
            st_dev=real.st_dev,
            st_nlink=real.st_nlink,
            st_uid=real.st_uid,
            st_gid=real.st_gid,
            st_size=real.st_size,
            st_atime=real.st_atime,
            st_mtime=real.st_mtime,
            st_ctime=real.st_ctime,
            st_flags=st_flags,
        ),
    )


class IsIcloudPlaceholderTest(unittest.TestCase):
    """``is_icloud_placeholder`` matches only ``.<name>.icloud`` filenames."""

    def test_valid_placeholders_match(self) -> None:
        for name in (".track.mp3.icloud", ".a.icloud", "..hidden.m4a.icloud"):
            with self.subTest(name=name):
                self.assertTrue(bs.is_icloud_placeholder(name))

    def test_non_placeholders_do_not_match(self) -> None:
        for name in (
            "",
            ".icloud",
            "..icloud",
            "track.mp3.icloud",
            ".track.mp3",
            ".track.mp3.icloud.bak",
            ".DS_Store",
        ):
            with self.subTest(name=name):
                self.assertFalse(bs.is_icloud_placeholder(name))


class PathIdTest(unittest.TestCase):
    """``path_id`` tells one path from another without naming it."""

    def test_it_is_a_short_digest_of_any_path(self) -> None:
        self.assertEqual(bs.path_id(Path("a")), "ca978112ca1bbdca")
        self.assertRegex(bs.path_id(Path("a\udcff.mp3")), r"\A[0-9a-f]{16}\Z")


class ScanFolderTest(unittest.TestCase):
    """``scan_folder`` counts offloaded files, skips noise, and never opens files."""

    def test_refuses_symlinked_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "real"
            target.mkdir()
            link = root / "link"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                bs.scan_folder(link)
            as_file = root / "not_a_dir"
            as_file.write_bytes(b"x")
            with self.assertRaises(OSError):
                bs.scan_folder(as_file)

    def test_counts_normal_dataless_and_placeholder_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = root / "album" / "01-track.mp3"
            normal.parent.mkdir()
            normal.write_bytes(b"ok")

            dataless = root / "album" / "02-dataless.m4a"
            dataless.write_bytes(b"")

            placeholder = root / "album" / ".03-offloaded.mp3.icloud"
            placeholder.write_bytes(b"")

            (root / ".DS_Store").write_bytes(b"noise")
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / ".ignored.icloud").write_bytes(b"")

            def fake_lstat(path: Path) -> os.stat_result:
                real = os.lstat(path)
                flags = bs.SF_DATALESS if path == dataless else 0
                return _fake_stat(real, st_flags=flags)

            result = bs.scan_folder(root, lstat=fake_lstat)

        self.assertEqual(
            result,
            bs.FolderScan(
                path=root,
                files_scanned=3,
                dataless_count=1,
                icloud_placeholder_count=1,
                unreadable_entries=0,
                offloaded_ids=tuple(
                    sorted((bs.path_id(dataless), bs.path_id(placeholder)))
                ),
                unreadable_ids=(),
            ),
        )

    def test_symlinks_are_not_followed_or_counted_as_regular_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = Path(tmp) / "_outside"
            outside.mkdir()
            (outside / ".should_not_be_seen.mp3.icloud").write_bytes(b"")

            watched = root / "watched"
            watched.mkdir()
            (watched / "local.mp3").write_bytes(b"ok")
            (watched / "link_dir").symlink_to(outside)
            (watched / "link_file.mp3").symlink_to(
                outside / ".should_not_be_seen.mp3.icloud"
            )

            result = bs.scan_folder(watched)

        self.assertEqual(
            result,
            bs.FolderScan(
                path=watched,
                files_scanned=1,
                dataless_count=0,
                icloud_placeholder_count=0,
                unreadable_entries=0,
                offloaded_ids=(),
                unreadable_ids=(),
            ),
        )

    def test_unreadable_entry_lstat_error_is_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "good.mp3"
            good.write_bytes(b"ok")
            broken = root / "broken.mp3"
            broken.write_bytes(b"ok")

            def failing_lstat(path: Path) -> os.stat_result:
                if path == broken:
                    raise PermissionError("denied")
                return os.lstat(path)

            result = bs.scan_folder(root, lstat=failing_lstat)

        self.assertEqual(
            result,
            bs.FolderScan(
                path=root,
                files_scanned=1,
                dataless_count=0,
                icloud_placeholder_count=0,
                unreadable_entries=1,
                offloaded_ids=(),
                unreadable_ids=(bs.path_id(broken),),
            ),
        )

    def test_unreadable_subdirectory_is_counted_without_aborting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "visible.mp3").write_bytes(b"ok")
            locked = root / "locked"
            locked.mkdir()
            (locked / "hidden.mp3").write_bytes(b"ok")

            real_scandir = os.scandir

            def guarded_scandir(path: Path) -> object:
                if Path(path) == locked:
                    raise PermissionError("directory denied")
                return real_scandir(path)

            with mock.patch.object(os, "scandir", side_effect=guarded_scandir):
                result = bs.scan_folder(root)

        self.assertEqual(
            result,
            bs.FolderScan(
                path=root,
                files_scanned=1,
                dataless_count=0,
                icloud_placeholder_count=0,
                unreadable_entries=1,
                offloaded_ids=(),
                unreadable_ids=(bs.path_id(locked),),
            ),
        )

    def test_missing_root_raises_os_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist"
            with self.assertRaises(OSError):
                bs.scan_folder(missing)

    def test_scan_folder_never_calls_builtins_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "artist" / "album"
            sub.mkdir(parents=True)
            (sub / "01.mp3").write_bytes(b"data")
            (sub / ".02.mp3.icloud").write_bytes(b"")

            def forbid_open(*args: object, **kwargs: object) -> object:
                raise AssertionError(
                    f"builtins.open must not be called: {args!r} {kwargs!r}"
                )

            with mock.patch.object(builtins, "open", side_effect=forbid_open):
                result = bs.scan_folder(root)

        self.assertEqual(result.files_scanned, 2)
        self.assertEqual(result.icloud_placeholder_count, 1)

    def test_stat_without_st_flags_defaults_to_not_dataless(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            track = root / "track.mp3"
            track.write_bytes(b"ok")

            def stat_without_flags(path: Path) -> os.stat_result:
                real = os.lstat(path)
                return cast(
                    os.stat_result,
                    SimpleNamespace(
                        st_mode=stat.S_IFREG | 0o644 if path == track else real.st_mode,
                        st_ino=real.st_ino,
                        st_dev=real.st_dev,
                        st_size=real.st_size,
                    ),
                )

            result = bs.scan_folder(root, lstat=stat_without_flags)

        self.assertEqual(result.files_scanned, 1)
        self.assertEqual(result.dataless_count, 0)

    def test_placeholder_with_dataless_flag_is_not_double_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            both = root / ".04-both.mp3.icloud"
            both.write_bytes(b"")

            def fake_lstat(path: Path) -> os.stat_result:
                real = os.lstat(path)
                return _fake_stat(real, st_flags=bs.SF_DATALESS if path == both else 0)

            result = bs.scan_folder(root, lstat=fake_lstat)

        self.assertEqual(result.files_scanned, 1)
        self.assertEqual(result.icloud_placeholder_count, 1)
        self.assertEqual(result.dataless_count, 0)


if __name__ == "__main__":
    unittest.main()
