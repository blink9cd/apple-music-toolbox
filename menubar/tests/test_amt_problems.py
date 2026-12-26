"""What names each problem in `state.json`, from the tools' answers to the entry's words.

The tray acknowledges a problem by its cause, so each test checks that the failure keeps its
cause while it lasts and that the next one has another. Every line is invented, in the words
its tool uses.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_problems
from amt_problems import Problem
from test_amt_slow import _LATER, ProbeCase

_LATE = subprocess.TimeoutExpired(["probe"], 120.0)


def _status(*reasons: Mapping[str, object]) -> str:
    """One `scrobbler.py status --json` answer with `reasons`."""
    return json.dumps({"format": 1, "summary": "x", "rows": [], "reasons": reasons})


@unittest.skipIf(sys.platform == "win32", "a refresh takes a POSIX lock")
class EntryProblemsTest(ProbeCase):
    """The problems each job's entry carries after a refresh."""

    def problems(self, index: int) -> Any:  # noqa: ANN401 - decoded JSON
        """The problems of the job at `index` in the state just written."""
        return self._state()["jobs"][index]["problems"]

    def test_a_healthy_job_has_none(self) -> None:
        self._refresh()
        self.assertEqual([self.problems(index) for index in range(4)], [[], [], [], []])

    def test_each_scrobbler_reason_is_one_with_the_tools_cause(self) -> None:
        moving = {
            "kind": "needs attention",
            "text": "the app's heartbeat is 200 s old",
            "cause": "no heartbeat since 1797177400",
        }
        fixed = {"kind": "cannot judge", "text": "launchctl gave an unexpected answer"}
        late = {
            "kind": "cannot judge",
            "text": "the signature was not checked: codesign ran out of time",
            "timed_out": True,
        }
        self.answers["scrobbler"] = (2, _status(moving, fixed, late))
        self._refresh()
        self.assertEqual(
            self.problems(0),
            [
                {
                    "text": moving["text"],
                    "verdict": "attention",
                    "cause": moving["cause"],
                },
                {"text": fixed["text"], "verdict": "error"},
            ],
        )

    def test_an_answer_that_left_checks_out_names_them(self) -> None:
        # A healthy answer too: the scrobbler forgets a refused token when it restarts.
        topics = ["automation", "send"]
        for name, index in (
            ("scrobbler", 0),
            ("curation_export", 1),
            ("play_count_baseline", 3),
        ):
            for code in (0, 1):
                with self.subTest(name=name, code=code):
                    made = json.loads(_status()) | {"unchecked": [*topics, 3]}
                    self.answers[name] = (code, json.dumps(made))
                    self._refresh()
                    entry = self._state()["jobs"][index]
                    self.assertEqual(entry["unchecked_topics"], topics)
                    self.assertIs(entry["unchecked"], False)

    def test_a_late_check_that_is_named_leaves_the_rest_checked(self) -> None:
        # The tool's own list is the word on what was not looked at. Without one, a late
        # check may have been any of them.
        late = {"kind": "cannot judge", "text": "runner check timed out"}
        late_status = json.loads(_status(late | {"timed_out": True}))
        cases: tuple[tuple[dict[str, object], bool, list[str]], ...] = (
            ({"unchecked": ["runner"]}, False, ["runner"]),
            ({"unchecked": []}, False, []),
            ({}, True, []),
            ({"unchecked": "runner"}, True, []),
        )
        for more, unchecked, topics in cases:
            with self.subTest(more=more):
                self.answers["backup_check"] = (1, json.dumps(late_status | more))
                self._refresh()
                entry = self._state()["jobs"][2]
                self.assertIs(entry["unchecked"], unchecked)
                self.assertEqual(entry["unchecked_topics"], topics)

    def test_the_causes_of_a_count_are_passed_on(self) -> None:
        reason = {
            "kind": "needs attention",
            "text": "2 offloaded file(s)",
            "cause": "offloaded: 2 offloaded file(s)",
            "causes": ["0123456789abcdef", "fedcba9876543210"],
        }
        self.answers["backup_check"] = (1, _status(reason))
        self._refresh()
        self.assertEqual(self.problems(2)[0]["causes"], reason["causes"])
        # A slow answer after it keeps them.
        self.answers["backup_check"] = _LATE
        self._refresh(_LATER + timedelta(minutes=5))
        self.assertEqual(self.problems(2)[0]["causes"], reason["causes"])

    def test_an_answer_that_cannot_be_read_checked_nothing(self) -> None:
        for name, index in (("scrobbler", 0), ("backup_check", 2)):
            for answer in ((1, "not JSON"), (2, "[]"), OSError("no interpreter")):
                with self.subTest(name=name, answer=answer):
                    self.answers[name] = answer
                    self._refresh()
                    entry = self._state()["jobs"][index]
                    self.assertIs(entry["unchecked"], True)
                    self.assertNotEqual(entry["verdict"], "healthy")

    def test_a_scheduled_job_tells_every_problem_with_its_cause(self) -> None:
        runner = {
            "kind": "needs attention",
            "text": "runner check failed: not in the allowlist",
            "cause": "runner: runner check failed: not in the allowlist",
        }
        run = {
            "kind": "cannot judge",
            "text": "Time Machine destination check failed: exit code 1",
            "cause": "destination: Time Machine destination check failed: exit code 1",
        }
        self.answers["backup_check"] = (2, _status(runner, run))
        self._refresh()
        entry = self._state()["jobs"][2]
        self.assertEqual(entry["reasons"], [runner["text"], run["text"]])
        self.assertEqual(
            [(found["cause"], found["verdict"]) for found in entry["problems"]],
            [(runner["cause"], "attention"), (run["cause"], "error")],
        )

    def test_the_scheduled_jobs_are_asked_for_json(self) -> None:
        asked: list[list[str]] = []

        def run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            asked.append(list(argv))
            return self._run(argv, cwd=cwd, timeout=timeout)

        self.kit.host = dataclasses.replace(self.kit.host, run=run)
        self._refresh()
        ends = [argv[2:] for argv in asked if "runner" not in argv[1]]
        scheduled = ["--mode", "status", "--format", "json"]
        self.assertCountEqual(
            ends, [["status", "--json"], scheduled, scheduled, scheduled]
        )

    def test_a_late_probe_keeps_the_problems_with_the_answer(self) -> None:
        self.test_a_scheduled_job_tells_every_problem_with_its_cause()
        known = self.problems(2)
        self.answers["backup_check"] = _LATE
        self._refresh(_LATER + timedelta(minutes=5))
        self.assertTrue(self._state()["jobs"][2]["slow"])
        self.assertEqual(self.problems(2), known)


class ReadProblemsTest(unittest.TestCase):
    """Problems read back from an earlier state file, any part of which may be damaged."""

    def test_an_entry_comes_back_as_it_was_written(self) -> None:
        for problem in (
            Problem("a line", "attention", "a cause"),
            Problem("a line", "error"),
            Problem("two lines", "error", "a: 2", ("x", "y")),
        ):
            self.assertEqual(amt_problems.read([problem.entry()]), (problem,))

    def test_damaged_entries_are_dropped_and_a_damaged_cause_is_none(self) -> None:
        self.assertEqual(amt_problems.read({"text": "x"}), ())
        self.assertEqual(
            amt_problems.read(
                [
                    "x",
                    {"text": 1, "verdict": "error"},
                    {"text": "x", "verdict": "healthy"},
                    {"text": "kept", "verdict": "error", "cause": 3},
                    {
                        "text": "all",
                        "verdict": "error",
                        "cause": "a",
                        "causes": ["b", 3],
                    },
                    {"text": "one", "verdict": "error", "cause": "a", "causes": "bc"},
                ]
            ),
            (
                Problem("kept", "error"),
                # Some of the causes would let the rest pass for new ones.
                Problem("all", "error", "a"),
                Problem("one", "error", "a"),
            ),
        )


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
