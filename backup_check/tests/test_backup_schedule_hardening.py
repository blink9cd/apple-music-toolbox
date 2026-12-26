"""Hardening regression tests for `backup_schedule` (RecursionError and ownership)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import backup_schedule as sched  # noqa: E402 - follows sys.path bootstrap


class ScheduleHardeningTest(unittest.TestCase):
    """Deep JSON recursion and foreign-owned directory refusal."""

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
                sched.save_config(
                    cfg_dir / "config.json", sched.ScheduleConfig((root,))
                )

    @unittest.skipUnless(sys.platform == "win32", "Windows ancestor walk check only")
    def test_ensure_private_dir_normalizes_path_before_mkdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "link" / ".." / "out"
            expected = Path(os.path.abspath(raw))
            seen: list[Path] = []
            real_mkdir = Path.mkdir

            def record_mkdir(
                path_self: Path,
                mode: int = 0o777,
                parents: bool = False,
                exist_ok: bool = False,
            ) -> None:
                seen.append(path_self)
                real_mkdir(path_self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", record_mkdir):
                sched._ensure_private_dir(raw)
            self.assertEqual(seen, [expected])


if __name__ == "__main__":
    unittest.main()
