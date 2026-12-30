"""Tests for `play_count_baseline --mode status` in text and JSON formats.

All tests use temporary directories and injected runner checks. No test invokes real
``launchctl``, real ``runner.py``, or touches real user data.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

_HERE = Path(__file__).resolve().parent
_TOOL_ROOT = _HERE.parent
sys.path[:0] = [str(_HERE), str(_TOOL_ROOT), str(_TOOL_ROOT / "src")]

import baseline_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import baseline_status as status_mod  # noqa: E402 - import follows sys.path bootstrap
import baseline_submit as bs  # noqa: E402 - import follows sys.path bootstrap
import play_count_baseline as pcb  # noqa: E402 - import follows sys.path bootstrap

_NOW = 1793100000.0  # 2026-10-27T11:20:00Z
_DAY = 86400


def _late_runner() -> str | None:
    """A runner check that timed out."""
    raise sched.RunnerTimeout("runner locate timed out")


class BaselineStatusTest(unittest.TestCase):
    """`baseline_status.check_status` exit codes, text, JSON, causes, and topics."""

    def setUp(self) -> None:
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.home = self.root / "home"
        self.state_dir = bs.default_state_dir(self.home)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = sched.config_path(self.home)
        sched.save_config(
            self.config_path, sched.ScheduleConfig(hour=7, minute=15, max_age_days=7)
        )

    def _write_state(self, last_success_at: int) -> None:
        (self.state_dir / "state.json").write_text(
            json.dumps({"last_hash": "a" * 64, "last_success_at": last_success_at})
            + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def _add_pending(self, name: str = "1793100000000.json") -> Path:
        pending = self.state_dir / "pending"
        pending.mkdir(parents=True, exist_ok=True)
        path = pending / name
        path.write_text('{"tracks": []}\n', encoding="utf-8", newline="\n")
        return path

    def _check(
        self,
        *,
        now: float = _NOW,
        check_runner: Callable[[], str | None] = lambda: None,
    ) -> status_mod.StatusResult:
        return status_mod.check_status(
            config_path=self.config_path,
            state_dir=self.state_dir,
            now=now,
            check_runner=check_runner,
        )

    def _check_json(
        self,
        *,
        now: float = _NOW,
        check_runner: Callable[[], str | None] = lambda: None,
    ) -> Any:  # noqa: ANN401 - decoded JSON
        return self._check(now=now, check_runner=check_runner).as_json()

    def test_status_healthy_when_recent_and_no_pending(self) -> None:
        self._write_state(int(_NOW) - 2 * _DAY)
        result = self._check()
        self.assertEqual(result.exit_code, 0)
        self.assertLess(len(result.line), 200)
        self.assertNotIn("\n", result.line)
        self.assertNotIn(str(self.root), result.line)
        payload = self._check_json()
        self.assertEqual(payload["tool"], "play_count_baseline")
        self.assertEqual(payload["exit_code"], 0)
        self.assertEqual(payload["verdict"], "healthy")
        self.assertEqual(payload["reasons"], [])
        self.assertEqual(payload["unchecked"], [])

    def test_status_attention_on_pending_backlog_or_stale_snapshot(self) -> None:
        # Case 1: Recent state.json, but non-empty pending/ backlog.
        self._write_state(int(_NOW) - _DAY)
        pending_file = self._add_pending()
        res_pending = self._check()
        self.assertEqual(res_pending.exit_code, 1)
        data_pending = self._check_json()
        self.assertEqual(data_pending["tool"], "play_count_baseline")
        self.assertEqual(data_pending["exit_code"], 1)
        reasons = data_pending["reasons"]
        self.assertEqual(len(reasons), 1)
        self.assertEqual(reasons[0]["topic"], "pending")
        self.assertTrue(reasons[0]["cause"].startswith("pending:"))

        # Case 2: Clear pending, make last_success_at older than max_age_days (7d).
        pending_file.unlink()
        self._write_state(int(_NOW) - 9 * _DAY)
        res_stale = self._check()
        self.assertEqual(res_stale.exit_code, 1)
        data_stale = self._check_json()
        stale_reasons = data_stale["reasons"]
        self.assertEqual(len(stale_reasons), 1)
        self.assertEqual(stale_reasons[0]["topic"], "snapshot")
        self.assertTrue(stale_reasons[0]["cause"].startswith("snapshot: stale since "))

        # Cause stays stable as another day passes even though summary age updates.
        res_later = self._check(now=_NOW + _DAY)
        self.assertEqual(
            self._check_json(now=_NOW + _DAY)["reasons"][0]["cause"],
            stale_reasons[0]["cause"],
        )
        self.assertNotEqual(res_later.line, res_stale.line)

    def test_status_attention_on_runner_mismatch_and_plain_reinstall_text(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        fault = "not in allowlist; run runner.py install again"
        result = self._check(check_runner=lambda: fault)
        self.assertEqual(result.exit_code, 1)
        payload = self._check_json(check_runner=lambda: fault)
        (reason,) = payload["reasons"]
        self.assertEqual(reason["topic"], "runner")
        self.assertIn("reinstall the Runner from the Toolbox app", reason["text"])
        self.assertIn("run runner.py install again", result.line)

    def test_status_runner_missing_exe_does_not_leak_path(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        missing_exe = self.root / "secret_user_dir" / "Runner"

        def locate_missing(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del timeout
            return subprocess.CompletedProcess(argv, 0, f"{missing_exe}\n", "")

        check = status_mod.runner_check(
            self.root / "runner.py",
            Path("/opt/toolbox/python"),
            Path("/opt/toolbox/play_count_baseline.py"),
            locate_missing,
        )
        result = self._check(check_runner=check)
        self.assertEqual(result.exit_code, 1)
        self.assertNotIn(str(self.root), result.line)
        self.assertNotIn("secret_user_dir", result.line)
        payload = self._check_json(check_runner=check)
        (reason,) = payload["reasons"]
        self.assertEqual(reason["topic"], "runner")
        self.assertEqual(
            reason["cause"],
            "runner: runner check failed: located runner executable does not exist",
        )
        self.assertNotIn("secret_user_dir", reason["text"])

    def test_status_handles_deeply_nested_state_json(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        real_loads = json.loads

        def fail_on_state(text: str) -> object:
            if "last_success_at" in text:
                raise RecursionError("deep")
            return real_loads(text)

        with mock.patch.object(status_mod.json, "loads", side_effect=fail_on_state):
            result = self._check()
        self.assertEqual(result.exit_code, 1)

    def test_status_cannot_judge_when_not_installed_or_bad_config(self) -> None:
        self.config_path.unlink()
        missing = self._check()
        self.assertEqual(missing.exit_code, 2)
        payload = self._check_json()
        self.assertEqual(payload["reasons"][0]["topic"], "config")
        self.assertEqual(payload["unchecked"], ["pending", "runner", "snapshot"])

        self.config_path.write_text("{corrupt", encoding="utf-8", newline="\n")
        corrupt = self._check()
        self.assertEqual(corrupt.exit_code, 2)

    def test_status_attention_on_out_of_range_last_success_at(self) -> None:
        self._write_state(10**20)
        result = self._check()
        self.assertEqual(result.exit_code, 1)
        payload = self._check_json()
        (reason,) = payload["reasons"]
        self.assertEqual(reason["topic"], "snapshot")
        self.assertEqual(reason["cause"], "snapshot: state file is invalid")

    def test_status_exit_75_on_runner_timeout_only(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        result = self._check(check_runner=_late_runner)
        self.assertEqual(result.exit_code, 75)
        payload = self._check_json(check_runner=_late_runner)
        self.assertEqual(payload["exit_code"], 75)
        self.assertEqual(payload["unchecked"], ["runner"])
        self.assertTrue(payload["reasons"][0]["timed_out"])

        # With a real pending backlog, exit 1 outranks timeout 75.
        self._add_pending()
        both = self._check(check_runner=_late_runner)
        self.assertEqual(both.exit_code, 1)
        self.assertEqual(both.as_json()["unchecked"], ["runner"])

    def test_cli_status_text_and_json_modes(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        runner_exe = self.root / "Runner"
        runner_exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")

        def locate_ok(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del timeout
            return subprocess.CompletedProcess(argv, 0, f"{runner_exe}\n", "")

        out_text, err_text = io.StringIO(), io.StringIO()
        wiring_text = pcb.Wiring(
            run=locate_ok,
            now=lambda: _NOW,
            stderr=err_text,
            stdout=out_text,
            platform="darwin",
            home=self.home,
            runner_script=self.root / "runner.py",
            python_exe=self.root / "python",
            script_path=self.root / "play_count_baseline.py",
        )
        with contextlib.redirect_stdout(out_text), contextlib.redirect_stderr(err_text):
            code_text = pcb.main(["--mode", "status"], wiring=wiring_text)

        out_json, err_json = io.StringIO(), io.StringIO()
        wiring_json = pcb.Wiring(
            run=locate_ok,
            now=lambda: _NOW,
            stderr=err_json,
            stdout=out_json,
            platform="darwin",
            home=self.home,
            runner_script=self.root / "runner.py",
            python_exe=self.root / "python",
            script_path=self.root / "play_count_baseline.py",
        )
        with contextlib.redirect_stdout(out_json), contextlib.redirect_stderr(err_json):
            code_json = pcb.main(
                ["--mode", "status", "--format", "json"], wiring=wiring_json
            )

        self.assertEqual(code_text, 0)
        self.assertEqual(code_json, 0)
        parsed = json.loads(out_json.getvalue())
        self.assertEqual(parsed["tool"], "play_count_baseline")
        self.assertEqual(parsed["exit_code"], 0)
        self.assertEqual(out_text.getvalue(), f"{parsed['summary']}\n")

    def test_runner_check_reraises_runner_timeout(self) -> None:
        def timeout_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(argv, timeout)

        check = status_mod.runner_check(
            self.root / "runner.py",
            Path("/opt/toolbox/python"),
            Path("/opt/toolbox/play_count_baseline.py"),
            timeout_run,
        )
        with self.assertRaises(sched.RunnerTimeout):
            check()

    def test_status_snapshot_missing_non_dict_or_bad_timestamp_type(self) -> None:
        # No state.json yet.
        res_missing = self._check()
        self.assertEqual(res_missing.exit_code, 1)
        self.assertEqual(
            self._check_json()["reasons"][0]["cause"],
            "snapshot: no baseline submitted yet",
        )

        # Valid JSON, not an object.
        (self.state_dir / "state.json").write_text(
            "[]\n", encoding="utf-8", newline="\n"
        )
        res_list = self._check()
        self.assertEqual(res_list.exit_code, 1)
        self.assertEqual(
            self._check_json()["reasons"][0]["cause"],
            "snapshot: state file is invalid",
        )

        # Missing or boolean last_success_at.
        for payload in ({"last_hash": "a" * 64}, {"last_success_at": True}):
            (self.state_dir / "state.json").write_text(
                json.dumps(payload) + "\n", encoding="utf-8", newline="\n"
            )
            res_bad = self._check()
            self.assertEqual(res_bad.exit_code, 1)
            self.assertEqual(
                self._check_json()["reasons"][0]["cause"],
                "snapshot: state file missing last_success_at",
            )

    def test_status_pending_errors_mark_pending_unchecked(self) -> None:
        self._write_state(int(_NOW) - _DAY)
        pending = self.state_dir / "pending"

        # 1) pending is a regular file, not a directory.
        pending.write_text("not a dir\n", encoding="utf-8", newline="\n")
        res_file = self._check()
        self.assertEqual(res_file.exit_code, 2)
        self.assertIn("pending", res_file.unchecked)
        pending.unlink()

        # 2) open_pending_session raises PendingDirError.
        with mock.patch.object(
            status_mod.baseline_pending,
            "open_pending_session",
            side_effect=status_mod.baseline_pending.PendingDirError("access denied"),
        ):
            res_lstat = self._check()
        self.assertEqual(res_lstat.exit_code, 2)
        self.assertIn("pending", res_lstat.unchecked)

        # 3) list_json_names raises OSError.
        pending.mkdir()
        with mock.patch.object(
            status_mod.baseline_pending.PendingSession,
            "list_json_names",
            side_effect=PermissionError("cannot read dir"),
        ):
            res_glob = self._check()
        self.assertEqual(res_glob.exit_code, 2)
        self.assertIn("pending", res_glob.unchecked)

    def test_status_handles_huge_last_success_at_without_overflow(self) -> None:
        self._write_state(10**400)
        res = self._check()
        self.assertEqual(res.exit_code, 1)
        self.assertEqual(
            self._check_json()["reasons"][0]["cause"],
            "snapshot: state file is invalid",
        )

    def test_status_handles_permission_error_on_state_file(self) -> None:
        state_path = self.state_dir / "state.json"
        real_exists = Path.exists
        real_read = status_mod.atomic_write.read_bytes_nofollow

        def deny_state_exists(path_self: Path) -> bool:
            if path_self == state_path:
                raise PermissionError("access denied")
            return real_exists(path_self)

        def deny_state_read(path: Path, *, max_bytes: int) -> object:
            if path == state_path:
                raise PermissionError("access denied")
            return real_read(path, max_bytes=max_bytes)

        with (
            mock.patch.object(Path, "exists", deny_state_exists),
            mock.patch.object(
                status_mod.atomic_write,
                "read_bytes_nofollow",
                side_effect=deny_state_read,
            ),
        ):
            res = self._check()
        self.assertEqual(res.exit_code, 1)
        (problem,) = res.problems
        self.assertEqual(problem.topic, "snapshot")
        self.assertEqual(problem.cause, "snapshot: state file is unreadable or invalid")


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
