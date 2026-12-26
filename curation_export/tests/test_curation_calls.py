"""curation_calls: read-only AppleScript templates and bounded calls through music_calls.

Every unit test uses `FakeMusic` so no test invokes ``osascript`` against Music.app.
On macOS, `osacompile` compiles each script template into a temporary file to verify
syntax and block closure without launching Music.app.
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import curation_calls  # noqa: E402 - import follows the sys.path bootstrap above
import curation_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import curation_rows  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - curation_calls put tag_refresh's src/ on sys.path
import script_text  # noqa: E402 - curation_calls put tag_refresh's src/ on sys.path

#: The script's one block that talks to Music.app.
_TELL_BLOCK = re.compile(r'tell application "Music"(.*?)end tell', re.DOTALL)
#: A ``set`` that assigns a script local: ``set <identifier> to``.
_SET_LOCAL = re.compile(r"set\s+([A-Za-z_]\w*)\s+to\b")
#: A ``set`` that appends to a list: ``set end of <identifier> to``.
_SET_APPEND = re.compile(r"set\s+end\s+of\s+([A-Za-z_]\w*)\s+to\b")
#: AppleScript and Music.app commands that change, start, or stop something.
_WRITING_COMMANDS = re.compile(
    r"\b(make|move|add|delete|duplicate|refresh|play|pause|stop|reveal|convert"
    r"|activate|launch|quit)\b"
)
#: Mutating property-set phrases that must never appear anywhere in a template.
_FORBIDDEN_PHRASES = (
    "set rating",
    "set favorited",
    "set disliked",
    "make new",
)


def _write_findings(script: str) -> list[str]:
    """Return any statement inside *script*'s ``tell`` block that could mutate Music."""
    block = _TELL_BLOCK.search(script)
    if block is None:
        return ["no tell block"]
    body = block.group(1)
    findings: list[str] = []
    locals_made: set[str] = set()
    for found in re.finditer(r"\bset\b", body):
        rest = body[found.start() :]
        local, append = _SET_LOCAL.match(rest), _SET_APPEND.match(rest)
        if local is not None:
            locals_made.add(local.group(1))
        elif append is None or append.group(1) not in locals_made:
            findings.append(rest.splitlines()[0])
    findings += [found.group(0) for found in _WRITING_COMMANDS.finditer(body)]
    return findings


class ListCurationTracksTest(unittest.TestCase):
    """`list_curation_tracks` sends the track curation script with a 1-based range."""

    def test_passes_range_after_double_dash(self) -> None:
        fake = fx.FakeMusic(tracks=[fx.INVENTED_TRACK])
        curation_calls.list_curation_tracks(1, 1, run=fake)
        self.assertEqual(
            fake.calls[-1],
            [
                "/usr/bin/osascript",
                "-e",
                curation_calls.TRACK_CURATION_SCRIPT,
                "--",
                "1",
                "1",
            ],
        )

    def test_reply_parses_back_to_tracks(self) -> None:
        fake = fx.FakeMusic(tracks=[fx.INVENTED_TRACK])
        reply = curation_calls.list_curation_tracks(1, 1, run=fake)
        parsed = curation_rows.parse_track_rows(reply)
        self.assertEqual(parsed, curation_rows.ParsedTracks((fx.INVENTED_TRACK,), 0))

    def test_refuses_invalid_range_before_calling(self) -> None:
        fake = fx.FakeMusic(tracks=[])
        for first, last in ((0, 1), (-1, 5), (2, 1)):
            with self.subTest(first=first, last=last):
                with self.assertRaises(ValueError):
                    curation_calls.list_curation_tracks(first, last, run=fake)
        self.assertEqual(fake.calls, [])

    def test_propagates_call_failed(self) -> None:
        failed = fx.completed(returncode=1, stderr="execution error: invented (-1728)")
        fake = fx.FakeMusic(
            tracks=[fx.INVENTED_TRACK], answers={(fx.TRACKS, 1): failed}
        )
        with self.assertRaises(music_calls.CallFailed):
            curation_calls.list_curation_tracks(1, 1, run=fake)

    def test_per_item_error_handlers_reraise_fatal_apple_event_codes(self) -> None:
        for script_name, script in (
            ("TRACK_CURATION_SCRIPT", curation_calls.TRACK_CURATION_SCRIPT),
            ("PLAYLISTS_SCRIPT", curation_calls.PLAYLISTS_SCRIPT),
        ):
            lines = [line.strip() for line in script.splitlines()]
            handlers = [
                lines[i + 1]
                for i, line in enumerate(lines)
                if line.startswith("on error ")
            ]
            self.assertGreater(len(handlers), 0, script_name)
            for handler in handlers:
                for code in ("-1712", "-1743", "-1744", "-600", "-609"):
                    with self.subTest(script=script_name, code=code):
                        self.assertIn(code, handler)


class ListPlaylistsTest(unittest.TestCase):
    """`list_playlists` sends the playlists script with no extra arguments."""

    def test_sends_playlists_script(self) -> None:
        fake = fx.FakeMusic(playlists=[fx.INVENTED_PLAYLIST])
        curation_calls.list_playlists(run=fake)
        self.assertEqual(
            fake.calls[-1],
            ["/usr/bin/osascript", "-e", curation_calls.PLAYLISTS_SCRIPT],
        )

    def test_reply_parses_back_to_playlists(self) -> None:
        fake = fx.FakeMusic(
            playlists=[
                fx.INVENTED_PLAYLIST,
                fx.INVENTED_FOLDER,
                fx.INVENTED_SMART_PLAYLIST,
            ]
        )
        reply = curation_calls.list_playlists(run=fake)
        parsed = curation_rows.parse_playlist_rows(reply)
        self.assertEqual(
            parsed,
            curation_rows.ParsedPlaylists(
                (fx.INVENTED_PLAYLIST, fx.INVENTED_FOLDER, fx.INVENTED_SMART_PLAYLIST),
                0,
            ),
        )


