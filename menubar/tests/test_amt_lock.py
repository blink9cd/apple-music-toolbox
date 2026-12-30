"""The refresh lock: where it can be imported, and who still holds it once a holder dies."""

from __future__ import annotations

import importlib
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_lock

_SOURCE = Path(amt_lock.__file__).resolve()
_WAIT_S = 120.0

#: A process that takes the lock of the folder it is given, starts a child, and then waits to
#: be killed. The child outlives it, and answers a line on stdin that both share.
_HOLDER = textwrap.dedent(
    """
    import subprocess, sys, time
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import amt_lock

    CHILD = "import sys; print('child', flush=True); sys.stdin.readline(); print('alive')"
    with amt_lock.refresh_lock(Path(sys.argv[2])) as held:
        # close_fds=False, so that only the lock's own descriptor flags keep it from the child.
        subprocess.Popen([sys.executable, "-c", CHILD], close_fds=False)
        print("held" if held else "refused", flush=True)
        while True:
            time.sleep(1)
    """
)


def _load_as(platform: str) -> ModuleType:
    """A new copy of `amt_lock`, imported on `platform` with `fcntl` missing."""
    with (
        mock.patch.object(sys, "platform", platform),
        mock.patch.dict(sys.modules, {"fcntl": None}),
    ):
        # Leaving the block puts the first copy back.
        del sys.modules["amt_lock"]
        return importlib.import_module("amt_lock")


class ImportTest(unittest.TestCase):
    """Windows has no `fcntl`, and the package must still import there."""

    def test_windows_imports_the_module_and_refuses_the_lock(self) -> None:
        module = _load_as("win32")
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(sys, "platform", "win32"),
            self.assertRaisesRegex(OSError, "needs macOS"),
            module.refresh_lock(Path(folder)),
        ):
            self.fail("the lock must be refused")

    def test_any_other_system_needs_fcntl(self) -> None:
        with self.assertRaises(ImportError):
            _load_as("darwin")


@unittest.skipIf(sys.platform == "win32", "the lock is POSIX flock")
class DeadHolderTest(unittest.TestCase):
    """The kernel, not a clean exit, is what frees the lock."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.holder = subprocess.Popen(
            [sys.executable, "-c", _HOLDER, str(_SOURCE.parent), str(self.folder)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self._end)
        assert self.holder.stdout is not None
        lines = {self.holder.stdout.readline().strip() for _ in range(2)}
        self.assertEqual(lines, {"held", "child"})

    def _end(self) -> None:
        """Kill the holder; closing the pipe ends its child, which waits on it."""
        self.holder.kill()
        if self.holder.stdin is not None and not self.holder.stdin.closed:
            self.holder.communicate(timeout=_WAIT_S)

    def _is_free(self) -> bool:
        with amt_lock.refresh_lock(self.folder) as held:
            return held

    def test_a_killed_holder_leaves_the_lock_free(self) -> None:
        self.assertFalse(self._is_free())
        self.holder.kill()
        self.holder.communicate(timeout=_WAIT_S)
        self.assertTrue(self._is_free())

    def test_a_child_started_under_the_lock_does_not_hold_it(self) -> None:
        self.holder.kill()
        self.holder.wait(timeout=_WAIT_S)
        self.assertTrue(self._is_free())
        # The answer proves that the child was still running while the lock was free.
        out, _ = self.holder.communicate("\n", timeout=_WAIT_S)
        self.assertIn("alive", out)

    def test_refuses_fifo_and_foreign_owned_lock_file(self) -> None:
        if sys.platform == "win32":  # pragma: only-on win32
            return
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fifo_dir = root / "fifo_dir"
            fifo_dir.mkdir()
            os.mkfifo(fifo_dir / amt_lock.LOCK_NAME)
            with (
                self.assertRaises(OSError),
                amt_lock.refresh_lock(fifo_dir),
            ):
                self.fail("FIFO lock must be refused")

            owned_dir = root / "owned_dir"
            owned_dir.mkdir()
            (owned_dir / amt_lock.LOCK_NAME).write_text(
                "", encoding="utf-8", newline="\n"
            )
            real_uid = os.getuid()
            with (
                mock.patch.object(os, "getuid", side_effect=[real_uid, -1]),
                self.assertRaisesRegex(
                    PermissionError, "refresh lock is owned by another user"
                ),
                amt_lock.refresh_lock(owned_dir),
            ):
                self.fail("foreign-owned lock must be refused")


class PrivateDirAnchorTest(unittest.TestCase):
    """POSIX anchor resolution and directory ownership/mode guards in `amt_lock`."""

    def test_private_dir_anchor_and_open_private_dir_errors(self) -> None:
        if sys.platform == "win32":
            raise unittest.SkipTest("POSIX-only directory checks")
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(Path, "home", return_value=Path("/nonexistent_amt_home")),
        ):
            root = Path(tmp)
            real_tmp = (root / "real_tmp").resolve()
            real_tmp.mkdir()
            link_tmp = root / "link_tmp"
            link_tmp.symlink_to(real_tmp)
            with mock.patch.object(tempfile, "gettempdir", return_value=str(link_tmp)):
                self.assertEqual(
                    amt_lock._private_dir_anchor(real_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    amt_lock._private_dir_anchor(link_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    amt_lock._private_dir_anchor(Path("/opt/amt_anchor_probe/sub")),
                    (Path("/"), ("opt", "amt_anchor_probe", "sub")),
                )

            leaf = root / "leaf_owned"
            leaf.mkdir(mode=0o700)
            leaf_stat = leaf.stat()
            real_fstat = os.fstat

            def foreign_leaf_fstat(fd: int) -> os.stat_result:
                info = real_fstat(fd)
                if (info.st_dev, info.st_ino) == (leaf_stat.st_dev, leaf_stat.st_ino):
                    vals = list(info)
                    vals[stat.ST_UID] = os.getuid() + 1
                    return os.stat_result(vals)
                return info

            with (
                mock.patch.object(os, "fstat", side_effect=foreign_leaf_fstat),
                self.assertRaisesRegex(
                    PermissionError, "state folder is owned by another user"
                ),
            ):
                amt_lock._open_private_dir(leaf)

            wide = root / "wide_parent"
            wide.mkdir(mode=0o700)
            os.chmod(wide, 0o775)
            with self.assertRaisesRegex(
                PermissionError, "parent directory is group or world writable"
            ):
                amt_lock._open_private_dir(wide / "child")


if __name__ == "__main__":
    unittest.main()
