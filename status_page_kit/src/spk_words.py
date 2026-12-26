"""The status page kit's words: the placeholders, and the time and age formats.

Why this exists
---------------
Every page built on the kit shows a time, an age or a missing value the same way, and its
build record stores times in one form. The helpers are pure: a time renders in the zone
the caller passes, never the process's own, and a missing value renders as a visible
placeholder rather than an empty cell.

Entry point assumptions
-----------------------
Import-only and private to status_page_kit, which re-exports every public name here.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, tzinfo
from typing import Final

#: What an absent number, id or word shows as: an en dash.
DASH: Final = "–"
#: What an absent time shows as.
TIME_UNKNOWN: Final = "time unknown"
#: What an absent age shows as, where "ago" would follow it.
AGE_UNKNOWN: Final = "age unknown"

_MINUTE: Final = 60
_HOUR: Final = 3600
_DAY: Final = 86400


def or_dash(value: str | None) -> str:
    """*value*, or the dash when it is absent."""
    return DASH if value is None else value


def _require_aware(when: datetime) -> datetime:
    """Return *when* if timezone-aware, otherwise raise ``ValueError``."""
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return when


def local_time(when: datetime | None, tz: tzinfo, today: date) -> str:
    """*when* in *tz*: "HH:MM" on *today*, "MM-DD HH:MM" otherwise, or "time unknown"."""
    if when is None:
        return TIME_UNKNOWN
    local = _require_aware(when).astimezone(tz)
    if local.date() == today:
        return local.strftime("%H:%M")
    return local.strftime("%m-%d %H:%M")


def full_time(when: datetime, tz: tzinfo) -> str:
    """*when* in *tz* as "YYYY-MM-DD HH:MM", for a page's build stamp."""
    return _require_aware(when).astimezone(tz).strftime("%Y-%m-%d %H:%M")


def age(seconds: float | None) -> str:
    """A duration in its largest readable unit: "40 s", "12 min", "3 h 5 min" or "2 d"."""
    if seconds is None or not math.isfinite(seconds):
        return DASH
    whole = max(0, int(seconds))
    if whole < _MINUTE:
        return f"{whole} s"
    if whole < _HOUR:
        return f"{whole // _MINUTE} min"
    if whole < _DAY:
        hours, minutes = divmod(whole // _MINUTE, 60)
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{whole // _DAY} d"


def ago(seconds: float | None) -> str:
    """The age followed by "ago", or "age unknown" when the age is not known."""
    if seconds is None or not math.isfinite(seconds):
        return AGE_UNKNOWN
    return f"{age(seconds)} ago"


def utc_text(moment: datetime | None) -> str | None:
    """A time as UTC ISO 8601, or None when it is unknown; the status files' one form."""
    if moment is None:
        return None
    return _require_aware(moment).astimezone(UTC).isoformat()
