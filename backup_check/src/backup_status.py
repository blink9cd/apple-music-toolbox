"""`--mode status`: every problem of the scheduled backup check, as one line or as JSON.

Every check is made whatever the others found, so one fault never hides another, and what
could not be looked at is listed as unchecked. A tray that keeps acknowledged problems needs
both: a problem that is missing has recovered only when its topic was checked.

The exit code and the line follow `status_report`: "cannot judge" outranks "needs
attention", and a runner lookup that only ran late gives 75 when nothing else is wrong.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Final

import backup_problems
import backup_schedule
import status_report
from backup_problems import ATTENTION, CANNOT_JUDGE, Problem, problem

#: The tool's name in the JSON object.
JSON_TOOL: Final = "backup_check"
#: The topics only `--mode status` itself can tell about.
CONFIG: Final = "config"
RUNNER: Final = "runner"
SCHEDULE: Final = "schedule"
_LATE: Final = "runner check timed out"
#: The runner's own word on what to do, and what the JSON says in its place.
_INSTALL_COMMAND: Final = re.compile(r"\brun \S+ install( again)?$")
_INSTALL_PLAIN: Final = "reinstall the Runner from the Toolbox app"


@dataclass(frozen=True)
class StatusResult:
    """What status found: its line, its problems, and the topics it could not check."""

    line: str
    problems: tuple[Problem, ...] = ()
    unchecked: frozenset[str] = frozenset()
    #: Whether the runner lookup only ran out of time.
    late: bool = False

    def report(self) -> status_report.StatusReport:
        """This result as the shared library's report."""
        reasons = [status_report.Reason(p.kind, p.text) for p in self.problems]
        if self.late:
            late = status_report.Reason(CANNOT_JUDGE, _LATE, timed_out=True)
            reasons.append(late)
        return status_report.StatusReport(JSON_TOOL, (), tuple(reasons))

    @property
    def exit_code(self) -> int:
        """0, 1, 2, or 75, by `status_report`'s rule."""
        return self.report().exit_code


@dataclass(frozen=True)
class _Recorded:
    """What the last check left: its line, its problems, and what it could not check."""

    line: str
    problems: tuple[Problem, ...]
    unchecked: frozenset[str]


def _age_problem(age: timedelta, stamp: str, most: int) -> tuple[Problem, ...]:
    """The problem of a last check older than `most` days, named by that check."""
    if age <= timedelta(days=most):
        return ()
    text = f"last check, {stamp}, is {age.days}d old (max {most}d)"
    return (problem(CANNOT_JUDGE, SCHEDULE, text, f"last check {stamp}"),)


def _run_problems(
    recorded: backup_schedule.RecordedStatus, stamp: str
) -> tuple[Problem, ...]:
    """The failed run's problems, or one named by its time when it gave no reasons."""
    if recorded.exit_code == 0 or recorded.problems:
        return recorded.problems
    kind = CANNOT_JUDGE if recorded.exit_code == 2 else ATTENTION
    return (problem(kind, "run", recorded.line, stamp),)


def _read_recorded(status_path: Path, now: datetime, max_age_days: int) -> _Recorded:
    """The last check's record; one that is missing or damaged is a problem itself."""
    try:
        recorded = backup_schedule.load_status(status_path)
    except backup_schedule.ScheduleError as error:
        text = backup_schedule.single_line(f"status unavailable: {error}")
        found = problem(CANNOT_JUDGE, SCHEDULE, text)
        return _Recorded(text, (found,), frozenset(backup_problems.RUN_TOPICS))
    zoned = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now
    checked = backup_schedule.parse_timestamp(recorded.checked_at)
    stamp = f"{checked:%Y-%m-%dT%H:%M:%SZ}"
    old = _age_problem(max(timedelta(0), zoned - checked), stamp, max_age_days)
    line = recorded.line
    if old:
        line = old[0].text
    elif recorded.exit_code != 0:
        finished = f"; finished {stamp}"
        line = line[: backup_schedule.STATUS_LINE_LIMIT - len(finished)] + finished
    problems = (*old, *_run_problems(recorded, stamp))
    return _Recorded(line, problems, frozenset(recorded.unchecked))


def _line(runner: tuple[Problem, ...], last: _Recorded, late: bool) -> str:
    """The words of the first problem that decides the exit code, else that all is well."""
    problems = (*runner, *last.problems)
    if not problems:
        return _LATE if late else last.line
    kinds = {found.kind for found in problems}
    worst = CANNOT_JUDGE if CANNOT_JUDGE in kinds else ATTENTION
    decided = next(found for found in problems if found.kind == worst)
    return decided.text if decided in runner else last.line


def evaluate_status(
    *,
    config_path: Path,
    status_path: Path,
    now: datetime,
    check_runner: Callable[[], str | None],
) -> StatusResult:
    """Look at the config, the runner, and the last check, whatever each one finds.

    Without a config there is no telling how old a check may be, so the last one is then
    left unchecked, and so is the runner, which the config is installed with.
    """
    try:
        config = backup_schedule.load_config(config_path)
    except backup_schedule.ScheduleError as error:
        text = backup_schedule.single_line(f"config error: {error}")
        rest = frozenset({RUNNER, SCHEDULE, "run", *backup_problems.RUN_TOPICS})
        return StatusResult(text, (problem(CANNOT_JUDGE, CONFIG, text),), rest)
    runner: tuple[Problem, ...] = ()
    late = False
    try:
        if (fault := check_runner()) is not None:
            text = backup_schedule.single_line(f"runner check failed: {fault}")
            runner = (problem(ATTENTION, RUNNER, text),)
    except backup_schedule.RunnerTimeout:
        late = True
    last = _read_recorded(status_path, now, config.max_status_age_days)
    unchecked = last.unchecked | ({RUNNER} if late else set())
    line = _line(runner, last, late)
    return StatusResult(line, (*runner, *last.problems), unchecked, late)


def _plain(found: Problem) -> Problem:
    """`found` in words for a tray, which sends no one to a terminal; its cause as it is."""
    if found.text == backup_problems.FULL_DISK_ACCESS:
        return replace(found, text=backup_problems.FULL_DISK_ACCESS_PLAIN)
    return replace(found, text=_INSTALL_COMMAND.sub(_INSTALL_PLAIN, found.text))


def report_json(result: StatusResult) -> str:
    """`result` as one line of JSON, in the shared `status_report` shape."""
    result = replace(result, problems=tuple(map(_plain, result.problems)))
    made: dict[str, object] = json.loads(status_report.report_json(result.report()))
    if result.exit_code == 0:
        made["summary"] = result.line
    made["reasons"] = backup_problems.entries(result.problems) + (
        [{"kind": CANNOT_JUDGE, "text": _LATE, "timed_out": True}]
        if result.late
        else []
    )
    made["unchecked"] = sorted(result.unchecked)
    return json.dumps(made)
