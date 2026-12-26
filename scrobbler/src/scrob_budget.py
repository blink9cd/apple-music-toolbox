"""The time a status check may take: one budget over every call, and a session's own limit.

`Budget` holds what remains of a time budget, and `budgeted` clamps a host's launchctl and
tool calls to it, and a launchctl call to `BUDGETED_CALL_TIMEOUT_S` as well, so one that
hangs leaves codesign its time; a call the budget no longer covers is not started.
`session_host` gives each launchctl call the short session limit.

Entry point assumptions: imported by the scrobbler's modules, with `src/` and the shared
libraries on `sys.path`.
"""

from __future__ import annotations

import dataclasses
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

import launchd_agent
from scrob_host import Host
from swgate_model import RunFn

#: The most one launchctl call may take of any budget. launchd_agent's own limit is longer
#: than a whole budget, so without this a hung call would leave codesign unasked, and a
#: broken signature would read as a slow one.
BUDGETED_CALL_TIMEOUT_S: Final = 10.0


class Budget:
    """What remains of a time budget, read from a monotonic `clock`; None is unbounded."""

    def __init__(self, clock: Callable[[], float], budget_s: float | None) -> None:
        """Fix the deadline now, `budget_s` from the clock's reading."""
        self.clock = clock
        self.deadline = None if budget_s is None else clock() + budget_s

    def timeout(self, limit: float) -> float:
        """`limit`, clamped to what remains; zero or less once the budget is spent."""
        if self.deadline is None:
            return limit
        return min(limit, self.deadline - self.clock())

    def clamp_launchctl(self, run: launchd_agent.RunCmd) -> launchd_agent.RunCmd:
        """The launchctl runner with each call's timeout clamped."""

        def clamped(
            argv: Sequence[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return run(argv, self._remaining(argv, timeout))

        return clamped

    def clamp(self, run: RunFn) -> RunFn:
        """The tool runner with each call's timeout clamped."""

        def clamped(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return run(argv, cwd=cwd, timeout=self._remaining(argv, timeout))

        return clamped

    def _remaining(self, argv: Sequence[str], timeout: float) -> float:
        """What a call may take; TimeoutExpired, the call not started, when nothing is left."""
        remaining = self.timeout(timeout)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(list(argv), 0)
        return remaining


def budgeted(host: Host, budget: Budget) -> Host:
    """`host` with its launchctl and tool calls clamped to `budget`.

    A launchctl call takes no more than its share, too. An unbounded budget changes nothing.
    """
    launchctl = dataclasses.replace(
        host.launchctl, run=budget.clamp_launchctl(host.launchctl.run)
    )
    if budget.deadline is not None:
        launchctl = launchd_agent.capped(launchctl, BUDGETED_CALL_TIMEOUT_S)
    return dataclasses.replace(host, launchctl=launchctl, run=budget.clamp(host.run))


def session_host(host: Host) -> Host:
    """`host` for a session check: no launchctl call may take the whole session budget."""
    limit = launchd_agent.SESSION_CALL_TIMEOUT_S
    return dataclasses.replace(
        host, launchctl=launchd_agent.capped(host.launchctl, limit)
    )
