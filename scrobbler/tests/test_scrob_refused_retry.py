"""Hardening regression tests for `scrob_refused.retry` (link races and sidecar unlink)."""

from __future__ import annotations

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

import scrob_refused  # noqa: E402 - follows sys.path bootstrap

_FIRST = "2026-04-01T12-00-00Z-aaaa.json"


def _why(name: str) -> str:
    return name.removesuffix(".json") + ".why.json"


class RetryHardeningTest(unittest.TestCase):
    """Bounded FileExistsError retries and sidecar unlink error reporting."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.refused = root / "refused"
        self.queue = root / "queue"
        self.refused.mkdir()

    def _put(self, name: str, body: str = "body") -> None:
        (self.refused / name).write_text(body, encoding="utf-8", newline="\n")
        (self.refused / _why(name)).write_text("why", encoding="utf-8", newline="\n")

    def test_retry_retries_file_exists_error_with_fresh_name(self) -> None:
        self._put(_FIRST, "retried")
        real_link = os.link
        calls = 0

        def race_once(src: Path, dst: Path, *, follow_symlinks: bool = True) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                dst.write_text("raced", encoding="utf-8", newline="\n")
                raise FileExistsError(17, "File exists", str(dst))
            real_link(src, dst, follow_symlinks=follow_symlinks)

        with mock.patch.object(scrob_refused.os, "link", side_effect=race_once):
            done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, (_FIRST,))
        self.assertEqual(done.failed, ())
        self.assertEqual(calls, 2)

    def test_retry_reports_sidecar_unlink_error(self) -> None:
        self._put(_FIRST, "retried")
        real_unlink = os.unlink

        def fail_sidecar(path: Path) -> None:
            if Path(path).name == _why(_FIRST):
                raise PermissionError(13, "Permission denied")
            real_unlink(path)

        with mock.patch.object(scrob_refused.os, "unlink", side_effect=fail_sidecar):
            done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, ())
        self.assertEqual(len(done.failed), 1)
        self.assertIn("findings sidecar", done.failed[0][1])

    def test_retry_reports_non_collision_link_oserror(self) -> None:
        self._put(_FIRST, "retried")
        with mock.patch.object(
            scrob_refused.os, "link", side_effect=PermissionError(13, "denied")
        ):
            done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, ())
        self.assertEqual(done.failed, ((_FIRST, "denied"),))

    def test_retry_ignores_already_gone_sidecar(self) -> None:
        self._put(_FIRST, "retried")
        real_unlink = os.unlink

        def vanish_sidecar(path: Path) -> None:
            if Path(path).name == _why(_FIRST):
                raise FileNotFoundError(2, "No such file")
            real_unlink(path)

        with mock.patch.object(scrob_refused.os, "unlink", side_effect=vanish_sidecar):
            done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, (_FIRST,))
        self.assertEqual(done.failed, ())


if __name__ == "__main__":
    unittest.main()
