"""What the scrobbler's `status --json` and `status.json` add to its state entry.

Split from `amt_collect`, which runs the probe and builds the entry, to keep both short.
Every value read here is untrusted: a wrong type is dropped, never passed on.

Entry point assumptions: imported after `amt_libs.install` has placed the shared libraries
on `sys.path`.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Final

from amt_answers import (
    TIME_FORMAT,
    Answer,
    LastState,
    Probe,
    failed,
    from_object,
    status_object,
)

#: The scrobbler's id in the state file.
SCROBBLER_ID: Final = "scrobbler"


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


def _extract_now_playing(raw: object) -> dict[str, str] | None:
    """Extract track/artist/release names from a scrobbler `now_playing` object."""
    if not isinstance(raw, dict):
        return None
    meta = raw.get("track_metadata")
    source = meta if isinstance(meta, dict) else raw
    result = {
        key: val
        for key in ("artist_name", "track_name", "release_name")
        if isinstance(val := source.get(key), str) and val
    }
    return result or None


def _opt_bool(value: object) -> bool | None:
    """Return `value` when it is a `bool`, otherwise None."""
    return value if isinstance(value, bool) else None


def _opt_int(value: object) -> int | None:
    """Return `value` when it is a plain `int` (not `bool`), otherwise None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _opt_str(value: object) -> str | None:
    """Return `value` when it is a non-empty `str`, otherwise None."""
    return value if isinstance(value, str) and value else None


def scrobbler_details(
    status_doc: dict[str, object] | None, cli_rows: object
) -> tuple[dict[str, object], str | None]:
    """Build scrobbler `details` and `last_activity_at` from `status.json` and CLI rows."""
    details: dict[str, object] = (
        {"rows": cli_rows} if isinstance(cli_rows, list) else {}
    )
    if status_doc is None:
        return details, None
    heartbeat = unix_to_iso(status_doc.get("heartbeat_at"))
    last_sent = unix_to_iso(status_doc.get("last_sent_at"))
    for k in ("music_running", "playing", "automation_denied"):
        details[k] = _opt_bool(status_doc.get(k))
    for k in ("queue_backlog", "refused_count", "unrecordable_count"):
        details[k] = _opt_int(status_doc.get(k))
    details["last_send_error"] = _opt_str(status_doc.get("last_send_error"))
    for k in (
        "started_at",
        "oldest_queued_at",
        "last_queued_at",
        "automation_asked_at",
    ):
        details[k] = unix_to_iso(status_doc.get(k))
    details["heartbeat_at"] = heartbeat
    details["last_sent_at"] = last_sent
    details["now_playing"] = _extract_now_playing(status_doc.get("now_playing"))
    return details, heartbeat or last_sent


def scrobbler_answer(probe: Probe, last: LastState) -> tuple[Answer | None, object]:
    """The scrobbler's answer, None when it is not installed, and its CLI rows."""
    if probe.failure is not None:
        return failed(probe.failure), None
    if probe.done is None:
        details = last.job(SCROBBLER_ID).get("details")
        rows = details.get("rows") if isinstance(details, dict) else None
        return last.held(SCROBBLER_ID), rows
    parsed = status_object(probe.done)
    if parsed is None:
        return failed("Scrobbler status returned malformed JSON"), None
    code = probe.done.returncode
    answer = from_object(code, parsed)
    words = (answer.summary, *answer.reasons)
    if code == 2 and any("not installed" in text.lower() for text in words):
        return None, None
    return answer, parsed.get("rows")
