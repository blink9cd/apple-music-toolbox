"""Scan dated curation snapshot files and read bounded non-symlink JSON objects.

Extracted from `amt_collect` to keep both modules concise. Every filesystem read uses
`O_NOFOLLOW` or `follow_symlinks=False` and catches `OSError` so an unreadable directory
or vanished file never aborts the rest of a `menubar.py --mode refresh` run.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Final

import atomic_write
from amt_scrobbler_entry import unix_to_iso

#: Default byte cap for small status/config JSON documents.
MAX_JSON_BYTES: Final = 64 * 1024
_MAX_SNAPSHOT_BYTES: Final = 16 * 1024 * 1024
_MAX_RECENT_SNAPSHOTS: Final = 10
_SNAPSHOT_RE: Final = re.compile(
    r"^music-curation-(\d{4}-\d{2}-\d{2})\.json$", re.ASCII
)


def read_json_dict(
    path: Path, *, max_bytes: int = MAX_JSON_BYTES
) -> dict[str, object] | None:
    """Read a regular non-symlink JSON object from `path`, or None on any failure."""
    try:
        raw = atomic_write.read_bytes_nofollow(path, max_bytes=max_bytes).data
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def scan_curation_snapshots(
    output_dir: Path, now: datetime
) -> tuple[dict[str, object], str | None]:
    """Scan `output_dir` for dated curation snapshots and read the newest summary."""
    try:
        with os.scandir(output_dir) as entries:
            raw_entries = list(entries)
    except OSError:
        return {}, None
    matches: list[tuple[date, os.DirEntry[str]]] = []
    for entry in raw_entries:
        if not (match := _SNAPSHOT_RE.match(entry.name)):
            continue
        try:
            if entry.is_file(follow_symlinks=False):
                matches.append((date.fromisoformat(match.group(1)), entry))
        except (OSError, ValueError):
            continue
    matches.sort(key=lambda pair: pair[0], reverse=True)
    recent: list[dict[str, object]] = []
    for snap_date, entry in matches[:_MAX_RECENT_SNAPSHOTS]:
        try:
            size = entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
        recent.append(
            {"date": snap_date.isoformat(), "filename": entry.name, "size_bytes": size}
        )
    info: dict[str, object] = {"recent_snapshots": recent}
    if not matches:
        return info, None
    latest_date, latest_entry = matches[0]
    info["latest_date"] = latest_date.isoformat()
    info["latest_age_days"] = (now.date() - latest_date).days
    latest_doc = read_json_dict(Path(latest_entry.path), max_bytes=_MAX_SNAPSHOT_BYTES)
    last_activity = f"{latest_date.isoformat()}T00:00:00Z"
    if latest_doc is not None:
        exported_at = latest_doc.get("exported_at")
        if isinstance(exported_at, str) and exported_at:
            last_activity = exported_at
        summary = latest_doc.get("summary")
        if isinstance(summary, dict):
            info["summary"] = summary
    return info, last_activity


def scan_baseline_state(
    state_path: Path, pending_dir: Path
) -> tuple[dict[str, object], str | None]:
    """Read `play_count_baseline` `state.json` and count regular `pending/*.json` files."""
    details: dict[str, object] = {}
    last_activity: str | None = None
    state_doc = read_json_dict(state_path)
    if state_doc is not None:
        raw_ts = state_doc.get("last_success_at")
        if isinstance(raw_ts, int) and not isinstance(raw_ts, bool):
            iso = unix_to_iso(raw_ts)
            if iso is not None:
                last_activity = details["last_success_at"] = iso
    try:
        with os.scandir(pending_dir) as entries:
            count = sum(
                1
                for entry in entries
                if entry.name.endswith(".json") and entry.is_file(follow_symlinks=False)
            )
    except OSError:
        count = 0
    details["pending_count"] = count
    return details, last_activity
