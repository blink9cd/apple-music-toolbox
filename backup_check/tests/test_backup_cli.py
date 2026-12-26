"""End-to-end CLI tests for ``backup_check.py`` across all modes and exit codes."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import unittest
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE.parent / "src")]

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above
import backup_scan  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - import follows the sys.path bootstrap above

_PLIST_HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0">\n'
)
_PLIST_TAIL = "\n</plist>\n"
_NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)


def _plist(body: str) -> str:
    """Wrap *body* in a standard Apple XML plist envelope."""
    return f"{_PLIST_HEAD}{body}{_PLIST_TAIL}"


def _ok_proc(
    argv: list[str], *, stdout: str = "", stderr: str = "", returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    """Build a ``CompletedProcess`` fixture."""
    return subprocess.CompletedProcess(
        args=argv, returncode=returncode, stdout=stdout, stderr=stderr
    )


def _make_launchctl(*, fail_on_verb: str | None = None) -> launchd_agent.Launchctl:
    """Build an in-memory ``launchd_agent.Launchctl`` without touching launchd."""
    state = {"loaded": False}

    def run(argv: Sequence[str], _timeout: float) -> subprocess.CompletedProcess[str]:
        cmd = list(argv)
        verb = cmd[1] if len(cmd) > 1 else ""
        if fail_on_verb is not None and verb == fail_on_verb:
            return _ok_proc(cmd, returncode=1, stderr="launchctl failed\n")
        if verb == "bootout":
            state["loaded"] = False
        elif verb == "bootstrap":
            state["loaded"] = True
        elif verb == "print":
            rc = 0 if state["loaded"] else launchd_agent.PRINT_ABSENT_RC
            return _ok_proc(cmd, returncode=rc)
        return _ok_proc(cmd)

    clock = [0.0]
    return launchd_agent.Launchctl(
        run=run,
        uid=501,
        clock=lambda: clock[0],
        sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )


def _make_tm_runner(
    *,
    excluded: set[str] | None = None,
    destinations: bool = True,
    latest_stdout: str = "/Volumes/Backup/2026-12-12-080000.backup\n",
    latest_rc: int = 0,
    latest_stderr: str = "",
    fail_stage: str | None = None,
    runner_exe: Path | None = None,
    runner_rc: int = 0,
    runner_stderr: str = "",
) -> Callable[[list[str], float], subprocess.CompletedProcess[str]]:
    """Build a fake subprocess runner covering both ``tmutil`` and ``runner.py``."""
    excluded_set = excluded or set()

    def _run(argv: list[str], _timeout: float) -> subprocess.CompletedProcess[str]:
        if len(argv) >= 3 and argv[2] == "locate":
            if runner_rc != 0:
                return _ok_proc(argv, returncode=runner_rc, stderr=runner_stderr)
            return _ok_proc(argv, stdout=f"{runner_exe}\n")
        sub = argv[1] if len(argv) > 1 else ""
        if fail_stage == sub:
            return _ok_proc(argv, returncode=1, stderr=f"{sub} failed")
        if sub == "isexcluded":
            flag = 1 if argv[4] in excluded_set else 0
            return _ok_proc(
                argv,
                stdout=_plist(
                    f"<array><dict><key>IsExcluded</key><integer>{flag}</integer></dict></array>"
                ),
            )
        if sub == "destinationinfo":
            body = (
                "<dict><key>Destinations</key><array><dict>"
                "<key>Name</key><string>Backup</string>"
                "<key>Kind</key><string>Local</string>"
                "<key>MountPoint</key><string>/Volumes/Backup</string>"
                "</dict></array></dict>"
                if destinations
                else "<dict><key>Destinations</key><array/></dict>"
            )
            return _ok_proc(argv, stdout=_plist(body))
        if sub == "latestbackup":
            return _ok_proc(
                argv, returncode=latest_rc, stdout=latest_stdout, stderr=latest_stderr
            )
        raise AssertionError(f"unexpected argv: {argv}")

    return _run


class CliTestBase(unittest.TestCase):
    """Shared temporary workspace and ``Wiring`` builder for CLI tests."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.lib = self.root / "library"
        self.lib.mkdir()
        (self.lib / "song.mp3").write_text("audio", encoding="utf-8", newline="\n")
        self.runner_exe = self.root / "RunnerApp"
        self.runner_exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        self.config_path = self.root / "state" / "config.json"
        self.status_path = self.root / "state" / "status.json"
        self.tm_prefs_path = self.root / "tm-prefs.plist"
        self.agents_dir = self.root / "LaunchAgents"
        self.agents_dir.mkdir()
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.launchctl = _make_launchctl()

    def wiring(
        self,
        *,
        run: Callable[[list[str], float], subprocess.CompletedProcess[str]]
        | None = None,
        lstat: Callable[[Path], os.stat_result] = os.lstat,
        now: datetime = _NOW,
        platform: str = "darwin",
        launchctl: launchd_agent.Launchctl | None = None,
    ) -> bc.Wiring:
        """Build an isolated ``Wiring`` pointing at ``self.root``."""
        active_launchctl = launchctl or self.launchctl
        return bc.Wiring(
            run=run or _make_tm_runner(runner_exe=self.runner_exe),
            lstat=lstat,
            now=lambda: now,
            to_local=lambda instant: instant.astimezone(UTC),
            stdout=self.stdout,
            stderr=self.stderr,
            platform=platform,
            config_path=self.config_path,
            status_path=self.status_path,
            tm_prefs_path=self.tm_prefs_path,
            agents_dir=self.agents_dir,
            runner_script=self.root / "runner.py",
            python_exe=Path(sys.executable),
            script_path=self.root / "backup_check.py",
            launchctl_factory=lambda: active_launchctl,
        )


