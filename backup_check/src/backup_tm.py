"""Bounded ``tmutil`` calls and strict parsers for Time Machine status.

Every subprocess invocation flows through an injected ``Runner`` callable with an
explicit timeout. XML plist and timestamp parsers validate types strictly and never
leak raw parser exceptions.
"""

from __future__ import annotations

import plistlib
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.parsers.expat import ExpatError

#: Default per-call timeout in seconds for every ``tmutil`` invocation.
TMUTIL_TIMEOUT_SECONDS: float = 15.0

#: Subprocess runner seam: ``(argv, timeout_seconds) -> CompletedProcess[str]``.
Runner = Callable[[list[str], float], subprocess.CompletedProcess[str]]

_TMUTIL_BIN = "/usr/bin/tmutil"
_FDA_MARKER = "full disk access"
_BACKUP_BASENAME_RE = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})-([0-9]{2})([0-9]{2})([0-9]{2})(?:\.backup)?"
)


class TmError(Exception):
    """Raised when ``tmutil`` fails, times out, or returns malformed output."""


class FdaRequiredError(TmError):
    """Raised when ``tmutil latestbackup`` reports Full Disk Access is required."""


@dataclass(frozen=True)
class DestinationInfo:
    """One configured Time Machine destination."""

    name: str
    kind: str
    mounted: bool


@dataclass(frozen=True)
class LatestBackup:
    """Timestamp and whole-day age of the latest completed Time Machine backup."""

    timestamp: datetime
    age_days: int


def _load_plist_root(xml_text: str, context: str) -> object:
    """Parse *xml_text* as an XML plist and return its root object."""
    try:
        return plistlib.loads(xml_text.encode("utf-8"))
    except (
        plistlib.InvalidFileException,
        ExpatError,
        ValueError,
        TypeError,
        OverflowError,
    ) as exc:
        raise TmError(f"{context}: invalid XML plist: {exc}") from exc


def _load_plist_dict(xml_text: str, context: str) -> dict[str, object]:
    """Parse *xml_text* as an XML plist and require a top-level dictionary."""
    parsed = _load_plist_root(xml_text, context)
    if not isinstance(parsed, dict):
        raise TmError(f"{context}: expected dictionary plist root")
    return parsed


def _run_tmutil(argv: list[str], *, run: Runner) -> subprocess.CompletedProcess[str]:
    """Execute *argv* through *run* with ``TMUTIL_TIMEOUT_SECONDS``."""
    try:
        return run(argv, TMUTIL_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise TmError(f"tmutil execution failed: {exc}") from exc


def _failure_detail(result: subprocess.CompletedProcess[str]) -> str:
    """Return a concise single-line detail string from a failed process result."""
    detail = (result.stderr or result.stdout).strip().splitlines()
    return detail[-1] if detail else f"exit code {result.returncode}"


# fuzz-target
def parse_is_excluded(xml_text: str) -> bool:
    """Parse ``tmutil isexcluded -X`` XML output strictly.

    macOS ``tmutil isexcluded -X <path>`` emits a top-level ``<array>`` of ``<dict>``
    entries (one per queried path), each holding an integer ``IsExcluded`` field.
    Rejects booleans for ``IsExcluded`` and raises ``TmError`` on malformed XML or
    unexpected structure.
    """
    parsed = _load_plist_root(xml_text, "tmutil isexcluded")
    if not isinstance(parsed, list) or not parsed:
        raise TmError("tmutil isexcluded: expected non-empty array plist root")
    excluded = False
    for entry in parsed:
        if not isinstance(entry, dict):
            raise TmError("tmutil isexcluded: entry is not a dictionary")
        value = entry.get("IsExcluded")
        if type(value) is not int:
            raise TmError("tmutil isexcluded: missing integer IsExcluded field")
        if value != 0:
            excluded = True
    return excluded


# fuzz-target
def parse_destinations(xml_text: str) -> tuple[DestinationInfo, ...]:
    """Parse ``tmutil destinationinfo -X`` XML output strictly.

    Raises ``TmError`` on malformed XML or unexpected field types.
    """
    root = _load_plist_dict(xml_text, "tmutil destinationinfo")
    raw_destinations = root.get("Destinations")
    if not isinstance(raw_destinations, list):
        raise TmError("tmutil destinationinfo: missing Destinations list")

    destinations: list[DestinationInfo] = []
    for item in raw_destinations:
        if not isinstance(item, dict):
            raise TmError(
                "tmutil destinationinfo: destination entry is not a dictionary"
            )
        name = item.get("Name")
        kind = item.get("Kind")
        mount_point = item.get("MountPoint")
        if not isinstance(name, str) or not isinstance(kind, str):
            raise TmError(
                "tmutil destinationinfo: destination missing string Name or Kind"
            )
        if mount_point is not None and not isinstance(mount_point, str):
            raise TmError("tmutil destinationinfo: MountPoint must be a string")
        destinations.append(
            DestinationInfo(name=name, kind=kind, mounted=bool(mount_point))
        )
    return tuple(destinations)


# fuzz-target
def parse_latest_backup_timestamp(stdout_text: str) -> datetime | None:
    """Parse ``YYYY-MM-DD-HHMMSS`` from the last nonblank line's basename.

    Returns ``None`` when no nonblank line is present or the basename is not a valid
    calendar timestamp.
    """
    last_line = ""
    for line in stdout_text.splitlines():
        stripped = line.strip()
        if stripped:
            last_line = stripped
    if not last_line:
        return None

    basename = Path(last_line).name
    match = _BACKUP_BASENAME_RE.fullmatch(basename)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def check_excluded(path: Path, *, run: Runner) -> bool:
    """Return True if *path* is excluded from Time Machine backups."""
    result = _run_tmutil([_TMUTIL_BIN, "isexcluded", "-X", "--", str(path)], run=run)
    if result.returncode != 0:
        raise TmError(f"tmutil isexcluded failed: {_failure_detail(result)}")
    return parse_is_excluded(result.stdout)


def list_destinations(*, run: Runner) -> tuple[DestinationInfo, ...]:
    """Return all configured Time Machine destinations."""
    result = _run_tmutil([_TMUTIL_BIN, "destinationinfo", "-X"], run=run)
    if result.returncode != 0:
        raise TmError(f"tmutil destinationinfo failed: {_failure_detail(result)}")
    return parse_destinations(result.stdout)


def latest_backup(*, now: datetime, run: Runner) -> LatestBackup:
    """Return the latest Time Machine backup timestamp and whole-day age.

    Raises ``FdaRequiredError`` if ``tmutil`` reports Full Disk Access is required, or
    ``TmError`` on any other execution or parsing failure.
    """
    result = _run_tmutil([_TMUTIL_BIN, "latestbackup"], run=run)
    combined = f"{result.stdout}\n{result.stderr}"
    if _FDA_MARKER in combined.lower():
        raise FdaRequiredError("tmutil latestbackup requires Full Disk Access")
    if result.returncode != 0:
        raise TmError(f"tmutil latestbackup failed: {_failure_detail(result)}")
    timestamp = parse_latest_backup_timestamp(result.stdout)
    if timestamp is None:
        raise TmError("tmutil latestbackup returned an unparseable timestamp")
    age_days = max(0, (now.replace(tzinfo=None) - timestamp).days)
    return LatestBackup(timestamp=timestamp, age_days=age_days)
