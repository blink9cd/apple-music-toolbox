"""Shared fixtures for the curation_export suites: a fake Music.app and invented records.

`FakeMusic` is the `Runner` a test hands the tool in place of ``osascript``. It
recognizes the five read-only scripts the tool sends (``is running``, track count,
track curation listing, playlist listing, and per-playlist track IDs) by their text,
answers from invented `RawTrack` and `RawPlaylist` records rendered in the scripts'
row formats, and records every argv. Nothing here spawns a process, so no test can
reach Music.app, a real library, or the host.

Not discovered as a suite (no ``test_`` prefix). Suites import it by bare name with
this directory on ``sys.path``.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import curation_calls  # noqa: E402 - import follows the sys.path bootstrap above
import curation_rows  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - curation_calls put tag_refresh's src/ on sys.path

#: The kind of each script, the key a canned answer is filed under.
IS_RUNNING = "is_running"
COUNT = "count"
TRACKS = "tracks"
PLAYLISTS = "playlists"
PLAYLIST_TRACKS = "playlist_tracks"

_KINDS = {
    music_calls.IS_RUNNING_SCRIPT: IS_RUNNING,
    music_calls.COUNT_TRACKS_SCRIPT: COUNT,
    curation_calls.TRACK_CURATION_SCRIPT: TRACKS,
    curation_calls.PLAYLISTS_SCRIPT: PLAYLISTS,
    curation_calls.PLAYLIST_TRACKS_SCRIPT: PLAYLIST_TRACKS,
}
#: Where a script's own arguments start in an argv: ``osascript -e <script> --``.
_ARGS_START = 4

Answer = subprocess.CompletedProcess[str] | BaseException

#: Invented track with user rating and favorite set.
INVENTED_TRACK = curation_rows.RawTrack(
    persistent_id="A1B2C3D4E5F60001",
    database_id=101,
    location="/Invented/Library/Example Artist/Example Album/01 Track.mp3",
    name="Example Track",
    artist="Example Artist",
    album_artist="Example Artist",
    album="Example Album",
    disc_number=1,
    track_number=1,
    year=2020,
    duration_ms=215000,
    rating=80,
    favorited=True,
    disliked=False,
    album_rating=None,
    album_favorited=False,
    album_disliked=False,
)

#: Invented track with no user curation at all.
UNCURATED_TRACK = curation_rows.RawTrack(
    persistent_id="A1B2C3D4E5F60002",
    database_id=102,
    location="/Invented/Library/Example Artist/Example Album/02 Track.mp3",
    name="Plain Track",
    artist="Example Artist",
    album_artist="Example Artist",
    album="Example Album",
    disc_number=1,
    track_number=2,
    year=2020,
    duration_ms=198000,
    rating=None,
    favorited=False,
    disliked=False,
    album_rating=None,
    album_favorited=False,
    album_disliked=False,
)

#: Invented standard playlist.
INVENTED_PLAYLIST = curation_rows.RawPlaylist(
    playlist_id="1001",
    persistent_id="F1B2C3D4E5F60001",
    name="Road Trip",
    kind="standard",
    parent_persistent_id=None,
    description="Long drive favorites",
    favorited=False,
    disliked=False,
)

#: Invented folder playlist.
INVENTED_FOLDER = curation_rows.RawPlaylist(
    playlist_id="1002",
    persistent_id="F1B2C3D4E5F60002",
    name="Moods",
    kind="folder",
    parent_persistent_id=None,
    description="",
    favorited=False,
    disliked=False,
)

#: Invented smart playlist inside the folder.
INVENTED_SMART_PLAYLIST = curation_rows.RawPlaylist(
    playlist_id="1003",
    persistent_id="F1B2C3D4E5F60003",
    name="Top Rated",
    kind="smart",
    parent_persistent_id="F1B2C3D4E5F60002",
    description="Highly rated picks",
    favorited=True,
    disliked=False,
)

#: What the script's ``escapedText`` writes for each character it escapes.
_ESCAPED = {char: f"%{ord(char):02X}" for char in "%\x1f\t\n\r"}


def completed(
    stdout: str = "", *, returncode: int = 0, stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    """A finished ``osascript`` with the given streams and exit status."""
    return subprocess.CompletedProcess(["osascript"], returncode, stdout, stderr)


def escape_field(text: str) -> str:
    """Return *text* with each delimiter character replaced by its percent escape."""
    return "".join(_ESCAPED.get(char, char) for char in text)


def track_row_of(
    track: curation_rows.RawTrack,
    *,
    computed_rating: int = 0,
    computed_album_rating: int = 0,
) -> str:
    """The listing row Music would print for *track*, with its trailing linefeed."""
    rating_val = computed_rating if track.rating is None else track.rating
    rating_kind = "computed" if track.rating is None else "user"
    album_rating_val = (
        computed_album_rating if track.album_rating is None else track.album_rating
    )
    album_rating_kind = "computed" if track.album_rating is None else "user"
    fields = (
        track.persistent_id,
        str(track.database_id),
        escape_field(track.location),
        escape_field(track.name),
        escape_field(track.artist),
        escape_field(track.album_artist),
        escape_field(track.album),
        str(track.disc_number),
        str(track.track_number),
        str(track.year),
        "" if track.duration_ms is None else str(track.duration_ms),
        str(rating_val),
        rating_kind,
        "true" if track.favorited else "false",
        "true" if track.disliked else "false",
        str(album_rating_val),
        album_rating_kind,
        "true" if track.album_favorited else "false",
        "true" if track.album_disliked else "false",
    )
    return "\t".join(fields) + "\n"


def playlist_row_of(playlist: curation_rows.RawPlaylist) -> str:
    """The listing row Music would print for *playlist*, with its trailing linefeed."""
    playlist_class = "folder" if playlist.kind == "folder" else "user"
    is_smart = "true" if playlist.kind == "smart" else "false"
    fields = (
        playlist.playlist_id,
        playlist.persistent_id,
        escape_field(playlist.name),
        playlist_class,
        is_smart,
        playlist.parent_persistent_id or "",
        escape_field(playlist.description),
        "true" if playlist.favorited else "false",
        "true" if playlist.disliked else "false",
    )
    return "\t".join(fields) + "\n"


class FakeMusic:
    """A `Runner` playing ``osascript`` and Music.app from invented records.

    ``answers`` maps ``(kind, n)`` to what the n-th call (1-based) of that kind
    answers instead: a `CompletedProcess`, or an exception to raise.
    """

    def __init__(
        self,
        *,
        running: bool = True,
        tracks: Iterable[curation_rows.RawTrack] = (),
        playlists: Iterable[curation_rows.RawPlaylist] = (),
        playlist_tracks: Mapping[str, Sequence[str]] | None = None,
        answers: Mapping[tuple[str, int], Answer] | None = None,
    ) -> None:
        """Hold the invented library, playlists, and optional canned answers."""
        self.running = running
        self.tracks = tuple(tracks)
        self.playlists = tuple(playlists)
        self.playlist_tracks = {
            pid: tuple(ids) for pid, ids in (playlist_tracks or {}).items()
        }
        self.answers = dict(answers or {})
        self.calls: list[list[str]] = []

    def __call__(
        self, argv: list[str], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Record the call, then answer it from canned answers or the invented data."""
        self.calls.append(list(argv))
        kind = _KINDS[argv[2]]
        canned = self.answers.get((kind, self.kinds().count(kind)))
        if isinstance(canned, BaseException):
            raise canned
        if canned is not None:
            return canned
        return completed(self._answer(kind, argv[_ARGS_START:]))

    def _answer(self, kind: str, args: Sequence[str]) -> str:
        """What Music would print for one call of *kind* with *args*."""
        if kind == IS_RUNNING:
            return "true\n" if self.running else "false\n"
        if kind == COUNT:
            return f"{len(self.tracks)}\n"
        if kind == TRACKS:
            first, last = int(args[0]), int(args[1])
            return (
                "".join(track_row_of(t) for t in self.tracks[first - 1 : last]) + "\n"
            )
        if kind == PLAYLISTS:
            if not self.playlists:
                return "\n"
            return "".join(playlist_row_of(p) for p in self.playlists) + "\n"
        playlist_pid = args[1]
        ids = self.playlist_tracks.get(playlist_pid, ())
        if not ids:
            return "\n"
        return "\n".join(ids) + "\n\n"

    def kinds(self) -> list[str]:
        """The kind of every call made, in order."""
        return [_KINDS[argv[2]] for argv in self.calls]
