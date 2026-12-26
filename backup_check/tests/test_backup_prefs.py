"""Unit and Hypothesis property tests for ``backup_prefs``."""

from __future__ import annotations

import errno
import plistlib
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from hypothesis import given
from hypothesis import strategies as st

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import _backup_check_fuzz_profile  # noqa: E402, F401 - loads the deterministic profile before any @given
import backup_prefs as prefs  # noqa: E402 - import follows the sys.path bootstrap above

_OLD = datetime(2026, 12, 1, 8, 0, 0)
_NEW = datetime(2026, 12, 10, 3, 30, 0)

#: A date as a property list stores it, to the whole second.
_PLIST_DATE = st.datetimes().map(lambda when: when.replace(microsecond=0))

#: Any value a property list can hold, so malformed shapes are drawn as valid files.
_PLIST_VALUE = st.recursive(
    st.booleans()
    | st.integers(-(2**31), 2**31)
    | st.text(st.characters(min_codepoint=32, max_codepoint=0xD7FF), max_size=8)
    | _PLIST_DATE,
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(
            st.sampled_from(["Destinations", "SnapshotDates", "Other"]),
            inner,
            max_size=3,
        )
    ),
    max_leaves=12,
)


def _xml(body: str, *, encoding: str = "UTF-8") -> bytes:
    """Wrap *body* in an XML plist envelope."""
    return (
        f'<?xml version="1.0" encoding="{encoding}"?><plist version="1.0">'
        f"{body}</plist>"
    ).encode()


class ParseLastBackupDateTest(unittest.TestCase):
    """``parse_last_backup_date`` finds the newest date and reads it as UTC."""

    def test_newest_across_destinations_in_either_format(self) -> None:
        root = {
            "Destinations": [
                {"SnapshotDates": [_NEW, _OLD]},
                {"SnapshotDates": [_OLD]},
                {"SnapshotDates": []},
                {"LastKnownVolumeName": "never used"},
            ]
        }
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            with self.subTest(fmt=fmt):
                self.assertEqual(
                    prefs.parse_last_backup_date(plistlib.dumps(root, fmt=fmt)),
                    _NEW.replace(tzinfo=UTC),
                )

    def test_rejects_malformed_shapes(self) -> None:
        shapes: list[dict[str, object] | list[object]] = [
            [],
            {},
            {"Destinations": "bad"},
            {"Destinations": ["bad"]},
            {"Destinations": [{"SnapshotDates": "bad"}]},
            {"Destinations": [{"SnapshotDates": [_NEW, "bad"]}]},
        ]
        for shape in shapes:
            with self.subTest(shape=shape):
                with self.assertRaisesRegex(prefs.PrefsError, "unexpected shape"):
                    prefs.parse_last_backup_date(plistlib.dumps(shape))

    def test_no_recorded_date_is_named(self) -> None:
        cases: list[list[dict[str, object]]] = [[], [{}], [{"SnapshotDates": []}]]
        for destinations in cases:
            with self.subTest(destinations=destinations):
                with self.assertRaisesRegex(prefs.PrefsError, "no completed backup"):
                    prefs.parse_last_backup_date(
                        plistlib.dumps({"Destinations": destinations})
                    )

    def test_rejects_every_way_a_plist_can_be_broken(self) -> None:
        for raw in (
            b"",
            b"not a plist",
            b"bplist00",
            _xml("<dict>"),
            _xml("<date>not a date</date>"),
            _xml("<date>2026-13-45T00:00:00Z</date>"),
            _xml("<dict/>", encoding="no-such-encoding"),
        ):
            with self.subTest(raw=raw[:60]):
                with self.assertRaises(prefs.PrefsError):
                    prefs.parse_last_backup_date(raw)

    @given(
        st.binary(max_size=200)
        | st.binary(max_size=100).map(lambda tail: b"bplist00" + tail)
        | _PLIST_VALUE.map(plistlib.dumps)
        | _PLIST_VALUE.map(lambda value: plistlib.dumps({"Destinations": value}))
        | st.lists(_PLIST_DATE, max_size=3).map(
            lambda dates: plistlib.dumps({"Destinations": [{"SnapshotDates": dates}]})
        )
    )
    def test_fuzz_parse_last_backup_date(self, raw: bytes) -> None:
        try:
            result = prefs.parse_last_backup_date(raw)
        except prefs.PrefsError:
            return
        self.assertIs(result.tzinfo, UTC)


class ReadLastBackupDateTest(unittest.TestCase):
    """``read_last_backup_date`` reads a bounded file and names what stopped it."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.path = Path(holder.name) / "prefs.plist"

    def test_reads_a_file(self) -> None:
        self.path.write_bytes(
            plistlib.dumps({"Destinations": [{"SnapshotDates": [_NEW]}]})
        )
        self.assertEqual(
            prefs.read_last_backup_date(self.path), _NEW.replace(tzinfo=UTC)
        )

    def test_missing_file(self) -> None:
        with self.assertRaisesRegex(prefs.PrefsError, "No such file"):
            prefs.read_last_backup_date(self.path)

    def test_oversize_file_is_refused(self) -> None:
        self.path.write_bytes(b"x" * (prefs.MAX_PREFS_BYTES + 1))
        with self.assertRaisesRegex(prefs.PrefsError, "too large"):
            prefs.read_last_backup_date(self.path)

    def test_a_privacy_refusal_names_full_disk_access(self) -> None:
        refusal = PermissionError(errno.EPERM, "Operation not permitted")
        with mock.patch.object(Path, "open", side_effect=refusal):
            with self.assertRaisesRegex(prefs.PrefsError, "Full Disk Access"):
                prefs.read_last_backup_date(self.path)


if __name__ == "__main__":
    unittest.main()