class CheckModeTest(CliTestBase):
    """Tests for ``--mode check`` across healthy, attention, and cannot-judge paths."""

    def test_healthy_text_and_json_output(self) -> None:
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)], wiring=self.wiring()
        )
        self.assertEqual(code, bc.EXIT_OK)
        self.assertIn("ok: 1 folder(s), 1 file(s), 0 offloaded", self.stdout.getvalue())
        self.assertIn("last backup 1d ago", self.stdout.getvalue())

        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib), "--format", "json"],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_OK)
        payload = json.loads(self.stdout.getvalue())
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["exit_code"], 0)
        self.assertEqual(payload["files_scanned"], 1)
        self.assertEqual(payload["latest_backup_age_days"], 1)

    def test_max_backup_age_zero_skips_latestbackup(self) -> None:
        seen_subs: list[str] = []

        def tracking_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            seen_subs.append(argv[1])
            return _make_tm_runner(runner_exe=self.runner_exe)(argv, timeout)

        code = bc.main(
            ["--mode", "check", "--path", str(self.lib), "--max-backup-age-days", "0"],
            wiring=self.wiring(run=tracking_run),
        )
        self.assertEqual(code, bc.EXIT_OK)
        self.assertNotIn("latestbackup", seen_subs)
        self.assertIn("latest backup check disabled", self.stdout.getvalue())

    def test_offloaded_placeholder_and_dataless_exit_1_without_filename(self) -> None:
        secret_name = ".very_private_track.mp3.icloud"
        (self.lib / secret_name).write_text("stub", encoding="utf-8", newline="\n")

        def dataless_lstat(path: Path) -> os.stat_result:
            real = os.lstat(path)
            flags = backup_scan.SF_DATALESS if path.name == "song.mp3" else 0
            return SimpleNamespace(st_mode=real.st_mode, st_flags=flags)  # type: ignore[return-value]

        code = bc.main(
            ["--mode", "check", "--path", str(self.lib), "--record-status"],
            wiring=self.wiring(lstat=dataless_lstat),
        )
        self.assertEqual(code, bc.EXIT_ATTENTION)
        out = self.stdout.getvalue()
        self.assertIn("attention: 2 offloaded file(s)", out)
        self.assertNotIn(secret_name, out)
        recorded = backup_schedule.load_status(self.status_path)
        self.assertEqual(recorded.exit_code, bc.EXIT_ATTENTION)
        self.assertNotIn(secret_name, recorded.line)
        self.assertEqual(stat.S_IMODE(self.status_path.stat().st_mode), 0o600)

    def test_excluded_no_destination_and_stale_backup_exit_1(self) -> None:
        runner = _make_tm_runner(
            excluded={str(self.lib)},
            destinations=False,
            latest_stdout="/Volumes/Backup/2026-12-01-080000.backup\n",
        )
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)],
            wiring=self.wiring(run=runner),
        )
        self.assertEqual(code, bc.EXIT_ATTENTION)
        out = self.stdout.getvalue()
        self.assertIn("excluded from Time Machine", out)
        self.assertIn("no Time Machine destination configured", out)
        self.assertIn("12d old (max 7d)", out)

    def test_fda_required_exits_2_and_records_status(self) -> None:
        runner = _make_tm_runner(
            latest_rc=1,
            latest_stderr="latestbackup requires Full Disk Access privileges.",
        )
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib), "--record-status"],
            wiring=self.wiring(run=runner),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        out = self.stdout.getvalue()
        self.assertIn("Full Disk Access", out)
        self.assertIn("--max-backup-age-days 0", out)
        recorded = backup_schedule.load_status(self.status_path)
        self.assertEqual(recorded.exit_code, bc.EXIT_CANNOT)
        self.assertIn("Full Disk Access", recorded.line)

    def test_tmutil_and_scan_errors_exit_2(self) -> None:
        for stage in ("isexcluded", "destinationinfo", "latestbackup"):
            with self.subTest(stage=stage):
                self.stdout = io.StringIO()
                code = bc.main(
                    ["--mode", "check", "--path", str(self.lib)],
                    wiring=self.wiring(run=_make_tm_runner(fail_stage=stage)),
                )
                self.assertEqual(code, bc.EXIT_CANNOT)
                self.assertIn("cannot judge:", self.stdout.getvalue())

        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(self.root / "missing")],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("watched directory not found", self.stdout.getvalue())

        link_lib = self.root / "link-lib"
        link_lib.symlink_to(self.lib)
        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(link_lib)],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("symbolic link", self.stdout.getvalue())

        file_lib = self.root / "file-lib"
        file_lib.write_text("x", encoding="utf-8", newline="\n")
        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(file_lib)],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("watched directory not found", self.stdout.getvalue())

        def broken_lstat(path: Path) -> os.stat_result:
            if path == self.lib:
                return os.lstat(path)
            raise PermissionError("denied")

        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)],
            wiring=self.wiring(lstat=broken_lstat),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("unreadable", self.stdout.getvalue())

        with mock.patch.object(
            backup_scan, "scan_folder", side_effect=OSError("disk error")
        ):
            self.stdout = io.StringIO()
            code = bc.main(
                ["--mode", "check", "--path", str(self.lib)],
                wiring=self.wiring(),
            )
            self.assertEqual(code, bc.EXIT_CANNOT)
            self.assertIn("folder scan failed", self.stdout.getvalue())

    def test_use_config_and_argument_errors(self) -> None:
        parser = bc.build_parser()
        self.assertNotIn("(default: False)", parser.format_help())
        d = parser.parse_args([])
        self.assertEqual((d.use_config, d.record_status, d.remove_config), (None,) * 3)
        backup_schedule.save_config(
            self.config_path,
            backup_schedule.ScheduleConfig(paths=(self.lib,), max_backup_age_days=0),
        )
        code = bc.main(
            ["--mode", "check", "--use-config", "--record-status"],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_OK)
        self.assertEqual(backup_schedule.load_status(self.status_path).exit_code, 0)

        for bad_argv in (
            ["--mode", "check"],
            ["--mode", "check", "--use-config", "--path", str(self.lib)],
            ["--mode", "check", "--path", str(self.lib), "--max-backup-age-days", "-1"],
        ):
            with self.subTest(argv=bad_argv):
                self.stderr = io.StringIO()
                self.assertEqual(
                    bc.main(bad_argv, wiring=self.wiring()), bc.EXIT_CANNOT
                )
                self.assertTrue(self.stderr.getvalue().strip())

        self.config_path.unlink()
        self.stderr = io.StringIO()
        self.assertEqual(
            bc.main(["--mode", "check", "--use-config"], wiring=self.wiring()),
            bc.EXIT_CANNOT,
        )

    def test_record_status_write_failure_exits_2(self) -> None:
        with mock.patch.object(
            backup_schedule,
            "save_status",
            side_effect=backup_schedule.ScheduleError("disk full"),
        ):
            code = bc.main(
                ["--mode", "check", "--path", str(self.lib), "--record-status"],
                wiring=self.wiring(),
            )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("disk full", self.stderr.getvalue())

    def test_long_summary_line_is_truncated_cleanly(self) -> None:
        long_reason = "x" * 260
        runner = _make_tm_runner(latest_rc=1, latest_stderr=long_reason)
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)],
            wiring=self.wiring(run=runner),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        line = self.stdout.getvalue().strip()
        self.assertLessEqual(len(line), backup_schedule.STATUS_LINE_LIMIT)
        self.assertTrue(line.endswith("..."))


