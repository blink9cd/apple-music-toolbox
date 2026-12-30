"""Snapshot storage, validation, atomic/no-clobber writes, and retention pruning.

Every write routes through `report_file` in the sibling ``tag_refresh/src/`` folder so
curation snapshots are never written into a git working tree, are published whole with
mode 0600, and are verified by an ``O_NOFOLLOW`` read-back before any older snapshot is
pruned.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import NamedTuple

#: Sibling ``tag_refresh/src/`` folder holding the shared atomic/no-clobber write seam.
SEAM_DIR = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
# atomic_write sits directly under the project root (this file's great-grandparent),
# beside curation_export/, so it takes one fixed place rather than walking ancestors.
sys.path += [
    str(SEAM_DIR),
    str(Path(__file__).resolve().parents[2] / "atomic_write"),
]

import atomic_write  # noqa: E402 - import follows the sys.path bootstrap above
import report_file  # noqa: E402 - import follows the sys.path bootstrap above
from curation_map import SCHEMA_VERSION  # noqa: E402 - sibling src/ module

#: Maximum accepted snapshot file size (64 MiB) when reading back or verifying status.
SNAPSHOT_MAX_BYTES: int = 64 << 20

#: Filename prefix for dated curation snapshots.
SNAPSHOT_PREFIX: str = "music-curation-"
#: Filename suffix for dated curation snapshots.
SNAPSHOT_SUFFIX: str = ".json"

#: Strict ASCII YYYY-MM-DD pattern; rejects non-hyphenated or week-date ISO forms.
_SNAPSHOT_PATTERN = re.compile(
    rf"^{re.escape(SNAPSHOT_PREFIX)}(\d{{4}})-(\d{{2}})-(\d{{2}})"
    rf"{re.escape(SNAPSHOT_SUFFIX)}$",
    re.ASCII,
)


class StoreError(Exception):
    """Raised when a snapshot target is refused, cannot be written, or fails validation."""


class ReadBackError(StoreError):
    """Raised when a written snapshot cannot be read back or fails validation."""


class SnapshotInfo(NamedTuple):
    """One dated snapshot file discovered inside an output directory."""

    path: Path
    snapshot_date: date


def snapshot_filename(on_date: date) -> str:
    """Return the dated snapshot filename for *on_date*."""
    return f"{SNAPSHOT_PREFIX}{on_date.isoformat()}{SNAPSHOT_SUFFIX}"


def parse_snapshot_date(name: str) -> date | None:
    """Parse *name* as ``music-curation-YYYY-MM-DD.json``; return None if not a valid date."""
    match = _SNAPSHOT_PATTERN.fullmatch(name)
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def validate_snapshot_bytes(data: bytes) -> bool:
    """Return True if *data* is a valid UTF-8 v1 curation snapshot JSON object."""
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return False
    if not isinstance(parsed, dict):
        return False
    version = parsed.get("schema_version")
    return (
        type(version) is int
        and version == SCHEMA_VERSION
        and isinstance(parsed.get("exported_at"), str)
        and isinstance(parsed.get("summary"), dict)
        and isinstance(parsed.get("tracks"), list)
        and isinstance(parsed.get("playlists"), list)
    )


def _encode_document(document: Mapping[str, object]) -> bytes:
    """Serialize *document* as sorted, 2-space indented UTF-8 JSON with a trailing newline."""
    try:
        text = (
            json.dumps(
                document,
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        )
    except (TypeError, ValueError) as error:
        raise StoreError(f"cannot serialize snapshot: {error}") from error
    return text.encode("utf-8")


def _read_back_nofollow(path: Path) -> bytes:
    """Read *path* without following symbolic links, raising `StoreError` on I/O failure."""
    try:
        return atomic_write.read_bytes_nofollow(path, max_bytes=SNAPSHOT_MAX_BYTES).data
    except OSError as error:
        raise ReadBackError(
            f"cannot read back snapshot {path}: {error.strerror or error}"
        ) from error


def _verify_written(path: Path) -> None:
    """Read *path* back with ``O_NOFOLLOW`` and confirm it passes v1 snapshot validation."""
    raw = _read_back_nofollow(path)
    if not validate_snapshot_bytes(raw):
        raise ReadBackError(f"snapshot failed read-back validation: {path}")


def write_single_file(
    target: Path,
    document: Mapping[str, object],
    *,
    notice: Callable[[str], None] | None = None,
) -> None:
    """Write *document* to a new file at *target* without clobbering any existing entry.

    Refuses existing files, dangling symlinks, missing parent directories, directories,
    and any path inside a git working tree. Validates the published file by reading it
    back with ``O_NOFOLLOW``. When *notice* is provided, reports any leftover staging
    file through it instead of writing directly to ``sys.stderr``.
    """
    reason = report_file.refusal(target)
    if reason is not None:
        raise StoreError(reason)
    if os.path.lexists(target):
        raise StoreError(f"target already exists: {target}")
    payload = _encode_document(document)
    try:
        leftover = report_file.write_new(target, payload)
    except OSError as error:
        raise StoreError(
            f"cannot write snapshot {target}: {error.strerror or error}"
        ) from error
    if leftover is not None and notice is not None:
        notice(f"snapshot was written; remove its staging file {leftover}")
    try:
        _verify_written(target)
    except KeyboardInterrupt:
        raise report_file.InterruptedAfterPublish from None


def _prune_oldest(output_dir: Path, keep: int) -> tuple[Path, ...]:
    """Delete the oldest matching snapshots in *output_dir* beyond *keep*."""
    snapshots = list_snapshots(output_dir)
    excess = len(snapshots) - keep
    if excess <= 0:
        return ()
    to_remove = snapshots[:excess]
    for info in to_remove:
        try:
            info.path.unlink()
        except OSError as error:
            raise StoreError(
                f"cannot prune snapshot {info.path}: {error.strerror or error}"
            ) from error
    return tuple(info.path for info in to_remove)


def write_dated_snapshot(
    output_dir: Path,
    document: Mapping[str, object],
    *,
    on_date: date,
    keep: int,
) -> tuple[Path, tuple[Path, ...]]:
    """Atomically write ``music-curation-YYYY-MM-DD.json`` in *output_dir* and prune old ones.

    Refuses negative *keep*, a missing or non-directory *output_dir*, and any directory
    inside a git working tree. Reads back and validates the written file before pruning
    older matching snapshots beyond *keep* (when ``keep > 0``). Returns
    ``(written_path, pruned_paths)``.
    """
    if keep < 0:
        raise StoreError(f"keep must be non-negative, got {keep}")
    try:
        dir_stat = output_dir.lstat()
    except OSError as error:
        raise StoreError(f"{output_dir} is not a directory") from error
    if atomic_write.is_link_like(
        dir_stat.st_mode, getattr(dir_stat, "st_file_attributes", 0)
    ) or not stat.S_ISDIR(dir_stat.st_mode):
        raise StoreError(f"{output_dir} is not a real directory")
    target = output_dir / snapshot_filename(on_date)
    # Pass *target* rather than *output_dir* because `working_tree_of` inspects the
    # target's parent directory (i.e. *output_dir* itself, including a repo root).
    tree = report_file.working_tree_of(target)
    if tree is not None:
        raise StoreError(f"{output_dir} is inside git working tree {tree}")
    payload = _encode_document(document)
    try:
        report_file.write_atomically(target, payload)
    except OSError as error:
        raise StoreError(
            f"cannot write snapshot {target}: {error.strerror or error}"
        ) from error
    try:
        _verify_written(target)
    except KeyboardInterrupt:
        raise report_file.InterruptedAfterPublish from None
    pruned = _prune_oldest(output_dir, keep) if keep > 0 else ()
    return target, pruned


def list_snapshots(output_dir: Path) -> tuple[SnapshotInfo, ...]:
    """Return regular files in *output_dir* matching dated snapshots, oldest to newest."""
    found: list[SnapshotInfo] = []
    try:
        with os.scandir(output_dir) as entries:
            for entry in entries:
                snapshot_date = parse_snapshot_date(entry.name)
                if snapshot_date is not None and entry.is_file(follow_symlinks=False):
                    found.append(
                        SnapshotInfo(
                            path=Path(entry.path),
                            snapshot_date=snapshot_date,
                        )
                    )
    except OSError as error:
        raise StoreError(
            f"cannot list snapshots in {output_dir}: {error.strerror or error}"
        ) from error
    found.sort(key=lambda info: info.snapshot_date)
    return tuple(found)


def latest_snapshot(output_dir: Path) -> SnapshotInfo | None:
    """Return the newest dated snapshot in *output_dir*, or None when none exist."""
    snapshots = list_snapshots(output_dir)
    return snapshots[-1] if snapshots else None
