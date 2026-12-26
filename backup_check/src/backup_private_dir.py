"""Private 0700 directory creation helper for `backup_schedule`.

Creates directories without following symbolic links or Windows reparse points, and on
POSIX verifies ownership and restricts overly open modes via ``os.fstat`` / ``os.fchmod``.

Entry point assumptions: imported after `backup_schedule` has placed `atomic_write` on
`sys.path`.
"""

from __future__ import annotations

import errno
import os
import stat
import sys
from pathlib import Path

import atomic_write


def ensure_private_dir(folder: Path, *, mode: int) -> None:
    """Create *folder* and missing parents at *mode* without following links."""
    target = Path(os.path.abspath(folder))
    if sys.platform == "win32":  # pragma: only-on win32
        candidate = target
        while candidate != candidate.parent:
            try:
                info = candidate.lstat()
            except FileNotFoundError:
                candidate = candidate.parent
                continue
            if atomic_write.is_link_like(
                info.st_mode, getattr(info, "st_file_attributes", 0)
            ):
                raise OSError(errno.ELOOP, "symbolic link refused", str(candidate))
            candidate = candidate.parent
        target.mkdir(mode=mode, parents=True, exist_ok=True)
        return
    else:  # pragma: only-on posix
        if target == target.parent:  # pragma: no cover - filesystem root
            return
        base = target.parent
        names = [target.name]
        while not os.path.lexists(base) and base != base.parent:
            names.insert(0, base.name)
            base = base.parent
        parent_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC
        current = base
        try:
            for name in names:
                current = current / name
                try:
                    os.mkdir(name, mode, dir_fd=parent_fd)
                except FileExistsError:
                    pass
                child_fd = os.open(name, flags, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = child_fd
                info = os.fstat(parent_fd)
                if info.st_uid != os.getuid():
                    raise PermissionError(
                        errno.EPERM, "directory is owned by another user", str(current)
                    )
                if stat.S_IMODE(info.st_mode) & ~mode:
                    os.fchmod(parent_fd, mode)
        finally:
            os.close(parent_fd)
