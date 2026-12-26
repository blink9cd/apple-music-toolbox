"""Tests for a Time Machine drive that is not connected, a normal state for a portable one.

``tmutil latestbackup`` then exits 0 with nothing on stdout and a mount failure on stderr,
so the age is judged by the last backup date macOS keeps in its own preferences.
"""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import time
import unittest
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule  # noqa: E402 - import follows the sys.path bootstrap above
import backup_tm as tm  # noqa: E402 - import follows the sys.path bootstrap above
import test_backup_cli as cli  # noqa: E402 - import follows the sys.path bootstrap above

#: The answer macOS gives on stderr, with exit 0, while the drive is unplugged.
_ABSENT = (
    "Failed to mount backup destination, error: Error "
    'Domain=com.apple.backupd.ErrorDomain Code=18 "Failed to mount destination." '
    "UserInfo={NSLocalizedDescription=Failed to mount destination.}\n"
)


class DriveAbsentTest(cli.CliTestBase):
    """The mount failure is read as an absent drive, and only that answer is."""

    def _record(self, *dates: datetime) -> None:
        """Write Time Machine preferences holding *dates* (UTC)."""
        self.tm_prefs_path.write_bytes(
            plistlib.dumps({"Destinations": [{"SnapshotDates": list(dates)}]})
        )

    def _check(self, *extra: str) -> int:
        """Run ``--mode check`` against the absent drive."""
        runner = cli._make_tm_runner(latest_stdout="", latest_stderr=_ABSENT)
        return bc.main(
            ["--mode", "check", "--path", str(self.lib), *extra],
            wiring=self.wiring(run=runner),
        )

    def test_a_fresh_backup_is_healthy_and_says_so(self) -> None:
        self._record(datetime(2026, 12, 11, 8, 0, 0))
        self.assertEqual(self._check(), bc.EXIT_OK)
        self.assertIn(
            "ok: 1 folder(s), 1 file(s), 0 offloaded, backup drive not connected, "
            "last backup 2026-12-11 (2d ago)",
            self.stdout.getvalue(),
        )

    def test_json_says_the_drive_is_absent(self) -> None:
        self._record(datetime(2026, 12, 11, 8, 0, 0))
        self.assertEqual(self._check("--format", "json"), bc.EXIT_OK)
        payload = json.loads(self.stdout.getvalue())
        self.assertIs(payload["backup_drive_connected"], False)
        self.assertEqual(payload["latest_backup_at"], "2026-12-11T08:00:00")

    def test_the_shown_date_goes_through_the_zone_seam(self) -> None:
        self._record(datetime(2026, 12, 11, 8, 0, 0))
        runner = cli._make_tm_runner(latest_stdout="", latest_stderr=_ABSENT)
        far_west = timezone(timedelta(hours=-10))
        wiring = replace(
            self.wiring(run=runner),
            to_local=lambda instant: instant.astimezone(far_west),
        )
        bc.main(["--mode", "check", "--path", str(self.lib)], wiring=wiring)
        self.assertIn("last backup 2026-12-10 (2d ago)", self.stdout.getvalue())

    def test_an_old_backup_needs_attention_and_names_both(self) -> None:
        self._record(datetime(2026, 12, 1, 8, 0, 0))
        self.assertEqual(self._check(), bc.EXIT_ATTENTION)
        self.assertIn(
            "attention: backup drive not connected, and the latest Time Machine backup "
            "(2026-12-01) is 12d old (max 7d)",
            self.stdout.getvalue(),
        )

    def test_the_age_limit_itself_is_still_fresh(self) -> None:
        self._record(cli._NOW.replace(tzinfo=None) - timedelta(days=7, hours=23))
        self.assertEqual(self._check(), bc.EXIT_OK)

    def test_an_unreadable_date_cannot_be_judged(self) -> None:
        self.assertEqual(self._check("--record-status"), bc.EXIT_CANNOT)
        line = backup_schedule.load_status(self.status_path).line
        self.assertIn(
            "cannot judge: backup drive not connected, and the last backup date "
            "could not be read: ",
            line,
        )
        self.assertFalse(line.endswith("..."))


