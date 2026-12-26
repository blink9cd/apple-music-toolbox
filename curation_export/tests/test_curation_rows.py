"""curation_rows: strict parsers for tracks, playlists, and playlist track IDs.

Pure: every input is a string built here. Property tests verify that each parser never
raises and never accounts for more rows than the text has newline-delimited segments.
"""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import _curation_export_fuzz_profile  # noqa: E402, F401 - loads the deterministic profile before any @given
import curation_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import curation_rows as cr  # noqa: E402 - import follows the sys.path bootstrap above

#: Text rich in delimiters, percent escapes, hex digits, slashes, and Unicode.
_RICH_TEXT = st.text(
    alphabet=st.sampled_from("%\t\n\r\x1f0129ADF/\u0301\u2028\u0085") | st.characters()
)

#: All 19 fields of one valid track row, in column order.
_TRACK_FIELDS = {
    "pid": "A1B2C3D4E5F60001",
    "dbid": "101",
    "location": "/Invented/Library/Example Artist/Example Album/01 Track.mp3",
    "name": "Example Track",
    "artist": "Example Artist",
    "album_artist": "Example Artist",
    "album": "Example Album",
    "disc": "1",
    "track_no": "1",
    "year": "2020",
    "duration": "215000",
    "rating": "80",
    "rating_kind": "user",
    "favorited": "true",
    "disliked": "false",
    "album_rating": "0",
    "album_rating_kind": "computed",
    "album_favorited": "false",
    "album_disliked": "false",
}

#: All 9 fields of one valid playlist row, in column order.
_PLAYLIST_FIELDS = {
    "playlist_id": "1001",
    "pid": "F1B2C3D4E5F60001",
    "name": "Road Trip",
    "playlist_class": "user",
    "smart": "false",
    "parent_pid": "",
    "description": "Long drive favorites",
    "favorited": "false",
    "disliked": "false",
}


def _track_row(**overrides: str) -> str:
    """Build one track listing row with *overrides* substituted."""
    values = dict(_TRACK_FIELDS)
    values.update(overrides)
    return "\t".join(values.values()) + "\n"


def _playlist_row(**overrides: str) -> str:
    """Build one playlist listing row with *overrides* substituted."""
    values = dict(_PLAYLIST_FIELDS)
    values.update(overrides)
    return "\t".join(values.values()) + "\n"


class ParseTrackRowsTest(unittest.TestCase):
    """`parse_track_rows` parses valid rows strictly and counts malformed rows."""

    def test_valid_user_rated_row_parses(self) -> None:
        parsed = cr.parse_track_rows(_track_row() + "\n")
        self.assertEqual(parsed, cr.ParsedTracks((fx.INVENTED_TRACK,), 0))

    def test_computed_ratings_become_none(self) -> None:
        row = _track_row(
            rating="80",
            rating_kind="computed",
            album_rating="60",
            album_rating_kind="computed",
        )
        (track,) = cr.parse_track_rows(row).rows
        self.assertIsNone(track.rating)
        self.assertIsNone(track.album_rating)

    def test_user_ratings_within_bounds_are_kept(self) -> None:
        for value in (1, 20, 100):
            with self.subTest(value=value):
                row = _track_row(
                    rating=str(value),
                    rating_kind="user",
                    album_rating=str(value),
                    album_rating_kind="user",
                )
                (track,) = cr.parse_track_rows(row).rows
                self.assertEqual(track.rating, value)
                self.assertEqual(track.album_rating, value)

    def test_user_ratings_zero_or_above_100_become_none(self) -> None:
        for value in ("0", "101", "200"):
            with self.subTest(value=value):
                row = _track_row(
                    rating=value,
                    rating_kind="user",
                    album_rating=value,
                    album_rating_kind="user",
                )
                (track,) = cr.parse_track_rows(row).rows
                self.assertIsNone(track.rating)
                self.assertIsNone(track.album_rating)

    def test_empty_location_and_duration_parse(self) -> None:
        row = _track_row(location="", duration="")
        (track,) = cr.parse_track_rows(row).rows
        self.assertEqual(track.location, "")
        self.assertIsNone(track.duration_ms)

    def test_nul_byte_in_text_field_is_unparsed(self) -> None:
        row = _track_row(name="bad\x00title")
        parsed = cr.parse_track_rows(row + "\n")
        self.assertEqual(parsed, cr.ParsedTracks((), 1))

    def test_escaped_text_fields_round_trip(self) -> None:
        awkward = "Alpha\tBeta\nGamma\rDelta\x1f100%25"
        track = replace(
            fx.INVENTED_TRACK,
            name=awkward,
            artist=awkward,
            album_artist=awkward,
            album=awkward,
            location="/Invented/Dir%25/01\tTrack\n.mp3",
        )
        parsed = cr.parse_track_rows(fx.track_row_of(track) + "\n")
        self.assertEqual(parsed, cr.ParsedTracks((track,), 0))

    def test_unicode_line_separators_do_not_split_rows(self) -> None:
        track = replace(fx.INVENTED_TRACK, name="Line\u2028Sep\u0085Next")
        parsed = cr.parse_track_rows(fx.track_row_of(track) + "\n")
        self.assertEqual(parsed, cr.ParsedTracks((track,), 0))

    def test_malformed_track_rows_are_counted(self) -> None:
        bad_rows = (
            _track_row(pid="NOTHEX"),
            _track_row(dbid="abc"),
            _track_row(location="relative/path.mp3"),
            _track_row(rating_kind="unknown"),
            _track_row(album_rating_kind="other"),
            _track_row(favorited="yes"),
            _track_row(disliked="0"),
            _track_row(album_favorited="TRUE"),
            _track_row(album_disliked=""),
            "\t".join(list(_TRACK_FIELDS.values())[:-1]) + "\n",
            "\t".join([*_TRACK_FIELDS.values(), "extra"]) + "\n",
        )
        for bad in bad_rows:
            with self.subTest(bad=bad):
                self.assertEqual(cr.parse_track_rows(bad), cr.ParsedTracks((), 1))

    def test_unterminated_trailing_row_is_counted(self) -> None:
        reply = _track_row() + _track_row().rstrip("\n")
        parsed = cr.parse_track_rows(reply)
        self.assertEqual(parsed, cr.ParsedTracks((fx.INVENTED_TRACK,), 1))

    def test_empty_replies_produce_zero_rows(self) -> None:
        for reply in ("", "\n", "\n\n"):
            self.assertEqual(cr.parse_track_rows(reply), cr.ParsedTracks((), 0))

    @given(_RICH_TEXT)
    def test_fuzz_parse_track_rows(self, text: str) -> None:
        parsed = cr.parse_track_rows(text)
        self.assertLessEqual(len(parsed.rows) + parsed.unparsed, text.count("\n") + 1)
        for track in parsed.rows:
            self.assertTrue(track.location == "" or track.location.startswith("/"))
            if track.rating is not None:
                self.assertTrue(0 <= track.rating <= 100)
            if track.album_rating is not None:
                self.assertTrue(0 <= track.album_rating <= 100)


