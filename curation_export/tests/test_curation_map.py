"""curation_map: curation filtering, deterministic assembly, and summary counts.

Pure: every input is an invented `RawTrack` or `RawPlaylist`. Property tests verify
that `build_document` never raises, keeps tracks sorted by persistent ID, enforces
folder and smart playlist invariants, and produces consistent summary counts.
"""

from __future__ import annotations

import json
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
import curation_map as cm  # noqa: E402 - import follows the sys.path bootstrap above
import curation_rows as cr  # noqa: E402 - import follows the sys.path bootstrap above

_EXPORTED_AT = "2026-12-12T12:00:00Z"

_HEX_PID = st.from_regex(r"[0-9A-F]{16}", fullmatch=True)

_RAW_TRACK_ST = st.builds(
    cr.RawTrack,
    persistent_id=_HEX_PID,
    database_id=st.integers(min_value=1, max_value=999_999),
    location=st.just("") | st.just("/Invented/Track.mp3"),
    name=st.text(max_size=20),
    artist=st.text(max_size=20),
    album_artist=st.text(max_size=20),
    album=st.text(max_size=20),
    disc_number=st.integers(min_value=0, max_value=10),
    track_number=st.integers(min_value=0, max_value=99),
    year=st.integers(min_value=0, max_value=2100),
    duration_ms=st.none() | st.integers(min_value=0, max_value=600_000),
    rating=st.none() | st.integers(min_value=0, max_value=100),
    favorited=st.booleans(),
    disliked=st.booleans(),
    album_rating=st.none() | st.integers(min_value=0, max_value=100),
    album_favorited=st.booleans(),
    album_disliked=st.booleans(),
)

_RAW_PLAYLIST_ST = st.builds(
    cr.RawPlaylist,
    playlist_id=st.integers(min_value=1, max_value=99_999).map(str),
    persistent_id=_HEX_PID,
    name=st.text(max_size=20),
    kind=st.sampled_from(("standard", "smart", "folder")),
    parent_persistent_id=st.none() | _HEX_PID,
    description=st.text(max_size=20),
    favorited=st.booleans(),
    disliked=st.booleans(),
)


class HasUserCurationTest(unittest.TestCase):
    """`has_user_curation` returns True for any single curation signal and False otherwise."""

    def test_uncurated_track_is_false(self) -> None:
        self.assertFalse(cm.has_user_curation(fx.UNCURATED_TRACK))

    def test_each_curation_field_triggers_true(self) -> None:
        cases = (
            ("rating", replace(fx.UNCURATED_TRACK, rating=0)),
            ("rating_nonzero", replace(fx.UNCURATED_TRACK, rating=60)),
            ("favorited", replace(fx.UNCURATED_TRACK, favorited=True)),
            ("disliked", replace(fx.UNCURATED_TRACK, disliked=True)),
            ("album_rating", replace(fx.UNCURATED_TRACK, album_rating=80)),
            ("album_favorited", replace(fx.UNCURATED_TRACK, album_favorited=True)),
            ("album_disliked", replace(fx.UNCURATED_TRACK, album_disliked=True)),
        )
        for label, track in cases:
            with self.subTest(field=label):
                self.assertTrue(cm.has_user_curation(track))


