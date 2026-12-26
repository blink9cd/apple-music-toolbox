"""One refresh at a time, over one state folder.

The tray never starts a refresh while its own runs, but a refresh typed by hand, or one
that outlived a tray that quit, is another process. Two at once would double the load that
makes probes slow, and the second to finish could overwrite the answer the first one got.

The lock is `flock`, which the kernel drops when its holder dies, so nothing goes stale.
The shared `run_lock` library does the same and more, but the public export of the toolbox
does not ship it, and the few lines here are all this needs.

Entry point assumptions: imports anywhere. Taking the lock needs macOS or Linux, as the
tray's host does; on Windows it is refused.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Final

# An `if`, as in `run_lock`: Windows has no `fcntl`, and an import there must not fail.
if sys.platform != "win32":
    import fcntl

#: The lock file's name inside the state folder. It is never deleted: unlinking it would
#: let two processes each lock a file of that name.
LOCK_NAME: Final = "refresh.lock"
_FILE_MODE: Final = 0o600
_FOLDER_MODE: Final = 0o700


if sys.platform != "win32":  # pragma: only-on posix

    def _open_private_dir(folder: Path) -> int:
        """Create `folder` and missing parents at 0700 without following links; return dir fd."""
        target = Path(os.path.abspath(folder))
        if target == target.parent:  # pragma: no cover - filesystem root
            return os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        base = target.parent
        names = [target.name]
        while not os.path.lexists(base) and base != base.parent:
            names.insert(0, base.name)
            base = base.parent
        parent_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        current = base
        try:
            for name in names:
                current = current / name
                try:
                    os.mkdir(name, _FOLDER_MODE, dir_fd=parent_fd)
                except FileExistsError:
                    pass
                child_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC,
                    dir_fd=parent_fd,
                )
                os.close(parent_fd)
                parent_fd = child_fd
                info = os.fstat(parent_fd)
                if info.st_uid != os.getuid():
                    raise PermissionError(
                        errno.EPERM,
                        "state folder is owned by another user",
                        str(current),
                    )
                if stat.S_IMODE(info.st_mode) & ~_FOLDER_MODE:
                    os.fchmod(parent_fd, _FOLDER_MODE)
        except BaseException:
            os.close(parent_fd)
            raise
        return parent_fd


@contextlib.contextmanager
def refresh_lock(folder: Path) -> Iterator[bool]:
    """Hold `folder`'s refresh lock for the block; False when another refresh holds it.

    A link, FIFO, or foreign-owned file planted at the lock's path is refused with
    OSError, never followed.
    """
    if sys.platform == "win32":
        raise OSError(errno.ENOSYS, "a refresh needs macOS")
    else:  # pragma: only-on posix
        dir_fd = _open_private_dir(folder)
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            descriptor = os.open(LOCK_NAME, flags, _FILE_MODE, dir_fd=dir_fd)
        finally:
            os.close(dir_fd)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise OSError(
                    errno.EINVAL,
                    "refresh lock is not a regular file",
                    str(folder / LOCK_NAME),
                )
            if info.st_uid != os.getuid():
                raise PermissionError(
                    errno.EPERM,
                    "refresh lock is owned by another user",
                    str(folder / LOCK_NAME),
                )
            if stat.S_IMODE(info.st_mode) & ~_FILE_MODE:
                os.fchmod(descriptor, _FILE_MODE)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True
        finally:
            # Closing the only descriptor of this open file releases the lock.
            os.close(descriptor)