class ParsePlaylistRowsTest(unittest.TestCase):
    """`parse_playlist_rows` parses standard, smart, and folder playlists strictly."""

    def test_standard_folder_and_smart_playlists_parse(self) -> None:
        reply = (
            fx.playlist_row_of(fx.INVENTED_PLAYLIST)
            + fx.playlist_row_of(fx.INVENTED_FOLDER)
            + fx.playlist_row_of(fx.INVENTED_SMART_PLAYLIST)
            + "\n"
        )
        parsed = cr.parse_playlist_rows(reply)
        self.assertEqual(
            parsed,
            cr.ParsedPlaylists(
                (fx.INVENTED_PLAYLIST, fx.INVENTED_FOLDER, fx.INVENTED_SMART_PLAYLIST),
                0,
            ),
        )

    def test_escaped_playlist_name_and_description_round_trip(self) -> None:
        playlist = replace(
            fx.INVENTED_PLAYLIST,
            name="Mix\tOne\nTwo%25",
            description="Line 1\r\nLine 2\x1fEnd",
        )
        parsed = cr.parse_playlist_rows(fx.playlist_row_of(playlist) + "\n")
        self.assertEqual(parsed, cr.ParsedPlaylists((playlist,), 0))

    def test_malformed_playlist_rows_are_counted(self) -> None:
        bad_rows = (
            _playlist_row(playlist_id="0"),
            _playlist_row(playlist_id="abc"),
            _playlist_row(pid="SHORT"),
            _playlist_row(playlist_class="other"),
            _playlist_row(smart="yes"),
            _playlist_row(parent_pid="BADPID"),
            _playlist_row(favorited="1"),
            _playlist_row(disliked="no"),
            "\t".join(list(_PLAYLIST_FIELDS.values())[:-1]) + "\n",
        )
        for bad in bad_rows:
            with self.subTest(bad=bad):
                self.assertEqual(cr.parse_playlist_rows(bad), cr.ParsedPlaylists((), 1))

    def test_unterminated_trailing_playlist_row_is_counted(self) -> None:
        reply = _playlist_row() + _playlist_row().rstrip("\n")
        parsed = cr.parse_playlist_rows(reply)
        self.assertEqual(parsed, cr.ParsedPlaylists((fx.INVENTED_PLAYLIST,), 1))

    @given(_RICH_TEXT)
    def test_fuzz_parse_playlist_rows(self, text: str) -> None:
        parsed = cr.parse_playlist_rows(text)
        self.assertLessEqual(len(parsed.rows) + parsed.unparsed, text.count("\n") + 1)
        for playlist in parsed.rows:
            self.assertIn(playlist.kind, ("standard", "smart", "folder"))


class ParsePlaylistTrackIdsTest(unittest.TestCase):
    """`parse_playlist_track_ids` parses newline-separated 16-hex persistent IDs."""

    def test_valid_ids_preserve_order_and_duplicates(self) -> None:
        reply = "A1B2C3D4E5F60001\nA1B2C3D4E5F60002\nA1B2C3D4E5F60001\n\n"
        parsed = cr.parse_playlist_track_ids(reply)
        self.assertEqual(
            parsed,
            cr.ParsedPlaylistTracks(
                ("A1B2C3D4E5F60001", "A1B2C3D4E5F60002", "A1B2C3D4E5F60001"),
                0,
            ),
        )

    def test_invalid_and_unterminated_ids_are_counted(self) -> None:
        reply = "A1B2C3D4E5F60001\nNOT_HEX\nA1B2C3D4E5F60002"
        parsed = cr.parse_playlist_track_ids(reply)
        self.assertEqual(
            parsed,
            cr.ParsedPlaylistTracks(("A1B2C3D4E5F60001",), 2),
        )

    def test_empty_reply_returns_empty_tuple(self) -> None:
        for reply in ("", "\n", "\n\n"):
            self.assertEqual(
                cr.parse_playlist_track_ids(reply), cr.ParsedPlaylistTracks((), 0)
            )

    @given(_RICH_TEXT)
    def test_fuzz_parse_playlist_track_ids(self, text: str) -> None:
        parsed = cr.parse_playlist_track_ids(text)
        self.assertLessEqual(
            len(parsed.persistent_ids) + parsed.unparsed, text.count("\n") + 1
        )
        for pid in parsed.persistent_ids:
            self.assertEqual(len(pid), 16)


if __name__ == "__main__":
    unittest.main()
