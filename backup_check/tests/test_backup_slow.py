"""``--mode status`` when asking the runner ran out of time: exit 75 only when alone."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule as sched  # noqa: E402 - import follows the bootstrap above
import launchd_agent  # noqa: E402 - backup_schedule puts utilities on sys.path
import test_backup_cli as cli  # noqa: E402 - import follows the bootstrap above


def _late(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """A locate still running at its bound."""
    raise subprocess.TimeoutExpired(argv, timeout)


def _late_inside(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """A locate whose own codesign ran out of time, by its exit code."""
    del timeout
    return subprocess.CompletedProcess(argv, launchd_agent.EXIT_TIMED_OUT, "", "")


class SlowRunnerTest(cli.CliTestBase):
    """The recorded check is judged beside a late runner check."""

    def record(self, code: int, line: str) -> None:
        """A configured job whose last check, just now, came to *code* and *line*."""
        sched.save_config(self.config_path, sched.ScheduleConfig((self.lib,)))
        taken = cli._NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
        sched.save_status(self.status_path, sched.RecordedStatus(taken, code, line))

    def status(self, run: sched.Runner) -> tuple[int, str]:
        """``--mode status`` over *run*: its exit code and stdout."""
        self.stdout.seek(0)
        self.stdout.truncate()
        code = bc.main(["--mode", "status"], wiring=self.wiring(run=run))
        return code, self.stdout.getvalue()

    def test_the_locate_bound_outlasts_a_slow_codesign(self) -> None:
        self.assertEqual(sched.LOCATE_TIMEOUT_SECONDS, 60.0)
        asked: list[list[str]] = []

        def run(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
            asked.append(argv)
            return _late(argv, timeout)

        with self.assertRaises(sched.RunnerTimeout):
            sched.locate_runner(self.root, self.root, self.root, run=run)
        # Room is left inside the one bound for the allowlist check after codesign.
        self.assertEqual(asked[0][-2:], ["--codesign-timeout", "50"])

    def test_a_late_runner_alone_exits_75(self) -> None:
        self.record(0, "ok: invented")
        for run in (_late, _late_inside):
            with self.subTest(run=run.__name__):
                self.assertEqual(self.status(run), (75, "runner check timed out\n"))

    def test_a_real_problem_beside_a_late_runner_keeps_its_code(self) -> None:
        self.assertEqual(self.status(_late)[0], 2)
        for code in (1, 2):
            with self.subTest(code=code):
                self.record(code, "attention: invented")
                told, line = self.status(_late)
                self.assertEqual(told, code)
                self.assertRegex(line, r"^attention: invented; finished \S+Z\n$")


if __name__ == "__main__":
    unittest.main()
