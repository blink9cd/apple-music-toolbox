"""`--mode status`: every problem of the scheduled curation export, as one line or as JSON.

Every check is made whatever the others found, so one fault never hides another. Each problem
has a cause: a topic, a colon, and the fault, which stays the same while the fault lasts,
though its words may hold an age. The topics that could not be looked at are listed as
unchecked, so a problem that is missing for that reason is not taken as over. The Apple Music
Toolbox tray keeps what the user acknowledged by both.

The exit code and the line follow `status_report`: "cannot judge" outranks "needs
attention", and a runner lookup that only ran late gives 75 when nothing else is wrong.
"""

from __future__ import annotations

import json
import re
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Final

import atomic_write
import curation_schedule
import curation_store
import status_report
from status_report import CANNOT_JUDGE, NEEDS_ATTENTION

#: The tool's name in the JSON object.
JSON_TOOL: Final = "curation_export"
#: The topics, each the first word of its causes.
CONFIG: Final = "config"
FOLDER: Final = "folder"
RUNNER: Final = "runner"
SNAPSHOT: Final = "snapshot"
_LATE: Final = "runner check timed out"
#: The runner's own word on what to do, and what the JSON says in its place.
_INSTALL_COMMAND: Final = re.compile(r"\brun \S+ install( again)?$")
_INSTALL_PLAIN: Final = "reinstall the Runner from the Toolbox app"


@dataclass(frozen=True)
class Problem:
    """One thing wrong: how bad, its words, and what names its failure."""

    kind: str
    text: str
    cause: str


@dataclass(frozen=True)
class StatusResult:
    """What status found: its problems, the topics left unchecked, and the healthy line."""

    problems: tuple[Problem, ...]
    unchecked: frozenset[str] = frozenset()
    #: Whether the runner lookup only ran out of time.
    late: bool = False
    healthy: str = ""

    def as_json(self) -> dict[str, object]:
        """The shared `status_report` JSON object, without rows.

        A tray shows it, and sends no one to a terminal, so a text that names a command is
        told in plain words; its cause is as it was.
        """
        plain = tuple(
            replace(p, text=_INSTALL_COMMAND.sub(_INSTALL_PLAIN, p.text))
            for p in self.problems
        )
        return replace(self, problems=plain)._object()

    def _object(self) -> dict[str, object]:
        """That object, with every problem in its own words."""
        reasons = [status_report.Reason(p.kind, p.text) for p in self.problems]
        listed: list[dict[str, object]] = [asdict(p) for p in self.problems]
        if self.late:
            reasons.append(status_report.Reason(CANNOT_JUDGE, _LATE, timed_out=True))
            listed.append({"kind": CANNOT_JUDGE, "text": _LATE, "timed_out": True})
        report = status_report.StatusReport(JSON_TOOL, (), tuple(reasons))
        made: dict[str, object] = json.loads(status_report.report_json(report))
        if not reasons:
            made["summary"] = self.healthy
        return made | {"reasons": listed, "unchecked": sorted(self.unchecked)}

    @property
    def exit_code(self) -> int:
        """0, 1, 2, or 75, by `status_report`'s rule."""
        code = self._object()["exit_code"]
        assert isinstance(code, int)
        return code

    @property
    def line(self) -> str:
        """The words of the first problem that decides the exit code, or that all is well."""
        return str(self._object()["summary"])


def _problem(kind: str, topic: str, text: str, fault: str | None = None) -> Problem:
    """A problem of `topic`, named by `fault`, or by `text` when that never moves."""
    shown = curation_schedule.single_line(text)
    return Problem(kind, shown, f"{topic}: {shown if fault is None else fault}")


def runner_check(
    runner_script: Path,
    python_exe: Path,
    script_path: Path,
    run: curation_schedule.Runner,
) -> Callable[[], str | None]:
    """A check of the installed runner: why it is wrong, None, or `RunnerTimeout`."""

    def check() -> str | None:
        try:
            curation_schedule.locate_runner(
                runner_script, python_exe, script_path, run=run
            )
        except curation_schedule.RunnerTimeout:
            raise
        except curation_schedule.ScheduleError as error:
            return str(error)
        return None

    return check


def _folder_fault(folder: Path) -> str | None:
    """Why the output folder cannot be used, or None."""
    try:
        info = folder.lstat()
    except OSError:
        return "output directory is missing"
    if atomic_write.is_link_like(
        info.st_mode, getattr(info, "st_file_attributes", 0) or 0
    ):
        return "output directory is a symbolic link"
    return None if stat.S_ISDIR(info.st_mode) else "output directory is missing"


def _is_valid(path: Path) -> bool | None:
    """Whether the snapshot at `path` is one, or None when it cannot be read.

    Read without following a symbolic link.
    """
    limit = curation_store.SNAPSHOT_MAX_BYTES
    try:
        raw = atomic_write.read_bytes_nofollow(path, max_bytes=limit).data
    except OSError:
        return None
    return curation_store.validate_snapshot_bytes(raw)


def _snapshot_result(
    config: curation_schedule.ScheduleConfig, today: date
) -> StatusResult:
    """What the newest snapshot says of the export."""
    try:
        latest = curation_store.latest_snapshot(config.output_dir)
    except curation_store.StoreError:
        found = _problem(CANNOT_JUDGE, SNAPSHOT, "cannot scan snapshots")
        return StatusResult((found,), frozenset({SNAPSHOT}))
    if latest is None:
        return StatusResult(
            (_problem(NEEDS_ATTENTION, SNAPSHOT, "no snapshots found"),)
        )
    taken = latest.snapshot_date.isoformat()
    valid = _is_valid(latest.path)
    if not valid:
        fault = "is unreadable or symlinked" if valid is None else "failed validation"
        text = f"latest snapshot {taken} {fault}"
        return StatusResult((_problem(NEEDS_ATTENTION, SNAPSHOT, text),))
    age, most = max(0, (today - latest.snapshot_date).days), config.max_age_days
    if age > most:
        text = f"latest snapshot {taken} is {age}d old (max {most}d)"
        # Its own date, not its age: a day older is no new problem.
        stale = _problem(NEEDS_ATTENTION, SNAPSHOT, text, f"stale since {taken}")
        return StatusResult((stale,))
    return StatusResult(
        (), healthy=f"ok: latest snapshot {taken} ({age}d old, max {most}d)"
    )


def evaluate_status(
    *,
    config_path: Path,
    today: date,
    check_runner: Callable[[], str | None],
) -> StatusResult:
    """Look at the config, the folder, the runner, and the snapshots, whatever each finds.

    Without a config nothing else can be looked for, and without a folder no snapshot can.
    """
    try:
        config = curation_schedule.load_config(config_path)
    except curation_schedule.ScheduleError as error:
        found = _problem(CANNOT_JUDGE, CONFIG, f"config error: {error}")
        return StatusResult((found,), frozenset({FOLDER, RUNNER, SNAPSHOT}))
    fault = _folder_fault(config.output_dir)
    if fault is None:
        rest = _snapshot_result(config, today)
    else:
        found = _problem(CANNOT_JUDGE, FOLDER, fault)
        rest = StatusResult((found,), frozenset({SNAPSHOT}))
    runner: tuple[Problem, ...] = ()
    unchecked, late = rest.unchecked, False
    try:
        if (why := check_runner()) is not None:
            text = f"runner check failed: {why}"
            runner = (_problem(NEEDS_ATTENTION, RUNNER, text),)
    except curation_schedule.RunnerTimeout:
        unchecked, late = unchecked | {RUNNER}, True
    return StatusResult((*runner, *rest.problems), unchecked, late, rest.healthy)
