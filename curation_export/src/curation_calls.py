"""Read-only AppleScript templates and bounded Music.app calls for curation_export.

Every call routes through `music_calls.call` in the sibling ``tag_refresh/src/`` folder,
sharing its in-script timeout, client kill bound, and typed failure hierarchy. Nothing
here parses rows or mutates Music.app.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

#: Sibling ``tag_refresh/src/`` folder holding the shared Music.app call seam.
SEAM_DIR = Path(__file__).resolve().parents[2] / "tag_refresh" / "src"
sys.path[:0] = [str(SEAM_DIR)]

import music_calls  # noqa: E402 - import follows the sys.path bootstrap above
import script_text  # noqa: E402 - import follows the sys.path bootstrap above

#: Number of library tracks requested per AppleScript batch.
BATCH_TRACKS: int = 1000

#: Valid positive decimal playlist ID (up to 9 digits) and 16-hex persistent ID.
_PLAYLIST_ID = re.compile(r"[1-9][0-9]{0,8}")
_PERSISTENT_ID = re.compile(r"[0-9A-Fa-f]{16}")

# argv: first and last 1-based inclusive track index in library playlist 1.
# Strictly read-only. Every local variable uses a ``ce`` prefix to avoid Music.app
# dictionary collisions (-10003). Rating kinds are mapped inside the tell block so
# Music.app's ``user`` enumeration resolves cleanly.
TRACK_CURATION_SCRIPT: str = (
    script_text.ESCAPE_HANDLER
    + f"""
on ceNumberText(ceValue)
    if ceValue is missing value then return "0"
    return ceValue as string
end ceNumberText

on ceBoolText(ceFlag)
    if ceFlag is true then return "true"
    return "false"
end ceBoolText

on ceMilliseconds(ceSeconds)
    -- A 149-hour ceiling: from 536870 seconds on, milliseconds overflow AppleScript integers.
    if ceSeconds is missing value then return ""
    if ceSeconds is less than 0 then return ""
    if ceSeconds is greater than or equal to 536870 then return ""
    return (round (ceSeconds * 1000)) as text
end ceMilliseconds

