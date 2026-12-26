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
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import backup_prefs

#: Default per-call timeout in seconds for every ``tmutil`` invocation.
TMUTIL_TIMEOUT_SECONDS: float = 15.0

#: Subprocess runner seam: ``(argv, timeout_seconds) -> CompletedProcess[str]``.
Runner = Callable[[list[str], float], subprocess.CompletedProcess[str]]

_TMUTIL_BIN = "/usr/bin/tmutil"
_FDA_MARKER = "full disk access"
#: What ``latestbackup`` prints on stderr, exiting 0, when the backup drive is absent.
#: Code 18 alone means that; any other code is a failure to report, not a missing drive.
_ABSENT_RE = re.compile(
    r"Failed to mount backup destination, error: Error "
    r"Domain=com\.apple\.backupd\.ErrorDomain Code=18\b"
)
#: No real backup predates the year Time Machine shipped.
_EARLIEST_BACKUP = datetime(2007, 1, 1, tzinfo=UTC)
#: How far ahead of the clock a recorded date may be; further would read fresh forever.
_CLOCK_SLACK = timedelta(days=1)
_BACKUP_BASENAME_RE = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})-([0-9]{2})([0-9]{2})([0-9]{2})(?:\.backup)?"
)


class TmError(Exception):
    """Raised when ``tmutil`` fails, times out, or returns malformed output."""


class FdaRequiredError(TmError):
    """Raised when ``tmutil latestbackup`` reports Full Disk Access is required."""


class DriveAbsentError(TmError):
    """Raised when the backup drive is absent and its last backup date is unreadable."""


@dataclass(frozen=True)
class DestinationInfo:
    """One configured Time Machine destination."""

    name: str
    kind: str
    mounted: bool


@dataclass(frozen=True)
class LatestBackup:
    """Local timestamp and whole-day age of the latest completed Time Machine backup.

    ``connected`` is False when the drive is absent and the date came from macOS's
    preferences instead of the drive.
    """

    timestamp: datetime
    age_days: int
    connected: bool = True

    def describe_age(self) -> str:
        """Return the healthy summary's closing words."""
        if self.connected:
            return f"last backup {self.age_days}d ago"
        return (
            "backup drive not connected, "
            f"last backup {self.timestamp:%Y-%m-%d} ({self.age_days}d ago)"
        )

    def stale_reason(self, max_age_days: int) -> str | None:
        """Return why this backup needs attention, or None within *max_age_days*."""
        if self.age_days <= max_age_days:
            return None
        if self.connected:
            subject = "latest Time Machine backup"
        else:
            subject = (
                "backup drive not connected, and the latest Time Machine backup "
                f"({self.timestamp:%Y-%m-%d})"
            )
        return f"{subject} is {self.age_days}d old (max {max_age_days}d)"


#: Maximum bytes accepted for a ``tmutil -X`` XML plist output (1 MiB).
MAX_PLIST_XML_BYTES = 1024 * 1024


def _load_plist_root(xml_text: str, context: str) -> object:
    """Parse *xml_text* as an XML plist and return its root object."""
    try:
        raw = xml_text.encode("utf-8")
        if len(raw) > MAX_PLIST_XML_BYTES:
            raise TmError(f"{context}: XML plist exceeds {MAX_PLIST_XML_BYTES} bytes")
        return plistlib.loads(raw)
    except backup_prefs.PLIST_ERRORS as exc:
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


def system_local(instant: datetime) -> datetime:
    """Return aware *instant* in the system zone, at the offset in force on its date."""
    return instant.astimezone()


def system_localize(naive: datetime) -> datetime:
    """Attach the system zone's historical offset in force on *naive*'s date."""
    return naive.astimezone()


def _latest_while_absent(
    now: datetime,
    read_last: Callable[[], datetime],
    to_local: Callable[[datetime], datetime],
) -> LatestBackup:
    """Judge the last backup by the date macOS keeps while the drive is absent."""
    try:
        recorded = read_last()
        if not _EARLIEST_BACKUP <= recorded <= now.astimezone(UTC) + _CLOCK_SLACK:
            raise backup_prefs.PrefsError("the recorded date is implausible")
    except backup_prefs.PrefsError as exc:
        raise DriveAbsentError(
            "backup drive not connected, and the last backup date could not be read: "
            f"{exc}"
        ) from exc
    # Both sides are aware, so the age is exact; only the shown timestamp turns local,
    # to match the local time tmutil puts in a backup's name. now's own tzinfo is a fixed
    # offset, wrong for a backup made on the other side of a daylight saving change.
    age_days = max(0, (now.astimezone(UTC) - recorded).days)
    timestamp = to_local(recorded).replace(tzinfo=None)
    return LatestBackup(timestamp=timestamp, age_days=age_days, connected=False)


def _localize_backup(
    timestamp: datetime,
    now: datetime,
    to_aware: Callable[[datetime], datetime] | None,
) -> datetime:
    """Attach the local offset in force on *timestamp*'s date."""
    if to_aware is not None:
        return to_aware(timestamp)
    if now.tzinfo is UTC:
        return timestamp.replace(tzinfo=UTC)
    if isinstance(now.tzinfo, timezone):
        # Fixed-offset tzinfo (e.g. datetime.now().astimezone()) does not carry DST
        # history; ask the system zone for the offset on *timestamp*'s own date.
        return system_localize(timestamp)
    return timestamp.replace(tzinfo=now.tzinfo)


def latest_backup(
    *,
    now: datetime,
    run: Runner,
    read_last: Callable[[], datetime],
    to_local: Callable[[datetime], datetime] = system_local,
    to_aware: Callable[[datetime], datetime] | None = None,
) -> LatestBackup:
    """Return the latest Time Machine backup timestamp and whole-day age.

    *read_last* returns macOS's own record of the last backup (UTC), and is called only
    when ``tmutil`` answers that the backup drive could not be mounted; *to_local* turns
    that date into the local time shown. *to_aware*, when given, attaches timezone info
    to a naive ``tmutil`` timestamp; otherwise explicit ``UTC`` stays ``UTC``, a
    fixed-offset *now* uses ``system_localize`` for the historical offset on the
    backup's date, and a named zone (``ZoneInfo``) is applied directly. Raises
    ``FdaRequiredError`` if ``tmutil`` reports Full Disk Access is required,
    ``DriveAbsentError`` if the drive is absent and *read_last* fails, or ``TmError``
    on any other execution or parsing failure.
    """
    result = _run_tmutil([_TMUTIL_BIN, "latestbackup"], run=run)
    if result.returncode != 0:
        combined = f"{result.stdout}\n{result.stderr}"
        if _FDA_MARKER in combined.lower():
            raise FdaRequiredError("tmutil latestbackup requires Full Disk Access")
        raise TmError(f"tmutil latestbackup failed: {_failure_detail(result)}")
    timestamp = parse_latest_backup_timestamp(result.stdout)
    if timestamp is None:
        if not result.stdout.strip() and _ABSENT_RE.search(result.stderr):
            return _latest_while_absent(now, read_last, to_local)
        raise TmError("tmutil latestbackup returned an unparseable timestamp")
    if now.tzinfo is not None:
        aware_ts = _localize_backup(timestamp, now, to_aware)
        age_days = max(0, (now.astimezone(UTC) - aware_ts.astimezone(UTC)).days)
    else:
        age_days = max(0, (now - timestamp).days)
    return LatestBackup(timestamp=timestamp, age_days=age_days)
