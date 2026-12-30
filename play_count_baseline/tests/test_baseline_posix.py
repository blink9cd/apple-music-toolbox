"""POSIX private-directory and spool-deduplication coverage tests for `play_count_baseline`.

Entry point assumptions: run standalone or via `test_play_count_baseline.py` discovery.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_TOOL_ROOT = Path(__file__).resolve().parents[1]
if str(_TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(_TOOL_ROOT))

import play_count_baseline  # noqa: E402, F401 - puts src/ and shared libraries on sys.path
import baseline_pending as bp  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_submit as bs  # noqa: E402 - import follows the sys.path bootstrap above


class BaselinePosixAndSpoolTest(unittest.TestCase):
    """Cover POSIX private-dir anchor/guards and `_spool_if_changed` branches."""

    def test_private_dir_anchor_and_posix_permission_errors(self) -> None:
        if sys.platform == "win32":
            raise unittest.SkipTest("POSIX-only directory checks")
        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.object(Path, "home", return_value=Path("/nonexistent_amt_home")),
        ):
            root = Path(td)
            real_tmp = (root / "real_tmp").resolve()
            real_tmp.mkdir()
            link_tmp = root / "link_tmp"
            link_tmp.symlink_to(real_tmp)
            with mock.patch.object(tempfile, "gettempdir", return_value=str(link_tmp)):
                self.assertEqual(
                    bp._private_dir_anchor(real_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    bp._private_dir_anchor(link_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    bp._private_dir_anchor(Path("/opt/amt_anchor_probe/sub")),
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
                    PermissionError, "directory is owned by another user"
                ),
            ):
                bp.ensure_private_dir(leaf, mode=0o700)

            wide = root / "wide_parent"
            wide.mkdir(mode=0o700)
            os.chmod(wide, 0o775)
            with self.assertRaisesRegex(
                PermissionError, "parent directory is group or world writable"
            ):
                bp.ensure_private_dir(wide / "child", mode=0o700)

    def test_spool_if_changed_empty_unreadable_and_matching_pending(self) -> None:
        doc: dict[str, object] = {"tracks": [{"title": "Track A", "play_count": 3}]}
        body = json.dumps(doc).encode("utf-8")
        digest = bs.tracks_digest(doc)

        with tempfile.TemporaryDirectory() as td:
            state_dir = Path(td) / "state"
            pending = state_dir / "pending"
            pending.mkdir(parents=True)

            # Empty pending dir: no existing snapshots to compare, so spool directly.
            with bp.open_pending_session(state_dir) as session:
                res_empty = bs._spool_if_changed(
                    state_dir, body, digest, None, session, 1700000001, drained=0
                )
            self.assertTrue(res_empty.queued)
            self.assertFalse(res_empty.unchanged)

            # Matching latest pending snapshot digest: skip duplicate spooling.
            with bp.open_pending_session(state_dir) as session:
                res_same = bs._spool_if_changed(
                    state_dir, body, digest, None, session, 1700000002, drained=0
                )
            self.assertTrue(res_same.unchanged)
            self.assertFalse(res_same.queued)

            # Unreadable latest pending snapshot (OSError): fall through and spool.
            with (
                bp.open_pending_session(state_dir) as session,
                mock.patch.object(
                    session, "read_json", side_effect=OSError("unreadable")
                ),
            ):
                res_err = bs._spool_if_changed(
                    state_dir, body, digest, None, session, 1700000003, drained=0
                )
            self.assertTrue(res_err.queued)
            self.assertFalse(res_err.unchanged)


if __name__ == "__main__":
    unittest.main()