class ListPlaylistTracksTest(unittest.TestCase):
    """`list_playlist_tracks` validates both IDs and sends them after ``--``."""

    def test_passes_playlist_id_and_persistent_id(self) -> None:
        fake = fx.FakeMusic(
            playlist_tracks={
                fx.INVENTED_PLAYLIST.persistent_id: [fx.INVENTED_TRACK.persistent_id]
            }
        )
        reply = curation_calls.list_playlist_tracks(
            fx.INVENTED_PLAYLIST.playlist_id,
            fx.INVENTED_PLAYLIST.persistent_id,
            run=fake,
        )
        self.assertEqual(
            fake.calls[-1],
            [
                "/usr/bin/osascript",
                "-e",
                curation_calls.PLAYLIST_TRACKS_SCRIPT,
                "--",
                fx.INVENTED_PLAYLIST.playlist_id,
                fx.INVENTED_PLAYLIST.persistent_id,
            ],
        )
        parsed = curation_rows.parse_playlist_track_ids(reply)
        self.assertEqual(
            parsed,
            curation_rows.ParsedPlaylistTracks((fx.INVENTED_TRACK.persistent_id,), 0),
        )

    def test_refuses_malformed_ids_before_calling(self) -> None:
        fake = fx.FakeMusic()
        bad_pairs = (
            ("0", "F1B2C3D4E5F60001"),
            ("-5", "F1B2C3D4E5F60001"),
            ("abc", "F1B2C3D4E5F60001"),
            ("", "F1B2C3D4E5F60001"),
            ("1001", "SHORT"),
            ("1001", "G1B2C3D4E5F60001"),
            ("1001", ""),
        )
        for playlist_id, persistent_id in bad_pairs:
            with self.subTest(playlist_id=playlist_id, persistent_id=persistent_id):
                with self.assertRaises(ValueError):
                    curation_calls.list_playlist_tracks(
                        playlist_id, persistent_id, run=fake
                    )
        self.assertEqual(fake.calls, [])


class ScriptsSafetyAndSyntaxTest(unittest.TestCase):
    """All three AppleScript templates are read-only, bounded, and compile cleanly."""

    def test_batch_tracks_constant(self) -> None:
        self.assertEqual(curation_calls.BATCH_TRACKS, 1000)

    def test_all_templates_are_read_only_and_bounded(self) -> None:
        templates = {
            "TRACK_CURATION_SCRIPT": curation_calls.TRACK_CURATION_SCRIPT,
            "PLAYLISTS_SCRIPT": curation_calls.PLAYLISTS_SCRIPT,
            "PLAYLIST_TRACKS_SCRIPT": curation_calls.PLAYLIST_TRACKS_SCRIPT,
        }
        timeout_header = (
            f"with timeout of {music_calls.IN_SCRIPT_TIMEOUT_SECONDS} seconds"
        )
        for name, script in templates.items():
            with self.subTest(script=name):
                self.assertEqual(_write_findings(script), [])
                self.assertIn(timeout_header, script)
                self.assertIn("end timeout", script)
                lowered = script.lower()
                for phrase in _FORBIDDEN_PHRASES:
                    self.assertNotIn(phrase, lowered)

    def test_text_listing_scripts_include_shared_escape_handler(self) -> None:
        self.assertTrue(
            curation_calls.TRACK_CURATION_SCRIPT.startswith(script_text.ESCAPE_HANDLER)
        )
        self.assertTrue(
            curation_calls.PLAYLISTS_SCRIPT.startswith(script_text.ESCAPE_HANDLER)
        )

    def test_track_curation_script_reads_bulk_properties_once(self) -> None:
        script = curation_calls.TRACK_CURATION_SCRIPT
        for prop in (
            "class",
            "persistent ID",
            "database ID",
            "name",
            "artist",
            "album artist",
            "album",
            "disc number",
            "track number",
            "year",
            "duration",
            "rating",
            "rating kind",
            "favorited",
            "disliked",
            "album rating",
            "album rating kind",
            "album favorited",
            "album disliked",
        ):
            with self.subTest(prop=prop):
                read = (
                    f" to {prop} of tracks ceLowIndex thru ceHighIndex"
                    " of library playlist 1"
                )
                self.assertEqual(script.count(read), 1)

    @unittest.skipUnless(sys.platform == "darwin", "osacompile is macOS-only")
    def test_all_templates_compile_with_osacompile(self) -> None:
        templates = (
            ("track_curation", curation_calls.TRACK_CURATION_SCRIPT),
            ("playlists", curation_calls.PLAYLISTS_SCRIPT),
            ("playlist_tracks", curation_calls.PLAYLIST_TRACKS_SCRIPT),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            for name, script in templates:
                with self.subTest(script=name):
                    src_path = Path(tmp_dir) / f"{name}.applescript"
                    out_path = Path(tmp_dir) / f"{name}.scpt"
                    src_path.write_text(script, encoding="utf-8", newline="\n")
                    proc = music_calls.real_run(
                        ["/usr/bin/osacompile", "-o", str(out_path), str(src_path)],
                        30.0,
                    )
                    self.assertEqual(
                        proc.returncode,
                        0,
                        f"osacompile failed for {name}: {proc.stderr}",
                    )


if __name__ == "__main__":
    unittest.main()
