"""Tests for `amt_collect`: state collection across jobs, runner, and atomic refresh."""

from __future__ import annotations

import dataclasses
import json
import os
import stat
import subprocess
import unittest
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import _mk_fixtures as mkfx
import amt_collect
import status_page_kit as kit

_NOW = datetime(2026, 12, 13, 16, 0, 0, tzinfo=timezone.utc)
_Handler = Callable[[Sequence[str], Path, float], subprocess.CompletedProcess[str]]


def _write_json(path: Path, data: object) -> None:
    """Write `data` as UTF-8 JSON to `path`, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")


class CollectStateTest(unittest.TestCase):
    """Verify `collect_state` across healthy, partial, degraded, and error states."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.toolbox_root = self.kit.host.script.parents[1]

    def _set_runner(self, handler: _Handler) -> None:
        def run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return handler(argv, cwd, timeout)

        self.kit.host = dataclasses.replace(self.kit.host, run=run)

    def _collect(self) -> dict[str, object]:
        return amt_collect.collect_state(
            self.kit.host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            now=_NOW,
        )

    def _install_runner_bundle(self) -> Path:
        app = self.kit.home.joinpath(*amt_collect.RUNNER_APP_REL)
        app.mkdir(parents=True, exist_ok=True)
        return app

    def _install_all_plists(self) -> None:
        for key in ("scrobbler_label", "curation_label", "backup_label"):
            self.kit.put_plist(self.kit.layout.extras[key])

    def _write_healthy_job_files(self) -> None:
        _write_json(
            self.kit.home.joinpath(*amt_collect.SCROBBLER_STATUS_REL),
            {
                "format": 1,
                "started_at": 1797170000,
                "heartbeat_at": 1797177585,
                "music_running": True,
                "playing": True,
                "queue_backlog": 0,
                "oldest_queued_at": None,
                "refused_count": 0,
                "unrecordable_count": 0,
                "last_queued_at": 1797177500,
                "last_sent_at": 1797177510,
                "last_send_error": None,
                "automation_denied": False,
                "automation_asked_at": None,
                "now_playing": {
                    "track_metadata": {
                        "artist_name": "Example Artist",
                        "track_name": "Example Song",
                        "release_name": "Example Album",
                    }
                },
            },
        )
        curation_dir = self.kit.home / "Backups" / "curation"
        _write_json(
            self.kit.home.joinpath(*amt_collect.CURATION_CONFIG_REL),
            {
                "hour": 7,
                "minute": 0,
                "keep": 30,
                "max_age_days": 7,
                "output_dir": str(curation_dir),
            },
        )
        _write_json(
            curation_dir / "music-curation-2026-12-13.json",
            {
                "schema_version": 1,
                "exported_at": "2026-12-13T07:00:12Z",
                "summary": {
                    "library_tracks_scanned": 500,
                    "tracks_exported": 120,
                    "playlists_exported": 8,
                },
            },
        )
        _write_json(
            curation_dir / "music-curation-2026-12-12.json",
            {"schema_version": 1, "exported_at": "2026-12-12T07:00:05Z", "summary": {}},
        )
        (curation_dir / "unrelated.txt").write_text(
            "ignore", encoding="utf-8", newline="\n"
        )
        _write_json(
            self.kit.home.joinpath(*amt_collect.BACKUP_CONFIG_REL),
            {
                "hour": 7,
                "minute": 30,
                "max_backup_age_days": 7,
                "max_status_age_days": 2,
                "paths": [str(self.kit.home / "Music")],
            },
        )
        _write_json(
            self.kit.home.joinpath(*amt_collect.BACKUP_STATUS_REL),
            {
                "checked_at": "2026-12-13T07:30:10Z",
                "exit_code": 0,
                "line": "ok: 1 watched folder",
            },
        )

    def test_all_jobs_and_runner_healthy(self) -> None:
        self._install_runner_bundle()
        self._install_all_plists()
        self._write_healthy_job_files()
        timeouts: list[float] = []

        def handle(
            argv: Sequence[str], cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd
            timeouts.append(timeout)
            script = Path(argv[1]).name
            if script == "runner.py":
                return mkfx.done(argv, 0, out="HEALTHY\n")
            if script == "scrobbler.py":
                payload = {
                    "format": 1,
                    "exit_code": 0,
                    "verdict": "healthy",
                    "summary": "healthy",
                    "rows": [["agent", "loaded"]],
                    "reasons": [],
                }
                return mkfx.done(argv, 0, out=json.dumps(payload) + "\n")
            if script == "curation_export.py":
                return mkfx.done(argv, 0, out="ok: latest snapshot 2026-12-13\n")
            return mkfx.done(argv, 0, out="ok: 1 watched folder downloaded\n")

        self._set_runner(handle)
        state = self._collect()
        self.assertEqual(state["format"], amt_collect.STATE_FORMAT)
        self.assertEqual(state["generated_at"], "2026-12-13T16:00:00Z")
        runner = state["runner"]
        assert isinstance(runner, dict)
        self.assertTrue(runner["installed"] and runner["healthy"])
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        self.assertEqual(
            [j["id"] for j in jobs], ["scrobbler", "curation_export", "backup_check"]
        )
        for job in jobs:
            self.assertEqual(job["verdict"], "healthy")
        self.assertEqual(
            jobs[0]["details"]["now_playing"]["track_name"], "Example Song"
        )
        self.assertEqual(jobs[1]["schedule"], {"hour": 7, "minute": 0})
        self.assertEqual(len(jobs[1]["details"]["recent_snapshots"]), 2)
        self.assertEqual(jobs[2]["last_activity_at"], "2026-12-13T07:30:10Z")
        self.assertEqual(timeouts, [amt_collect.COMMAND_TIMEOUT_S] * 4)

    def test_partial_install_marks_absent_jobs_not_installed(self) -> None:
        called: list[str] = []

        def record(
            argv: Sequence[str], cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            called.append(argv[1])
            return mkfx.done(argv, 0)

        self._set_runner(record)
        state = self._collect()
        runner = state["runner"]
        assert isinstance(runner, dict)
        self.assertFalse(runner["installed"])
        self.assertEqual(called, [])
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        for job in jobs:
            self.assertFalse(job["installed"])
            self.assertEqual(job["verdict"], "not_installed")

    def test_continue_on_error_when_one_job_times_out_or_returns_bad_json(self) -> None:
        self._install_runner_bundle()
        self._install_all_plists()

        def handle(
            argv: Sequence[str], cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            script = Path(argv[1]).name
            if script == "runner.py":
                return mkfx.done(argv, 1, out="NEEDS ATTENTION: signature mismatch\n")
            if script == "scrobbler.py":
                return mkfx.done(argv, 0, out="{not valid json")
            if script == "curation_export.py":
                raise subprocess.TimeoutExpired(argv, amt_collect.COMMAND_TIMEOUT_S)
            return mkfx.done(argv, 1, out="1 offloaded file found\n")

        self._set_runner(handle)
        state = self._collect()
        runner = state["runner"]
        assert isinstance(runner, dict)
        self.assertTrue(runner["installed"] and not runner["healthy"])
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        self.assertEqual(jobs[0]["verdict"], "error")
        self.assertIn("malformed JSON", jobs[0]["summary"])
        self.assertEqual(jobs[1]["verdict"], "error")
        self.assertIn("timed out", jobs[1]["summary"])
        self.assertEqual(jobs[2]["verdict"], "attention")

    def test_runner_timeout_oserror_and_exit_2(self) -> None:
        self._install_runner_bundle()
        cases: tuple[tuple[object, bool, str], ...] = (
            (subprocess.TimeoutExpired(["runner"], 15.0), True, "timed out"),
            (OSError("exec failed"), True, "could not run"),
            (mkfx.done(["runner"], 2, out="NOT INSTALLED\n"), False, "NOT INSTALLED"),
        )
        for outcome, expected_installed, word in cases:

            def handle(
                argv: Sequence[str], cwd: Path, timeout: float, resp: object = outcome
            ) -> subprocess.CompletedProcess[str]:
                del argv, cwd, timeout
                if isinstance(resp, BaseException):
                    raise resp
                assert isinstance(resp, subprocess.CompletedProcess)
                return resp

            self._set_runner(handle)
            runner = self._collect()["runner"]
            assert isinstance(runner, dict)
            self.assertEqual(runner["installed"], expected_installed)
            self.assertIn(word, runner["summary"])

    def test_scrobbler_attention_error_oserror_timeout_and_not_installed(self) -> None:
        self.kit.put_plist(self.kit.layout.extras["scrobbler_label"])
        cases: tuple[tuple[object, str], ...] = (
            (
                mkfx.done(
                    ["scrob"],
                    1,
                    out=json.dumps(
                        {
                            "format": 1,
                            "summary": "automation denied",
                            "reasons": [
                                {"kind": "needs attention", "text": "automation denied"}
                            ],
                        }
                    ),
                ),
                "attention",
            ),
            (
                mkfx.done(
                    ["scrob"],
                    2,
                    out=json.dumps(
                        {
                            "format": 1,
                            "summary": "not installed",
                            "reasons": [
                                {"kind": "cannot judge", "text": "not installed"}
                            ],
                        }
                    ),
                ),
                "not_installed",
            ),
            (
                mkfx.done(
                    ["scrob"],
                    2,
                    out=json.dumps(
                        {
                            "format": 1,
                            "summary": "codesign unavailable",
                            "reasons": [
                                {"kind": "cannot judge", "text": "codesign unavailable"}
                            ],
                        }
                    ),
                ),
                "error",
            ),
            (subprocess.TimeoutExpired(["scrob"], 15.0), "error"),
            (OSError("no such file"), "error"),
        )
        for outcome, expected_verdict in cases:

            def handle(
                argv: Sequence[str], cwd: Path, timeout: float, resp: object = outcome
            ) -> subprocess.CompletedProcess[str]:
                del argv, cwd, timeout
                if isinstance(resp, BaseException):
                    raise resp
                assert isinstance(resp, subprocess.CompletedProcess)
                return resp

            self._set_runner(handle)
            jobs = self._collect()["jobs"]
            assert isinstance(jobs, list)
            self.assertEqual(jobs[0]["verdict"], expected_verdict)

    def test_curation_and_backup_oserror_exit_2_and_malformed_files(self) -> None:
        self.kit.put_plist(self.kit.layout.extras["curation_label"])
        self.kit.put_plist(self.kit.layout.extras["backup_label"])
        curation_cfg = self.kit.home.joinpath(*amt_collect.CURATION_CONFIG_REL)
        curation_cfg.parent.mkdir(parents=True, exist_ok=True)
        curation_cfg.write_text("not json", encoding="utf-8", newline="\n")
        backup_cfg = self.kit.home.joinpath(*amt_collect.BACKUP_CONFIG_REL)
        backup_cfg.parent.mkdir(parents=True, exist_ok=True)
        backup_cfg.write_text("[]", encoding="utf-8", newline="\n")

        def handle(
            argv: Sequence[str], cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            if Path(argv[1]).name == "curation_export.py":
                raise OSError("missing binary")
            return mkfx.done(argv, 2, err="config unreadable\n")

        self._set_runner(handle)
        jobs = self._collect()["jobs"]
        assert isinstance(jobs, list)
        self.assertEqual(jobs[1]["verdict"], "error")
        self.assertEqual(jobs[2]["verdict"], "error")

    def test_edge_cases_in_snapshot_scan_and_partial_configs(self) -> None:
        self._install_all_plists()
        _write_json(
            self.kit.home.joinpath(*amt_collect.SCROBBLER_STATUS_REL),
            {"heartbeat_at": True, "now_playing": None},
        )
        curation_cfg = self.kit.home.joinpath(*amt_collect.CURATION_CONFIG_REL)
        empty_dir = self.kit.home / "empty-curation"
        _write_json(
            curation_cfg, {"hour": True, "minute": 0, "output_dir": str(empty_dir)}
        )
        _write_json(self.kit.home.joinpath(*amt_collect.BACKUP_CONFIG_REL), {})
        _write_json(
            self.kit.home.joinpath(*amt_collect.BACKUP_STATUS_REL),
            {"checked_at": "", "line": "", "exit_code": True},
        )
        self._set_runner(
            lambda argv, cwd, timeout: (
                mkfx.done(argv, 0, out=json.dumps({"format": 1, "summary": ""}))
                if Path(argv[1]).name == "scrobbler.py"
                else mkfx.done(argv, 0, out="\n")
            )
        )
        jobs = self._collect()["jobs"]
        assert isinstance(jobs, list)
        self.assertIsNone(jobs[0]["details"]["now_playing"])
        self.assertIsNone(jobs[1]["schedule"])

        empty_dir.mkdir(parents=True)
        jobs2 = self._collect()["jobs"]
        assert isinstance(jobs2, list)
        self.assertEqual(jobs2[1]["details"]["recent_snapshots"], [])

        (empty_dir / "music-curation-2026-12-13.json").write_text(
            "bad", encoding="utf-8", newline="\n"
        )
        jobs3 = self._collect()["jobs"]
        assert isinstance(jobs3, list)
        self.assertEqual(jobs3[1]["last_activity_at"], "2026-12-13T00:00:00Z")

        _write_json(empty_dir / "music-curation-2026-12-13.json", {"schema_version": 1})
        self._collect()
        _write_json(curation_cfg, {"hour": 7, "minute": 0})
        self._collect()

    def test_snapshot_scan_skips_symlinks_invalid_dates_and_oserrors(self) -> None:
        curation_dir = self.kit.home / "curation-guard"
        curation_dir.mkdir(parents=True)
        outside = self.kit.home / "outside.json"
        _write_json(outside, {"schema_version": 1})
        (curation_dir / "music-curation-2026-12-14.json").symlink_to(outside)
        (curation_dir / "music-curation-2026-02-30.json").write_text(
            "{}", encoding="utf-8", newline="\n"
        )
        good = curation_dir / "music-curation-2026-12-13.json"
        _write_json(good, {"schema_version": 1})
        vanished = curation_dir / "music-curation-2026-12-12.json"
        _write_json(vanished, {"schema_version": 1})

        info, _ = amt_collect._scan_curation_snapshots(curation_dir, _NOW)
        recent = info["recent_snapshots"]
        assert isinstance(recent, list)
        self.assertEqual(
            [row["filename"] for row in recent],
            ["music-curation-2026-12-13.json", "music-curation-2026-12-12.json"],
        )

        # Vanished entry during stat is skipped without aborting.
        real_scandir = os.scandir

        class _VanishingEntry:
            def __init__(self, inner: os.DirEntry[str]) -> None:
                self._inner = inner
                self.name = inner.name
                self.path = inner.path

            def is_file(self, *, follow_symlinks: bool = True) -> bool:
                return self._inner.is_file(follow_symlinks=follow_symlinks)

            def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
                if self.name == vanished.name:
                    raise FileNotFoundError(self.path)
                return self._inner.stat(follow_symlinks=follow_symlinks)

        class _ScanCtx:
            def __init__(self, path: Path) -> None:
                self._ctx = real_scandir(path)

            def __enter__(self) -> list[_VanishingEntry]:
                return [_VanishingEntry(e) for e in self._ctx.__enter__()]

            def __exit__(self, *args: object) -> None:
                self._ctx.__exit__(None, None, None)

        with mock.patch.object(os, "scandir", side_effect=_ScanCtx):
            info2, _ = amt_collect._scan_curation_snapshots(curation_dir, _NOW)
        self.assertEqual(info2["recent_snapshots"], [recent[0]])
        with mock.patch.object(os, "scandir", side_effect=PermissionError("denied")):
            self.assertEqual(
                amt_collect._scan_curation_snapshots(curation_dir, _NOW), ({}, None)
            )

    def test_unix_to_iso_returns_none_for_non_finite_and_out_of_range(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf"), 1e20, -1e20, 10**400):
            with self.subTest(bad=bad):
                self.assertIsNone(amt_collect._unix_to_iso(bad))

    def test_refresh_writes_state_html_and_build_record_atomically_0600(self) -> None:
        self._set_runner(lambda argv, cwd, timeout: mkfx.done(argv, 0))
        target = self.kit.home / "state-out"
        rc = amt_collect.refresh(
            self.kit.host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            state_dir=target,
            now=_NOW,
        )
        self.assertEqual(rc, 0)
        state_file = target / amt_collect.STATE_FILE_NAME
        html_file = target / amt_collect.STATUS_HTML_NAME
        self.assertEqual(stat.S_IMODE(state_file.stat().st_mode), kit.FILE_MODE)
        self.assertEqual(stat.S_IMODE(html_file.stat().st_mode), kit.FILE_MODE)
        self.assertEqual(
            json.loads(state_file.read_text(encoding="utf-8"))["format"], 1
        )
        self.assertIn("Content-Security-Policy", html_file.read_text(encoding="utf-8"))
        record = kit.read_build_record(target)
        assert record is not None
        self.assertTrue(record.ok)


if __name__ == "__main__":
    unittest.main()
