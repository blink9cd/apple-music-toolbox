"""Regression tests for held runner entries in `amt_collect._held_runner`."""

from __future__ import annotations

import unittest

import _amt_fixtures as fx
import amt_answers
import amt_collect


class HeldRunnerTest(unittest.TestCase):
    """`_held_runner` keeps prior diagnostics when valid and resets when damaged."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.app_path = self.kit.home.joinpath(*amt_collect.RUNNER_APP_REL)
        self.app_path.mkdir(parents=True, exist_ok=True)

    def test_held_runner_preserves_reasons_problems_and_unchecked(self) -> None:
        runner_entry: dict[str, object] = {
            "installed": True,
            "healthy": False,
            "summary": "signature fails",
            "answered_at": "2026-12-13T15:55:00Z",
            "reasons": ["signature fails", "earlier copy remains", 7],
            "problems": [
                {
                    "text": "signature fails",
                    "verdict": "attention",
                    "cause": "runner: signature fails",
                }
            ],
            "unchecked": True,
            "unchecked_topics": ["runner", 9],
        }
        previous: dict[str, object] = {
            "format": amt_collect.STATE_FORMAT,
            "generated_at": "2026-12-13T15:55:00Z",
            "runner": runner_entry,
            "jobs": [],
        }
        held = amt_collect._held_runner(
            amt_answers.LastState(previous, amt_collect.STATE_FORMAT), self.app_path
        )
        self.assertTrue(held["slow"])
        self.assertFalse(held["healthy"])
        self.assertEqual(held["answered_at"], "2026-12-13T15:55:00Z")
        self.assertEqual(held["reasons"], ["signature fails", "earlier copy remains"])
        self.assertEqual(
            held["problems"],
            [
                {
                    "text": "signature fails",
                    "verdict": "attention",
                    "cause": "runner: signature fails",
                }
            ],
        )
        self.assertTrue(held["unchecked"])
        self.assertEqual(held["unchecked_topics"], ["runner"])

        # Damaged summary resets to waiting and drops stale reasons/problems.
        damaged: dict[str, object] = {
            **previous,
            "runner": {**runner_entry, "summary": 7},
        }
        waiting = amt_collect._held_runner(
            amt_answers.LastState(damaged, amt_collect.STATE_FORMAT), self.app_path
        )
        self.assertIsNone(waiting["answered_at"])
        self.assertEqual(waiting["summary"], amt_answers.WAITING_SUMMARY)
        self.assertEqual(waiting["reasons"], [])
        self.assertEqual(waiting["problems"], [])
        self.assertFalse(waiting["unchecked"])
        self.assertEqual(waiting["unchecked_topics"], [])

        # Non-list reasons/unchecked_topics do not crash and yield empty tuples.
        non_list: dict[str, object] = {
            **previous,
            "runner": {
                **runner_entry,
                "reasons": "bad",
                "unchecked_topics": "bad",
            },
        }
        held_nl = amt_collect._held_runner(
            amt_answers.LastState(non_list, amt_collect.STATE_FORMAT), self.app_path
        )
        self.assertEqual(held_nl["reasons"], [])
        self.assertEqual(held_nl["unchecked_topics"], [])

    def test_last_state_held_preserves_unchecked_and_unchecked_topics(self) -> None:
        previous: dict[str, object] = {
            "format": amt_collect.STATE_FORMAT,
            "generated_at": "2026-12-13T15:55:00Z",
            "jobs": [
                {
                    "id": "backup_check",
                    "installed": True,
                    "verdict": "attention",
                    "summary": "runner slow",
                    "answered_at": "2026-12-13T15:55:00Z",
                    "reasons": ["runner slow"],
                    "unchecked": True,
                    "unchecked_topics": ["runner", 9],
                }
            ],
        }
        held = amt_answers.LastState(previous, amt_collect.STATE_FORMAT).held(
            "backup_check"
        )
        self.assertTrue(held.slow)
        self.assertTrue(held.unchecked)
        self.assertEqual(held.unchecked_topics, ("runner",))


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
