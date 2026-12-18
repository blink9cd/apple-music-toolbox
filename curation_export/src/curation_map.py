"""Pure assembly of parsed tracks and playlists into the v1 curation JSON document.

Nothing here performs I/O, reads the clock, or invokes a subprocess. Tracks are filtered
to those carrying user curation or referenced by at least one exported non-folder
playlist, and sorted deterministically by ``persistent_id``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from curation_rows import RawPlaylist, RawTrack

#: Snapshot JSON schema version emitted by `build_document`.
SCHEMA_VERSION: int = 1


@dataclass(frozen=True)
class ExportSummary:
    """Counts summarizing what `build_document` scanned and exported."""

    library_tracks_scanned: int
    tracks_exported: int
    tracks_rated: int
    tracks_favorited: int
    tracks_disliked: int
    playlists_exported: int
    folders_exported: int
    smart_playlists_exported: int


def has_user_curation(track: RawTrack) -> bool:
    """Return True if *track* carries any user-set rating, favorite, or dislike."""
    return (
        track.rating is not None
        or track.favorited
        or track.disliked
        or track.album_rating is not None
        or track.album_favorited
        or track.album_disliked
    )


def _track_entry(track: RawTrack) -> dict[str, object]:
    """Convert one `RawTrack` into its v1 JSON dictionary representation."""
    return {
        "persistent_id": track.persistent_id,
        "database_id": track.database_id,
        "location": track.location or None,
        "name": track.name,
        "artist": track.artist,
        "album_artist": track.album_artist,
        "album": track.album,
        "disc_number": track.disc_number,
        "track_number": track.track_number,
        "year": track.year,
        "duration_ms": track.duration_ms,
        "rating": track.rating,
        "favorited": track.favorited,
        "disliked": track.disliked,
        "album_rating": track.album_rating,
        "album_favorited": track.album_favorited,
        "album_disliked": track.album_disliked,
    }


def _playlist_entry(
    playlist: RawPlaylist, playlist_tracks: Mapping[str, Sequence[str]]
) -> dict[str, object]:
    """Convert one `RawPlaylist` into its v1 JSON dictionary representation."""
    is_folder = playlist.kind == "folder"
    track_ids = (
        [] if is_folder else list(playlist_tracks.get(playlist.persistent_id, ()))
    )
    return {
        "persistent_id": playlist.persistent_id,
        "name": playlist.name,
        "kind": playlist.kind,
        "parent_persistent_id": playlist.parent_persistent_id,
        "description": playlist.description,
        "favorited": playlist.favorited,
        "disliked": playlist.disliked,
        "rules_exported": False if playlist.kind == "smart" else None,
        "track_persistent_ids": track_ids,
    }


# fuzz-target
def build_document(
    tracks: Sequence[RawTrack],
    playlists: Sequence[RawPlaylist],
    playlist_tracks: Mapping[str, Sequence[str]],
    *,
    exported_at: str,
) -> tuple[dict[str, object], ExportSummary]:
    """Build the v1 curation snapshot JSON dict and its `ExportSummary`."""
    referenced_ids: set[str] = set()
    for playlist in playlists:
        if playlist.kind != "folder":
            referenced_ids.update(playlist_tracks.get(playlist.persistent_id, ()))

    kept_tracks = sorted(
        (
            track
            for track in tracks
            if has_user_curation(track) or track.persistent_id in referenced_ids
        ),
        key=lambda track: track.persistent_id,
    )
    sorted_playlists = sorted(playlists, key=lambda pl: pl.persistent_id)

    summary = ExportSummary(
        library_tracks_scanned=len(tracks),
        tracks_exported=len(kept_tracks),
        tracks_rated=sum(track.rating is not None for track in kept_tracks),
        tracks_favorited=sum(track.favorited for track in kept_tracks),
        tracks_disliked=sum(track.disliked for track in kept_tracks),
        playlists_exported=sum(pl.kind != "folder" for pl in sorted_playlists),
        folders_exported=sum(pl.kind == "folder" for pl in sorted_playlists),
        smart_playlists_exported=sum(pl.kind == "smart" for pl in sorted_playlists),
    )

    document: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "exported_at": exported_at,
        "summary": {
            "library_tracks_scanned": summary.library_tracks_scanned,
            "tracks_exported": summary.tracks_exported,
            "tracks_rated": summary.tracks_rated,
            "tracks_favorited": summary.tracks_favorited,
            "tracks_disliked": summary.tracks_disliked,
            "playlists_exported": summary.playlists_exported,
            "folders_exported": summary.folders_exported,
            "smart_playlists_exported": summary.smart_playlists_exported,
        },
        "tracks": [_track_entry(track) for track in kept_tracks],
        "playlists": [
            _playlist_entry(playlist, playlist_tracks) for playlist in sorted_playlists
        ],
    }
    return document, summary
