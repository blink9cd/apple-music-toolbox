"""Regression tests for curation_export hardening (symlink refusal, config-before-locate, future age, ReadBackError)."""

from __future__ import annotations

import contextlib
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import curation_export as ce  # noqa: E402 - import follows the sys.path bootstrap above
import curation_private_dir as cpd  # noqa: E402 - import follows the sys.path bootstrap above
import curation_schedule as cs  # noqa: E402 - import follows the sys.path bootstrap above
import curation_status as cst  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store as cstore  # noqa: E402 - import follows the sys.path bootstrap above
import report_file  # noqa: E402 - import follows the sys.path bootstrap above


class CurationHardeningTest(unittest.TestCase):
    def test_validate_install_target_refuses_symlink_and_non_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            file_path = root / "not_a_dir.txt"
            file_path.write_text("x", encoding="utf-8", newline="\n")
            cfg_file = cs.ScheduleConfig(output_dir=file_path)
            with self.assertRaises(cs.ScheduleError):
                cs.validate_install_target(cfg_file)

            fake_stat = mock.Mock(st_mode=0o120777, st_file_attributes=0)
            with mock.patch.object(Path, "lstat", return_value=fake_stat):
                with self.assertRaisesRegex(cs.ScheduleError, "symbolic link"):
                    cs.validate_install_target(cs.ScheduleConfig(output_dir=root))

    def test_install_validates_config_before_locate_runner(self) -> None:
        locate_called = False

        def boom(*_args: object, **_kwargs: object) -> Path:
            nonlocal locate_called
            locate_called = True
            raise AssertionError("locate_runner should not be called")

        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does_not_exist"
            wiring = ce.Wiring(
                run=lambda _a, _t: mock.Mock(returncode=0, stdout="", stderr=""),
                now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc),
                today=lambda: date(2026, 12, 29),
                platform="darwin",
                stderr=io.StringIO(),
                stdout=io.StringIO(),
                config_path=Path(td) / "config.json",
                agents_dir=Path(td) / "agents",
                runner_script=Path(td) / "runner.py",
                python_exe=Path(sys.executable),
                script_path=Path(ce.__file__).resolve(),
                launchctl_factory=lambda: mock.Mock(),
            )
            with mock.patch.object(cs, "locate_runner", side_effect=boom):
                code = ce.main(
                    ["--mode", "install", "--output-dir", str(missing)],
                    wiring=wiring,
                )
        self.assertEqual(code, ce.EXIT_CANNOT)
        self.assertFalse(locate_called)

    def test_future_dated_snapshot_clamps_age_to_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            snap = out_dir / "music-curation-2026-12-31.json"
            snap.write_text('{"schema_version": 1}\n', encoding="utf-8", newline="\n")
            cfg = cs.ScheduleConfig(output_dir=out_dir, max_age_days=7)
            with mock.patch.object(cst, "_is_valid", return_value=True):
                result = cst._snapshot_result(cfg, date(2026, 12, 29))
        self.assertEqual(result.exit_code, 0)
        self.assertIn("(0d old", result.line)

    def test_read_back_error_is_store_error_subclass(self) -> None:
        self.assertTrue(issubclass(cstore.ReadBackError, cstore.StoreError))
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            bad.write_text("not json", encoding="utf-8", newline="\n")
            with self.assertRaises(cstore.ReadBackError):
                cstore._verify_written(bad)

    def test_folder_fault_detects_reparse_point_via_is_link_like(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            reparse_stat = mock.Mock(st_mode=0o040755, st_file_attributes=0x0400)
            with mock.patch.object(Path, "lstat", return_value=reparse_stat):
                self.assertEqual(
                    cst._folder_fault(folder),
                    "output directory is a symbolic link",
                )

    def test_write_single_file_reports_leftover_staging_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "out.json"
            leftover = Path(td) / ".out\x1b[31m.tmp"
            wiring_err = io.StringIO()
            sys_err = io.StringIO()

            def fake_write_new(dest: Path, data: bytes) -> Path:
                dest.write_bytes(data)
                return leftover

            def fake_run(argv: list[str], timeout: float) -> mock.Mock:
                del timeout
                script = argv[argv.index("-e") + 1] if "-e" in argv else ""
                if "is running" in script:
                    return mock.Mock(returncode=0, stdout="true\n", stderr="")
                if "count of tracks" in script:
                    return mock.Mock(returncode=0, stdout="0\n", stderr="")
                return mock.Mock(returncode=0, stdout="", stderr="")

            wiring = ce.Wiring(
                run=fake_run,
                now=lambda: datetime(2026, 12, 29, tzinfo=timezone.utc),
                today=lambda: date(2026, 12, 29),
                platform="darwin",
                stderr=wiring_err,
                stdout=io.StringIO(),
                config_path=Path(td) / "config.json",
                agents_dir=Path(td) / "agents",
                runner_script=Path(td) / "runner.py",
                python_exe=Path(sys.executable),
                script_path=Path(ce.__file__).resolve(),
                launchctl_factory=lambda: mock.Mock(),
            )
            with (
                mock.patch.object(report_file, "write_new", side_effect=fake_write_new),
                contextlib.redirect_stderr(sys_err),
            ):
                code = ce.main(
                    ["--mode", "export", "--output", str(target)],
                    wiring=wiring,
                )
        self.assertEqual(code, ce.EXIT_OK)
        self.assertEqual(sys_err.getvalue(), "")
        self.assertIn("remove its staging file", wiring_err.getvalue())
        self.assertNotIn("\x1b", wiring_err.getvalue())
        self.assertIn("\\x1b[31m", wiring_err.getvalue())

    def test_verify_written_ctrl_c_raises_interrupted_after_publish(self) -> None:
        doc: dict[str, object] = {
            "schema_version": 1,
            "exported_at": "2026-12-29T00:00:00Z",
            "summary": {},
            "tracks": [],
            "playlists": [],
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with (
                mock.patch.object(report_file, "write_new", return_value=None),
                mock.patch.object(
                    cstore, "_verify_written", side_effect=KeyboardInterrupt
                ),
                self.assertRaises(report_file.InterruptedAfterPublish),
            ):
                cstore.write_single_file(root / "single.json", doc)

            with (
                mock.patch.object(report_file, "write_atomically", return_value=None),
                mock.patch.object(
                    cstore, "_verify_written", side_effect=KeyboardInterrupt
                ),
                self.assertRaises(report_file.InterruptedAfterPublish),
            ):
                cstore.write_dated_snapshot(
                    root, doc, on_date=date(2026, 12, 29), keep=7
                )

    def test_locate_runner_missing_exe_omits_path_from_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir()
            snap = out_dir / "music-curation-2026-12-29.json"
            snap.write_text('{"schema_version": 1}\n', encoding="utf-8", newline="\n")
            config_path = root / "config.json"
            cs.save_config(config_path, cs.ScheduleConfig(output_dir=out_dir))
            missing_exe = root / "secret_user_dir" / "Runner.app" / "runner"

            def locate_missing(
                argv: list[str], timeout: float
            ) -> subprocess.CompletedProcess[str]:
                del timeout
                return subprocess.CompletedProcess(argv, 0, f"{missing_exe}\n", "")

            check = cst.runner_check(
                root / "runner.py",
                Path("/opt/toolbox/python"),
                Path("/opt/toolbox/curation_export.py"),
                locate_missing,
            )
            with mock.patch.object(cst, "_is_valid", return_value=True):
                result = cst.evaluate_status(
                    config_path=config_path,
                    today=date(2026, 12, 29),
                    check_runner=check,
                )
        self.assertEqual(result.exit_code, 1)
        self.assertNotIn("secret_user_dir", result.line)
        self.assertNotIn(str(missing_exe), result.line)
        payload = result.as_json()
        reasons = payload["reasons"]
        assert isinstance(reasons, list)
        (reason,) = reasons
        self.assertEqual(
            reason["cause"],
            "runner: runner check failed: located runner executable does not exist",
        )
        self.assertNotIn("secret_user_dir", reason["text"])
        self.assertNotIn(str(missing_exe), reason["text"])

    def test_snapshot_scan_error_omits_output_dir_from_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "secret_user_dir" / "out"
            out_dir.mkdir(parents=True)
            cfg = cs.ScheduleConfig(output_dir=out_dir, max_age_days=7)
            err = cstore.StoreError(
                f"cannot read snapshot directory {out_dir}: permission denied"
            )
            with mock.patch.object(cstore, "latest_snapshot", side_effect=err):
                result = cst._snapshot_result(cfg, date(2026, 12, 29))
        self.assertEqual(result.exit_code, 2)
        self.assertEqual(result.line, "cannot scan snapshots")
        self.assertNotIn(str(out_dir), result.line)
        payload = result.as_json()
        reasons = payload["reasons"]
        assert isinstance(reasons, list)
        (reason,) = reasons
        self.assertEqual(reason["text"], "cannot scan snapshots")
        self.assertEqual(reason["cause"], "snapshot: cannot scan snapshots")
        self.assertNotIn(str(out_dir), reason["text"])
        self.assertNotIn(str(out_dir), reason["cause"])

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
                    cpd._private_dir_anchor(real_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    cpd._private_dir_anchor(link_tmp / "sub"),
                    (real_tmp, ("sub",)),
                )
                self.assertEqual(
                    cpd._private_dir_anchor(Path("/opt/amt_anchor_probe/sub")),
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
                cpd.ensure_private_dir(leaf, mode=0o700)

            wide = root / "wide_parent"
            wide.mkdir(mode=0o700)
            os.chmod(wide, 0o775)
            with self.assertRaisesRegex(
                PermissionError, "parent directory is group or world writable"
            ):
                cpd.ensure_private_dir(wide / "child", mode=0o700)
