"""Read-only folder scanner for iCloud Drive offloaded files.

Walks a directory tree with ``os.scandir`` and ``lstat`` (never following symlinks and
never opening any file), counting regular files with macOS's ``SF_DATALESS`` flag and
hidden ``.<name>.icloud`` placeholder files.
"""

from __future__ import annotations

import hashlib
import os
import stat as stat_module
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: The ``st_flags`` bit macOS sets on a dataless iCloud Drive file. Named in ``stat``
#: from Python 3.13; macOS's ``<sys/stat.h>`` value stands in on Python 3.12.
SF_DATALESS: int = getattr(stat_module, "SF_DATALESS", 0x40000000)

_ICLOUD_SUFFIX = ".icloud"
_MIN_PLACEHOLDER_LEN = len("..icloud")
_DS_STORE_NAME = ".DS_Store"
_GIT_DIR_NAME = ".git"
#: The hex digits of a path's digest that name it: 64 bits, far past any library's size.
_ID_LEN = 16


@dataclass(frozen=True)
class FolderScan:
    """Per-folder counts from a single read-only scan, and the `path_id`s counted."""

    path: Path
    files_scanned: int
    dataless_count: int
    icloud_placeholder_count: int
    unreadable_entries: int
    #: The dataless files and the placeholders, sorted.
    offloaded_ids: tuple[str, ...]
    unreadable_ids: tuple[str, ...]


def path_id(path: Path) -> str:
    """What tells *path* from any other without naming it: the start of its SHA-256."""
    return hashlib.sha256(os.fsencode(path)).hexdigest()[:_ID_LEN]


def is_icloud_placeholder(name: str) -> bool:
    """Return True if *name* matches the ``.<name>.icloud`` placeholder pattern."""
    return (
        name.startswith(".")
        and name.endswith(_ICLOUD_SUFFIX)
        and len(name) > _MIN_PLACEHOLDER_LEN
    )


def _is_dataless(info: os.stat_result) -> bool:
    """Return True if *info* carries the macOS ``SF_DATALESS`` flag."""
    # st_flags exists on macOS and BSDs only; treat absence or None as zero.
    flags = int(getattr(info, "st_flags", 0) or 0)
    return bool(flags & SF_DATALESS)


def scan_folder(
    root: Path,
    *,
    lstat: Callable[[Path], os.stat_result] = os.lstat,
) -> FolderScan:
    """Scan *root* recursively without opening files or following symlinks.

    Skips ``.DS_Store`` entries and ``.git`` directories. Counts unreadable entries and
    unreadable subdirectories in ``unreadable_entries``, and names each file or folder it
    counts by its ``path_id``. Raises ``OSError`` if *root*
    itself cannot be scanned.
    """
    root_info = lstat(root)
    if stat_module.S_ISLNK(root_info.st_mode):
        raise OSError(f"refusing to scan symbolic link root: {root}")
    files_scanned = 0
    dataless_count = 0
    icloud_placeholder_count = 0
    offloaded: list[str] = []
    unreadable: list[str] = []
    pending: list[Path] = [root]

    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                entry_list = list(entries)
        except OSError:
            if current == root:
                raise
            unreadable.append(path_id(current))
            continue

        for entry in entry_list:
            name = entry.name
            if name == _DS_STORE_NAME:
                continue
            entry_path = Path(entry.path)
            try:
                info = lstat(entry_path)
            except OSError:
                unreadable.append(path_id(entry_path))
                continue

            mode = info.st_mode
            if stat_module.S_ISDIR(mode):
                if name != _GIT_DIR_NAME:
                    pending.append(entry_path)
            elif stat_module.S_ISREG(mode):
                files_scanned += 1
                if is_icloud_placeholder(name):
                    icloud_placeholder_count += 1
                    offloaded.append(path_id(entry_path))
                elif _is_dataless(info):
                    dataless_count += 1
                    offloaded.append(path_id(entry_path))

    return FolderScan(
        path=root,
        files_scanned=files_scanned,
        dataless_count=dataless_count,
        icloud_placeholder_count=icloud_placeholder_count,
        unreadable_entries=len(unreadable),
        offloaded_ids=tuple(sorted(offloaded)),
        unreadable_ids=tuple(sorted(unreadable)),
    )
