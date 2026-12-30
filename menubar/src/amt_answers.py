"""One probe's answer, and the answer a slow probe keeps from the last refresh.

A probe is one sibling tool's status command. One that ran past `COMMAND_TIMEOUT_S`, or
exited 75 because a timeout of its own is the only thing wrong, is slow: it said nothing
about the job. Slowness is known by those two signals alone, never by message text. A slow
probe keeps the last answer, good or bad, that the previous `state.json` holds, and an
entry carries two marks:

- `slow`: this refresh got no answer, so the verdict is an earlier one, or there is none;
- `answered_at`: when the answer shown was given, or null when there has never been one.

Any other exit is the tool's own answer. The sibling tools exit 2 for definite faults, a
missing output folder among them, so exit 2 is an error like any code but 0 and 1.

The last answer lives in the state file so that quitting or reinstalling the tray never
loses a known failure. Every verdict stays one that a tray built before these marks can
read: a job that never answered is `not_installed` with `installed` true. A state file
written before the marks held answers only, so what it says is taken as an answer given
when the file was generated, and so is an answer whose own time is damaged.

Entry point assumptions: imported after `amt_libs.install` has placed the shared libraries
on `sys.path`.
"""

from __future__ import annotations

import dataclasses
import json
import math
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

import amt_problems
import launchd_agent
from app_host import Host

#: How long one probe may run, in seconds. It outlasts the tools' own launchctl and
#: codesign limits (60 s each), so a tool usually reports its own slowness.
COMMAND_TIMEOUT_S: Final = 120.0
#: The summary of an entry whose probe is slow and has never answered.
WAITING_SUMMARY: Final = "Slow to answer; no answer yet"
#: The verdicts an installed job can have; any other in a state file is no answer.
_ANSWERS: Final = ("healthy", "attention", "error")
#: How the collector writes every time in the state file, always in UTC.
TIME_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Probe:
    """How one status command ended: finished, never started, or neither, which is slow."""

    done: subprocess.CompletedProcess[str] | None = None
    #: Why the command could not run, or None.
    failure: str | None = None


@dataclass(frozen=True)
class Answer:
    """What a job's entry says: its verdict and words, and the marks described above."""

    verdict: str
    summary: str
    reasons: tuple[str, ...] = ()
    slow: bool = False
    #: When a held answer was given; None for a new one, whose time is the refresh's own.
    answered_at: str | None = None
    #: What tells each of its failures from the next, where the tool knows (`amt_problems`).
    problems: tuple[amt_problems.Problem, ...] = ()
    #: Whether some check gave no answer, so a problem not named here may still stand.
    unchecked: bool = False
    #: The topics a tool names as not looked at: a problem whose cause starts with one may
    #: still stand.
    unchecked_topics: tuple[str, ...] = ()


#: The entry of a slow job with no earlier answer.
WAITING: Final = Answer("not_installed", WAITING_SUMMARY, slow=True)


