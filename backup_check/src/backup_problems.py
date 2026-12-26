"""What a backup check found wrong, each problem with what names its failure.

A failed check used to be known only by its time, so an unchanged fault read as a new one
every day. Each problem now has a cause: a topic, a colon, and the fault, the same from one
daily run to the next while nothing changed. A problem that counts files or folders has
`causes` too, one for each of them, since a count stays the same when one takes another's
place. A check that could not look at something names the topic as unchecked, so a problem
that is missing for that reason is not taken as over.

`Findings` gathers them during a run; `backup_schedule` keeps them in `status.json`, and
`backup_status` reports them. Every text is a count or a tool's own words, and every one of
the `causes` a digest of a path, never a file name.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Final

#: How bad a problem is, in the words every status command here uses.
ATTENTION: Final = "needs attention"
CANNOT_JUDGE: Final = "cannot judge"
_KINDS: Final = (ATTENTION, CANNOT_JUDGE)

#: The topics of a check.
FOLDERS: Final = "folders"
LINKED: Final = "linked folders"
SCAN: Final = "scan"
UNREADABLE: Final = "unreadable"
OFFLOADED: Final = "offloaded"
EXCLUDED: Final = "excluded"
DESTINATION: Final = "destination"
LATEST: Final = "latest backup"
#: What a check never reaches when a watched folder is not one.
AFTER_FOLDERS: Final = (SCAN, UNREADABLE, OFFLOADED, EXCLUDED, DESTINATION, LATEST)
#: Every topic only a check can tell about.
RUN_TOPICS: Final = (FOLDERS, LINKED, *AFTER_FOLDERS)
#: The most causes one problem lists; more than that go by their count.
MOST_CAUSES: Final = 500
#: What a check says when `tmutil` may not read the last backup's date, and what
#: `--mode status --format json` says in its place: a tray sends no one to a terminal.
FULL_DISK_ACCESS: Final = (
    "tmutil latestbackup requires Full Disk Access "
    "(grant Full Disk Access to your terminal or Apple Music Toolbox Runner.app, "
    "or pass --max-backup-age-days 0)"
)
FULL_DISK_ACCESS_PLAIN: Final = (
    "the last backup's date cannot be read: allow Apple Music Toolbox Runner in System "
    "Settings, Privacy & Security, Full Disk Access"
)


@dataclass(frozen=True)
class Problem:
    """One thing wrong: how bad, its words, and what names its failure."""

    kind: str
    text: str
    cause: str
    #: For a problem that counts files or folders, what names each one; empty for any other
    #: problem, and for more than `MOST_CAUSES`.
    causes: tuple[str, ...] = ()


def problem(kind: str, topic: str, text: str, fault: str | None = None) -> Problem:
    """A problem of `topic`, named by `fault`, or by `text` when that never moves."""
    return Problem(kind, text, f"{topic}: {text if fault is None else fault}")


@dataclass
class Findings:
    """The problems of one check so far, and the topics it could not look at."""

    problems: list[Problem] = field(default_factory=list)
    unchecked: set[str] = field(default_factory=set)

    def attention(self, topic: str, text: str, fault: str | None = None) -> None:
        """Add a problem a person should act on."""
        self.problems.append(problem(ATTENTION, topic, text, fault))

    def cannot(self, topic: str, text: str, *also: str) -> None:
        """Add a problem that kept `topic`, and the topics `also`, from being checked."""
        self.problems.append(problem(CANNOT_JUDGE, topic, text))
        self.unchecked.update((topic, *also))

    def counted(
        self, kind: str, topic: str, text: str, ids: Iterable[str], *also: str
    ) -> None:
        """Add a problem that counts what `ids` names, and the topics `also` it hid.

        `topic` itself was looked at in full, so whatever it no longer counts is over.
        """
        named = tuple(sorted(set(ids)))
        causes = named if len(named) <= MOST_CAUSES else ()
        self.problems.append(replace(problem(kind, topic, text), causes=causes))
        self.unchecked.update(also)

    def texts(self, kind: str) -> list[str]:
        """The words of the problems of `kind`, in the order found."""
        return [found.text for found in self.problems if found.kind == kind]


def _entry(found: Problem) -> dict[str, object]:
    """`found` as a JSON object, its `causes` only when it has any."""
    made: dict[str, object] = {
        "kind": found.kind,
        "text": found.text,
        "cause": found.cause,
    }
    return made | ({"causes": list(found.causes)} if found.causes else {})


def entries(problems: Iterable[Problem]) -> list[dict[str, object]]:
    """`problems` as JSON objects, one for each cause."""
    return [_entry(found) for found in {p.cause: p for p in problems}.values()]


def read(raw: object) -> tuple[Problem, ...]:
    """The problems `entries` wrote, or none at all when any part of `raw` is damaged."""
    found: list[Problem] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            return ()
        kind, text, cause = (item.get(key) for key in ("kind", "text", "cause"))
        if kind not in _KINDS or not isinstance(text, str) or not text:
            return ()
        if not isinstance(cause, str) or not cause:
            return ()
        # Absent in a file from a check that knew the count alone.
        causes = item.get("causes", [])
        if not isinstance(causes, list) or not all(type(c) is str for c in causes):
            return ()
        found.append(Problem(str(kind), text, cause, tuple(causes)))
    return tuple(found)
