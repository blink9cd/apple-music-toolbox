"""scrob_status_json: the scrobbler's report as the status JSON object listensmith shares.

Each test builds a report by hand, so the object's keys and order are pinned apart from
the checks that gather a real one.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402, F401 - import follows the sys.path bootstrap above
import scrob_status  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_status_json  # noqa: E402 - the subject, on sys.path once _scrob_fixtures is

_ATTENTION = scrob_status.Reason(scrob_status.NEEDS_ATTENTION, "invented attention")
_CANNOT = scrob_status.Reason(scrob_status.CANNOT_JUDGE, "invented doubt")


def _report(*reasons: scrob_status.Reason) -> scrob_status.StatusReport:
    """A report with two invented rows and `reasons`."""
    return scrob_status.StatusReport((("agent", "loaded"), ("backlog", "0")), reasons)


class ReportJsonTest(unittest.TestCase):
    """The same keys, verdicts, and order as every listensmith role's `status --json`."""

    def test_a_healthy_report(self) -> None:
        self.assertEqual(
            scrob_status_json.report_json(_report()),
            {
                "format": 1,
                "tool": "scrobbler",
                "exit_code": 0,
                "verdict": "healthy",
                "summary": "healthy",
                "rows": [["agent", "loaded"], ["backlog", "0"]],
                "reasons": [],
                "unchecked": [],
            },
        )

    def test_the_worst_reason_sets_the_verdict_and_the_summary(self) -> None:
        made = scrob_status_json.report_json(_report(_ATTENTION, _CANNOT))
        self.assertEqual((made["exit_code"], made["verdict"]), (2, "cannot judge"))
        self.assertEqual(made["summary"], "invented doubt")
        self.assertEqual(
            made["reasons"],
            [
                {"kind": "needs attention", "text": "invented attention"},
                {"kind": "cannot judge", "text": "invented doubt"},
            ],
        )

    def test_the_verdict_is_the_text_forms_in_lower_case(self) -> None:
        for reasons in ((), (_ATTENTION,), (_CANNOT,)):
            report = _report(*reasons)
            with self.subTest(reasons=reasons):
                first = scrob_status.format_lines(report)[0]
                made = scrob_status_json.report_json(report)
                self.assertIn(f": {str(made['verdict']).upper()} (exit", first)


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
