"""Set refused records aside, put them back, or retry them: `set-aside`, `put-back`, `retry`.

A record the store refused stays in the refused folder, where the app counts it, until
someone acts. Setting one aside moves it, with the findings beside it, to a sibling folder
nothing counts; retrying moves a regular record back into the queue without overwriting
any queued file and removes its old findings sidecar. Nothing in the target is overwritten.

The app needs no lock for this. Its instance lock is held for as long as it runs, so it
cannot be waited for, and the app only ever renames a whole record into the refused folder
or lists the folder. Two moves by this module take turns through a lock on the folders
themselves, so a free name one of them found is still free when it is used.

For set-aside and put-back, the record moves before its findings. Stopped between the two,
a move leaves the record where it was asked to go and its findings behind; the next move,
either way, brings the findings to their record.

Entry point assumptions: imported by `scrobbler.py` and `scrob_status`, with `src/` on
`sys.path`.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import sys
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

if sys.platform == "win32":
    # The folders are locked with flock; this arm lets a win32 type-check treat the
    # module below as unreachable.
    raise ImportError("the scrobbler needs macOS")  # pragma: only-on win32

import fcntl

#: What a record's file name ends with, and its findings file's.
RECORD_SUFFIX: Final = ".json"
FINDINGS_SUFFIX: Final = ".why.json"
#: What a record that is not there, or is a folder, is reported with.
NO_RECORD: Final = "no such record"
#: The most refusals told apart by their own times: the newest ones.
MOST_REFUSALS: Final = 500
_PRIVATE_DIR_MODE: Final = 0o700
_OPEN_DIR: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
#: How long a move waits for another one: far longer than any takes.
_LOCK_POLL_S: Final = 0.2
_LOCK_POLLS: Final = 50


class BadEntry(ValueError):
    """A name that no record has."""


class MoveInProgress(Exception):
    """Another move held the folders for the whole wait."""


@dataclass(frozen=True)
class Moved:
    """What one move did: the names moved, then each that was not, with why."""

    moved: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


def is_record_name(name: str) -> bool:
    """Whether `name` is one the app counts as a record's: `QueueStore.isRecordName`."""
    return (
        name.endswith(RECORD_SUFFIX)
        and not name.endswith(FINDINGS_SUFFIX)
        and not name.startswith(".")
    )


def records(folder: Path) -> tuple[str, ...]:
    """The records directly inside `folder`, in name order; none when it is absent.

    A link with a record's name is listed, since the app counts it; a folder is not.
    """
    try:
        with os.scandir(folder) as entries:
            names = [
                entry.name
                for entry in entries
                if is_record_name(entry.name)
                and not entry.is_dir(follow_symlinks=False)
            ]
    except FileNotFoundError:
        return ()
    return tuple(sorted(names))


def refusals(*folders: Path) -> tuple[tuple[int, ...], bool]:
    """When each refusal in `folders` was written, and whether every folder was read.

    The times are in nanoseconds, the newest first, and at most `MOST_REFUSALS`. The app
    writes a record's findings as it refuses it, and a move keeps their time, so over both
    folders no move changes the answer. An absent folder holds none.
    """
    times: set[int] = set()
    whole = True
    for folder in folders:
        if not os.path.lexists(folder):
            continue
        # A folder that cannot be listed says nothing of the other one.
        try:
            with os.scandir(folder) as entries:
                times.update(
                    entry.stat(follow_symlinks=False).st_mtime_ns
                    for entry in entries
                    if entry.name.endswith(FINDINGS_SUFFIX)
                )
        except OSError:
            whole = False
    return tuple(sorted(times, reverse=True)[:MOST_REFUSALS]), whole


def _findings_name(name: str) -> str:
    """The name of the findings file beside the record `name`."""
    return name.removesuffix(RECORD_SUFFIX) + FINDINGS_SUFFIX


def _record_name(findings: str) -> str:
    """The name of the record the findings file `findings` belongs beside."""
    return findings.removesuffix(FINDINGS_SUFFIX) + RECORD_SUFFIX


def _is_one_name(entry: str) -> bool:
    """Whether `entry` can only name a file directly in a folder, and prints on one line.

    A space of any kind, or a leading dash, is a name's own business.
    """
    return "/" not in entry and not any(
        unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in entry
    )


def _free_name(name: str, folder: Path) -> str:
    """`name`, or it with the first number that leaves its two files' names free."""
    stem, number, candidate = name.removesuffix(RECORD_SUFFIX), 1, name
    while any(
        os.path.lexists(folder / taken)
        for taken in (candidate, _findings_name(candidate))
    ):
        number += 1
        candidate = f"{stem}-{number}{RECORD_SUFFIX}"
    return candidate


@contextlib.contextmanager
def _locked(folder: Path, sleep: Callable[[float], None]) -> Iterator[None]:
    """Hold `folder`, which must be a real folder and not a link, for the block."""
    descriptor = os.open(folder, _OPEN_DIR)
    try:
        for _ in range(_LOCK_POLLS):
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                sleep(_LOCK_POLL_S)
        else:
            raise MoveInProgress("another move of refused plays is still running")
        yield
    finally:
        os.close(descriptor)


def _lost_findings(folder: Path) -> list[str]:
    """The findings files in `folder` with no record beside them, in name order."""
    return sorted(
        name
        for name in os.listdir(folder)
        if name.endswith(FINDINGS_SUFFIX)
        and not os.path.lexists(folder / _record_name(name))
    )


