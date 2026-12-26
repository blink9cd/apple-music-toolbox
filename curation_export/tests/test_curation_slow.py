"""``--mode status`` when asking the runner ran out of time: exit 75 only when alone."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import curation_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import launchd_agent  # noqa: E402 - curation_schedule puts utilities on sys.path
import test_curation_cli as cli  # noqa: E402 - import follows sys.path bootstrap


def _late(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """A locate still running at its bound."""
    raise subprocess.TimeoutExpired(argv, timeout)


def _late_inside(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """A locate whose own codesign ran out of time, by its exit code."""
    del timeout
    return subprocess.CompletedProcess(argv, launchd_agent.EXIT_TIMED_OUT, "", "")


class SlowRunnerTest(cli.CliCase):
    """The rest of status is judged beside a late runner check."""

    def configure(self) -> None:
        """Point the schedule at the snapshot folder."""
        sched.save_config(self.config_path, sched.ScheduleConfig(self.out_dir))

    def status(self, run: sched.Runner) -> tuple[int, str]:
        """``--mode status`` over *run*: its exit code and stdout."""
        code, out, _err, _calls = self.run_cli(["--mode", "status"], runner_fn=run)
        return code, out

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
        self.configure()
        code, _o, err, _calls = self.run_cli(
            ["--mode", "export", "--output-dir", str(self.out_dir)]
        )
        self.assertEqual(code, 0, err)
        for run in (_late, _late_inside):
            with self.subTest(run=run.__name__):
                self.assertEqual(self.status(run), (75, "runner check timed out\n"))

    def test_a_real_problem_beside_a_late_runner_keeps_its_code(self) -> None:
        self.assertEqual(self.status(_late)[0], 2)
        self.configure()
        self.assertEqual(self.status(_late), (1, "no snapshots found\n"))


if __name__ == "__main__":
    unittest.main()
