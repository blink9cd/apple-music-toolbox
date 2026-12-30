"""Tests for baseline HTTP submission, change detection, offline spool, and CLI flags.

All HTTP calls go through an injected fake `PostFn` (no real network), and all Music.app
calls go through `baseline_fixtures.FakeMusic` (no real ``osascript``). POSIX mode
assertions are guarded by ``os.name == "posix"`` so the suite runs on Windows and macOS.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import stat
import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import baseline_fixtures as bf  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_map  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_schema  # noqa: E402 - import follows the sys.path bootstrap above
import baseline_submit as bs  # noqa: E402 - import follows the sys.path bootstrap above
import play_count_baseline as pcb  # noqa: E402 - import follows the sys.path bootstrap above
from baseline_cli_fixtures import (  # noqa: E402 - import follows the sys.path bootstrap above
    NOW as _NOW,
    SECOND as _SECOND,
)

#: An invented write token used across submission tests (never a real secret).
_FAKE_TOKEN = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"


def _doc(
    tracks: list[bf.baseline_rows.RawTrack] | None = None,
    *,
    captured_at: int = int(_NOW),
) -> dict[str, object]:
    """Build a schema-valid baseline document from invented tracks."""
    rows = [bf.INVENTED_TRACK] if tracks is None else tracks
    document, _ = baseline_map.build_document(
        rows, captured_at=captured_at, version=pcb.VERSION
    )
    return document


class SubmitUnitTest(unittest.TestCase):
    """Unit tests for `baseline_submit` with an injected fake `post`."""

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

    def test_submit_skips_when_tracks_unchanged(self) -> None:
        calls: list[tuple[str, dict[str, str], bytes, float]] = []

        def fake_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            calls.append((url, dict(headers), body, timeout))
            return 200, '{"status": "ok"}'

        doc1 = _doc(captured_at=1793100000)
        res1 = bs.submit_baseline(
            doc1,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fake_post,
            now=lambda: 1793100005.0,
        )
        self.assertEqual(
            res1,
            bs.SubmitResult(
                submitted=True, unchanged=False, queued=False, drained=0, error=None
            ),
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            calls[0][0], f"http://127.0.0.1:{bs.DEFAULT_STORE_PORT}/1/submit-baseline"
        )
        self.assertEqual(calls[0][1]["Authorization"], f"Token {_FAKE_TOKEN}")
        self.assertEqual(calls[0][1]["Content-Type"], "application/json")

        state_file = self.state_dir / "state.json"
        self.assertTrue(state_file.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(state_file).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(self.state_dir).st_mode), 0o700)
        state = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["last_hash"], bs.tracks_digest(doc1))
        self.assertEqual(state["last_success_at"], 1793100005)

        # Same tracks, newer captured_at: must skip without calling post.
        doc2 = _doc(captured_at=1793100999)
        self.assertEqual(bs.tracks_digest(doc1), bs.tracks_digest(doc2))
        res2 = bs.submit_baseline(
            doc2,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fake_post,
            now=lambda: 1793101000.0,
        )
        self.assertEqual(
            res2,
            bs.SubmitResult(
                submitted=False, unchanged=True, queued=False, drained=0, error=None
            ),
        )
        self.assertEqual(len(calls), 1)

    def test_submit_spools_to_pending_on_connection_error_and_drains_next_run(
        self,
    ) -> None:
        doc1 = _doc(tracks=[bf.INVENTED_TRACK], captured_at=1793100000)

        def fail_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            raise ConnectionRefusedError("connection refused")

        res1 = bs.submit_baseline(
            doc1,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fail_post,
            now=lambda: 1793100010.0,
        )
        self.assertEqual(
            res1,
            bs.SubmitResult(
                submitted=False, unchanged=False, queued=True, drained=0, error=None
            ),
        )
        pending_dir = self.state_dir / "pending"
        pending_files = sorted(pending_dir.glob("*.json"))
        self.assertEqual(len(pending_files), 1)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(pending_dir).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(pending_files[0]).st_mode), 0o600)
        spooled = json.loads(pending_files[0].read_text(encoding="utf-8"))
        self.assertEqual(baseline_schema.findings(spooled), [])
        self.assertEqual(spooled["captured_at"], 1793100000)

        # Next run with a new snapshot: drains pending oldest-first, deletes it, submits new.
        sent_captured_at: list[int] = []

        def ok_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            payload = json.loads(body.decode("utf-8"))
            sent_captured_at.append(int(payload["captured_at"]))
            return 200, '{"status": "ok"}'

        updated = dataclasses.replace(bf.INVENTED_TRACK, played_count=8)
        doc2 = _doc(tracks=[updated], captured_at=1793100200)
        res2 = bs.submit_baseline(
            doc2,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=ok_post,
            now=lambda: 1793100210.0,
        )
        self.assertEqual(
            res2,
            bs.SubmitResult(
                submitted=True, unchanged=False, queued=False, drained=1, error=None
            ),
        )
        self.assertEqual(sent_captured_at, [1793100000, 1793100200])
        self.assertEqual(list(pending_dir.glob("*.json")), [])

    def test_submit_spools_on_503(self) -> None:
        def busy_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            return 503, '{"code": 503, "error": "server busy"}'

        res = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=busy_post,
            now=lambda: 1793100020.0,
        )
        self.assertTrue(res.queued)
        self.assertFalse(res.submitted)
        self.assertIsNone(res.error)
        self.assertEqual(len(list((self.state_dir / "pending").glob("*.json"))), 1)

    def test_submit_refuses_400_or_401_without_deleting_or_succeeding(self) -> None:
        # Pre-seed a pending file so we verify 4xx leaves pending files untouched.
        pending_dir = self.state_dir / "pending"
        pending_dir.mkdir(parents=True, exist_ok=True)
        pending_file = pending_dir / "1793100000000.json"
        pending_doc = _doc(captured_at=1793100000)
        pending_file.write_text(json.dumps(pending_doc), encoding="utf-8", newline="\n")

        for status in (400, 401):
            with self.subTest(status=status):

                def reject_post(
                    url: str,
                    headers: Mapping[str, str],
                    body: bytes,
                    timeout: float,
                    code: int = status,
                ) -> tuple[int, str]:
                    return (
                        code,
                        f"rejected {_FAKE_TOKEN} {bf.INVENTED_TRACK.name}",
                    )

                res = bs.submit_baseline(
                    _doc(tracks=[_SECOND], captured_at=1793100500),
                    state_dir=self.state_dir,
                    token_path=self.token_path,
                    port=bs.DEFAULT_STORE_PORT,
                    post=reject_post,
                    now=lambda: 1793100505.0,
                )
                self.assertIsNotNone(res.error)
                self.assertTrue(res.rejected)
                assert res.error is not None
                self.assertFalse(res.submitted)
                self.assertFalse(res.queued)
                self.assertNotIn(_FAKE_TOKEN, res.error)
                self.assertNotIn(bf.INVENTED_TRACK.name, res.error)
                self.assertNotIn(bf.INVENTED_TRACK.artist, res.error)
                self.assertNotIn(_SECOND.name, res.error)
                self.assertTrue(pending_file.is_file())
                self.assertFalse((self.state_dir / "state.json").exists())

    def test_submit_missing_token_returns_error(self) -> None:
        missing_token = self.root / "no_such_token"
        called = False

        def never_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            nonlocal called
            called = True
            return 200, "ok"

        res = bs.submit_baseline(
            _doc(),
            state_dir=self.state_dir,
            token_path=missing_token,
            port=bs.DEFAULT_STORE_PORT,
            post=never_post,
        )
        self.assertIsNotNone(res.error)
        self.assertFalse(res.submitted)
        self.assertFalse(called)

    def test_resolve_store_port_default_and_override(self) -> None:
        home = self.root / "home"
        self.assertEqual(bs.resolve_store_port(home), bs.DEFAULT_STORE_PORT)

        cfg = home / ".config" / "listensmith" / "scrobbler.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(
            json.dumps({"store_port": 48999}), encoding="utf-8", newline="\n"
        )
        self.assertEqual(bs.resolve_store_port(home), 48999)

        # Invalid values fall back to default.
        for bad in (True, 0, 70000, "48999", None):
            with self.subTest(bad=bad):
                cfg.write_text(
                    json.dumps({"store_port": bad}), encoding="utf-8", newline="\n"
                )
                self.assertEqual(bs.resolve_store_port(home), bs.DEFAULT_STORE_PORT)

    def test_default_state_dir(self) -> None:
        home = Path("/fake/home")
        self.assertEqual(
            bs.default_state_dir(home),
            home
            / "Library"
            / "Application Support"
            / "apple_music_toolbox"
            / "play_count_baseline",
        )

    def test_same_millisecond_pending_files_sort_oldest_first(self) -> None:
        def fail_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            raise ConnectionRefusedError("offline")

        doc1 = _doc(tracks=[bf.INVENTED_TRACK], captured_at=1793100001)
        doc2 = _doc(tracks=[_SECOND], captured_at=1793100002)
        same_clock = lambda: 1793100010.0  # noqa: E731

        res1 = bs.submit_baseline(
            doc1,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fail_post,
            now=same_clock,
        )
        res2 = bs.submit_baseline(
            doc2,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=fail_post,
            now=same_clock,
        )
        self.assertTrue(res1.queued)
        self.assertTrue(res2.queued)
        names = [p.name for p in sorted((self.state_dir / "pending").glob("*.json"))]
        self.assertEqual(names, ["1793100010000-000.json", "1793100010000-001.json"])

        sent: list[int] = []

        def ok_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            sent.append(int(json.loads(body.decode("utf-8"))["captured_at"]))
            return 200, '{"status": "ok"}'

        res3 = bs.submit_baseline(
            doc2,
            state_dir=self.state_dir,
            token_path=self.token_path,
            port=bs.DEFAULT_STORE_PORT,
            post=ok_post,
            now=lambda: 1793100020.0,
        )
        self.assertEqual(res3.drained, 2)
        self.assertTrue(res3.unchanged)
        self.assertEqual(sent, [1793100001, 1793100002])

    def test_oserror_during_spool_or_state_write_returns_non_leaking_error(
        self,
    ) -> None:
        def fail_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            raise ConnectionRefusedError("offline")

        def ok_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            return 200, '{"status": "ok"}'

        secret_msg = f"disk full at {self.root} {_FAKE_TOKEN}"
        with mock.patch.object(
            bs.atomic_write, "create_bytes", side_effect=OSError(secret_msg)
        ):
            spool_res = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=fail_post,
                now=lambda: 1793100010.0,
            )
        self.assertFalse(spool_res.queued)
        self.assertIsNotNone(spool_res.error)
        assert spool_res.error is not None
        self.assertNotIn(str(self.root), spool_res.error)
        self.assertNotIn(_FAKE_TOKEN, spool_res.error)

        with mock.patch.object(
            bs.atomic_write, "replace_bytes", side_effect=PermissionError(secret_msg)
        ):
            state_res = bs.submit_baseline(
                _doc(),
                state_dir=self.state_dir,
                token_path=self.token_path,
                port=bs.DEFAULT_STORE_PORT,
                post=ok_post,
                now=lambda: 1793100010.0,
            )
        self.assertFalse(state_res.submitted)
        self.assertIsNotNone(state_res.error)
        assert state_res.error is not None
        self.assertNotIn(str(self.root), state_res.error)
        self.assertNotIn(_FAKE_TOKEN, state_res.error)


class CliSubmitTest(unittest.TestCase):
    """CLI tests for `--submit`, `--if-running`, and preserved `--output` mode."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.home = self.root / "home"
        token = self.home / ".config" / "listensmith" / "token"
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(_FAKE_TOKEN + "\n", encoding="utf-8", newline="\n")
        if os.name == "posix":
            os.chmod(token, 0o600)

    def _run(
        self,
        music: bf.FakeMusic,
        argv: list[str],
        *,
        post: bs.PostFn | None = None,
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        wiring = pcb.Wiring(
            run=music,
            now=lambda: _NOW,
            stderr=err,
            platform="darwin",
            post=post or bs.real_post,
            home=self.home,
        )
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = pcb.main(argv, wiring=wiring)
            except SystemExit as stop:
                code = int(stop.code or 0)
        return code, out.getvalue(), err.getvalue()

    def test_cli_if_running_exits_0_when_music_not_running(self) -> None:
        music = bf.FakeMusic(running=False, tracks=[bf.INVENTED_TRACK])
        code, _out, err = self._run(music, ["--submit", "--if-running"])
        self.assertEqual(code, 0)
        self.assertEqual(music.kinds(), [bf.IS_RUNNING])
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("not running", err.lower())

    def test_cli_output_mode_preserved(self) -> None:
        target = self.root / "baseline.json"
        music = bf.FakeMusic(tracks=[bf.INVENTED_TRACK])
        code, _out, _err = self._run(music, ["--output", str(target)])
        self.assertEqual(code, 0)
        self.assertTrue(target.is_file())
        doc = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(baseline_schema.findings(doc), [])
        self.assertEqual(doc["captured_at"], int(_NOW))

    def test_cli_submit_and_output_mutually_exclusive(self) -> None:
        music = bf.FakeMusic(tracks=[bf.INVENTED_TRACK])
        code, _out, _err = self._run(
            music, ["--submit", "--output", str(self.root / "b.json")]
        )
        self.assertEqual(code, 2)
        self.assertEqual(music.calls, [])

    def test_cli_submit_end_to_end(self) -> None:
        posted: list[bytes] = []

        def fake_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            posted.append(body)
            return 200, '{"status": "ok"}'

        music = bf.FakeMusic(tracks=[bf.INVENTED_TRACK])
        code, _out, err = self._run(music, ["--submit"], post=fake_post)
        self.assertEqual(code, 0)
        self.assertEqual(len(posted), 1)
        self.assertNotIn(_FAKE_TOKEN, err)
        self.assertNotIn(bf.INVENTED_TRACK.name, err)

    def test_cli_submit_4xx_exits_1(self) -> None:
        def reject_post(
            url: str, headers: Mapping[str, str], body: bytes, timeout: float
        ) -> tuple[int, str]:
            return 401, f"unauthorized {_FAKE_TOKEN}"

        music = bf.FakeMusic(tracks=[bf.INVENTED_TRACK])
        code, _out, err = self._run(music, ["--submit"], post=reject_post)
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)
        self.assertNotIn(_FAKE_TOKEN, err)


if __name__ == "__main__":
    unittest.main()
