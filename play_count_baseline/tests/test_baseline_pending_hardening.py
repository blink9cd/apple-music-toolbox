"""Hardening regression tests for pending-directory checks in `baseline_submit`."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import baseline_fixtures as bf  # noqa: E402 - follows sys.path bootstrap above
import baseline_map  # noqa: E402 - follows sys.path bootstrap above
import baseline_submit as bs  # noqa: E402 - follows sys.path bootstrap above
import play_count_baseline as pcb  # noqa: E402 - follows sys.path bootstrap above

_FAKE_TOKEN = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"


def _doc() -> dict[str, object]:
    """Build one minimal schema-valid baseline document."""
    document, _ = baseline_map.build_document(
        [bf.INVENTED_TRACK], captured_at=1793100000, version=pcb.VERSION
    )
    return document


def _ok_post(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> tuple[int, str]:
    del url, headers, body, timeout
    return 200, '{"status": "ok"}'


class PendingHardeningTest(unittest.TestCase):
    """`submit_baseline` refuses symlinked/non-dir `pending/` and oversized snapshots."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.state_dir = self.root / "state"
        self.token_path = self.root / "token"
        self.token_path.write_text(_FAKE_TOKEN + "\n", encoding="utf-8", newline="\n")
        if os.name == "posix":
            os.chmod(self.token_path, 0o600)

    def test_submit_refuses_non_dir_pending_and_oversized_or_symlink_pending(
        self,
    ) -> None:
        pending = self.state_dir / "pending"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        pending.write_text("not a dir\n", encoding="utf-8", newline="\n")
        res_file = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=_ok_post,
        )
        self.assertFalse(res_file.submitted)
        self.assertEqual(
            res_file.error, "pending baseline directory is not a real directory"
        )
        pending.unlink()

        fake_link_stat = os.stat_result((0o120777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        real_path_lstat = Path.lstat
        real_os_lstat = os.lstat

        def link_pending_path_lstat(path_self: Path) -> os.stat_result:
            if path_self == pending:
                return fake_link_stat
            return real_path_lstat(path_self)

        def link_pending_os_lstat(
            path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            *,
            dir_fd: int | None = None,
        ) -> os.stat_result:
            if path == "pending" and dir_fd is not None:
                return fake_link_stat
            return real_os_lstat(path, dir_fd=dir_fd)

        with (
            mock.patch.object(Path, "lstat", link_pending_path_lstat),
            mock.patch.object(os, "lstat", link_pending_os_lstat),
        ):
            res_link = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_link.submitted)
        self.assertEqual(
            res_link.error, "pending baseline directory is not a real directory"
        )

        pending.mkdir()
        oversized = pending / "1793100000000.json"
        oversized.write_text("x" * 128, encoding="utf-8", newline="\n")
        with mock.patch.object(bs, "MAX_PENDING_BYTES", 64):
            res_big = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_big.submitted)
        self.assertEqual(res_big.error, "could not read pending baseline snapshot")

    def test_submit_reports_error_on_pending_lstat_oserror_and_link_ancestor(
        self,
    ) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        pending = self.state_dir / "pending"
        real_lstat = Path.lstat
        real_os_lstat = os.lstat

        def denied_pending_lstat(path_self: Path) -> os.stat_result:
            if path_self == pending:
                raise PermissionError("access denied")
            return real_lstat(path_self)

        def denied_pending_os_lstat(
            path: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            *,
            dir_fd: int | None = None,
        ) -> os.stat_result:
            if path == "pending" and dir_fd is not None:
                raise PermissionError("access denied")
            return real_os_lstat(path, dir_fd=dir_fd)

        with (
            mock.patch.object(Path, "lstat", denied_pending_lstat),
            mock.patch.object(os, "lstat", denied_pending_os_lstat),
        ):
            res_err = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_err.submitted)
        self.assertEqual(res_err.error, "could not inspect pending baseline directory")

        # Ancestor symlink check and normalized mkdir target on Windows.
        if sys.platform == "win32":  # pragma: only-on win32
            link_parent = self.root / "link_parent"
            nested = link_parent / "child"
            fake_link_stat = os.stat_result((0o120777, 0, 0, 1, 0, 0, 0, 0, 0, 0))

            def link_ancestor_lstat(path_self: Path) -> os.stat_result:
                if path_self == link_parent:
                    return fake_link_stat
                return real_lstat(path_self)

            with (
                mock.patch.object(Path, "lstat", link_ancestor_lstat),
                self.assertRaises(OSError) as cm,
            ):
                bs._ensure_private_dir(nested)
            self.assertEqual(cm.exception.errno, errno.ELOOP)

            raw = self.root / "link" / ".." / "out"
            expected = Path(os.path.abspath(raw))
            seen_mkdir: list[Path] = []
            real_mkdir = Path.mkdir

            def record_mkdir(
                path_self: Path,
                mode: int = 0o777,
                parents: bool = False,
                exist_ok: bool = False,
            ) -> None:
                seen_mkdir.append(path_self)
                real_mkdir(path_self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", record_mkdir):
                bs._ensure_private_dir(raw)
            self.assertEqual(seen_mkdir, [expected])

    def test_submit_refuses_symlinked_or_foreign_state_dir_without_pending(
        self,
    ) -> None:
        # Symlinked state_dir with pending/ absent must fail before _load_last_hash.
        fake_link_stat = os.stat_result((0o120777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        real_lstat = Path.lstat

        def link_state_lstat(path_self: Path) -> os.stat_result:
            if path_self == self.state_dir:
                return fake_link_stat
            return real_lstat(path_self)

        with (
            mock.patch.object(Path, "lstat", link_state_lstat),
            mock.patch.object(bs, "_load_last_hash") as mock_load,
        ):
            res = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res.submitted)
        self.assertEqual(res.error, "baseline state directory is not a real directory")
        mock_load.assert_not_called()

    def test_submit_posix_refuses_foreign_state_dir_and_dev_ino_mismatch(
        self,
    ) -> None:
        def _st(mode: int, uid: int, dev: int = 1, ino: int = 10) -> os.stat_result:
            return os.stat_result((mode, ino, dev, 1, uid, 0, 0, 0, 0, 0))

        self.state_dir.mkdir(parents=True, exist_ok=True)
        real_lstat = Path.lstat
        state_lstat = _st(0o040700, 501, dev=1, ino=10)
        pending_lstat = _st(0o040700, 501, dev=1, ino=20)

        def fake_path_lstat(path_self: Path) -> os.stat_result:
            if path_self == self.state_dir:
                return state_lstat
            return real_lstat(path_self)

        # 1) Foreign-owned state_dir (pending/ absent) fails before _load_last_hash.
        with (
            mock.patch.object(bs, "_read_token", return_value=_FAKE_TOKEN),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.multiple(
                os,
                create=True,
                getuid=lambda: 501,
                O_DIRECTORY=0x10000,
                O_NOFOLLOW=0x20000,
                O_CLOEXEC=0x80000,
                O_NONBLOCK=0x0800,
            ),
            mock.patch.object(Path, "lstat", fake_path_lstat),
            mock.patch.object(os, "open", return_value=101),
            mock.patch.object(os, "fstat", return_value=_st(0o040700, 999, 1, 10)),
            mock.patch.object(os, "close"),
            mock.patch.object(bs, "_load_last_hash") as mock_load,
        ):
            res_foreign = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_foreign.submitted)
        self.assertEqual(
            res_foreign.error, "baseline state directory is not a real directory"
        )
        mock_load.assert_not_called()

        # 2) Mismatched (st_dev, st_ino) on state_dir fails.
        with (
            mock.patch.object(bs, "_read_token", return_value=_FAKE_TOKEN),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.multiple(
                os,
                create=True,
                getuid=lambda: 501,
                O_DIRECTORY=0x10000,
                O_NOFOLLOW=0x20000,
                O_CLOEXEC=0x80000,
                O_NONBLOCK=0x0800,
            ),
            mock.patch.object(Path, "lstat", fake_path_lstat),
            mock.patch.object(os, "open", return_value=101),
            mock.patch.object(os, "fstat", return_value=_st(0o040700, 501, 1, 999)),
            mock.patch.object(os, "close"),
        ):
            res_ino = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_ino.submitted)
        self.assertEqual(
            res_ino.error, "baseline state directory is not a real directory"
        )

        # 3) Mismatched (st_dev, st_ino) on pending/ fails.
        open_fds = iter([101, 102])
        fstat_map = {101: state_lstat, 102: _st(0o040700, 501, 1, 888)}
        with (
            mock.patch.object(bs, "_read_token", return_value=_FAKE_TOKEN),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.multiple(
                os,
                create=True,
                getuid=lambda: 501,
                O_DIRECTORY=0x10000,
                O_NOFOLLOW=0x20000,
                O_CLOEXEC=0x80000,
                O_NONBLOCK=0x0800,
            ),
            mock.patch.object(Path, "lstat", fake_path_lstat),
            mock.patch.object(os, "lstat", return_value=pending_lstat),
            mock.patch.object(os, "open", side_effect=lambda *a, **kw: next(open_fds)),
            mock.patch.object(os, "fstat", side_effect=lambda fd: fstat_map[fd]),
            mock.patch.object(os, "close"),
        ):
            res_pending_ino = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertFalse(res_pending_ino.submitted)
        self.assertEqual(
            res_pending_ino.error, "pending baseline directory is not a real directory"
        )

        # 4) Valid POSIX dir_fd drain pins listdir, open, read, and unlink to pending_fd.
        open_calls: list[tuple[object, int, int | None]] = []
        unlink_calls: list[tuple[str, int | None]] = []
        next_fd = iter([101, 102, 103])
        fstat_ok = {
            101: state_lstat,
            102: pending_lstat,
            103: _st(0o100600, 501, 1, 30),
        }
        chunks = iter([b'{"tracks": []}\n', b""])

        def fake_open(path: object, flags: int, dir_fd: int | None = None) -> int:
            open_calls.append((path, flags, dir_fd))
            return next(next_fd)

        def fake_unlink(name: str, *, dir_fd: int | None = None) -> None:
            unlink_calls.append((name, dir_fd))

        with (
            mock.patch.object(bs, "_read_token", return_value=_FAKE_TOKEN),
            mock.patch.object(bs, "_load_last_hash", return_value=None),
            mock.patch.object(bs, "_write_state"),
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch.multiple(
                os,
                create=True,
                getuid=lambda: 501,
                O_DIRECTORY=0x10000,
                O_NOFOLLOW=0x20000,
                O_CLOEXEC=0x80000,
                O_NONBLOCK=0x0800,
            ),
            mock.patch.object(Path, "lstat", fake_path_lstat),
            mock.patch.object(os, "lstat", return_value=pending_lstat),
            mock.patch.object(os, "open", side_effect=fake_open),
            mock.patch.object(os, "fstat", side_effect=lambda fd: fstat_ok[fd]),
            mock.patch.object(os, "listdir", return_value=["001.json", "ignore.txt"]),
            mock.patch.object(os, "read", side_effect=lambda fd, n: next(chunks)),
            mock.patch.object(os, "unlink", side_effect=fake_unlink),
            mock.patch.object(os, "close"),
        ):
            res_ok = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
            )
        self.assertTrue(res_ok.submitted)
        self.assertEqual(res_ok.drained, 1)
        self.assertEqual(open_calls[1][0], "pending")
        self.assertEqual(open_calls[1][2], 101)
        self.assertEqual(open_calls[2][0], "001.json")
        self.assertEqual(open_calls[2][2], 102)
        self.assertEqual(unlink_calls, [("001.json", 102)])

    def test_open_session_state_lstat_oserror_raises_pending_dir_error(self) -> None:
        import baseline_pending

        real_lstat = Path.lstat

        def denied(path_self: Path) -> os.stat_result:
            if path_self == self.state_dir:
                raise PermissionError("access denied")
            return real_lstat(path_self)

        with (
            mock.patch.object(Path, "lstat", denied),
            self.assertRaisesRegex(
                baseline_pending.PendingDirError, "could not inspect baseline state"
            ),
        ):
            baseline_pending.open_pending_session(self.state_dir)

    @unittest.skipIf(sys.platform == "win32", "POSIX dir_fd behavior only")
    def test_posix_read_json_rejects_non_regular_entry(self) -> None:
        import baseline_pending

        pending = self.state_dir / "pending"
        (pending / "nested.json").mkdir(parents=True)
        with baseline_pending.open_pending_session(self.state_dir) as session:
            with self.assertRaises(OSError) as cm:
                session.read_json("nested.json", max_bytes=1024)
            self.assertEqual(cm.exception.errno, errno.EINVAL)

    @unittest.skipIf(sys.platform == "win32", "POSIX dir_fd race paths only")
    def test_posix_open_races_on_state_and_pending_dirs(self) -> None:
        import baseline_pending

        pending = self.state_dir / "pending"
        pending.mkdir(parents=True)

        # state_dir vanishes or fails between lstat and os.open.
        with mock.patch.object(os, "open", side_effect=FileNotFoundError("gone")):
            with baseline_pending.open_pending_session(self.state_dir) as sess:
                self.assertFalse(sess.state_exists)
                self.assertFalse(sess.has_pending)

        for err_no, expected in (
            (errno.ELOOP, "baseline state directory is not a real directory"),
            (errno.EACCES, "could not inspect baseline state directory"),
        ):
            with (
                mock.patch.object(os, "open", side_effect=OSError(err_no, "boom")),
                self.assertRaisesRegex(baseline_pending.PendingDirError, expected),
            ):
                baseline_pending.open_pending_session(self.state_dir)

        # pending/ vanishes or fails between lstat and os.open.
        real_open = os.open

        def open_fail_pending(
            exc: BaseException,
        ) -> contextlib.AbstractContextManager[object]:
            def _side_effect(
                path: object, flags: int, dir_fd: int | None = None
            ) -> int:
                if path == "pending" and dir_fd is not None:
                    raise exc
                return real_open(path, flags, dir_fd=dir_fd)  # type: ignore[arg-type]

            return mock.patch.object(os, "open", side_effect=_side_effect)

        with open_fail_pending(FileNotFoundError("gone")):
            with baseline_pending.open_pending_session(self.state_dir) as sess:
                self.assertTrue(sess.state_exists)
                self.assertFalse(sess.has_pending)

        for err_no, expected in (
            (errno.ENOTDIR, "pending baseline directory is not a real directory"),
            (errno.EACCES, "could not inspect pending baseline directory"),
        ):
            with (
                open_fail_pending(OSError(err_no, "boom")),
                self.assertRaisesRegex(baseline_pending.PendingDirError, expected),
            ):
                baseline_pending.open_pending_session(self.state_dir)

    def test_spool_rejects_body_exceeding_max_pending_bytes(self) -> None:
        with mock.patch.object(bs, "MAX_PENDING_BYTES", 32):
            with self.assertRaises(OSError) as caught:
                bs._spool_pending(self.state_dir, b"x" * 64, 1793100000.0)
            self.assertEqual(caught.exception.errno, errno.EFBIG)
            result = bs._spool_result(
                self.state_dir, b"x" * 64, 1793100000.0, drained=0
            )
        self.assertFalse(result.queued)
        self.assertEqual(result.error, "pending baseline snapshot exceeds size limit")


if __name__ == "__main__":
    unittest.main()
