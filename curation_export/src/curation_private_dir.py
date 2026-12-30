"""Private 0700 directory creation helper for `curation_schedule`.

Creates directories without following symbolic links or Windows reparse points, and on
POSIX opens every component below a safe resolved anchor with ``O_NOFOLLOW`` and verifies
ownership and permissions via ``os.fstat`` / ``os.fchmod``.

Entry point assumptions: imported after `curation_schedule` has placed `atomic_write` on
`sys.path`.
"""

from __future__ import annotations

import errno
import os
import stat
import sys
import tempfile
from pathlib import Path

import atomic_write


def _private_dir_anchor(  # pragma: only-on posix
    target: Path,
) -> tuple[Path, tuple[str, ...]]:
    """Return a safe resolved anchor and every path component below it."""
    home = Path.home().resolve()
    if target.is_relative_to(home):
        return home, target.relative_to(home).parts
    tmp_raw = Path(os.path.abspath(tempfile.gettempdir()))
    tmp_real = tmp_raw.resolve()
    if target.is_relative_to(tmp_real):
        return tmp_real, target.relative_to(tmp_real).parts
    if target.is_relative_to(tmp_raw):
        return tmp_real, target.relative_to(tmp_raw).parts
    return Path(target.anchor), target.parts[1:]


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
        base, names = _private_dir_anchor(target)
        parent_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC
        current = base
        try:
            for index, name in enumerate(names):
                current = current / name
                created = False
                try:
                    os.mkdir(name, mode, dir_fd=parent_fd)
                    created = True
                except FileExistsError:
                    pass
                child_fd = os.open(name, flags, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = child_fd
                info = os.fstat(parent_fd)
                if created or index == len(names) - 1:
                    if info.st_uid != os.getuid():
                        raise PermissionError(
                            errno.EPERM,
                            "directory is owned by another user",
                            str(current),
                        )
                    if stat.S_IMODE(info.st_mode) & ~mode:
                        os.fchmod(parent_fd, mode)
                else:
                    if info.st_uid not in (0, os.getuid()):
                        raise PermissionError(
                            errno.EPERM,
                            "directory is owned by another user",
                            str(current),
                        )
                    if stat.S_IMODE(info.st_mode) & 0o022:
                        raise PermissionError(
                            errno.EPERM,
                            "parent directory is group or world writable",
                            str(current),
                        )
        finally:
            os.close(parent_fd)
