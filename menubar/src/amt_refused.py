"""Inspect refused scrobbler entries under `refused/`.

Lists refused single-listen JSON files and their `.why.json` sidecar findings without
following symbolic links, and counts refused plays that have been set aside. Mutations
(`refused-retry`, `refused-set-aside`, `refused-put-back`) run through `scrobbler.py`
(`amt_set_aside`) so they share its `O_NOFOLLOW` folder lock.

Entry point assumptions: imported after `amt_libs.install` has placed `atomic_write` on
`sys.path`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

import atomic_write

#: Home-relative path parts to the scrobbler's data root.
SCROBBLER_ROOT_REL: Final = (
    "Library",
    "Application Support",
    "listensmith",
    "scrobbler",
)
#: Maximum bytes read from a refused record or sidecar file (128 KiB).
MAX_ENTRY_BYTES: Final = 128 * 1024
#: Suffix used for refused reason sidecar files.
SIDECAR_SUFFIX: Final = ".why.json"
#: The scrobbler's folder of refused plays that were set aside, beside `refused/`.
SET_ASIDE_NAME: Final = "refused_set_aside"


def refused_dir(home: Path) -> Path:
    """Return the scrobbler `refused/` directory under `home`."""
    return home.joinpath(*SCROBBLER_ROOT_REL, "refused")


def _sidecar_path(entry_path: Path) -> Path:
    """Return the `.why.json` sidecar path beside `entry_path`."""
    stem = entry_path.name[: -len(".json")]
    return entry_path.parent / f"{stem}{SIDECAR_SUFFIX}"


def _format_finding(item: object) -> str | None:
    """Format one finding entry from a `.why.json` sidecar (plain string or dict)."""
    if isinstance(item, str) and item:
        return item
    if isinstance(item, dict):
        message = item.get("message")
        if isinstance(message, str) and message:
            path = item.get("path")
            if isinstance(path, str) and path:
                return f"{path}: {message}"
            return message
    return None


def _read_findings(sidecar: Path) -> list[str]:
    """Read `findings` or `error` text from `sidecar`, or a diagnostic note on failure."""
    if not sidecar.exists() and not sidecar.is_symlink():
        return []
    try:
        raw = atomic_write.read_bytes_nofollow(sidecar, max_bytes=MAX_ENTRY_BYTES).data
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return ["sidecar unreadable"]
    if not isinstance(doc, dict):
        return []
    raw_findings = doc.get("findings")
    if isinstance(raw_findings, list):
        formatted = [
            text for item in raw_findings if (text := _format_finding(item)) is not None
        ]
        if formatted:
            return formatted
    error = doc.get("error")
    if isinstance(error, str) and error:
        return [error]
    return []


def _extract_entry_metadata(raw: bytes) -> dict[str, object]:
    """Extract display metadata (`listened_at`, artist, track, release) from a record."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return {
            "listened_at": None,
            "artist_name": "",
            "track_name": "",
            "release_name": "",
        }
    if not isinstance(doc, dict):
        return {
            "listened_at": None,
            "artist_name": "",
            "track_name": "",
            "release_name": "",
        }
    payload = doc.get("payload")
    first = payload[0] if isinstance(payload, list) and payload else None
    item = first if isinstance(first, dict) else {}
    listened_raw = item.get("listened_at")
    listened_at = (
        listened_raw
        if isinstance(listened_raw, int) and not isinstance(listened_raw, bool)
        else None
    )
    meta_raw = item.get("track_metadata")
    meta = meta_raw if isinstance(meta_raw, dict) else {}
    return {
        "listened_at": listened_at,
        "artist_name": str(meta.get("artist_name") or ""),
        "track_name": str(meta.get("track_name") or ""),
        "release_name": str(meta.get("release_name") or ""),
    }


def _refused_filenames(folder: Path) -> list[str]:
    """Return sorted regular `.json` entry names (excluding `.why.json`) in `folder`."""
    if not folder.is_dir() or folder.is_symlink():
        return []
    names: list[str] = []
    for child in sorted(folder.iterdir(), key=lambda p: p.name):
        name = child.name
        if (
            name.startswith(".")
            or not name.endswith(".json")
            or name.endswith(SIDECAR_SUFFIX)
        ):
            continue
        if child.is_dir() and not child.is_symlink():
            continue
        names.append(name)
    return names


def _read_entries(folder: Path) -> list[dict[str, object]]:
    """Read metadata and sidecar findings for every regular record in `folder`."""
    entries: list[dict[str, object]] = []
    for name in _refused_filenames(folder):
        path = folder / name
        sidecar = _sidecar_path(path)
        try:
            raw = atomic_write.read_bytes_nofollow(path, max_bytes=MAX_ENTRY_BYTES).data
        except OSError:
            entries.append(
                {
                    "filename": name,
                    "size_bytes": 0,
                    "listened_at": None,
                    "artist_name": "",
                    "track_name": "",
                    "release_name": "",
                    "findings": ["entry unreadable"],
                }
            )
            continue
        meta = _extract_entry_metadata(raw)
        entries.append(
            {
                "filename": name,
                "size_bytes": len(raw),
                **meta,
                "findings": _read_findings(sidecar),
            }
        )
    return entries


def list_refused(home: Path) -> dict[str, object]:
    """List refused and set-aside scrobbler records under `home`."""
    folder = refused_dir(home)
    entries = _read_entries(folder)
    aside = folder.parent / SET_ASIDE_NAME
    aside_entries = _read_entries(aside)
    return {
        "refused_dir": str(folder),
        "entries": entries,
        "set_aside_dir": str(aside),
        "set_aside_count": len(aside_entries),
        "set_aside_entries": aside_entries,
    }
