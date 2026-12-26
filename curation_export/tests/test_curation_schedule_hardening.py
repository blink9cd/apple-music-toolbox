"""Hardening regression tests for `curation_schedule` (RecursionError, symlinks, uid)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import curation_schedule as sched  # noqa: E402 - follows sys.path bootstrap


class ScheduleHardeningTest(unittest.TestCase):
    """Deep JSON recursion, symlinked parent dirs, and foreign-owned directory refusal."""

    def test_load_config_rejects_deeply_nested_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deep.json"
            path.write_bytes(b"{}")
            with (
                mock.patch.object(
                    sched.json, "loads", side_effect=RecursionError("deep")
                ),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.load_config(path)

    def test_save_config_refuses_symlinked_parent_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            link = root / "link"
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(link / "config.json", sched.ScheduleConfig(root))

    @unittest.skipIf(sys.platform == "win32", "POSIX uid check only")
    def test_save_config_refuses_foreign_owned_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "foreign"
            cfg_dir.mkdir()
            with (
                mock.patch.object(os, "getuid", return_value=-1),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.save_config(cfg_dir / "config.json", sched.ScheduleConfig(root))


if __name__ == "__main__":
    unittest.main()
