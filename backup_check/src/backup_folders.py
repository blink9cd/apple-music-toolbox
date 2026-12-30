"""The part of a backup check that looks at the watched folders themselves.

Every problem of a count has one cause for each file or folder counted, a short digest of its
path, so one that takes another's place is a new problem and one that went away is not.

`backup_check.py` calls these in order: `check_roots`, then `scan_folders` when every folder
is one, then `tell_counts` once Time Machine was asked for its part.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import atomic_write
import backup_problems as bp
import backup_scan
import backup_tm


@dataclass
class FolderTotals:
    """What the scans of every watched folder counted, together."""

    files_scanned: int = 0
    dataless: int = 0
    placeholders: int = 0
    unreadable: int = 0
    offloaded_ids: list[str] = field(default_factory=list)
    unreadable_ids: list[str] = field(default_factory=list)
    #: The watched folders excluded from Time Machine.
    excluded_ids: list[str] = field(default_factory=list)

    def add(self, scan: backup_scan.FolderScan) -> None:
        """Count one folder's scan in."""
        self.files_scanned += scan.files_scanned
        self.dataless += scan.dataless_count
        self.placeholders += scan.icloud_placeholder_count
        self.unreadable += scan.unreadable_entries
        self.offloaded_ids += scan.offloaded_ids
        self.unreadable_ids += scan.unreadable_ids


def check_roots(
    paths: tuple[Path, ...],
    found: bp.Findings,
    *,
    lstat: Callable[[Path], os.stat_result],
) -> None:
    """Add a problem for the watched folders that are links, and one for those not there."""
    linked: list[str] = []
    missing: list[str] = []
    for folder in paths:
        try:
            info = lstat(folder)
        except OSError:
            missing.append(backup_scan.path_id(folder))
            continue
        if atomic_write.is_link_like(
            info.st_mode, getattr(info, "st_file_attributes", 0) or 0
        ):
            linked.append(backup_scan.path_id(folder))
        elif not stat.S_ISDIR(info.st_mode):
            missing.append(backup_scan.path_id(folder))
    for topic, ids, fault in (
        (bp.LINKED, linked, "is a symbolic link"),
        (bp.FOLDERS, missing, "not found"),
    ):
        if ids:
            word = "directory" if len(ids) == 1 else "directories"
            text = f"{len(ids)} watched {word} {fault}"
            found.counted(bp.CANNOT_JUDGE, topic, text, ids, *bp.AFTER_FOLDERS)


def scan_folders(
    paths: tuple[Path, ...],
    found: bp.Findings,
    *,
    lstat: Callable[[Path], os.stat_result],
    run: backup_tm.Runner,
) -> FolderTotals:
    """Scan every watched folder and ask whether Time Machine leaves it out."""
    totals = FolderTotals()
    failed: list[str] = []
    for folder in paths:
        try:
            totals.add(backup_scan.scan_folder(folder, lstat=lstat))
        except OSError:
            failed.append(backup_scan.path_id(folder))
            continue
        try:
            if backup_tm.check_excluded(folder, run=run):
                totals.excluded_ids.append(backup_scan.path_id(folder))
        except backup_tm.TmError as error:
            text = f"Time Machine exclusion check failed: {error}"
            found.cannot(bp.EXCLUDED, text)
    if failed:
        text = "folder scan failed"
        unseen = (bp.UNREADABLE, bp.OFFLOADED, bp.EXCLUDED)
        found.counted(bp.CANNOT_JUDGE, bp.SCAN, text, failed, *unseen)
    return totals


def tell_counts(totals: FolderTotals, found: bp.Findings) -> None:
    """Add the problems of what the scans counted."""
    if totals.unreadable > 0:
        word = "entry" if totals.unreadable == 1 else "entries"
        text = f"{totals.unreadable} unreadable {word}"
        ids = totals.unreadable_ids
        found.counted(bp.CANNOT_JUDGE, bp.UNREADABLE, text, ids, bp.OFFLOADED)
    if (offloaded := totals.dataless + totals.placeholders) > 0:
        text = f"{offloaded} offloaded file(s)"
        found.counted(bp.ATTENTION, bp.OFFLOADED, text, totals.offloaded_ids)
    if excluded := totals.excluded_ids:
        text = f"{len(excluded)} watched folder(s) excluded from Time Machine"
        found.counted(bp.ATTENTION, bp.EXCLUDED, text, excluded)
