"""Unit and Hypothesis property tests for ``backup_tm``."""

from __future__ import annotations

import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from hypothesis import given
from hypothesis import strategies as st

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import _backup_check_fuzz_profile  # noqa: E402, F401 - loads the deterministic profile before any @given
import backup_tm as tm  # noqa: E402 - import follows the sys.path bootstrap above

#: Text rich in XML punctuation, digits, slashes, and Unicode.
_XML_TEXT = st.text(
    alphabet=st.sampled_from("<>/\"'&;=\n\r\t0129-:.backup") | st.characters()
)

#: Valid XML plist header/footer for test fixtures.
_PLIST_HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0">\n'
)
_PLIST_TAIL = "\n</plist>\n"


def _plist(body: str) -> str:
    """Wrap *body* in a standard Apple XML plist envelope."""
    return f"{_PLIST_HEAD}{body}{_PLIST_TAIL}"


#: Broken plists that ``plistlib`` answers with an unusual exception type.
_ODD_PLISTS = (
    _plist("<date>not a date</date>"),
    _PLIST_HEAD.replace("UTF-8", "no-such-encoding") + "<dict/>" + _PLIST_TAIL,
)


def _completed(
    args: list[str],
    *,
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    """Build a ``CompletedProcess`` fixture."""
    return subprocess.CompletedProcess(
        args=args, returncode=returncode, stdout=stdout, stderr=stderr
    )


def _latest(now: datetime, run: tm.Runner) -> tm.LatestBackup:
    """Call ``latest_backup`` with a preferences reader that must not be needed."""
    return tm.latest_backup(
        now=now, run=run, read_last=mock.Mock(side_effect=AssertionError)
    )


class ParseIsExcludedTest(unittest.TestCase):
    """``parse_is_excluded`` parses ``tmutil isexcluded -X`` plists strictly."""

    def test_zero_is_not_excluded(self) -> None:
        xml = _plist(
            "<array><dict><key>Path</key><string>/music</string>"
            "<key>IsExcluded</key><integer>0</integer></dict></array>"
        )
        self.assertFalse(tm.parse_is_excluded(xml))

    def test_nonzero_is_excluded(self) -> None:
        xml = _plist(
            "<array><dict><key>Path</key><string>/music</string>"
            "<key>IsExcluded</key><integer>1</integer></dict></array>"
        )
        self.assertTrue(tm.parse_is_excluded(xml))

    def test_rejects_bool_missing_key_wrong_root_and_bad_xml(self) -> None:
        bad_inputs = [
            "not xml",
            _plist("<array/>"),
            _plist("<dict/>"),
            _plist("<array><string>bad</string></array>"),
            _plist("<array><dict/></array>"),
            _plist("<array><dict><key>IsExcluded</key><true/></dict></array>"),
            _plist("<array><dict><key>IsExcluded</key><false/></dict></array>"),
            _plist(
                "<array><dict><key>IsExcluded</key><string>0</string></dict></array>"
            ),
        ]
        for xml in bad_inputs:
            with self.subTest(xml=xml[:40]):
                with self.assertRaises(tm.TmError):
                    tm.parse_is_excluded(xml)

    def test_a_bad_date_or_encoding_is_a_tm_error(self) -> None:
        for xml in _ODD_PLISTS:
            with self.subTest(xml=xml[:50]):
                with self.assertRaisesRegex(tm.TmError, "invalid XML plist"):
                    tm.parse_is_excluded(xml)

    @given(_XML_TEXT)
    def test_fuzz_parse_is_excluded(self, xml_text: str) -> None:
        try:
            result = tm.parse_is_excluded(xml_text)
        except tm.TmError:
            return
        self.assertIsInstance(result, bool)


class ParseDestinationsTest(unittest.TestCase):
    """``parse_destinations`` parses ``tmutil destinationinfo -X`` plists strictly."""

    def test_parses_mounted_and_unmounted_destinations(self) -> None:
        xml = _plist(
            "<dict><key>Destinations</key><array>"
            "<dict>"
            "<key>Name</key><string>External</string>"
            "<key>Kind</key><string>Local</string>"
            "<key>MountPoint</key><string>/Volumes/External</string>"
            "</dict>"
            "<dict>"
            "<key>Name</key><string>Offsite</string>"
            "<key>Kind</key><string>Network</string>"
            "</dict>"
            "</array></dict>"
        )
        self.assertEqual(
            tm.parse_destinations(xml),
            (
                tm.DestinationInfo(name="External", kind="Local", mounted=True),
                tm.DestinationInfo(name="Offsite", kind="Network", mounted=False),
            ),
        )

    def test_empty_destinations_array_returns_empty_tuple(self) -> None:
        xml = _plist("<dict><key>Destinations</key><array/></dict>")
        self.assertEqual(tm.parse_destinations(xml), ())

    def test_rejects_malformed_destinations_structure(self) -> None:
        bad_inputs = [
            "not xml",
            _plist("<array/>"),
            _plist("<dict/>"),
            _plist("<dict><key>Destinations</key><string>bad</string></dict>"),
            _plist(
                "<dict><key>Destinations</key><array><string>x</string></array></dict>"
            ),
            _plist(
                "<dict><key>Destinations</key><array>"
                "<dict><key>Kind</key><string>Local</string></dict>"
                "</array></dict>"
            ),
            _plist(
                "<dict><key>Destinations</key><array>"
                "<dict><key>Name</key><string>Disk</string></dict>"
                "</array></dict>"
            ),
            _plist(
                "<dict><key>Destinations</key><array>"
                "<dict><key>Name</key><string>Disk</string>"
                "<key>Kind</key><string>Local</string>"
                "<key>MountPoint</key><integer>1</integer></dict>"
                "</array></dict>"
            ),
        ]
        for xml in bad_inputs:
            with self.subTest(xml=xml[:50]):
                with self.assertRaises(tm.TmError):
                    tm.parse_destinations(xml)

    def test_a_bad_date_or_encoding_is_a_tm_error(self) -> None:
        for xml in _ODD_PLISTS:
            with self.subTest(xml=xml[:50]):
                with self.assertRaisesRegex(tm.TmError, "invalid XML plist"):
                    tm.parse_destinations(xml)

    @given(_XML_TEXT)
    def test_fuzz_parse_destinations(self, xml_text: str) -> None:
        try:
            result = tm.parse_destinations(xml_text)
        except tm.TmError:
            return
        self.assertIsInstance(result, tuple)
        for dest in result:
            self.assertIsInstance(dest, tm.DestinationInfo)
            self.assertIsInstance(dest.name, str)
            self.assertIsInstance(dest.kind, str)
            self.assertIsInstance(dest.mounted, bool)


class ParseLatestBackupTimestampTest(unittest.TestCase):
    """``parse_latest_backup_timestamp`` extracts ``YYYY-MM-DD-HHMMSS`` basenames."""

    def test_parses_apfs_and_hfs_paths(self) -> None:
        apfs = "/Volumes/Backup/2026-12-10-081530.backup\n\n"
        self.assertEqual(
            tm.parse_latest_backup_timestamp(apfs),
            datetime(2026, 12, 10, 8, 15, 30),
        )
        hfs = "header line\n/Volumes/Backup/Backups.backupdb/Host/2026-12-11-235959\n"
        self.assertEqual(
            tm.parse_latest_backup_timestamp(hfs),
            datetime(2026, 12, 11, 23, 59, 59),
        )

    def test_invalid_or_blank_returns_none(self) -> None:
        for text in (
            "",
            "   \n\t\n",
            "/Volumes/Backup/not-a-timestamp.backup",
            "/Volumes/Backup/2026-02-30-120000.backup",
            "/Volumes/Backup/2026-12-10-250000.backup",
        ):
            with self.subTest(text=text):
                self.assertIsNone(tm.parse_latest_backup_timestamp(text))

    @given(_XML_TEXT)
    def test_fuzz_parse_latest_backup_timestamp(self, stdout_text: str) -> None:
        result = tm.parse_latest_backup_timestamp(stdout_text)
        if result is not None:
            self.assertIsInstance(result, datetime)


class TmutilRunnerCallsTest(unittest.TestCase):
    """Runner-backed calls pass exact arguments, timeouts, and map errors."""

    def test_check_excluded_invokes_tmutil_and_parses(self) -> None:
        seen: list[tuple[list[str], float]] = []

        def fake_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            seen.append((argv, timeout))
            return _completed(
                argv,
                stdout=_plist(
                    "<array><dict><key>IsExcluded</key><integer>1</integer></dict></array>"
                ),
            )

        self.assertTrue(tm.check_excluded(Path("/tmp/music"), run=fake_run))
        self.assertEqual(
            seen,
            [
                (
                    ["/usr/bin/tmutil", "isexcluded", "-X", "--", "/tmp/music"],
                    tm.TMUTIL_TIMEOUT_SECONDS,
                )
            ],
        )

    def test_check_excluded_nonzero_and_timeout_raise_tm_error(self) -> None:
        def nonzero(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(argv, returncode=1, stderr="cannot stat")

        with self.assertRaises(tm.TmError):
            tm.check_excluded(Path("/tmp/music"), run=nonzero)

        def timed_out(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(argv, timeout)

        with self.assertRaises(tm.TmError):
            tm.check_excluded(Path("/tmp/music"), run=timed_out)

        def value_err(
            _argv: list[str], _timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise ValueError("embedded null byte")

        with self.assertRaises(tm.TmError):
            tm.check_excluded(Path("/tmp/music"), run=value_err)

    def test_list_destinations_invokes_tmutil_and_handles_errors(self) -> None:
        seen: list[tuple[list[str], float]] = []

        def fake_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            seen.append((argv, timeout))
            return _completed(
                argv,
                stdout=_plist("<dict><key>Destinations</key><array/></dict>"),
            )

        self.assertEqual(tm.list_destinations(run=fake_run), ())
        self.assertEqual(
            seen,
            [(["/usr/bin/tmutil", "destinationinfo", "-X"], tm.TMUTIL_TIMEOUT_SECONDS)],
        )

        def nonzero(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(argv, returncode=1, stdout="no destinations")

        with self.assertRaises(tm.TmError):
            tm.list_destinations(run=nonzero)

    def test_latest_backup_computes_age_and_clamps_future(self) -> None:
        def fake_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(argv, stdout="/Volumes/Backup/2026-12-10-080000.backup\n")

        result = _latest(datetime(2026, 12, 13, 12, 0, 0), fake_run)
        self.assertEqual(
            result,
            tm.LatestBackup(timestamp=datetime(2026, 12, 10, 8, 0, 0), age_days=3),
        )

        future = _latest(datetime(2026, 12, 9, 8, 0, 0), fake_run)
        self.assertEqual(future.age_days, 0)

    def test_latest_backup_fda_required_raises_fda_error(self) -> None:
        def fda_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(
                argv,
                returncode=1,
                stderr="latestbackup requires Full Disk Access privileges.",
            )

        with self.assertRaises(tm.FdaRequiredError):
            _latest(datetime(2026, 12, 13, 12, 0, 0), fda_run)

    def test_latest_backup_ignores_fda_text_when_returncode_is_zero(self) -> None:
        def ok_run(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
            return _completed(
                argv,
                returncode=0,
                stdout="/Volumes/Full Disk Access Backup/2026-12-10-080000.backup\n",
            )

        result = _latest(datetime(2026, 12, 12, 8, 0, 0), ok_run)
        self.assertEqual(result.age_days, 2)

    def test_latest_backup_handles_dst_transition_without_naive_skew(self) -> None:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")

        # 2026-03-08 is US spring-forward (23-hour day): 00:00 EST to 00:00 EDT is 23h.
        def dst_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(
                argv,
                returncode=0,
                stdout="/Volumes/Backup/2026-03-08-000000.backup\n",
            )

        now = datetime(2026, 3, 9, 0, 0, 0, tzinfo=tz)
        result = _latest(now, dst_run)
        self.assertEqual(result.age_days, 0)

    def test_latest_backup_fixed_offset_now_uses_historical_offset(self) -> None:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/New_York")

        def dst_run(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(
                argv,
                returncode=0,
                stdout="/Volumes/Backup/2026-03-08-000000.backup\n",
            )

        # Fixed-offset EDT (-04:00) as returned by datetime.now().astimezone();
        # 2026-03-08 00:00 was EST (-05:00), so elapsed time is 23h -> 0 days.
        now = datetime(2026, 3, 9, 0, 0, 0, tzinfo=timezone(timedelta(hours=-4)))
        result = tm.latest_backup(
            now=now,
            run=dst_run,
            read_last=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
            to_aware=lambda dt: dt.replace(tzinfo=tz),
        )
        self.assertEqual(result.age_days, 0)

        # Default to_aware=None with fixed-offset now resolves historical offset via
        # system_localize even when a custom to_local is supplied.
        with mock.patch.object(
            tm, "system_localize", side_effect=lambda dt: dt.replace(tzinfo=tz)
        ):
            result_default = tm.latest_backup(
                now=now,
                run=dst_run,
                read_last=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
                to_local=lambda dt: dt,
            )
        self.assertEqual(result_default.age_days, 0)

        # Explicit UTC now stays UTC without consulting system_localize.
        utc_now = datetime(2026, 3, 9, 0, 0, 0, tzinfo=timezone.utc)
        with mock.patch.object(
            tm, "system_localize", side_effect=AssertionError("must not localize UTC")
        ):
            result_utc = tm.latest_backup(
                now=utc_now,
                run=dst_run,
                read_last=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(result_utc.age_days, 1)
        self.assertIsNotNone(tm.system_localize(datetime(2026, 3, 8, 0, 0, 0)).tzinfo)

    def test_parse_is_excluded_rejects_oversized_xml(self) -> None:
        oversized = "x" * (tm.MAX_PLIST_XML_BYTES + 1)
        with self.assertRaisesRegex(tm.TmError, "exceeds"):
            tm.parse_is_excluded(oversized)

    def test_latest_backup_nonzero_unparseable_and_os_error_raise_tm_error(
        self,
    ) -> None:
        def nonzero(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(
                argv, returncode=1, stderr="Unable to locate machine directory"
            )

        with self.assertRaises(tm.TmError):
            _latest(datetime(2026, 12, 13, 12, 0, 0), nonzero)

        def unparseable(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            return _completed(argv, returncode=0, stdout="/Volumes/Backup/bad-name\n")

        with self.assertRaises(tm.TmError):
            _latest(datetime(2026, 12, 13, 12, 0, 0), unparseable)

        def missing_binary(
            argv: list[str], timeout: float
        ) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError("tmutil missing")

        with self.assertRaises(tm.TmError):
            _latest(datetime(2026, 12, 13, 12, 0, 0), missing_binary)


if __name__ == "__main__":
    unittest.main()
