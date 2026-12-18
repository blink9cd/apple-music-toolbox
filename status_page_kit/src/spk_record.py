"""The status page kit's files: the atomic private write, and the build record.

Why this exists
---------------
A page and its machine-readable files are read while the next build writes them, by a
browser, a tray or a health check. Each is written through `atomic_write` (staged beside
the target, fsynced, renamed), so a reader sees the old file or the new one, never half of
either, and two overlapping builds need no lock. Mode 0600: a status page names the
user's work, so no other account reads it. The build record says when the last build
ran, whether it worked, and when one last did, which is what a health check reads.

Entry point assumptions
-----------------------
Import-only and private to status_page_kit, which re-exports every public name here, and
which has put `atomic_write` on `sys.path` before this module is imported.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import atomic_write
from spk_words import utc_text

#: The build record's file name, in the folder the page is written to.
BUILD_NAME: Final = "status-build.json"
#: Every output is readable by the user only.
FILE_MODE: Final = 0o600
#: A folder the writer makes is the user's only, too.
FOLDER_MODE: Final = 0o700
#: The build record's format number; any other reads as no record.
BUILD_FORMAT: Final = 1
#: The most a build record is read: a real one is under 200 bytes plus its error text.
MAX_RECORD_BYTES: Final = 64 * 1024


@dataclass(frozen=True)
class BuildRecord:
    """The last build: when, whether it worked, the last time one did, and why not."""

    built: datetime
    ok: bool
    last_ok: datetime | None
    error: str | None


def replace_private(folder: Path, name: str, text: str) -> None:
    """Replace `folder/name` with *text* atomically at 0600, making the folder first.

    When *folder* itself is made here it is 0700, owner only, like the files in it; any
    missing parent made on the way takes the umask's mode, and an existing folder keeps
    its own.
    """
    folder.mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    atomic_write.replace_text(folder / name, text, mode=FILE_MODE)


def write_build_record(
    folder: Path, built: datetime, ok: bool, error: str | None
) -> None:
    """Record this build in *folder*; a failed one keeps the previous record's `last_ok`."""
    if ok:
        last_ok: datetime | None = built
    else:
        previous = read_build_record(folder)
        last_ok = None if previous is None else previous.last_ok
    record = {
        "format": BUILD_FORMAT,
        "built": utc_text(built),
        "ok": ok,
        "last_ok": utc_text(last_ok),
        "error": error,
    }
    replace_private(folder, BUILD_NAME, json.dumps(record, indent=2) + "\n")


def _parse_time(value: object) -> datetime:
    """An aware ISO 8601 time in UTC; ValueError for anything else."""
    if not isinstance(value, str):
        raise ValueError("a time is not a string")
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("a time carries no zone")
    return moment.astimezone(UTC)


def _parse_record(data: object) -> BuildRecord:
    """A decoded record as a `BuildRecord`; ValueError or KeyError when misshapen."""
    # `type(...) is int`, not `==`: `true == 1`, so a boolean format would pass.
    if not isinstance(data, dict) or type(data["format"]) is not int:
        raise ValueError("not a format-1 record")
    if data["format"] != BUILD_FORMAT:
        raise ValueError("not a format-1 record")
    ok, error, last_ok = data["ok"], data["error"], data["last_ok"]
    if not isinstance(ok, bool) or not (error is None or isinstance(error, str)):
        raise ValueError("ok or error misshapen")
    return BuildRecord(
        built=_parse_time(data["built"]),
        ok=ok,
        last_ok=None if last_ok is None else _parse_time(last_ok),
        error=error,
    )


def read_build_record(folder: Path) -> BuildRecord | None:
    """The last build's record in *folder*, or None when absent, unreadable or misshapen.

    Read without following a link, since the folder is one the build writes to. Every
    failure reads alike: a health check reports "no build record" for each, and the next
    build writes a good one over it.
    """
    try:
        raw = atomic_write.read_bytes_nofollow(
            folder / BUILD_NAME, max_bytes=MAX_RECORD_BYTES
        ).data
        return _parse_record(json.loads(raw.decode("utf-8")))
    except (OSError, ValueError, KeyError, OverflowError):
        # OSError: absent, refused or unreadable; ValueError covers bad UTF-8, bad
        # JSON (JSONDecodeError) and a misshapen value; KeyError a missing key;
        # OverflowError a time whose move to UTC leaves datetime's range (year 1 with a
        # positive offset), raised by astimezone.
        return None