def _rejoin(folder: Path, other: Path) -> None:
    """Bring findings that a stopped move left in `folder` to their record in `other`.

    Their record has the same name there, or one with a number. Findings that no record
    without any, or more than one, could own stay where they are.
    """
    for name in _lost_findings(folder):
        stem = re.escape(_record_name(name).removesuffix(RECORD_SUFFIX))
        same = re.compile(rf"{stem}(-\d+)?{re.escape(RECORD_SUFFIX)}")
        owners = [
            record
            for record in records(other)
            if same.fullmatch(record)
            and not os.path.lexists(other / _findings_name(record))
        ]
        if len(owners) == 1:
            # They are safe where they are, and the next move tries again.
            with contextlib.suppress(OSError):
                os.rename(folder / name, other / _findings_name(owners[0]))


def _move_one(name: str, source: Path, target: Path) -> str | None:
    """Move the record `name` and its findings; why it could not be done, or None."""
    kept = _free_name(name, target)
    try:
        os.rename(source / name, target / kept)
        if os.path.lexists(source / _findings_name(name)):
            os.rename(source / _findings_name(name), target / _findings_name(kept))
    except OSError as error:
        return error.strerror or type(error).__name__
    return None


#: Bounded attempts for `os.link` if a concurrent writer claims `_free_name`.
_MAX_LINK_ATTEMPTS: Final = 16


def _retry_one(name: str, source: Path, target: Path) -> str | None:
    """Move the regular record `name` into `target` without overwriting, then drop its findings."""
    src = source / name
    try:
        st = os.lstat(src)
    except OSError as error:
        return error.strerror or type(error).__name__
    if stat.S_ISLNK(st.st_mode):
        return "entry is a symbolic link"
    if not stat.S_ISREG(st.st_mode):
        return "entry is not a regular file"
    kept = ""
    last_error: OSError | None = None
    for _ in range(_MAX_LINK_ATTEMPTS):
        kept = _free_name(name, target)
        try:
            os.link(src, target / kept, follow_symlinks=False)
            last_error = None
            break
        except FileExistsError as error:
            last_error = error
        except OSError as error:
            return error.strerror or type(error).__name__
    if last_error is not None:
        return last_error.strerror or type(last_error).__name__
    try:
        os.unlink(src)
    except OSError as error:
        reason = error.strerror or type(error).__name__
        return (
            f"linked into queue as {kept}, but could not remove refused copy: {reason}"
        )
    sidecar = source / _findings_name(name)
    if os.path.lexists(sidecar) and not os.path.islink(sidecar):
        try:
            os.unlink(sidecar)
        except FileNotFoundError:
            pass
        except OSError as error:
            reason = error.strerror or type(error).__name__
            return f"linked into queue as {kept}, but could not remove findings sidecar: {reason}"
    return None


def _run_locked(
    source: Path,
    target: Path,
    entry: str | None,
    *,
    sleep: Callable[[float], None],
    rejoin: bool,
    step: Callable[[str, Path, Path], str | None],
) -> Moved:
    """Lock `source` and `target` with `O_NOFOLLOW` + `flock` and apply `step` per record."""
    if entry is not None and not (is_record_name(entry) and _is_one_name(entry)):
        raise BadEntry(f"not a refused record's name: {entry!r}")
    if not os.path.lexists(source):
        return Moved((), () if entry is None else ((entry, NO_RECORD),))
    target.mkdir(mode=_PRIVATE_DIR_MODE, exist_ok=True)
    # Always in the same order, so two moves in opposite directions cannot deadlock.
    first, second = sorted((source, target))
    moved: list[str] = []
    failed: list[tuple[str, str]] = []
    with _locked(first, sleep), _locked(second, sleep):
        if rejoin:
            _rejoin(source, target)
            _rejoin(target, source)
        present = records(source)
        for name in present if entry is None else (entry,):
            why = step(name, source, target) if name in present else NO_RECORD
            if why is None:
                moved.append(name)
            else:
                failed.append((name, why))
    return Moved(tuple(moved), tuple(failed))


def move(
    source: Path,
    target: Path,
    entry: str | None,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Moved:
    """Move the record `entry`, or every record when None, from `source` to `target`.

    `target` is made when absent. A name already taken there gets a number, so nothing is
    overwritten. One record that cannot be moved is reported and the rest go on. Raises
    `BadEntry` for a name no record has, `MoveInProgress` when another move does not end,
    and OSError when either folder is a link or cannot be opened.
    """
    return _run_locked(source, target, entry, sleep=sleep, rejoin=True, step=_move_one)


def retry(
    source: Path,
    target: Path,
    entry: str | None,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Moved:
    """Move refused record `entry`, or every regular record when None, into `target` (`queue/`).

    Locks both folders with `O_NOFOLLOW`, never overwrites an existing queued file
    (numbering collisions and linking without replace), refuses symbolic-link and
    non-regular-file records, and removes each moved record's `.why.json` sidecar in
    `source`. Raises `BadEntry`, `MoveInProgress`, and `OSError` under the same rules
    as `move`.
    """
    return _run_locked(
        source, target, entry, sleep=sleep, rejoin=False, step=_retry_one
    )
