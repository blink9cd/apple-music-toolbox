"""Loopback HTTP submission, tracks-hash change detection, and offline pending spool.

Submits validated play-count baseline documents to the local listensmith store's
``POST /1/submit-baseline`` endpoint over ``127.0.0.1``. Decoupled from
``listensmith``: reads only the token file and optional ``store_port`` from
``~/.config/listensmith/`` and never imports listensmith code or opens its database.

Every HTTP call goes through an injectable `PostFn` so unit tests run without a network.
State and spooled snapshots are written atomically at mode 0600 inside 0700 directories
(on POSIX) using `atomic_write`. Error messages never include tokens, track titles,
artists, or library paths.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from typing import IO, Final

#: Shared libraries at fixed sibling folders directly under the project root.
_LIBRARIES: Final = ("atomic_write",)
_SRC_DIR: Final = Path(__file__).resolve().parent

sys.path += [
    str(_SRC_DIR),
    *(str(Path(__file__).resolve().parents[2] / name) for name in _LIBRARIES),
]

import atomic_write  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_pending  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_schema  # noqa: E402 - import follows the sys.path bootstrap above

#: Default loopback port for ``listensmith store``.
DEFAULT_STORE_PORT: Final = 47831
#: HTTP request timeout in seconds, matching the store's request deadline.
DEFAULT_TIMEOUT_S: Final = 30.0
#: Byte caps for careful reads of small config/token/state files and HTTP bodies.
_MAX_TOKEN_BYTES: Final = 4096
_MAX_CONFIG_BYTES: Final = 64 * 1024
#: Maximum number of pending baseline snapshots kept in the offline spool.
MAX_PENDING_FILES: Final = 64
#: Maximum total byte size of all pending snapshots in the offline spool (128 MiB).
MAX_PENDING_TOTAL_BYTES: Final = 128 * 1024 * 1024
_MAX_STATE_BYTES: Final = 64 * 1024
_MAX_RESPONSE_BYTES: Final = 64 * 1024
#: Byte cap for spooled pending baseline snapshots (matches baseline_export readback).
MAX_PENDING_BYTES: Final = 64 * 1024 * 1024
#: Private file and directory modes on POSIX.
_PRIVATE_FILE_MODE: Final = 0o600
_PRIVATE_DIR_MODE: Final = 0o700

#: HTTP POST callable: ``(url, headers, body, timeout) -> (status_code, body_text)``.
PostFn = Callable[[str, Mapping[str, str], bytes, float], tuple[int, str]]


@dataclass(frozen=True)
class SubmitResult:
    """Outcome of a single `submit_baseline` invocation."""

    submitted: bool
    unchanged: bool
    queued: bool
    drained: int
    error: str | None
    rejected: bool = False


def tracks_digest(document: Mapping[str, object]) -> str:
    """SHA-256 hex digest of canonical JSON of ``document['tracks']`` (ignores ``captured_at``)."""
    canonical = json.dumps(
        document["tracks"], sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def default_state_dir(home: Path) -> Path:
    """Default state and pending-spool directory under *home*."""
    return home / "Library/Application Support/apple_music_toolbox/play_count_baseline"


def default_token_path(home: Path) -> Path:
    """Default listensmith store write-token path under *home*."""
    return home / ".config" / "listensmith" / "token"


def resolve_store_port(home: Path) -> int:
    """Read ``store_port`` from ``~/.config/listensmith/scrobbler.json`` or return default."""
    config_path = home / ".config" / "listensmith" / "scrobbler.json"
    try:
        raw = atomic_write.read_bytes_nofollow(
            config_path, max_bytes=_MAX_CONFIG_BYTES
        ).data
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return DEFAULT_STORE_PORT
    if not isinstance(parsed, dict):
        return DEFAULT_STORE_PORT
    port = parsed.get("store_port")
    if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
        return port
    return DEFAULT_STORE_PORT


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP redirects so Authorization headers never leave loopback."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Return None so urllib raises HTTPError instead of following redirects."""
        del req, fp, code, msg, headers, newurl
        return None


