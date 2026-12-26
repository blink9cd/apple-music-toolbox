"""Strict pure parsers for curation_export AppleScript replies.

Nothing here talks to Music.app, runs a process, or prints. Every parser splits on
linefeeds only (never ``splitlines()``), unescapes text fields through
``script_text.unescape_field``, never raises on malformed input, and counts any
unparseable or unterminated row so the caller can abort rather than write partial data.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

#: Sibling ``tag_refresh/src/`` folder holding the shared percent-escape decoder.
_SEAM_DIR = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
sys.path[:0] = [str(_SEAM_DIR)]

from script_text import unescape_field  # noqa: E402 - follows the sys.path bootstrap

#: Sole row terminator; never ``splitlines()`` which breaks on Unicode line separators.
_TERMINATOR = "\n"
#: Maximum decimal digits accepted for integer fields (bounds integers below 10**9).
_MAX_NUMBER_DIGITS = 9
_MAX_RATING = 100

_PID = r"[0-9A-Fa-f]{16}"
_NUMBER = rf"[0-9]{{1,{_MAX_NUMBER_DIGITS}}}"
_POS_ID = r"[1-9][0-9]{0,8}"
_TEXT = r"[^\t\r\x00]*"
_PATH = r"(?:/[^\t\r\x00]*)?"
_BOOL = r"(?:true|false)"
_RATING_KIND = r"(?:user|computed)"

#: 19 tab-separated fields emitted by `curation_calls.TRACK_CURATION_SCRIPT`.
_TRACK_ROW = re.compile(
    rf"({_PID})\t({_NUMBER})\t({_PATH})\t({_TEXT})\t({_TEXT})\t({_TEXT})\t({_TEXT})"
    rf"\t({_NUMBER})\t({_NUMBER})\t({_NUMBER})\t((?:{_NUMBER})?)"
    rf"\t({_NUMBER})\t({_RATING_KIND})\t({_BOOL})\t({_BOOL})"
    rf"\t({_NUMBER})\t({_RATING_KIND})\t({_BOOL})\t({_BOOL})"
)

#: 9 tab-separated fields emitted by `curation_calls.PLAYLISTS_SCRIPT`.
_PLAYLIST_ROW = re.compile(
    rf"({_POS_ID})\t({_PID})\t({_TEXT})\t(folder|user)\t({_BOOL})"
    rf"\t((?:{_PID})?)\t({_TEXT})\t({_BOOL})\t({_BOOL})"
)

#: One 16-hex persistent ID emitted per line by `curation_calls.PLAYLIST_TRACKS_SCRIPT`.
_TRACK_ID_LINE = re.compile(_PID)


@dataclass(frozen=True)
class RawTrack:
    """One library track as reported by `TRACK_CURATION_SCRIPT`.

    ``rating`` and ``album_rating`` are populated (1..100) only when their corresponding
    rating kind is ``"user"``; computed or out-of-range ratings are stored as ``None``.
    """

    persistent_id: str
    database_id: int
    location: str
    name: str
    artist: str
    album_artist: str
    album: str
    disc_number: int
    track_number: int
    year: int
    duration_ms: int | None
    rating: int | None
    favorited: bool
    disliked: bool
    album_rating: int | None
    album_favorited: bool
    album_disliked: bool


@dataclass(frozen=True)
class RawPlaylist:
    """One non-special user playlist as reported by `PLAYLISTS_SCRIPT`."""

    playlist_id: str
    persistent_id: str
    name: str
    kind: str
    parent_persistent_id: str | None
    description: str
    favorited: bool
    disliked: bool


class ParsedTracks(NamedTuple):
    """Parsed `RawTrack` rows and count of malformed or unterminated segments."""

    rows: tuple[RawTrack, ...]
    unparsed: int


class ParsedPlaylists(NamedTuple):
    """Parsed `RawPlaylist` rows and count of malformed or unterminated segments."""

    rows: tuple[RawPlaylist, ...]
    unparsed: int


class ParsedPlaylistTracks(NamedTuple):
    """Parsed playlist track persistent IDs and count of malformed segments."""

    persistent_ids: tuple[str, ...]
    unparsed: int


def _user_rating(raw_value: str, kind: str) -> int | None:
    """Return an integer in 1..100 when *kind* is ``"user"``, else ``None``."""
    if kind != "user":
        return None
    value = int(raw_value)
    return value if 1 <= value <= _MAX_RATING else None


def _track_of(segment: str) -> RawTrack | None:
    """Parse one terminated track row, or return ``None`` if malformed."""
    found = _TRACK_ROW.fullmatch(segment)
    if found is None:
        return None
    (
        pid,
        dbid,
        location,
        name,
        artist,
        album_artist,
        album,
        disc,
        track_no,
        year,
        duration,
        rating,
        rating_kind,
        favorited,
        disliked,
        album_rating,
        album_rating_kind,
        album_favorited,
        album_disliked,
    ) = found.groups()
    return RawTrack(
        persistent_id=pid,
        database_id=int(dbid),
        location=unescape_field(location),
        name=unescape_field(name),
        artist=unescape_field(artist),
        album_artist=unescape_field(album_artist),
        album=unescape_field(album),
        disc_number=int(disc),
        track_number=int(track_no),
        year=int(year),
        duration_ms=int(duration) if duration else None,
        rating=_user_rating(rating, rating_kind),
        favorited=favorited == "true",
        disliked=disliked == "true",
        album_rating=_user_rating(album_rating, album_rating_kind),
        album_favorited=album_favorited == "true",
        album_disliked=album_disliked == "true",
    )


def _playlist_of(segment: str) -> RawPlaylist | None:
    """Parse one terminated playlist row, or return ``None`` if malformed."""
    found = _PLAYLIST_ROW.fullmatch(segment)
    if found is None:
        return None
    (
        playlist_id,
        pid,
        name,
        playlist_class,
        smart,
        parent_pid,
        description,
        favorited,
        disliked,
    ) = found.groups()
    if playlist_class == "folder":
        kind = "folder"
    elif smart == "true":
        kind = "smart"
    else:
        kind = "standard"
    return RawPlaylist(
        playlist_id=playlist_id,
        persistent_id=pid,
        name=unescape_field(name),
        kind=kind,
        parent_persistent_id=parent_pid or None,
        description=unescape_field(description),
        favorited=favorited == "true",
        disliked=disliked == "true",
    )


# fuzz-target
def parse_track_rows(text: str) -> ParsedTracks:
    """Parse track curation rows strictly, counting malformed or unterminated rows."""
    *terminated, tail = text.split(_TERMINATOR)
    rows: list[RawTrack] = []
    unparsed = 1 if tail else 0
    for segment in terminated:
        if not segment:
            continue
        track = _track_of(segment)
        if track is None:
            unparsed += 1
        else:
            rows.append(track)
    return ParsedTracks(tuple(rows), unparsed)


# fuzz-target
def parse_playlist_rows(text: str) -> ParsedPlaylists:
    """Parse playlist metadata rows strictly, counting malformed or unterminated rows."""
    *terminated, tail = text.split(_TERMINATOR)
    rows: list[RawPlaylist] = []
    unparsed = 1 if tail else 0
    for segment in terminated:
        if not segment:
            continue
        playlist = _playlist_of(segment)
        if playlist is None:
            unparsed += 1
        else:
            rows.append(playlist)
    return ParsedPlaylists(tuple(rows), unparsed)


# fuzz-target
def parse_playlist_track_ids(text: str) -> ParsedPlaylistTracks:
    """Parse newline-separated 16-hex playlist track persistent IDs strictly."""
    *terminated, tail = text.split(_TERMINATOR)
    ids: list[str] = []
    unparsed = 1 if tail else 0
    for segment in terminated:
        if not segment:
            continue
        if _TRACK_ID_LINE.fullmatch(segment) is None:
            unparsed += 1
        else:
            ids.append(segment)
    return ParsedPlaylistTracks(tuple(ids), unparsed)
