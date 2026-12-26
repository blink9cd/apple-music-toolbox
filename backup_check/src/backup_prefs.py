"""Read the last completed backup date from macOS's own Time Machine preferences.

``tmutil latestbackup`` answers only while the backup drive is connected. macOS also keeps
each destination's completed backup dates in a system preferences file, which stays
readable with the drive unplugged, given Full Disk Access. The file is read with a size
bound and parsed strictly: any surprise becomes a ``PrefsError``.
"""

from __future__ import annotations

import errno
import plistlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Final
from xml.parsers.expat import ExpatError

#: Where macOS keeps Time Machine's destinations and their completed backup dates.
TM_PREFS_PATH: Final = Path("/Library/Preferences/com.apple.TimeMachine.plist")
#: Largest preferences file read; a real one is a few kilobytes.
MAX_PREFS_BYTES: Final = 1024 * 1024

#: Everything ``plistlib.loads`` raises on malformed input.
PLIST_ERRORS: Final[tuple[type[Exception], ...]] = (
    plistlib.InvalidFileException,
    ExpatError,
    ValueError,
    TypeError,
    AttributeError,  # plistlib on a <date> that does not look like one
    LookupError,  # expat on an encoding name Python does not know
    OverflowError,
    RecursionError,
)

_FDA_REASON: Final = (
    "grant Full Disk Access to Apple Music Toolbox Runner.app or your terminal"
)


class PrefsError(Exception):
    """Raised when the last backup date cannot be read, with a short reason."""


def _load(raw: bytes) -> object:
    """Parse *raw* as an XML or binary property list."""
    try:
        return plistlib.loads(raw)
    except PLIST_ERRORS as exc:
        raise PrefsError("not a valid property list") from exc


# fuzz-target
def parse_last_backup_date(raw: bytes) -> datetime:
    """Return the newest completed backup date in *raw*, as an aware UTC datetime.

    The newest across all configured destinations is the answer, because the question is
    how old the most recent backup is, whichever drive holds it. A destination that has
    never finished a backup has no dates and is passed over. A wrong type anywhere on the
    way refuses the whole file, since a partial reading could hide the newest date.
    """
    root = _load(raw)
    destinations = root.get("Destinations") if isinstance(root, dict) else None
    if not isinstance(destinations, list):
        raise PrefsError("unexpected shape")
    dates: list[datetime] = []
    for destination in destinations:
        if not isinstance(destination, dict):
            raise PrefsError("unexpected shape")
        recorded = destination.get("SnapshotDates", [])
        if not isinstance(recorded, list):
            raise PrefsError("unexpected shape")
        for item in recorded:
            if not isinstance(item, datetime):
                raise PrefsError("unexpected shape")
            dates.append(item)
    if not dates:
        raise PrefsError("no completed backup is recorded")
    # plistlib returns a property list's UTC dates without a timezone.
    return max(dates).replace(tzinfo=UTC)


def read_last_backup_date(path: Path) -> datetime:
    """Read *path* within ``MAX_PREFS_BYTES`` and return its newest backup date (UTC)."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_PREFS_BYTES + 1)
    except OSError as exc:
        # EPERM on this world-readable file is macOS's privacy layer, not file modes.
        reason = _FDA_REASON if exc.errno == errno.EPERM else exc.strerror
        raise PrefsError(reason or "read failed") from exc
    if len(raw) > MAX_PREFS_BYTES:
        raise PrefsError("file is too large")
    return parse_last_backup_date(raw)