class BuildDocumentTest(unittest.TestCase):
    """`build_document` filters, sorts, maps playlists, and computes summary counts."""

    def test_schema_version_is_one(self) -> None:
        self.assertEqual(cm.SCHEMA_VERSION, 1)

    def test_includes_curated_and_playlist_referenced_tracks_sorted(self) -> None:
        curated = replace(fx.INVENTED_TRACK, persistent_id="C000000000000003")
        in_playlist = replace(fx.UNCURATED_TRACK, persistent_id="A000000000000001")
        excluded = replace(fx.UNCURATED_TRACK, persistent_id="B000000000000002")
        playlist = replace(fx.INVENTED_PLAYLIST, persistent_id="D000000000000001")
        folder = replace(fx.INVENTED_FOLDER, persistent_id="D000000000000002")
        smart = replace(
            fx.INVENTED_SMART_PLAYLIST,
            persistent_id="D000000000000003",
            parent_persistent_id=folder.persistent_id,
        )

        doc, summary = cm.build_document(
            [curated, excluded, in_playlist],
            [smart, folder, playlist],
            {
                playlist.persistent_id: [
                    curated.persistent_id,
                    in_playlist.persistent_id,
                    curated.persistent_id,
                ],
                folder.persistent_id: [excluded.persistent_id],
                smart.persistent_id: [curated.persistent_id],
            },
            exported_at=_EXPORTED_AT,
        )

        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["exported_at"], _EXPORTED_AT)

        tracks = doc["tracks"]
        assert isinstance(tracks, list)
        self.assertEqual(
            [t["persistent_id"] for t in tracks],
            [in_playlist.persistent_id, curated.persistent_id],
        )

        playlists = doc["playlists"]
        assert isinstance(playlists, list)
        self.assertEqual(
            [p["persistent_id"] for p in playlists],
            [playlist.persistent_id, folder.persistent_id, smart.persistent_id],
        )

        by_pid = {p["persistent_id"]: p for p in playlists}
        self.assertIsNone(by_pid[playlist.persistent_id]["rules_exported"])
        self.assertEqual(
            by_pid[playlist.persistent_id]["track_persistent_ids"],
            [
                curated.persistent_id,
                in_playlist.persistent_id,
                curated.persistent_id,
            ],
        )
        self.assertIsNone(by_pid[folder.persistent_id]["rules_exported"])
        self.assertEqual(by_pid[folder.persistent_id]["track_persistent_ids"], [])
        self.assertIs(by_pid[smart.persistent_id]["rules_exported"], False)
        self.assertEqual(
            by_pid[smart.persistent_id]["track_persistent_ids"],
            [curated.persistent_id],
        )

        expected_summary = cm.ExportSummary(
            library_tracks_scanned=3,
            tracks_exported=2,
            tracks_rated=1,
            tracks_favorited=1,
            tracks_disliked=0,
            playlists_exported=2,
            folders_exported=1,
            smart_playlists_exported=1,
        )
        self.assertEqual(summary, expected_summary)
        self.assertEqual(
            doc["summary"],
            {
                "library_tracks_scanned": 3,
                "tracks_exported": 2,
                "tracks_rated": 1,
                "tracks_favorited": 1,
                "tracks_disliked": 0,
                "playlists_exported": 2,
                "folders_exported": 1,
                "smart_playlists_exported": 1,
            },
        )

    def test_track_without_location_serializes_location_as_none(self) -> None:
        cloud_track = replace(fx.INVENTED_TRACK, location="", disliked=True)
        doc, summary = cm.build_document(
            [cloud_track], [], {}, exported_at=_EXPORTED_AT
        )
        tracks = doc["tracks"]
        assert isinstance(tracks, list)
        self.assertIsNone(tracks[0]["location"])
        self.assertEqual(summary.tracks_disliked, 1)

    def test_external_playlist_track_id_does_not_fail_export(self) -> None:
        doc, summary = cm.build_document(
            [],
            [fx.INVENTED_PLAYLIST],
            {fx.INVENTED_PLAYLIST.persistent_id: ["FFFFFFFFFFFFFFFF"]},
            exported_at=_EXPORTED_AT,
        )
        playlists = doc["playlists"]
        assert isinstance(playlists, list)
        self.assertEqual(playlists[0]["track_persistent_ids"], ["FFFFFFFFFFFFFFFF"])
        self.assertEqual(summary.tracks_exported, 0)
        self.assertEqual(summary.playlists_exported, 1)

    @given(
        st.lists(_RAW_TRACK_ST, max_size=15),
        st.lists(_RAW_PLAYLIST_ST, max_size=10),
        st.dictionaries(_HEX_PID, st.lists(_HEX_PID, max_size=10), max_size=10),
    )
    def test_fuzz_build_document(
        self,
        tracks: list[cr.RawTrack],
        playlists: list[cr.RawPlaylist],
        playlist_tracks: dict[str, list[str]],
    ) -> None:
        doc, summary = cm.build_document(
            tracks, playlists, playlist_tracks, exported_at=_EXPORTED_AT
        )
        # Must serialize cleanly to JSON.
        json.dumps(doc, sort_keys=True)
        exported_tracks = doc["tracks"]
        exported_playlists = doc["playlists"]
        assert isinstance(exported_tracks, list)
        assert isinstance(exported_playlists, list)
        track_pids = [t["persistent_id"] for t in exported_tracks]
        self.assertEqual(track_pids, sorted(track_pids))
        self.assertEqual(summary.library_tracks_scanned, len(tracks))
        self.assertEqual(summary.tracks_exported, len(exported_tracks))
        self.assertEqual(
            summary.playlists_exported + summary.folders_exported,
            len(exported_playlists),
        )
        for pl in exported_playlists:
            if pl["kind"] == "folder":
                self.assertEqual(pl["track_persistent_ids"], [])
                self.assertIsNone(pl["rules_exported"])
            elif pl["kind"] == "smart":
                self.assertIs(pl["rules_exported"], False)
            else:
                self.assertIsNone(pl["rules_exported"])


if __name__ == "__main__":
    unittest.main()
