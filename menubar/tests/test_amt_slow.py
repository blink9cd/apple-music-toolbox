"""A slow probe keeps its last answer in `state.json`, and says so by a structured mark."""

from __future__ import annotations

import dataclasses
import json
import os
import stat
import subprocess
import sys
import threading
import time
import unittest
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

import _amt_fixtures as fx
import _mk_fixtures as mkfx
import amt_answers
import amt_collect
import amt_lock

_NOW = datetime(2026, 12, 13, 16, 0, 0, tzinfo=timezone.utc)
_LATER = _NOW + timedelta(minutes=5)
#: The verdicts a tray built before the slow mark can read; any other fails its decoding.
_OLD_VERDICTS = {"healthy", "attention", "error", "not_installed"}
_SCROBBLER_OK = json.dumps(
    {"format": 1, "summary": "healthy", "rows": [["agent", "loaded"]], "reasons": []}
)
#: How a probe can be late: past its limit, or saying so itself.
_LATE: tuple[BaseException | int, ...] = (
    subprocess.TimeoutExpired(["probe"], 120.0),
    75,
)


@unittest.skipIf(sys.platform == "win32", "a refresh takes a POSIX lock")
class ProbeCase(unittest.TestCase):
    """Refresh over scripted probes, each answering, failing, or running late."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.target = self.kit.home / "state-out"
        self.answers: dict[str, BaseException | tuple[int, str]] = {}
        self.kit.host = dataclasses.replace(self.kit.host, run=self._run)
        for key in (
            "scrobbler_label",
            "curation_label",
            "backup_label",
            "baseline_label",
        ):
            self.kit.put_plist(self.kit.layout.extras[key])
        self.kit.home.joinpath(*amt_collect.RUNNER_APP_REL).mkdir(parents=True)
        self._answer_all(0)

    def _run(
        self, argv: Sequence[str], *, cwd: Path, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        del cwd, timeout
        answer = self.answers[Path(argv[1]).stem]
        if isinstance(answer, BaseException):
            raise answer
        return mkfx.done(argv, answer[0], out=answer[1])

    def _answer_all(self, code: int) -> None:
        self.answers = {
            "runner": (code, "runner line\n"),
            "scrobbler": (code, _SCROBBLER_OK),
            "curation_export": (code, "curation line\n"),
            "backup_check": (code, "backup line\n"),
            "play_count_baseline": (code, "baseline line\n"),
        }

    def _late_all(self, late: BaseException | int) -> None:
        answer = late if isinstance(late, BaseException) else (late, "late line\n")
        self.answers = dict.fromkeys(self.answers, answer)

    def _refresh(self, now: datetime = _NOW) -> int:
        root = self.kit.host.script.parents[1]
        return amt_collect.refresh(
            self.kit.host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=root,
            state_dir=self.target,
            now=now,
        )

    @property
    def _state_file(self) -> Path:
        return self.target / amt_collect.STATE_FILE_NAME

    def _state(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self._state_file.read_text("utf-8"))
        return loaded

    def _rewrite(self, state: object) -> None:
        self._state_file.write_text(json.dumps(state), encoding="utf-8", newline="\n")


class SlowProbeTest(ProbeCase):
    """What a refresh writes when a probe runs late."""

    def test_a_late_probe_holds_the_last_good_answer(self) -> None:
        for late in _LATE:
            with self.subTest(late=late):
                self._answer_all(0)
                self._refresh()
                self._late_all(late)
                self._refresh(_LATER)
                state = self._state()
                for held in (state["runner"], *state["jobs"]):
                    self.assertIs(held["slow"], True)
                    self.assertEqual(held["answered_at"], "2026-12-13T16:00:00Z")
                self.assertIs(state["runner"]["healthy"], True)
                self.assertEqual(state["runner"]["summary"], "runner line")
                self.assertEqual([j["verdict"] for j in state["jobs"]], ["healthy"] * 4)
                self.assertEqual(state["jobs"][1]["summary"], "curation line")
                rows = state["jobs"][0]["details"]["rows"]
                self.assertEqual(rows, [["agent", "loaded"]])

    def test_a_late_probe_holds_a_known_failure_across_many_refreshes(self) -> None:
        self._answer_all(1)
        self._refresh()
        self._late_all(_LATE[0])
        for minutes in (5, 10, 15):
            self._refresh(_NOW + timedelta(minutes=minutes))
        state = self._state()
        self.assertEqual([j["verdict"] for j in state["jobs"]], ["attention"] * 4)
        self.assertEqual(state["jobs"][2]["reasons"], ["backup line"])
        self.assertEqual(state["jobs"][2]["answered_at"], "2026-12-13T16:00:00Z")
        self.assertIs(state["runner"]["healthy"], False)

    def test_a_late_probe_with_no_earlier_answer_is_waiting(self) -> None:
        self._late_all(_LATE[0])
        self._refresh()
        self._refresh(_LATER)
        state = self._state()
        for waiting in (state["runner"], *state["jobs"]):
            self.assertIs(waiting["installed"], True)
            self.assertIs(waiting["slow"], True)
            self.assertIsNone(waiting["answered_at"])
            self.assertEqual(waiting["summary"], amt_answers.WAITING_SUMMARY)
        self.assertNotIn("rows", state["jobs"][0]["details"])

    def test_an_answer_ends_the_slowness(self) -> None:
        self._late_all(_LATE[0])
        self._refresh()
        self._answer_all(0)
        self._refresh(_LATER)
        for job in self._state()["jobs"]:
            self.assertIs(job["slow"], False)
            self.assertEqual(job["answered_at"], "2026-12-13T16:05:00Z")

    def test_not_installed_is_never_held_as_an_answer(self) -> None:
        plist = self.kit.put_plist(self.kit.layout.extras["backup_label"])
        plist.unlink()
        self._refresh()
        self.assertIs(self._state()["jobs"][2]["slow"], False)
        plist.write_bytes(b"invented plist")
        self._late_all(_LATE[0])
        self._refresh(_LATER)
        self.assertIsNone(self._state()["jobs"][2]["answered_at"])

    def test_exit_2_is_a_failure_even_while_a_later_probe_is_late(self) -> None:
        # What `curation_export --mode status` prints for a folder that is gone.
        self.answers["curation_export"] = (2, "output directory is missing\n")
        self.answers["scrobbler"] = (2, json.dumps({"summary": "agent not loaded"}))
        self._refresh()
        for now in (_NOW, _LATER):
            jobs = self._state()["jobs"]
            self.assertEqual([j["verdict"] for j in jobs[:2]], ["error"] * 2)
            self.assertEqual(jobs[1]["reasons"], ["output directory is missing"])
            page = (self.target / amt_collect.STATUS_HTML_NAME).read_text("utf-8")
            self.assertIn('<span class="st bad">Error</span>', page)
            self.assertNotIn("Cannot Judge", page)
            self.assertNotIn("cannot_judge", jobs[1])
            self.assertIs(jobs[1]["slow"], now is _LATER)
            self._late_all(_LATE[0])
            self._refresh(_LATER)

    def test_an_old_state_file_gives_the_answer_to_hold(self) -> None:
        self._answer_all(1)
        self._refresh()
        old = self._state()
        for entry in (old["runner"], *old["jobs"]):
            for key in ("slow", "answered_at"):
                entry.pop(key, None)
        self._rewrite(old)
        self._late_all(_LATE[0])
        self._refresh(_LATER)
        for held in (self._state()["runner"], *self._state()["jobs"]):
            self.assertEqual(held["answered_at"], old["generated_at"])
        self.assertEqual(self._state()["jobs"][1]["verdict"], "attention")

    def test_a_damaged_answer_time_falls_back_to_the_files_own(self) -> None:
        damaged: tuple[object, ...] = (
            "soon",
            "",
            7,
            "2026-12-13",
            "2026-02-30T16:00:00Z",
            "2026-12-13T4:00:00Z",
            "2026-12-13T16:00:00",
        )
        for when in damaged:
            with self.subTest(when=when):
                self._answer_all(1)
                self._refresh()
                state = self._state()
                for entry in (state["runner"], *state["jobs"]):
                    entry["answered_at"] = when
                self._rewrite(state)
                self._late_all(_LATE[0])
                self._refresh(_LATER)
                held = self._state()
                for entry in (held["runner"], *held["jobs"]):
                    self.assertEqual(entry["answered_at"], state["generated_at"])
                self.assertEqual(held["jobs"][1]["verdict"], "attention")
                # With the file's own time damaged too, nothing dates the answer.
                state["generated_at"] = when
                self._rewrite(state)
                self._refresh(_LATER)
                self.assertIsNone(self._state()["jobs"][1]["answered_at"])

    def test_a_damaged_activity_time_costs_only_itself(self) -> None:
        # The tray refuses the whole file over one time it cannot read, so a damaged one in
        # a job's own file would hide every job. The second form is one Python alone takes.
        folder = self.kit.home / "curation"
        config = {"output_dir": str(folder)}
        for damaged in ("soon", "2026-12-13 07:30:10+00:00"):
            files = {
                self.kit.home.joinpath(*amt_collect.CURATION_CONFIG_REL): config,
                folder / "music-curation-2026-12-13.json": {"exported_at": damaged},
                self.kit.home.joinpath(*amt_collect.BACKUP_STATUS_REL): {
                    "checked_at": damaged
                },
            }
            for path, document in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
            self._refresh()
            for job in self._state()["jobs"]:
                with self.subTest(damaged=damaged, job=job["id"]):
                    self.assertIsNone(job["last_activity_at"])
                    self.assertEqual(job["verdict"], "healthy")

    def test_a_damaged_state_file_is_waiting_never_a_crash(self) -> None:
        self._late_all(_LATE[0])
        damaged: tuple[object, ...] = (
            [],
            {"format": 99},
            {"format": 1, "jobs": 7, "runner": 7},
            {"format": 1, "jobs": [7, {"id": 7}], "runner": {}},
            {"format": 1, "jobs": [{"id": "scrobbler", "installed": True}]},
            {
                "format": 1,
                "runner": {"installed": True},
                "jobs": [
                    {"id": "scrobbler", "installed": True, "verdict": "odd"},
                    {"id": "backup_check", "installed": True, "verdict": "healthy"},
                ],
            },
        )
        self.target.mkdir()
        for document in damaged:
            with self.subTest(document=document):
                self._rewrite(document)
                self.assertEqual(self._refresh(), 0)
                state = self._state()
                for waiting in (state["runner"], *state["jobs"]):
                    self.assertIsNone(waiting["answered_at"])

    def test_a_held_answer_with_damaged_words_keeps_its_verdict(self) -> None:
        self._refresh()
        state = self._state()
        state["jobs"][0].update(summary=7, reasons=7, details=7, verdict="error")
        state["jobs"][1].update(reasons=["kept", 7])
        self._rewrite(state)
        self._late_all(_LATE[0])
        self._refresh(_LATER)
        jobs = self._state()["jobs"]
        self.assertEqual((jobs[0]["verdict"], jobs[0]["summary"]), ("error", "error"))
        self.assertEqual(jobs[0]["reasons"], [])
        self.assertEqual(jobs[1]["reasons"], ["kept"])

    def test_an_older_tray_can_read_every_verdict(self) -> None:
        for late in (*_LATE, 0, 1, 2, 3):
            self._late_all(late)
            self._refresh()
            verdicts = {job["verdict"] for job in self._state()["jobs"]}
            self.assertLessEqual(verdicts, _OLD_VERDICTS)
            self.assertEqual(self._state()["format"], 1)


class RefreshBoundTest(ProbeCase):
    """How many probes, and how many refreshes, run at once."""

    def test_two_probes_at_a_time_and_never_more(self) -> None:
        pair = threading.Barrier(2)
        counting = threading.Lock()
        started = 0
        running: list[int] = []
        peak: list[int] = []

        def run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            nonlocal started
            with counting:
                started += 1
                wait_on_pair = started <= amt_collect.PROBES_AT_ONCE
                running.append(1)
                peak.append(len(running))
            if wait_on_pair:
                # Both of the first pair must be here at once, or the barrier breaks.
                pair.wait(timeout=60)
            time.sleep(0.02)
            done = self._run(argv, cwd=cwd, timeout=timeout)
            with counting:
                running.pop()
            return done

        self.kit.host = dataclasses.replace(self.kit.host, run=run)
        self.assertEqual(self._refresh(), 0)
        self.assertEqual(max(peak), amt_collect.PROBES_AT_ONCE)

    def test_a_second_refresh_is_refused_while_one_runs(self) -> None:
        self.target.mkdir()
        with amt_lock.refresh_lock(self.target) as held:
            self.assertTrue(held)
            self.assertEqual(self._refresh(), 75)
            self.assertFalse(self._state_file.exists())
        self.assertIn("already", self.kit.err.getvalue())
        self.assertEqual(self._refresh(), 0)

    def test_a_planted_link_is_never_followed_as_the_lock(self) -> None:
        self.target.mkdir()
        victim = self.kit.home / "victim"
        (self.target / amt_lock.LOCK_NAME).symlink_to(victim)
        with self.assertRaises(OSError):
            self._refresh()
        self.assertFalse(victim.exists())

    def test_lock_creates_nested_parents_tightens_mode_and_refuses_foreign_owner(
        self,
    ) -> None:
        nested = self.kit.home / "deep" / "nested" / "state"
        with amt_lock.refresh_lock(nested) as held:
            self.assertTrue(held)
        lock_file = nested / amt_lock.LOCK_NAME
        lock_file.chmod(0o644)
        with amt_lock.refresh_lock(nested) as held:
            self.assertTrue(held)
        self.assertEqual(stat.S_IMODE(lock_file.stat().st_mode), 0o600)
        foreign = os.stat_result((0o040700, 0, 0, 1, -1, 0, 0, 0, 0, 0))
        with (
            mock.patch.object(amt_lock.os, "fstat", return_value=foreign),
            self.assertRaises(PermissionError),
        ):
            with amt_lock.refresh_lock(nested):
                pass  # pragma: no cover - refused before yield


if __name__ == "__main__":
    unittest.main()
