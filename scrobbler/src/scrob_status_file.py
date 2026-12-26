"""Read the app's `status.json`, which the app rewrites at every heartbeat.

Times are Unix seconds, null when unknown. `StatusFileError` says why a file cannot be used:
missing, not a regular file (opened without blocking or following symlinks), over
`STATUS_MAX_BYTES`, not JSON (Infinity, NaN, or too deeply nested), not an object, another
format, or holding a wrong type or non-finite time. Every string is passed through
`shown_text` (capped at `SHOWN_TEXT_MAX`, unprintables replaced).

Entry point assumptions: imported by `scrob_status`, with `src/` on `sys.path`.
"""

from __future__ import annotations

import errno
import json
import math
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

if sys.platform == "win32":
    # The status file is read without blocking, a POSIX open flag; this arm also lets a
    # win32 type-check pass treat the POSIX names below as unreachable.
    raise ImportError("the scrobbler needs macOS")  # pragma: only-on win32

#: The status.json format this reader understands.
STATUS_FORMAT: Final = 1
#: The largest status.json read: the app's report is a few hundred bytes.
STATUS_MAX_BYTES: Final = 64 * 1024
#: The most characters of any status.json string shown, the cut marked with an ellipsis.
SHOWN_TEXT_MAX: Final = 120
#: What stands in for a character that does not print.
_UNPRINTABLE: Final = "?"
_ELLIPSIS: Final = "…"


@dataclass(frozen=True)
class AppStatus:
    """The fields of `status.json` this module reads."""

    version: str | None
    started_at: float | None
    heartbeat_at: float | None
    queue_backlog: int
    oldest_queued_at: float | None
    refused_count: int
    last_queued_at: float | None
    last_sent_at: float | None
    last_send_error: str | None
    playing: bool
    automation_denied: bool
    #: When the request for Automation still in flight began; None when none is.
    automation_asked_at: float | None


class StatusFileError(ValueError):
    """status.json is missing, unreadable, or not the format this module reads."""


def _optional_number(document: dict[str, object], key: str) -> float | None:
    """`key`'s value as seconds, or None; StatusFileError for any other type."""
    value = document.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise StatusFileError(f"{key} is not a number")
    if not math.isfinite(value):
        raise StatusFileError(f"{key} is not a finite number")
    return float(value)


def _count(document: dict[str, object], key: str) -> int:
    """`key`'s value as a whole count; StatusFileError when it is anything else."""
    value = document.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise StatusFileError(f"{key} is not a whole number")
    return value


def _optional_text(document: dict[str, object], key: str) -> str | None:
    """`key`'s value as text, or None; StatusFileError for any other type."""
    value = document.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise StatusFileError(f"{key} is not text")
    return shown_text(value)


def parse_app_status(document: object) -> AppStatus:
    """The fields of one status.json document; StatusFileError when it is not format 1."""
    if not isinstance(document, dict):
        raise StatusFileError("it cannot be read: it is not a JSON object")
    fmt = document.get("format")
    if type(fmt) is not int or fmt != STATUS_FORMAT:
        raise StatusFileError(f"its format is not {STATUS_FORMAT}")
    denied = document.get("automation_denied")
    if not isinstance(denied, bool):
        raise StatusFileError("automation_denied is not true or false")
    return AppStatus(
        version=_optional_text(document, "version"),
        started_at=_optional_number(document, "started_at"),
        heartbeat_at=_optional_number(document, "heartbeat_at"),
        queue_backlog=_count(document, "queue_backlog"),
        oldest_queued_at=_optional_number(document, "oldest_queued_at"),
        refused_count=_count(document, "refused_count"),
        last_queued_at=_optional_number(document, "last_queued_at"),
        last_sent_at=_optional_number(document, "last_sent_at"),
        last_send_error=_optional_text(document, "last_send_error"),
        playing=document.get("playing") is True,
        automation_denied=denied,
        automation_asked_at=_optional_number(document, "automation_asked_at"),
    )


def shown_text(text: str) -> str:
    """`text` safe to print on one line: unprintable characters replaced, and cut short."""
    printable = "".join(c if c.isprintable() else _UNPRINTABLE for c in text)
    if len(printable) <= SHOWN_TEXT_MAX:
        return printable
    return printable[: SHOWN_TEXT_MAX - len(_ELLIPSIS)] + _ELLIPSIS


def _read_bounded(path: Path) -> bytes:
    """The bytes of the regular file at `path`, refused when it is anything else or too big.

    Opened without blocking and without following a symbolic link, then checked through
    the open descriptor, so a FIFO, a device or a link is refused rather than read, and
    the file checked is the file read.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise StatusFileError("it is missing") from None
    except OSError as error:
        # O_NOFOLLOW fails a link at the path with ELOOP, a link to nothing included.
        if error.errno == errno.ELOOP:
            raise StatusFileError("it is a symbolic link, not a regular file") from None
        raise StatusFileError(f"it cannot be read ({type(error).__name__})") from None
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode):
            raise StatusFileError("it is not a regular file")
        if status.st_size > STATUS_MAX_BYTES:
            raise StatusFileError(f"it is too large ({status.st_size} bytes)")
        chunks: list[bytes] = []
        total = 0
        while total <= STATUS_MAX_BYTES:
            chunk = os.read(descriptor, STATUS_MAX_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > STATUS_MAX_BYTES:
            raise StatusFileError(f"it is too large (over {STATUS_MAX_BYTES} bytes)")
        return b"".join(chunks)
    except OSError as error:
        raise StatusFileError(f"it cannot be read ({type(error).__name__})") from None
    finally:
        os.close(descriptor)


def _refuse_constant(name: str) -> object:
    """The JSON parser's hook for Infinity, -Infinity and NaN, which no status.json holds."""
    raise ValueError(f"{name} is not a JSON number")


def read_app_status(path: Path) -> AppStatus:
    """The app's status file at `path`; StatusFileError when missing or unreadable."""
    raw = _read_bounded(path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise StatusFileError("it cannot be read (UnicodeDecodeError)") from None
    try:
        document = json.loads(text, parse_constant=_refuse_constant)
    # RecursionError is how the parser reports nesting too deep to follow.
    except (ValueError, RecursionError):
        raise StatusFileError("it cannot be read: it is not JSON") from None
    return parse_app_status(document)
