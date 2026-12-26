"""The session check's short limit on its launchctl call, and how a missed one reads.

A hung launchctl must not spend the whole `SESSION_BUDGET_S`, or codesign is never asked;
and an agent nobody got an answer about was not checked, which is not a fault.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_status  # noqa: E402 - on sys.path once _scrob_fixtures is imported

_NOT_CHECKED = "the agent was not checked: launchctl ran out of time"


class SessionLimitTest(unittest.TestCase):
    """A healthy install whose launchctl never answers."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.install_app()
        self.kit.write_status()
        self.limits: list[float] = []

        def hung(
            argv: Sequence[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            self.limits.append(timeout)
            self.kit.clock.sleep(timeout)
            raise subprocess.TimeoutExpired(list(argv), timeout)

        launchctl = dataclasses.replace(self.kit.host.launchctl, run=hung)
        self.host = dataclasses.replace(self.kit.host, launchctl=launchctl)

    def test_a_hung_call_ends_at_the_short_limit_and_codesign_still_runs(self) -> None:
        lines = scrob_status.session_lines(self.host, self.kit.layout)
        self.assertEqual(self.limits, [launchd_agent.SESSION_CALL_TIMEOUT_S])
        self.assertEqual(len(lines), 1)
        self.assertIn(f"cannot judge -- {_NOT_CHECKED}", lines[0])
        self.assertEqual(len(self.kit.tools.calls), 1)

    def test_status_itself_keeps_the_full_limit(self) -> None:
        report = scrob_status.gather_status(self.host, self.kit.layout)
        self.assertEqual(self.limits, [launchd_agent.LAUNCHCTL_TIMEOUT_S])
        self.assertEqual([reason.text for reason in report.reasons], [_NOT_CHECKED])


if __name__ == "__main__":
    unittest.main()
