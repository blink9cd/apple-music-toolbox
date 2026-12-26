"""Grouped suite: the placeholders, and the time, age and UTC formats.

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory.
"""

from __future__ import annotations

import sys
import unittest
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

#: A fixed zone two hours east of UTC, so local and UTC times differ.
TZ = timezone(timedelta(hours=2))
WHEN = datetime(2026, 11, 24, 11, 7, tzinfo=UTC)


class TimeTest(unittest.TestCase):
    """Times render in the zone given: short on the build's own day, dated otherwise."""

    def test_today_shows_the_time_only(self) -> None:
        self.assertEqual(kit.local_time(WHEN, TZ, date(2026, 11, 24)), "13:07")

    def test_another_day_shows_the_date(self) -> None:
        self.assertEqual(kit.local_time(WHEN, TZ, date(2026, 11, 25)), "11-24 13:07")

    def test_an_absent_time(self) -> None:
        self.assertEqual(kit.local_time(None, TZ, date(2026, 11, 24)), kit.TIME_UNKNOWN)
        self.assertEqual(kit.TIME_UNKNOWN, "time unknown")

    def test_the_full_stamp(self) -> None:
        self.assertEqual(kit.full_time(WHEN, TZ), "2026-11-24 13:07")

    def test_naive_datetime_is_refused(self) -> None:
        naive = datetime(2026, 11, 24, 11, 7)
        with self.assertRaises(ValueError):
            kit.local_time(naive, TZ, date(2026, 11, 24))
        with self.assertRaises(ValueError):
            kit.full_time(naive, TZ)
        with self.assertRaises(ValueError):
            kit.utc_text(naive)


class AgeTest(unittest.TestCase):
    """An age in its largest readable unit, never negative."""

    def test_units(self) -> None:
        cases = {
            40.9: "40 s",
            -3: "0 s",
            12 * 60 + 59: "12 min",
            3 * 3600 + 5 * 60: "3 h 5 min",
            8 * 3600: "8 h",
            2 * 86400 + 7: "2 d",
        }
        for seconds, words in cases.items():
            with self.subTest(seconds=seconds):
                self.assertEqual(kit.age(seconds), words)

    def test_an_absent_age_is_the_dash(self) -> None:
        self.assertEqual(kit.age(None), kit.DASH)
        self.assertEqual(kit.DASH, "–")

    def test_ago(self) -> None:
        self.assertEqual(kit.ago(40), "40 s ago")
        self.assertEqual(kit.ago(None), kit.AGE_UNKNOWN)
        self.assertEqual(kit.AGE_UNKNOWN, "age unknown")

    def test_non_finite_seconds_return_unknown_placeholders(self) -> None:
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assertEqual(kit.age(value), kit.DASH)
                self.assertEqual(kit.ago(value), kit.AGE_UNKNOWN)


class PlaceholderTest(unittest.TestCase):
    """An absent value shows as the dash; a UTC time is ISO 8601 or None."""

    def test_or_dash(self) -> None:
        self.assertEqual([kit.or_dash("a"), kit.or_dash(None)], ["a", kit.DASH])

    def test_utc_text(self) -> None:
        self.assertIsNone(kit.utc_text(None))
        self.assertEqual(kit.utc_text(WHEN.astimezone(TZ)), "2026-11-24T11:07:00+00:00")


if __name__ == "__main__":
    unittest.main()