def real_post(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> tuple[int, str]:
    """POST *body* to *url* over loopback HTTP without proxies or redirects.

    Returns ``(status, body_text)`` on 2xx/3xx/4xx/5xx (catching `HTTPError`), while
    letting `URLError` and other `OSError`s propagate to the caller.
    """
    req = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirectHandler()
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            text = resp.read(_MAX_RESPONSE_BYTES).decode("utf-8", errors="replace")
            return int(resp.status), text
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                text = exc.read(_MAX_RESPONSE_BYTES).decode("utf-8", errors="replace")
            except (OSError, HTTPException):
                text = ""
            return int(exc.code), text
    except HTTPException as exc:
        raise urllib.error.URLError(exc) from exc


def _ensure_private_dir(path: Path) -> None:
    """Create *path* and missing parents at 0700 without following links."""
    baseline_pending.ensure_private_dir(path, mode=_PRIVATE_DIR_MODE)


def _read_token(token_path: Path) -> str | None:
    """Read and validate the store write token, or return None if unsafe or invalid."""
    try:
        loaded = atomic_write.read_bytes_nofollow(
            token_path, max_bytes=_MAX_TOKEN_BYTES
        )
        if sys.platform == "win32":  # pragma: only-on win32
            pass
        else:  # pragma: only-on posix
            if loaded.status.st_uid != os.getuid():
                return None
            if stat.S_IMODE(loaded.status.st_mode) & 0o077:
                return None
        token = loaded.data.decode("utf-8").strip()
    except (OSError, ValueError):
        return None
    if not token or any(unicodedata.category(ch) in {"Cc", "Cs"} for ch in token):
        return None
    return token


def _load_last_hash(state_dir: Path) -> str | None:
    """Read ``last_hash`` from ``state_dir/state.json``, or None if absent/invalid."""
    state_path = state_dir / "state.json"
    try:
        raw = atomic_write.read_bytes_nofollow(
            state_path, max_bytes=_MAX_STATE_BYTES
        ).data
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("last_hash"), str):
        return str(parsed["last_hash"])
    return None


def _write_state(state_dir: Path, digest: str, success_at: int) -> None:
    """Atomically write ``state.json`` with ``last_hash`` and ``last_success_at``."""
    _ensure_private_dir(state_dir)
    payload = (
        json.dumps(
            {"last_hash": digest, "last_success_at": success_at},
            sort_keys=True,
            indent=2,
        )
        + "\n"
    ).encode("utf-8")
    atomic_write.replace_bytes(
        state_dir / "state.json", payload, mode=_PRIVATE_FILE_MODE
    )


def _spool_pending(state_dir: Path, body: bytes, timestamp: float) -> Path:
    """Atomically create a new spooled snapshot under ``state_dir/pending/`` at mode 0600."""
    if len(body) > MAX_PENDING_BYTES:
        raise OSError(errno.EFBIG, "pending baseline snapshot exceeds size limit")
    _ensure_private_dir(state_dir)
    pending_dir = state_dir / "pending"
    _ensure_private_dir(pending_dir)
    existing = sorted(pending_dir.glob("*.json"))
    total_bytes = sum(path.lstat().st_size for path in existing)
    if (
        len(existing) >= MAX_PENDING_FILES
        or total_bytes + len(body) > MAX_PENDING_TOTAL_BYTES
    ):
        raise OSError(errno.ENOSPC, "pending baseline spool is full")
    stamp_ms = int(timestamp * 1000)
    for seq in range(1000):
        name = f"{stamp_ms:013d}-{seq:03d}.json"
        target = pending_dir / name
        try:
            atomic_write.create_bytes(target, body, mode=_PRIVATE_FILE_MODE)
        except FileExistsError:
            continue
        return target
    raise OSError("could not allocate unique pending filename")


def _spool_result(
    state_dir: Path, body: bytes, timestamp: float, *, drained: int
) -> SubmitResult:
    """Spool *body* to `pending/` and return a `SubmitResult` without raising `OSError`."""
    try:
        _spool_pending(state_dir, body, timestamp)
    except OSError as error:
        if error.errno == errno.ENOSPC:
            message = "pending baseline spool is full"
        elif error.errno == errno.EFBIG:
            message = "pending baseline snapshot exceeds size limit"
        else:
            message = "could not spool pending baseline snapshot"
        return SubmitResult(
            submitted=False,
            unchanged=False,
            queued=False,
            drained=drained,
            error=message,
        )
    return SubmitResult(
        submitted=False,
        unchanged=False,
        queued=True,
        drained=drained,
        error=None,
    )


def _spool_if_changed(
    state_dir: Path,
    body: bytes,
    digest: str,
    last_hash: str | None,
    session: baseline_pending.PendingSession,
    timestamp: float,
    *,
    drained: int,
) -> SubmitResult:
    """Skip spooling when *digest* matches `last_hash` or the latest pending snapshot."""
    if digest == last_hash:
        return SubmitResult(
            submitted=False,
            unchanged=True,
            queued=False,
            drained=drained,
            error=None,
        )
    names = session.list_json_names()
    if names:
        try:
            latest_body = session.read_json(names[-1], max_bytes=MAX_PENDING_BYTES)
        except OSError:
            latest_body = b""
        if latest_body and _digest_of_bytes(latest_body) == digest:
            return SubmitResult(
                submitted=False,
                unchanged=True,
                queued=False,
                drained=drained,
                error=None,
            )
    return _spool_result(state_dir, body, timestamp, drained=drained)