class LatestBackupFallbackTest(unittest.TestCase):
    """``latest_backup`` falls back only for the mount failure, in the right zone."""

    def _latest(
        self,
        result: subprocess.CompletedProcess[str],
        *,
        now: datetime,
        recorded: datetime = datetime(2026, 12, 11, 2, 0, 0, tzinfo=UTC),
        to_local: Callable[[datetime], datetime] = tm.system_local,
    ) -> tm.LatestBackup:
        """Return ``latest_backup`` for one faked *result* and *recorded* date."""
        return tm.latest_backup(
            now=now,
            run=lambda _argv, _timeout: result,
            read_last=lambda: recorded,
            to_local=to_local,
        )

    def test_the_utc_date_is_aged_and_shown_in_local_time(self) -> None:
        west = timezone(timedelta(hours=-5))
        absent = cli._ok_proc([], stderr=_ABSENT)
        # 02:00 UTC is 21:00 the evening before; the two-day mark is 21:00 local.
        for hour, age in ((20, 1), (22, 2)):
            with self.subTest(hour=hour):
                self.assertEqual(
                    self._latest(
                        absent,
                        now=datetime(2026, 12, 12, hour, 0, 0, tzinfo=west),
                        to_local=lambda instant: instant.astimezone(west),
                    ),
                    tm.LatestBackup(
                        timestamp=datetime(2026, 12, 10, 21, 0, 0),
                        age_days=age,
                        connected=False,
                    ),
                )

    def test_a_slightly_future_date_is_clamped_like_a_connected_one(self) -> None:
        absent = cli._ok_proc([], stderr=_ABSENT)
        now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
        self.assertEqual(self._latest(absent, now=now).age_days, 0)

    def test_an_implausible_date_is_refused_not_judged(self) -> None:
        absent = cli._ok_proc([], stderr=_ABSENT)
        now = datetime(2026, 12, 13, tzinfo=timezone(timedelta(hours=-5)))
        for year in (1, 2006, 2027, 9999):
            with self.subTest(year=year):
                with self.assertRaisesRegex(tm.DriveAbsentError, "implausible"):
                    self._latest(
                        absent,
                        now=now,
                        recorded=datetime(year, 12, 31, tzinfo=UTC)
                        if year > 1
                        else datetime(1, 1, 1, tzinfo=UTC),
                    )

    def test_other_answers_keep_their_errors(self) -> None:
        now = datetime(2026, 12, 13, tzinfo=UTC)
        for result, message in (
            (cli._ok_proc([], stderr="something else"), "unparseable timestamp"),
            (cli._ok_proc([]), "unparseable timestamp"),
            (cli._ok_proc([], returncode=1, stderr=_ABSENT), "latestbackup failed"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(tm.TmError, message):
                    self._latest(result, now=now)

    def test_only_the_exact_mount_failure_means_absent(self) -> None:
        damaged = _ABSENT.replace("Code=18", "Code=99").replace(
            "Failed to mount destination.", "The disk is damaged."
        )
        cases = {
            "garbage on stdout": cli._ok_proc([], stdout="garbage\n", stderr=_ABSENT),
            "another code": cli._ok_proc([], stderr=damaged),
            "a longer code": cli._ok_proc(
                [], stderr=_ABSENT.replace("Code=18", "Code=180")
            ),
            "another domain": cli._ok_proc(
                [], stderr=_ABSENT.replace("com.apple.backupd", "com.example.other")
            ),
            "code without the mount failure": cli._ok_proc(
                [], stderr=_ABSENT.replace("Failed to mount backup destination, ", "")
            ),
            "failure on stdout": cli._ok_proc([], stdout=_ABSENT),
        }
        for name, result in cases.items():
            with self.subTest(name):
                with self.assertRaisesRegex(tm.TmError, "unparseable timestamp"):
                    self._latest(result, now=datetime(2026, 12, 13, tzinfo=UTC))

    def test_the_clock_slack_is_one_day(self) -> None:
        absent = cli._ok_proc([], stderr=_ABSENT)
        now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
        inside = now + timedelta(days=1, seconds=-1)
        self.assertEqual(self._latest(absent, now=now, recorded=inside).age_days, 0)
        for ahead in (timedelta(days=1, seconds=1), timedelta(days=2)):
            with self.subTest(ahead=ahead):
                with self.assertRaisesRegex(tm.DriveAbsentError, "implausible"):
                    self._latest(absent, now=now, recorded=now + ahead)

    def test_the_date_uses_the_offset_in_force_on_that_day(self) -> None:
        if sys.platform == "win32":  # pragma: no cover - the check is macOS-only
            raise unittest.SkipTest("time.tzset is POSIX-only")
        self.addCleanup(time.tzset)
        zone = mock.patch.dict(os.environ, {"TZ": "America/New_York"})
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()
        absent = cli._ok_proc([], stderr=_ABSENT)
        # Each backup is half an hour from midnight, on the far side of a clock change.
        for now_utc, recorded, shown in (
            (
                datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC),
                datetime(2026, 10, 31, 4, 30, 0, tzinfo=UTC),
                datetime(2026, 10, 31, 0, 30, 0),
            ),
            (
                datetime(2026, 3, 12, 12, 0, 0, tzinfo=UTC),
                datetime(2026, 3, 8, 4, 30, 0, tzinfo=UTC),
                datetime(2026, 3, 7, 23, 30, 0),
            ),
        ):
            with self.subTest(shown=shown):
                latest = self._latest(
                    absent, now=now_utc.astimezone(), recorded=recorded
                )
                self.assertEqual(latest.timestamp, shown)


if __name__ == "__main__":
    unittest.main()
