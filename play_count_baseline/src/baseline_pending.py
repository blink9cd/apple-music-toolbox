"""Hardened state-directory validation and dir_fd-pinned pending-spool session.

Validates ``state_dir`` before any state file or pending snapshot is read, and on POSIX
keeps a validated file descriptor open for ``pending/`` so enumeration, bounded
no-follow reads, and unlinks stay anchored to the exact directory that was inspected.

Entry point assumptions: imported after `baseline_submit` has placed `atomic_write` on
`sys.path`.
"""

from __future__ import annotations

import errno
import os
import stat
import sys
import tempfile
from pathlib import Path
from types import TracebackType
from typing import Final

import atomic_write

#: Chunk size used for bounded reads of pending snapshot files on POSIX.
_READ_CHUNK_BYTES: Final = 64 * 1024


class PendingDirError(Exception):
    """Raised with a non-leaking message when `state_dir` or `pending/` fails checks."""


class PendingSession:
    """Validated handle over `state_dir` and an optional pinned `pending/` directory."""

    def __init__(
        self,
        *,
        state_exists: bool,
        has_pending: bool,
        pending_dir: Path | None = None,
        pending_fd: int | None = None,
    ) -> None:
        """Store validated `state_dir` presence and optional `pending/` handle."""
        self.state_exists = state_exists
        self.has_pending = has_pending
        self._pending_dir = pending_dir
        self._pending_fd = pending_fd

    def __enter__(self) -> PendingSession:
        """Return *self* as a context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close any pinned directory descriptor on context exit."""
        del exc_type, exc, tb
        self.close()

    def close(self) -> None:
        """Close any open POSIX directory file descriptor."""
        if self._pending_fd is not None:  # pragma: only-on posix
            fd = self._pending_fd
            self._pending_fd = None
            os.close(fd)

    def list_json_names(self) -> list[str]:
        """Return sorted ``*.json`` entry names in `pending/`."""
        if not self.has_pending:
            return []
        if sys.platform != "win32":  # pragma: only-on posix
            assert self._pending_fd is not None
            return sorted(
                name for name in os.listdir(self._pending_fd) if name.endswith(".json")
            )
        else:  # pragma: only-on win32
            assert self._pending_dir is not None
            return sorted(path.name for path in self._pending_dir.glob("*.json"))

    def read_json(self, name: str, *, max_bytes: int) -> bytes:
        """Read one pending snapshot *name* without following links, up to *max_bytes*."""
        if sys.platform != "win32":  # pragma: only-on posix
            assert self._pending_fd is not None
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            fd = os.open(name, flags, dir_fd=self._pending_fd)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise OSError(errno.EINVAL, "not a regular file", name)
                chunks: list[bytes] = []
                total = 0
                while True:
                    chunk = os.read(fd, min(_READ_CHUNK_BYTES, max_bytes + 1 - total))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > max_bytes:
                        raise OSError(errno.EFBIG, "file exceeds size cap", name)
                return b"".join(chunks)
            finally:
                os.close(fd)
        else:  # pragma: only-on win32
            assert self._pending_dir is not None
            return atomic_write.read_bytes_nofollow(
                self._pending_dir / name, max_bytes=max_bytes
            ).data

    def unlink_json(self, name: str) -> None:
        """Remove one drained pending snapshot *name* from `pending/`."""
        if sys.platform != "win32":  # pragma: only-on posix
            assert self._pending_fd is not None
            os.unlink(name, dir_fd=self._pending_fd)
            return
        else:  # pragma: only-on win32
            assert self._pending_dir is not None
            (self._pending_dir / name).unlink()


def _open_posix_session(state_dir: Path, state_lstat: os.stat_result) -> PendingSession:
    """Open and verify `state_dir` and optional `pending/` via `dir_fd` on POSIX."""
    if sys.platform == "win32":  # pragma: no cover - POSIX helper only
        raise AssertionError("POSIX only")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        state_fd = os.open(state_dir, dir_flags)
    except FileNotFoundError:
        return PendingSession(state_exists=False, has_pending=False)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise PendingDirError(
                "baseline state directory is not a real directory"
            ) from error
        raise PendingDirError("could not inspect baseline state directory") from error
    try:
        state_finfo = os.fstat(state_fd)
        uid = os.getuid()
        if (
            state_finfo.st_uid != uid
            or (state_finfo.st_mode & (stat.S_IWGRP | stat.S_IWOTH))
            or (state_finfo.st_dev, state_finfo.st_ino)
            != (state_lstat.st_dev, state_lstat.st_ino)
        ):
            raise PendingDirError("baseline state directory is not a real directory")
        try:
            pending_lstat = os.lstat("pending", dir_fd=state_fd)
        except FileNotFoundError:
            return PendingSession(state_exists=True, has_pending=False)
        except OSError as error:
            raise PendingDirError(
                "could not inspect pending baseline directory"
            ) from error
        if atomic_write.is_link_like(pending_lstat.st_mode, 0) or not stat.S_ISDIR(
            pending_lstat.st_mode
        ):
            raise PendingDirError("pending baseline directory is not a real directory")
        try:
            pending_fd = os.open("pending", dir_flags, dir_fd=state_fd)
        except FileNotFoundError:
            return PendingSession(state_exists=True, has_pending=False)
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENOTDIR):
                raise PendingDirError(
                    "pending baseline directory is not a real directory"
                ) from error
            raise PendingDirError(
                "could not inspect pending baseline directory"
            ) from error
        try:
            pending_finfo = os.fstat(pending_fd)
            if (
                pending_finfo.st_uid != uid
                or (pending_finfo.st_mode & (stat.S_IWGRP | stat.S_IWOTH))
                or (pending_finfo.st_dev, pending_finfo.st_ino)
                != (pending_lstat.st_dev, pending_lstat.st_ino)
            ):
                raise PendingDirError(
                    "pending baseline directory is not a real directory"
                )
        except BaseException:
            os.close(pending_fd)
            raise
        return PendingSession(
            state_exists=True, has_pending=True, pending_fd=pending_fd
        )
    finally:
        os.close(state_fd)


def open_pending_session(state_dir: Path) -> PendingSession:
    """Validate `state_dir` and optional `pending/`; return a `PendingSession`."""
    try:
        state_lstat = state_dir.lstat()
    except FileNotFoundError:
        return PendingSession(state_exists=False, has_pending=False)
    except OSError as error:
        raise PendingDirError("could not inspect baseline state directory") from error
    if atomic_write.is_link_like(
        state_lstat.st_mode, getattr(state_lstat, "st_file_attributes", 0) or 0
    ) or not stat.S_ISDIR(state_lstat.st_mode):
        raise PendingDirError("baseline state directory is not a real directory")
    if sys.platform != "win32":  # pragma: only-on posix
        return _open_posix_session(state_dir, state_lstat)
    else:  # pragma: only-on win32
        pending_dir = state_dir / "pending"
        try:
            pending_info = pending_dir.lstat()
        except FileNotFoundError:
            return PendingSession(state_exists=True, has_pending=False)
        except OSError as error:
            raise PendingDirError(
                "could not inspect pending baseline directory"
            ) from error
        if atomic_write.is_link_like(
            pending_info.st_mode, getattr(pending_info, "st_file_attributes", 0) or 0
        ) or not stat.S_ISDIR(pending_info.st_mode):
            raise PendingDirError("pending baseline directory is not a real directory")
        return PendingSession(
            state_exists=True, has_pending=True, pending_dir=pending_dir
        )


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


def ensure_private_dir(folder: Path, *, mode: int = 0o700) -> None:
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
