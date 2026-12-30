"""Additional behavioral tests for `baseline_submit` and `baseline_export` submit paths."""

from __future__ import annotations

import contextlib
import email.message
import http.client
import io
import json
import os
import stat
import sys
import unittest
import urllib.error
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import play_count_baseline as pcb  # noqa: E402, I001 - populates sys.path for src & utilities
import baseline_export as be  # noqa: E402, I001 - follows play_count_baseline bootstrap
import baseline_fixtures as bf  # noqa: E402, I001 - follows sys.path bootstrap
import baseline_map  # noqa: E402, I001 - follows sys.path bootstrap
import baseline_pending  # noqa: E402, I001 - follows sys.path bootstrap
import baseline_submit as bs  # noqa: E402, I001 - follows sys.path bootstrap

_FAKE_TOKEN = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"


def _doc() -> dict[str, object]:
    """Build one minimal schema-valid baseline document."""
    document, _ = baseline_map.build_document(
        [bf.INVENTED_TRACK], captured_at=1793100000, version=pcb.VERSION
    )
    return document


def _ok_post(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> tuple[int, str]:
    del url, headers, body, timeout
    return 200, '{"status": "ok"}'


class _FakeResponse:
    """Minimal context-manager HTTP response for testing `real_post` without sockets."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read(self, amt: int | None = None) -> bytes:
        return self._body if amt is None else self._body[:amt]


class SubmitExtraTest(unittest.TestCase):
    """Covers `real_post`, config/state edge cases, pending drain errors, and export reporting."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.state_dir = self.root / "state"
        self.token_path = self.root / "token"
        self.token_path.write_text(_FAKE_TOKEN + "\n", encoding="utf-8", newline="\n")
        if os.name == "posix":
            os.chmod(self.token_path, 0o600)

    def test_resolve_store_port_non_dict_returns_default(self) -> None:
        home = self.root / "home"
        cfg = home / ".config" / "listensmith" / "scrobbler.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("[]\n", encoding="utf-8", newline="\n")
        self.assertEqual(bs.resolve_store_port(home), bs.DEFAULT_STORE_PORT)

    def test_real_post_success_and_http_errors(self) -> None:
        url = "http://127.0.0.1:47831/1/submit-baseline"
        headers = {"Authorization": f"Token {_FAKE_TOKEN}"}

        # 1) 200 OK response.
        ok_opener = mock.Mock()
        ok_opener.open.return_value = _FakeResponse(200, b'{"status":"ok"}')
        with mock.patch.object(
            bs.urllib.request, "build_opener", return_value=ok_opener
        ):
            status, text = bs.real_post(url, headers, b"{}", 5.0)
        self.assertEqual((status, text), (200, '{"status":"ok"}'))

        # 2) HTTPError with readable body.
        err_body = urllib.error.HTTPError(
            url, 401, "Unauthorized", email.message.Message(), io.BytesIO(b"bad token")
        )
        err_opener = mock.Mock()
        err_opener.open.side_effect = err_body
        with mock.patch.object(
            bs.urllib.request, "build_opener", return_value=err_opener
        ):
            status_401, text_401 = bs.real_post(url, headers, b"{}", 5.0)
        self.assertEqual((status_401, text_401), (401, "bad token"))

        # 3) HTTPError whose read() raises OSError falls back to empty string.
        broken_fp: Any = mock.Mock()
        broken_fp.closed = False
        broken_fp.read.side_effect = OSError("reset")
        err_broken = urllib.error.HTTPError(
            url, 503, "Busy", email.message.Message(), broken_fp
        )
        broken_opener = mock.Mock()
        broken_opener.open.side_effect = err_broken
        with mock.patch.object(
            bs.urllib.request, "build_opener", return_value=broken_opener
        ):
            status_503, text_503 = bs.real_post(url, headers, b"{}", 5.0)
        self.assertEqual((status_503, text_503), (503, ""))

    def test_real_post_refuses_redirects_and_caps_response_reads(self) -> None:
        url = "http://127.0.0.1:47831/1/submit-baseline"
        headers = {"Authorization": f"Token {_FAKE_TOKEN}"}

        # 1) build_opener receives a redirect handler that refuses every redirect.
        captured_handlers: list[bs.urllib.request.BaseHandler] = []
        real_build_opener = bs.urllib.request.build_opener

        def spy_build_opener(
            *handlers: bs.urllib.request.BaseHandler,
        ) -> mock.Mock:
            captured_handlers.extend(handlers)
            opener = mock.Mock()
            opener.open.return_value = _FakeResponse(200, b"x" * (65536 + 500))
            return opener

        with mock.patch.object(
            bs.urllib.request, "build_opener", side_effect=spy_build_opener
        ):
            status, text = bs.real_post(url, headers, b"{}", 5.0)
        self.assertEqual(status, 200)
        self.assertEqual(len(text), 65536)

        redirect_handlers = [
            h
            for h in captured_handlers
            if isinstance(h, bs.urllib.request.HTTPRedirectHandler)
        ]
        self.assertEqual(len(redirect_handlers), 1)
        req = bs.urllib.request.Request(url, data=b"{}", headers=headers, method="POST")
        redirect_headers = http.client.HTTPMessage()
        redirect_headers["Location"] = "http://198.51.100.1/steal"
        self.assertIsNone(
            redirect_handlers[0].redirect_request(
                req,
                io.BytesIO(b""),
                302,
                "Found",
                redirect_headers,
                "http://198.51.100.1/steal",
            )
        )

        # Confirm the built opener routes every redirect status only to _NoRedirectHandler.
        built = real_build_opener(*captured_handlers)
        self.assertIsInstance(built, bs.urllib.request.OpenerDirector)
        handle_error: dict[str, dict[int, list[object]]] = getattr(
            built, "handle_error"
        )
        for redirect_code in (301, 302, 303, 307, 308):
            handlers_for_code = handle_error["http"].get(redirect_code, [])
            self.assertEqual(len(handlers_for_code), 1)
            self.assertIsInstance(handlers_for_code[0], bs._NoRedirectHandler)

        # 2) HTTPError body read is also capped at 64 KiB.
        big_err = urllib.error.HTTPError(
            url,
            500,
            "Server Error",
            email.message.Message(),
            io.BytesIO(b"e" * (65536 + 500)),
        )
        err_opener = mock.Mock()
        err_opener.open.side_effect = big_err
        with mock.patch.object(
            bs.urllib.request, "build_opener", return_value=err_opener
        ):
            status_500, text_500 = bs.real_post(url, headers, b"{}", 5.0)
        self.assertEqual(status_500, 500)
        self.assertEqual(len(text_500), 65536)

    def test_read_token_rejects_control_chars_and_unsafe_posix_metadata(self) -> None:
        # Control characters inside the token are rejected cleanly instead of reaching HTTP headers.
        for bad_token in (
            f"{_FAKE_TOKEN}\r\nX-Injected: 1",
            f"{_FAKE_TOKEN}\nsecond-line",
            f"{_FAKE_TOKEN}\x00tail",
            f"{_FAKE_TOKEN}\ttab",
            f"{_FAKE_TOKEN}\x7fdel",
        ):
            with self.subTest(bad_token=repr(bad_token)):
                bad_path = self.root / "bad_token"
                bad_path.write_text(bad_token + "\n", encoding="utf-8", newline="\n")
                if os.name == "posix":
                    os.chmod(bad_path, 0o600)
                self.assertIsNone(bs._read_token(bad_path))
                res = bs.submit_baseline(
                    _doc(),
                    state_dir=self.state_dir,
                    token_path=bad_path,
                    port=bs.DEFAULT_STORE_PORT,
                    post=_ok_post,
                )
                self.assertFalse(res.submitted)
                self.assertIsNotNone(res.error)

        if sys.platform != "win32":
            # Group/world-readable token file is refused.
            loose_path = self.root / "loose_token"
            loose_path.write_text(_FAKE_TOKEN + "\n", encoding="utf-8", newline="\n")
            os.chmod(loose_path, 0o644)
            self.assertIsNone(bs._read_token(loose_path))

            # Private 0600 token owned by another user is refused.
            os.chmod(loose_path, 0o600)
            self.assertEqual(bs._read_token(loose_path), _FAKE_TOKEN)
            with mock.patch.object(os, "getuid", return_value=-1):
                self.assertIsNone(bs._read_token(loose_path))

    @unittest.skipIf(sys.platform == "win32", "POSIX uid/chmod checks only")
    def test_ensure_private_dir_foreign_owner_and_chmod_tightening(self) -> None:
        loose = self.root / "loose"
        loose.mkdir(mode=0o755)
        os.chmod(loose, 0o755)
        bs._ensure_private_dir(loose)
        self.assertEqual(stat.S_IMODE(loose.stat().st_mode), 0o700)

        with (
            mock.patch.object(os, "getuid", return_value=-1),
            self.assertRaises(PermissionError),
        ):
            bs._ensure_private_dir(loose)

    def test_load_last_hash_and_digest_of_bytes_invalid_inputs(self) -> None:
        self.state_dir.mkdir(parents=True)
        (self.state_dir / "state.json").write_text(
            json.dumps({"last_hash": 123}) + "\n", encoding="utf-8", newline="\n"
        )
        self.assertIsNone(bs._load_last_hash(self.state_dir))
        self.assertIsNone(bs._digest_of_bytes(b"{not json"))
        self.assertIsNone(bs._digest_of_bytes(b"{}"))

    def test_spool_pending_exhausts_all_slots(self) -> None:
        with (
            mock.patch.object(
                bs.atomic_write, "create_bytes", side_effect=FileExistsError("taken")
            ),
            self.assertRaisesRegex(OSError, "unique pending filename"),
        ):
            bs._spool_pending(self.state_dir, b"{}", 1793100000.0)

    def test_submit_rejects_schema_invalid_document_and_direct_401(self) -> None:
        res_bad = bs.submit_baseline(
            {"tracks": "not-a-list"},
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=_ok_post,
        )
        self.assertIsNotNone(res_bad.error)
        assert res_bad.error is not None
        self.assertIn("failed schema validation", res_bad.error)

        def reject_401(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            del url, headers, body, timeout
            return 401, "unauthorized"

        res_401 = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=reject_401,
        )
        self.assertEqual(res_401.error, "store rejected baseline with HTTP 401")

    def test_submit_pending_drain_edge_cases(self) -> None:
        pending = self.state_dir / "pending"
        pending.mkdir(parents=True)

        # 1) Pending file with no "tracks" key is still drained and unlinked.
        (pending / "1793100000000-000.json").write_text(
            "{}\n", encoding="utf-8", newline="\n"
        )
        res_no_tracks = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=_ok_post,
            now=lambda: 1793100010.0,
        )
        self.assertTrue(res_no_tracks.submitted)
        self.assertEqual(res_no_tracks.drained, 1)

        # 2) Pending drain _write_state OSError returns error.
        (pending / "1793100000001-000.json").write_text(
            json.dumps(_doc()) + "\n", encoding="utf-8", newline="\n"
        )
        with mock.patch.object(bs, "_write_state", side_effect=OSError("disk full")):
            res_state_err = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
                now=lambda: 1793100010.0,
            )
        self.assertEqual(res_state_err.error, "could not write baseline state")

        # 3) Pending drain unlink_json OSError returns error.
        (pending / "1793100000002-000.json").write_text(
            json.dumps(_doc()) + "\n", encoding="utf-8", newline="\n"
        )
        with mock.patch.object(
            baseline_pending.PendingSession,
            "unlink_json",
            side_effect=OSError("cannot unlink"),
        ):
            res_unlink_err = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=_ok_post,
                now=lambda: 1793100010.0,
            )
        self.assertEqual(
            res_unlink_err.error, "could not remove drained pending baseline snapshot"
        )

        # 4) Pending drain 503 skips duplicate spool when digest matches latest pending,
        #    and spools a distinct document offline.
        def busy_503(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            del url, headers, body, timeout
            return 503, "busy"

        res_503_dup = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=busy_503,
            now=lambda: 1793100020.0,
        )
        self.assertTrue(res_503_dup.unchanged)
        self.assertFalse(res_503_dup.queued)

        other_doc = _doc()
        tracks = other_doc["tracks"]
        assert isinstance(tracks, list) and isinstance(tracks[0], dict)
        tracks[0]["play_count"] = int(tracks[0]["play_count"]) + 1
        res_503 = bs.submit_baseline(
            other_doc,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=busy_503,
            now=lambda: 1793100021.0,
        )
        self.assertTrue(res_503.queued)
        self.assertIsNone(res_503.error)

    def test_spool_dedup_last_hash_and_spool_full_and_non_list_tracks(self) -> None:
        self.assertIsNone(bs._digest_of_bytes(b'{"tracks": "not-a-list"}'))
        pending = self.state_dir / "pending"
        pending.mkdir(parents=True)
        (pending / "1793100000001-000.json").write_text(
            json.dumps(_doc()) + "\n", encoding="utf-8", newline="\n"
        )
        bs._write_state(self.state_dir, bs.tracks_digest(_doc()), 1793100000)

        def fail_net(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            del url, headers, body, timeout
            raise OSError("offline")

        res_same = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fail_net,
            now=lambda: 1793100030.0,
        )
        self.assertTrue(res_same.unchanged)
        self.assertFalse(res_same.queued)

        with mock.patch.object(bs, "MAX_PENDING_FILES", 1):
            other_doc = _doc()
            tracks = other_doc["tracks"]
            assert isinstance(tracks, list) and isinstance(tracks[0], dict)
            tracks[0]["play_count"] = int(tracks[0]["play_count"]) + 2
            res_full = bs.submit_baseline(
                other_doc,
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=fail_net,
                now=lambda: 1793100031.0,
            )
        self.assertFalse(res_full.queued)
        self.assertEqual(res_full.error, "pending baseline spool is full")

    def test_report_submit_all_outcomes_and_cli_submit_error(self) -> None:
        buf = io.StringIO()
        be.report_submit(
            buf,
            bs.SubmitResult(
                submitted=False, unchanged=True, queued=False, drained=2, error=None
            ),
        )
        be.report_submit(
            buf,
            bs.SubmitResult(
                submitted=False, unchanged=False, queued=True, drained=0, error=None
            ),
        )
        be.report_submit(
            buf,
            bs.SubmitResult(
                submitted=False, unchanged=False, queued=False, drained=0, error="err"
            ),
        )
        out_text = buf.getvalue()
        self.assertIn("pending drained: 2", out_text)
        self.assertIn("submit: unchanged; skipped", out_text)
        self.assertIn("submit: store unreachable; queued offline", out_text)

        # CLI --submit with missing token raises CannotStart (exit 2).
        err = io.StringIO()
        wiring = pcb.Wiring(
            run=bf.FakeMusic(tracks=[bf.INVENTED_TRACK]),
            now=lambda: 1793100000.0,
            stderr=err,
            platform="darwin",
            post=_ok_post,
            home=self.root / "no_token_home",
        )
        with contextlib.redirect_stderr(err):
            code = pcb.main(["--submit"], wiring=wiring)
        self.assertEqual(code, pcb.EXIT_CANNOT)
        self.assertIn("missing or empty listensmith store token", err.getvalue())

    def test_real_post_catches_http_exceptions(self) -> None:
        url = "http://127.0.0.1:47831/1/submit-baseline"
        headers = {"Authorization": f"Token {_FAKE_TOKEN}"}
        broken_fp: Any = mock.Mock(closed=False)
        broken_fp.read.side_effect = http.client.IncompleteRead(b"part")
        opener = mock.Mock()
        opener.open.side_effect = urllib.error.HTTPError(
            url, 502, "Bad Gateway", email.message.Message(), broken_fp
        )
        with mock.patch.object(bs.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(bs.real_post(url, headers, b"{}", 5.0), (502, ""))

        opener.open.side_effect = http.client.BadStatusLine("garbage")
        with (
            mock.patch.object(bs.urllib.request, "build_opener", return_value=opener),
            self.assertRaises(urllib.error.URLError),
        ):
            bs.real_post(url, headers, b"{}", 5.0)

        bad_resp = _FakeResponse(200, b"")
        opener = mock.Mock(open=mock.Mock(return_value=bad_resp))
        with (
            mock.patch.object(
                bad_resp, "read", side_effect=http.client.IncompleteRead(b"")
            ),
            mock.patch.object(bs.urllib.request, "build_opener", return_value=opener),
            self.assertRaises(urllib.error.URLError),
        ):
            bs.real_post(url, headers, b"{}", 5.0)


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