on run argv
    set ceLowIndex to (item 1 of argv) as integer
    set ceHighIndex to (item 2 of argv) as integer
    tell application "Music"
        with timeout of {music_calls.IN_SCRIPT_TIMEOUT_SECONDS} seconds
            set ceTrackClasses to class of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackIDs to persistent ID of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceDatabaseIDs to database ID of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackNames to name of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackArtists to artist of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceAlbumArtists to album artist of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackAlbums to album of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceDiscNumbers to disc number of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackNumbers to track number of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackYears to year of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackDurations to duration of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackRatings to rating of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceRatingKinds to rating kind of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackFavorited to favorited of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceTrackDisliked to disliked of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceAlbumRatings to album rating of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceAlbumRatingKinds to album rating kind of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceAlbumFavorited to album favorited of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceAlbumDisliked to album disliked of tracks ceLowIndex thru ceHighIndex of library playlist 1
            set ceRatingKindTexts to {{}}
            repeat with ceKind in ceRatingKinds
                if contents of ceKind is user then
                    set end of ceRatingKindTexts to "user"
                else
                    set end of ceRatingKindTexts to "computed"
                end if
            end repeat
            set ceAlbumRatingKindTexts to {{}}
            repeat with ceKind in ceAlbumRatingKinds
                if contents of ceKind is user then
                    set end of ceAlbumRatingKindTexts to "user"
                else
                    set end of ceAlbumRatingKindTexts to "computed"
                end if
            end repeat
            set ceAllFileTracks to true
            repeat with ceTrackClass in ceTrackClasses
                if contents of ceTrackClass is not file track then set ceAllFileTracks to false
            end repeat
            if ceAllFileTracks then
                set ceTrackFiles to location of tracks ceLowIndex thru ceHighIndex of library playlist 1
            else
                set ceTrackFiles to {{}}
                repeat with ceOffset from 1 to count of ceTrackClasses
                    set ceTrackClass to item ceOffset of ceTrackClasses
                    set ceTrackFile to missing value
                    if contents of ceTrackClass is file track then
                        try
                            set ceTrackFile to location of track (ceLowIndex + ceOffset - 1) of library playlist 1
                        on error ceErrorText number ceErrorNumber
                            if ceErrorNumber is in {{-1712, -1743, -1744, -600, -609}} then error ceErrorText number ceErrorNumber
                        end try
                    end if
                    set end of ceTrackFiles to ceTrackFile
                end repeat
            end if
        end timeout
    end tell
    set ceExpectedLength to count of ceTrackIDs
    if (count of ceTrackClasses) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceDatabaseIDs) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackNames) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackArtists) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceAlbumArtists) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackAlbums) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceDiscNumbers) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackNumbers) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackYears) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackDurations) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackRatings) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceRatingKindTexts) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackFavorited) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackDisliked) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceAlbumRatings) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceAlbumRatingKindTexts) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceAlbumFavorited) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceAlbumDisliked) is not ceExpectedLength then error "the listed property lists differ in length"
    if (count of ceTrackFiles) is not ceExpectedLength then error "the listed property lists differ in length"
    set ceTrackRows to {{}}
    repeat with ceIndex from 1 to ceExpectedLength
        set ceTrackFile to item ceIndex of ceTrackFiles
        set ceTrackPath to ""
        if ceTrackFile is not missing value then set ceTrackPath to POSIX path of ceTrackFile
        set ceRowText to (item ceIndex of ceTrackIDs) & tab & (my ceNumberText(item ceIndex of ceDatabaseIDs)) & tab & (my escapedText(ceTrackPath)) & tab & (my escapedText(item ceIndex of ceTrackNames)) & tab & (my escapedText(item ceIndex of ceTrackArtists)) & tab & (my escapedText(item ceIndex of ceAlbumArtists)) & tab & (my escapedText(item ceIndex of ceTrackAlbums)) & tab & (my ceNumberText(item ceIndex of ceDiscNumbers)) & tab & (my ceNumberText(item ceIndex of ceTrackNumbers)) & tab & (my ceNumberText(item ceIndex of ceTrackYears)) & tab & (my ceMilliseconds(item ceIndex of ceTrackDurations)) & tab & (my ceNumberText(item ceIndex of ceTrackRatings)) & tab & (item ceIndex of ceRatingKindTexts) & tab & (my ceBoolText(item ceIndex of ceTrackFavorited)) & tab & (my ceBoolText(item ceIndex of ceTrackDisliked)) & tab & (my ceNumberText(item ceIndex of ceAlbumRatings)) & tab & (item ceIndex of ceAlbumRatingKindTexts) & tab & (my ceBoolText(item ceIndex of ceAlbumFavorited)) & tab & (my ceBoolText(item ceIndex of ceAlbumDisliked))
        set end of ceTrackRows to ceRowText
    end repeat
    if (count of ceTrackRows) is 0 then return ""
    set ceSavedDelimiters to AppleScript's text item delimiters
    set AppleScript's text item delimiters to linefeed
    set ceOutput to (ceTrackRows as text) & linefeed
    set AppleScript's text item delimiters to ceSavedDelimiters
    return ceOutput
end run"""
)

# Lists every user playlist whose special kind is none (excluding built-in playlists).
PLAYLISTS_SCRIPT: str = (
    script_text.ESCAPE_HANDLER
    + f"""
on ceBoolText(ceFlag)
    if ceFlag is true then return "true"
    return "false"
end ceBoolText