def run_probe(host: Host, argv: list[str], *, cwd: Path, name: str) -> Probe:
    """Run one status command under `COMMAND_TIMEOUT_S`."""
    try:
        done = host.run(argv, cwd=cwd, timeout=COMMAND_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return Probe()
    except OSError as error:
        return Probe(failure=f"{name} could not run: {error}")
    return Probe() if done.returncode == launchd_agent.EXIT_TIMED_OUT else Probe(done)


def first_line(text: str) -> str:
    """Return the first non-empty stripped line of `text`, or an empty string."""
    lines = [stripped for raw in text.splitlines() if (stripped := raw.strip())]
    return lines[0] if lines else ""


def failed(message: str) -> Answer:
    """The answer of a probe that is itself broken: `message` as summary and reason."""
    return Answer("error", message, (message,), unchecked=True)


def status_object(done: subprocess.CompletedProcess[str]) -> dict[str, object] | None:
    """The JSON object a status tool printed, or None when it printed anything else."""
    try:
        parsed = json.loads(done.stdout)
    except (ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def judged(code: int, summary: str, reasons: tuple[str, ...]) -> Answer:
    """The answer of a status tool that exited `code`: healthy, attention, or error."""
    verdict = {0: "healthy", 1: "attention"}.get(code, "error")
    return Answer(verdict, summary or verdict, reasons)


def _strings(raw: object) -> tuple[str, ...]:
    """The strings in the list `raw`; none when it is not a list."""
    return tuple(
        item for item in (raw if isinstance(raw, list) else []) if isinstance(item, str)
    )


def from_object(code: int, parsed: Mapping[str, object]) -> Answer:
    """The answer of a tool that exited `code` and printed a status JSON object."""
    raw, summary = parsed.get("reasons"), parsed.get("summary")
    topics = parsed.get("unchecked")
    texts = [item.get("text") for item in amt_problems.dicts(raw)]
    return dataclasses.replace(
        judged(code, summary if isinstance(summary, str) else "", _strings(texts)),
        problems=amt_problems.from_reasons(raw) if code != 0 else (),
        # The tool's own list says what a late check left out. Only a tool that gives none
        # leaves the whole answer in doubt.
        unchecked=not isinstance(topics, list) and amt_problems.any_late(raw),
        unchecked_topics=_strings(topics),
    )


def from_line(done: subprocess.CompletedProcess[str], *, title: str) -> Answer:
    """The answer of a tool that printed no JSON object: its first line, and nothing checked."""
    line = first_line(done.stdout or done.stderr)
    if done.returncode == 0:
        return dataclasses.replace(judged(0, line or "Healthy", ()), unchecked=True)
    fallback = (
        f"{title} needs attention"
        if done.returncode == 1
        else f"{title} status exited {done.returncode}"
    )
    answer = judged(done.returncode, line or fallback, (line or fallback,))
    return dataclasses.replace(answer, unchecked=True)


def utc_iso(moment: datetime) -> str:
    """Format `moment` as a UTC ISO-8601 string (`YYYY-MM-DDTHH:MM:SSZ`)."""
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def unix_to_iso(value: object) -> str | None:
    """Convert a numeric Unix timestamp to UTC ISO-8601, or None when absent/invalid."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
        if not math.isfinite(seconds):
            return None
        return utc_iso(datetime.fromtimestamp(seconds, tz=timezone.utc))
    except (ValueError, OverflowError, OSError):
        return None


def is_written_time(value: object) -> bool:
    """Whether `value` is a time exactly as the collector writes one.

    Anything looser could be a time that the tray cannot read, and it refuses a whole file
    over one such time.
    """
    if not isinstance(value, str):
        return False
    try:
        return datetime.strptime(value, TIME_FORMAT).strftime(TIME_FORMAT) == value
    except ValueError:
        return False


class LastState:
    """The entries of the previous `state.json`, any part of which may be missing or damaged."""

    def __init__(self, document: Mapping[str, object] | None, supported: int) -> None:
        """Read `document`, or nothing when it is absent or not in format `supported`."""
        known = document is not None and document.get("format") == supported
        self._document: Mapping[str, object] = (
            document if known and document is not None else {}
        )

    def job(self, job_id: str) -> dict[str, object]:
        """The entry of the job `job_id`, or an empty dict."""
        jobs = self._document.get("jobs")
        for entry in jobs if isinstance(jobs, list) else []:
            if isinstance(entry, dict) and entry.get("id") == job_id:
                return entry
        return {}

    def runner(self) -> dict[str, object]:
        """The runner's entry, or an empty dict."""
        entry = self._document.get("runner")
        return entry if isinstance(entry, dict) else {}

    def answered_at(self, entry: Mapping[str, object]) -> str | None:
        """When `entry`'s answer was given, or None when it holds no answer."""
        generated_at = self._document.get("generated_at")
        # An entry without the mark is an older collector's, which wrote answers only. A
        # null mark says that there has never been an answer.
        when = entry.get("answered_at", generated_at)
        if entry.get("installed") is not True or when is None:
            return None
        # A damaged time must not be copied forward: every later file would carry it.
        for time in (when, generated_at):
            if is_written_time(time):
                return str(time)
        return None

    def held(self, job_id: str) -> Answer:
        """What a slow job shows: its last answer, or `WAITING` when there is none."""
        entry = self.job(job_id)
        answered_at = self.answered_at(entry)
        verdict = entry.get("verdict")
        if answered_at is None or verdict not in _ANSWERS:
            return WAITING
        summary, reasons = entry.get("summary"), entry.get("reasons")
        words = reasons if isinstance(reasons, list) else []
        return Answer(
            str(verdict),
            summary if isinstance(summary, str) and summary else str(verdict),
            tuple(reason for reason in words if isinstance(reason, str)),
            slow=True,
            answered_at=answered_at,
            problems=amt_problems.read(entry.get("problems")),
            unchecked=entry.get("unchecked") is True,
            unchecked_topics=_strings(entry.get("unchecked_topics")),
        )