class ScheduleAndPlatformTest(CliTestBase):
    """Tests for ``install``, ``uninstall``, ``status``, platform guard, and Ctrl-C."""

    def test_install_status_and_uninstall_round_trip(self) -> None:
        with mock.patch.object(backup_schedule, "LIVE_FSTAB", None):
            code = bc.main(
                ["--mode", "install", "--path", str(self.lib), "--hour", "8"],
                wiring=self.wiring(),
            )
        self.assertEqual(code, bc.EXIT_OK)
        self.assertIn(backup_schedule.AGENT_LABEL, self.stderr.getvalue())

        code = bc.main(
            ["--mode", "check", "--use-config", "--record-status"],
            wiring=self.wiring(),
        )
        self.assertEqual(code, bc.EXIT_OK)

        self.stdout = io.StringIO()
        code = bc.main(["--mode", "status"], wiring=self.wiring())
        self.assertEqual(code, bc.EXIT_OK)
        self.assertIn("ok:", self.stdout.getvalue())

        self.stderr = io.StringIO()
        code = bc.main(["--mode", "uninstall", "--remove-config"], wiring=self.wiring())
        self.assertEqual(code, bc.EXIT_OK)
        self.assertFalse(self.config_path.exists())
        self.assertFalse(self.status_path.exists())

    def test_install_uninstall_and_status_error_paths(self) -> None:
        self.assertEqual(
            bc.main(["--mode", "install"], wiring=self.wiring()), bc.EXIT_CANNOT
        )
        self.assertEqual(
            bc.main(
                ["--mode", "install", "--path", str(self.lib)],
                wiring=self.wiring(
                    run=_make_tm_runner(runner_rc=1, runner_stderr="ERROR: not sealed")
                ),
            ),
            bc.EXIT_CANNOT,
        )
        self.assertEqual(
            bc.main(
                ["--mode", "uninstall"],
                wiring=self.wiring(launchctl=_make_launchctl(fail_on_verb="print")),
            ),
            bc.EXIT_CANNOT,
        )

        backup_schedule.save_config(
            self.config_path, backup_schedule.ScheduleConfig(paths=(self.lib,))
        )
        backup_schedule.save_status(
            self.status_path,
            backup_schedule.RecordedStatus("2026-12-13T07:30:00Z", 0, "ok: invented"),
        )
        self.stdout = io.StringIO()
        code = bc.main(
            ["--mode", "status"],
            wiring=self.wiring(
                run=_make_tm_runner(runner_rc=1, runner_stderr="ERROR: allowlist drift")
            ),
        )
        self.assertEqual(code, bc.EXIT_ATTENTION)
        self.assertIn("runner check failed", self.stdout.getvalue())

    def test_non_macos_exits_2_and_keyboard_interrupt_exits_130(self) -> None:
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)],
            wiring=self.wiring(platform="linux"),
        )
        self.assertEqual(code, bc.EXIT_CANNOT)
        self.assertIn("requires macOS", self.stderr.getvalue())

        def interrupting_run(
            _argv: list[str], _timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise KeyboardInterrupt

        self.stderr = io.StringIO()
        code = bc.main(
            ["--mode", "check", "--path", str(self.lib)],
            wiring=self.wiring(run=interrupting_run),
        )
        self.assertEqual(code, bc.EXIT_INTERRUPTED)
        self.assertIn("interrupted", self.stderr.getvalue())

    def test_real_wiring_returns_expected_defaults(self) -> None:
        real = bc.real_wiring()
        self.assertEqual(real.platform, sys.platform)
        self.assertEqual(real.config_path, backup_schedule.default_config_path())
        self.assertEqual(real.status_path, backup_schedule.default_status_path())
        self.assertEqual(real.runner_script, bc.RUNNER_SCRIPT)


if __name__ == "__main__":
    unittest.main()