def _digest_of_bytes(payload: bytes) -> str | None:
    """Compute `tracks_digest` from a serialized baseline JSON payload, if valid."""
    try:
        parsed = json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("tracks"), list):
        return tracks_digest(parsed)
    return None


def submit_baseline(
    document: Mapping[str, object],
    *,
    state_dir: Path,
    token_path: Path,
    port: int,
    post: PostFn,
    now: Callable[[], float] | None = None,
) -> SubmitResult:
    """Drain pending snapshots, skip if unchanged, else POST *document* or spool offline."""
    clock = now or time.time
    token = _read_token(token_path)
    if token is None:
        return SubmitResult(
            submitted=False,
            unchanged=False,
            queued=False,
            drained=0,
            error="missing or empty listensmith store token",
        )

    findings = baseline_schema.located_findings(document)
    if findings:
        return SubmitResult(
            submitted=False,
            unchanged=False,
            queued=False,
            drained=0,
            error=f"baseline failed schema validation ({len(findings)} finding(s))",
        )

    digest = tracks_digest(document)
    body = (json.dumps(document, ensure_ascii=False, sort_keys=True) + "\n").encode(
        "utf-8"
    )
    url = f"http://127.0.0.1:{port}/1/submit-baseline"
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json",
    }

    drained = 0
    try:
        session = baseline_pending.open_pending_session(state_dir)
    except baseline_pending.PendingDirError as error:
        return SubmitResult(
            submitted=False,
            unchanged=False,
            queued=False,
            drained=drained,
            error=str(error),
        )

    with session:
        last_hash = _load_last_hash(state_dir) if session.state_exists else None
        for pending_name in session.list_json_names():
            try:
                pending_body = session.read_json(
                    pending_name, max_bytes=MAX_PENDING_BYTES
                )
            except OSError:
                return SubmitResult(
                    submitted=False,
                    unchanged=False,
                    queued=False,
                    drained=drained,
                    error="could not read pending baseline snapshot",
                )
            try:
                status, _resp = post(url, headers, pending_body, DEFAULT_TIMEOUT_S)
            except OSError:
                return _spool_if_changed(
                    state_dir,
                    body,
                    digest,
                    last_hash,
                    session,
                    clock(),
                    drained=drained,
                )
            if status in (200, 201):
                try:
                    session.unlink_json(pending_name)
                except OSError:
                    return SubmitResult(
                        submitted=False,
                        unchanged=False,
                        queued=False,
                        drained=drained,
                        error="could not remove drained pending baseline snapshot",
                    )
                pending_digest = _digest_of_bytes(pending_body)
                if pending_digest is not None:
                    last_hash = pending_digest
                    try:
                        _write_state(state_dir, last_hash, int(clock()))
                    except OSError:
                        return SubmitResult(
                            submitted=False,
                            unchanged=False,
                            queued=False,
                            drained=drained,
                            error="could not write baseline state",
                        )
                drained += 1
            elif 400 <= status < 500:
                return SubmitResult(
                    submitted=False,
                    unchanged=False,
                    queued=False,
                    drained=drained,
                    error=f"store rejected pending baseline with HTTP {status}",
                    rejected=True,
                )
            else:
                return _spool_if_changed(
                    state_dir,
                    body,
                    digest,
                    last_hash,
                    session,
                    clock(),
                    drained=drained,
                )

    if digest == last_hash:
        return SubmitResult(
            submitted=False,
            unchanged=True,
            queued=False,
            drained=drained,
            error=None,
        )

    try:
        status, _resp = post(url, headers, body, DEFAULT_TIMEOUT_S)
    except OSError:
        return _spool_result(state_dir, body, clock(), drained=drained)

    if status in (200, 201):
        try:
            _write_state(state_dir, digest, int(clock()))
        except OSError:
            return SubmitResult(
                submitted=False,
                unchanged=False,
                queued=False,
                drained=drained,
                error="could not write baseline state",
            )
        return SubmitResult(
            submitted=True,
            unchanged=False,
            queued=False,
            drained=drained,
            error=None,
        )
    if 400 <= status < 500:
        return SubmitResult(
            submitted=False,
            unchanged=False,
            queued=False,
            drained=drained,
            error=f"store rejected baseline with HTTP {status}",
            rejected=True,
        )

    return _spool_result(state_dir, body, clock(), drained=drained)
