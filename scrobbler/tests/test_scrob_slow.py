"""A status that only ran out of time exits 75; any real reason beside it decides instead.

A busy machine answers launchctl and codesign late, which says nothing about the
scrobbler. Each late check is marked, in both forms, and leaves the exit code and the
summary to a real reason when there is one.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_budget  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_status  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_status_json  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrobbler  # noqa: E402 - on sys.path once _scrob_fixtures is imported

#: What a strict check of a signed bundle needs on a busy machine; seconds at rest.
CODESIGN_USEFUL_S = 25.0


class SlowTest(unittest.TestCase):
    """A healthy install on a machine too busy to answer in time."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.install_app()
        self.kit.write_status()
        self.host = self.kit.host
        self.fields: dict[str, object] = {}
        self.limits: list[float] = []

    def slow_launchctl(self) -> None:
        """Make every launchctl call run out of time."""

        def hung(
            argv: Sequence[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            self._spend(argv, timeout)

        launchctl = dataclasses.replace(self.host.launchctl, run=hung)
        self.host = dataclasses.replace(self.host, launchctl=launchctl)

    def slow_codesign(self) -> None:
        """Make codesign run out of time."""

        def hung(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            self._spend(argv, timeout)

        self.host = dataclasses.replace(self.host, run=hung)

    def _spend(self, argv: Sequence[str], timeout: float) -> NoReturn:
        """Take the whole `timeout`, then end as a killed command does."""
        self.limits.append(timeout)
        self.kit.clock.sleep(timeout)
        # The app goes on writing its heartbeat while the check waits.
        self.kit.write_status(**self.fields)
        raise subprocess.TimeoutExpired(list(argv), timeout)

    def made(self) -> dict[str, object]:
        """The JSON form's object, its exit code checked against the text form's."""
        report = scrob_status.gather_status(self.host, self.kit.layout)
        made = scrob_status_json.report_json(report)
        first = scrob_status.format_lines(report)[0]
        self.assertIn(f"(exit {made['exit_code']})", first)
        return made

    def test_each_late_check_alone_exits_75_marked(self) -> None:
        cases = {"launchctl": self.slow_launchctl, "codesign": self.slow_codesign}
        for name, make_slow in cases.items():
            self.host = self.kit.host
            make_slow()
            with self.subTest(late=name):
                made = self.made()
                self.assertEqual((made["exit_code"], made["verdict"]), (75, _CANNOT))
                reason = {"kind": _CANNOT, "text": made["summary"], "timed_out": True}
                self.assertEqual(made["reasons"], [reason])
                self.assertIn(f"{name} ran out of time", str(made["summary"]))

    def test_a_real_fault_beside_a_late_codesign_decides(self) -> None:
        self.slow_codesign()
        self.fields = {"refused_count": 2}
        self.kit.refuse(2)
        made = self.made()
        self.assertEqual((made["exit_code"], made["verdict"]), (1, "needs attention"))
        self.assertIn("2 plays the store refused", str(made["summary"]))

    def test_a_codesign_that_cannot_run_beside_a_late_launchctl_is_2(self) -> None:
        self.slow_launchctl()
        self.kit.tools.missing.add("codesign")
        made = self.made()
        self.assertEqual(made["exit_code"], 2)
        self.assertIn("codesign could not run", str(made["summary"]))

    def test_plain_status_gives_each_call_a_minute(self) -> None:
        self.slow_launchctl()
        self.slow_codesign()
        self.assertEqual(self.made()["exit_code"], launchd_agent.EXIT_TIMED_OUT)
        self.assertEqual(self.limits, [60.0, 60.0])

    def test_a_session_check_keeps_its_short_total(self) -> None:
        self.slow_launchctl()
        self.slow_codesign()
        lines = scrob_status.session_lines(self.host, self.kit.layout)
        self.assertEqual(len(lines), 2)
        self.assertEqual(self.limits, [launchd_agent.SESSION_CALL_TIMEOUT_S, 10.0])

    def test_the_command_exits_75_and_json_keeps_to_its_budget(self) -> None:
        self.slow_launchctl()
        self.slow_codesign()
        self.assertEqual(scrobbler.main(["status"], host=self.host), 75)
        self.limits.clear()
        self.assertEqual(scrobbler.main(["status", "--json"], host=self.host), 75)
        # launchctl takes its share and no more, so codesign is always really asked.
        share = scrob_budget.BUDGETED_CALL_TIMEOUT_S
        self.assertEqual(self.limits, [share, scrob_status.JSON_BUDGET_S - share])
        self.assertGreaterEqual(self.limits[1], CODESIGN_USEFUL_S)
        last = self.kit.host.out.getvalue().splitlines()[-1]  # type: ignore[attr-defined]
        self.assertEqual(json.loads(last)["exit_code"], 75)
        self.assertLess(scrob_status.JSON_BUDGET_S, 60.0)

    def test_a_broken_signature_beside_a_hung_launchctl_exits_1(self) -> None:
        self.slow_launchctl()

        def broken(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(list(argv), 1, "", "")

        self.host = dataclasses.replace(self.host, run=broken)
        self.assertEqual(scrobbler.main(["status", "--json"], host=self.host), 1)
        last = self.kit.host.out.getvalue().splitlines()[-1]  # type: ignore[attr-defined]
        self.assertIn("fails codesign", json.loads(last)["summary"])


_CANNOT = scrob_status.CANNOT_JUDGE


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
