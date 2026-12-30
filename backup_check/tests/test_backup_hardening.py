"""Regression tests for backup_check hardening (symlink refusal, config-before-locate, future age, sorted unchecked)."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above
import backup_private_dir as bpd  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule as bs  # noqa: E402 - import follows the sys.path bootstrap above
import backup_status as bst  # noqa: E402 - import follows the sys.path bootstrap above


class BackupHardeningTest(unittest.TestCase):
    def test_validate_install_target_refuses_symlink_and_non_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            file_path = root / "not_a_dir.txt"
            file_path.write_text("x", encoding="utf-8", newline="\n")
            with self.assertRaises(bs.ScheduleError):
                bs.validate_install_target(bs.ScheduleConfig(paths=(file_path,)))

            fake_stat = mock.Mock(st_mode=0o120777, st_file_attributes=0)
            with mock.patch.object(Path, "lstat", return_value=fake_stat):
                with self.assertRaisesRegex(bs.ScheduleError, "symbolic link"):
                    bs.validate_install_target(bs.ScheduleConfig(paths=(root,)))

    def test_install_validates_config_before_locate_runner(self) -> None:
        locate_called = False

        def boom(*_args: object, **_kwargs: object) -> Path:
            nonlocal locate_called
            locate_called = True
            raise AssertionError("locate_runner should not be called")

        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing_watched"
            wiring = bc.Wiring(
                run=lambda _a, _t: mock.Mock(returncode=0, stdout="", stderr=""),
                lstat=os.lstat,
                now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc),
                to_local=lambda dt: dt,
                platform="darwin",
                stderr=io.StringIO(),
                stdout=io.StringIO(),
                config_path=Path(td) / "config.json",
                status_path=Path(td) / "status.json",
                tm_prefs_path=Path(td) / "tm.plist",
                agents_dir=Path(td) / "agents",
                runner_script=Path(td) / "runner.py",
                python_exe=Path(sys.executable),
                script_path=Path(bc.__file__).resolve(),
                launchctl_factory=lambda: mock.Mock(),
            )
            with mock.patch.object(bs, "locate_runner", side_effect=boom):
                code = bc.main(
                    ["--mode", "install", "--path", str(missing)],
                    wiring=wiring,
                )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertFalse(locate_called)

    def test_save_status_sorts_unchecked_and_future_status_clamps_age(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            status_path = Path(td) / "status.json"
            rec = bs.RecordedStatus(
                checked_at="2026-12-31T00:00:00Z",
                exit_code=0,
                line="ok: all good",
                problems=(),
                unchecked=("tm", "files"),
            )
            bs.save_status(status_path, rec)
            raw = json.loads(status_path.read_text(encoding="utf-8"))
            self.assertEqual(raw["unchecked"], ["files", "tm"])
            read_rec = bst._read_recorded(
                status_path, datetime(2026, 12, 29, tzinfo=timezone.utc), 3
            )
            self.assertEqual(read_rec.problems, ())

    def test_check_roots_detects_reparse_point_via_is_link_like(self) -> None:
        import backup_folders
        import backup_problems as bp

        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            reparse_stat = mock.Mock(st_mode=0o040755, st_file_attributes=0x0400)
            found = bp.Findings()
            backup_folders.check_roots((folder,), found, lstat=lambda _p: reparse_stat)
        self.assertTrue(any("symbolic link" in p.text for p in found.problems))

    def test_locate_runner_missing_exe_omits_path_from_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            watched = root / "watched"
            watched.mkdir()
            config_path = root / "config.json"
            status_path = root / "status.json"
            bs.save_config(config_path, bs.ScheduleConfig(paths=(watched,)))
            bs.save_status(
                status_path,
                bs.RecordedStatus(
                    checked_at="2026-12-29T00:00:00Z",
                    exit_code=0,
                    line="ok: all good",
                    problems=(),
                    unchecked=(),
                ),
            )
            missing_exe = root / "secret_user_dir" / "Runner.app" / "runner"

            def locate_missing(
                argv: list[str], timeout: float
            ) -> subprocess.CompletedProcess[str]:
                del timeout
                return subprocess.CompletedProcess(argv, 0, f"{missing_exe}\n", "")

            line_out = io.StringIO()
            json_out = io.StringIO()
            wiring_line = bc.Wiring(
                run=locate_missing,
                lstat=os.lstat,
                now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc),
                to_local=lambda dt: dt,
                platform="darwin",
                stderr=io.StringIO(),
                stdout=line_out,
                config_path=config_path,
                status_path=status_path,
                tm_prefs_path=root / "tm.plist",
                agents_dir=root / "agents",
                runner_script=root / "runner.py",
                python_exe=Path(sys.executable),
                script_path=Path(bc.__file__).resolve(),
                launchctl_factory=lambda: mock.Mock(),
            )
            wiring_json = bc.Wiring(
                run=locate_missing,
                lstat=os.lstat,
                now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc),
                to_local=lambda dt: dt,
                platform="darwin",
                stderr=io.StringIO(),
                stdout=json_out,
                config_path=config_path,
                status_path=status_path,
                tm_prefs_path=root / "tm.plist",
                agents_dir=root / "agents",
                runner_script=root / "runner.py",
                python_exe=Path(sys.executable),
                script_path=Path(bc.__file__).resolve(),
                launchctl_factory=lambda: mock.Mock(),
            )
            code_line = bc.main(["--mode", "status"], wiring=wiring_line)
            code_json = bc.main(
                ["--mode", "status", "--format", "json"], wiring=wiring_json
            )
        self.assertEqual(code_line, bc.EXIT_ATTENTION)
        self.assertEqual(code_json, bc.EXIT_ATTENTION)
        self.assertNotIn("secret_user_dir", line_out.getvalue())
        self.assertNotIn(str(missing_exe), line_out.getvalue())
        payload = json.loads(json_out.getvalue())
        (reason,) = payload["reasons"]
        self.assertEqual(
            reason["cause"],
            "runner: runner check failed: located runner executable does not exist",
        )
        self.assertNotIn("secret_user_dir", reason["text"])
        self.assertNotIn(str(missing_exe), reason["text"])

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
                    bpd._private_dir_anchor(real_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    bpd._private_dir_anchor(link_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    bpd._private_dir_anchor(Path("/opt/amt_anchor_probe/sub")),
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
                bpd.ensure_private_dir(leaf, mode=0o700)

            wide = root / "wide_parent"
            wide.mkdir(mode=0o700)
            os.chmod(wide, 0o775)
            with self.assertRaisesRegex(
                PermissionError, "parent directory is group or world writable"
            ):
                bpd.ensure_private_dir(wide / "child", mode=0o700)