on run
    tell application "Music"
        with timeout of {music_calls.IN_SCRIPT_TIMEOUT_SECONDS} seconds
            set cePlaylistIDs to {{}}
            set cePersistentIDs to {{}}
            set ceNames to {{}}
            set ceClasses to {{}}
            set ceSmartFlags to {{}}
            set ceParentIDs to {{}}
            set ceDescriptions to {{}}
            set ceFavoritedFlags to {{}}
            set ceDislikedFlags to {{}}
            set cePlaylists to (every user playlist whose special kind is none)
            repeat with cePl in cePlaylists
                set end of cePlaylistIDs to ((id of cePl) as string)
                set end of cePersistentIDs to (persistent ID of cePl)
                set end of ceNames to (name of cePl)
                if class of cePl is folder playlist then
                    set end of ceClasses to "folder"
                else
                    set end of ceClasses to "user"
                end if
                set end of ceSmartFlags to (smart of cePl)
                set ceParentPID to ""
                try
                    set ceParentPl to parent of cePl
                    if ceParentPl is not missing value then set ceParentPID to persistent ID of ceParentPl
                on error ceErrorText number ceErrorNumber
                    if ceErrorNumber is in {{-1712, -1743, -1744, -600, -609}} then error ceErrorText number ceErrorNumber
                end try
                set end of ceParentIDs to ceParentPID
                set ceDesc to ""
                try
                    set ceRawDesc to description of cePl
                    if ceRawDesc is not missing value then set ceDesc to ceRawDesc
                on error ceErrorText number ceErrorNumber
                    if ceErrorNumber is in {{-1712, -1743, -1744, -600, -609}} then error ceErrorText number ceErrorNumber
                end try
                set end of ceDescriptions to ceDesc
                set end of ceFavoritedFlags to (favorited of cePl)
                set end of ceDislikedFlags to (disliked of cePl)
            end repeat
        end timeout
    end tell
    set ceRows to {{}}
    repeat with ceIndex from 1 to count of cePersistentIDs
        set ceRowText to (item ceIndex of cePlaylistIDs) & tab & (item ceIndex of cePersistentIDs) & tab & (my escapedText(item ceIndex of ceNames)) & tab & (item ceIndex of ceClasses) & tab & (my ceBoolText(item ceIndex of ceSmartFlags)) & tab & (item ceIndex of ceParentIDs) & tab & (my escapedText(item ceIndex of ceDescriptions)) & tab & (my ceBoolText(item ceIndex of ceFavoritedFlags)) & tab & (my ceBoolText(item ceIndex of ceDislikedFlags))
        set end of ceRows to ceRowText
    end repeat
    if (count of ceRows) is 0 then return ""
    set ceSavedDelimiters to AppleScript's text item delimiters
    set AppleScript's text item delimiters to linefeed
    set ceOutput to (ceRows as text) & linefeed
    set AppleScript's text item delimiters to ceSavedDelimiters
    return ceOutput
end run"""
)

# argv: playlist id (integer) and expected persistent ID (16 hex digits).
# Reads persistent ID of every track of the playlist in exact playlist order.
PLAYLIST_TRACKS_SCRIPT: str = f"""on run argv
    set cePlaylistID to (item 1 of argv) as integer
    set ceExpectedPID to item 2 of argv
    tell application "Music"
        with timeout of {music_calls.IN_SCRIPT_TIMEOUT_SECONDS} seconds
            set ceTargetPlaylist to user playlist id cePlaylistID
            set ceActualPID to persistent ID of ceTargetPlaylist
            if ceActualPID is not ceExpectedPID then error "playlist persistent ID mismatch"
            if (count of tracks of ceTargetPlaylist) is 0 then
                set ceTrackIDs to {{}}
            else
                set ceTrackIDs to persistent ID of every track of ceTargetPlaylist
            end if
        end timeout
    end tell
    if (count of ceTrackIDs) is 0 then return ""
    set ceSavedDelimiters to AppleScript's text item delimiters
    set AppleScript's text item delimiters to linefeed
    set ceOutput to (ceTrackIDs as text) & linefeed
    set AppleScript's text item delimiters to ceSavedDelimiters
    return ceOutput
end run"""


def list_curation_tracks(first: int, last: int, *, run: music_calls.Runner) -> str:
    """Return raw tab-separated curation rows for tracks *first* to *last* (1-based inclusive)."""
    if not 1 <= first <= last:
        raise ValueError(f"not a 1-based inclusive range: {first} to {last}")
    return music_calls.call(TRACK_CURATION_SCRIPT, (str(first), str(last)), run)


def list_playlists(*, run: music_calls.Runner) -> str:
    """Return raw tab-separated rows for all non-special user playlists."""
    return music_calls.call(PLAYLISTS_SCRIPT, (), run)


def list_playlist_tracks(
    playlist_id: str, persistent_id: str, *, run: music_calls.Runner
) -> str:
    """Return raw newline-separated track persistent IDs for one user playlist."""
    if _PLAYLIST_ID.fullmatch(playlist_id) is None:
        raise ValueError(f"invalid playlist_id: {playlist_id!r}")
    if _PERSISTENT_ID.fullmatch(persistent_id) is None:
        raise ValueError(f"invalid persistent_id: {persistent_id!r}")
    return music_calls.call(PLAYLIST_TRACKS_SCRIPT, (playlist_id, persistent_id), run)
