"""The problems a job's entry carries, each with what tells its failure from the next.

A tool's words move while nothing changes ("the heartbeat is 200 s old"), and stay the same
when something does (a backup check that fails again the next day). So a problem whose tool
knows better carries a `cause`: the same while the failure lasts, and another for the next
one. The tray acknowledges a problem by it. One that counts failures has `causes` too, one for
each of them: it returns only when one is added. A problem without one is known by its text, with
the ages the tray takes out of it.

An entry that needs attention and has no problems here is known by its `reasons`.

Entry point assumptions: imported with `src/` on `sys.path`; it needs no shared library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

#: The verdict of a job with a problem, by the tools' word for the kind of reason.
_KINDS: Final = {"needs attention": "attention", "cannot judge": "error"}
_VERDICTS: Final = tuple(_KINDS.values())


@dataclass(frozen=True)
class Problem:
    """One problem: its words, how bad it is, and what names its failure when known."""

    text: str
    verdict: str
    cause: str | None = None
    #: What names each failure it counts, when the tool lists them.
    causes: tuple[str, ...] = ()

    def entry(self) -> dict[str, object]:
        """This problem as it is written in the state file."""
        made: dict[str, object] = {"text": self.text, "verdict": self.verdict}
        if self.cause is not None:
            made["cause"] = self.cause
        if self.causes:
            made["causes"] = list(self.causes)
        return made


def _causes(raw: object) -> tuple[str, ...]:
    """The causes in the list `raw`; none when any of it is damaged, so none goes unseen."""
    listed = raw if isinstance(raw, list) else []
    return tuple(listed) if all(type(item) is str for item in listed) else ()


def _problem(item: dict[str, object], verdict: object) -> Problem | None:
    """The problem `item` words, or None when its text or `verdict` is damaged."""
    text, cause = item.get("text"), item.get("cause")
    if not isinstance(text, str) or verdict not in _VERDICTS:
        return None
    known = cause if isinstance(cause, str) else None
    return Problem(text, str(verdict), known, _causes(item.get("causes")))


def dicts(raw: object) -> list[dict[str, object]]:
    """The objects in the list `raw`; none when it is not a list."""
    return [
        item for item in (raw if isinstance(raw, list) else []) if type(item) is dict
    ]


def read(raw: object) -> tuple[Problem, ...]:
    """The problems an earlier state file's entry holds, without any that is damaged."""
    found = (_problem(item, item.get("verdict")) for item in dicts(raw))
    return tuple(problem for problem in found if problem is not None)


def from_reasons(raw: object) -> tuple[Problem, ...]:
    """The problems in a tool's `reasons`.

    A check that only ran out of time says nothing about the job, so it is none.
    """
    found = (
        _problem(item, _KINDS.get(str(item.get("kind"))))
        for item in dicts(raw)
        if item.get("timed_out") is not True
    )
    return tuple(problem for problem in found if problem is not None)


def any_late(raw: object) -> bool:
    """Whether any of a tool's `reasons` is a check that only ran out of time."""
    return any(item.get("timed_out") is True for item in dicts(raw))
