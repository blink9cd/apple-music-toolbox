"""``--remaining-list``: the MP3s left by a stopped explicit run, written for resume.

Every run goes through `main` with a `cli_fixtures.FakeMusic` runner; nothing reaches
Music.app. The list uses the same format ``--tracks-from`` reads, is replaced
atomically, and is refused before any call when it would land inside a git working tree.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent)]

import tag_refresh as amr  # noqa: E402 - import follows the sys.path bootstrap above
import cli_fixtures as cf  # noqa: E402 - import follows the sys.path bootstrap above

_OK, _PARTIAL, _USAGE, _INTERRUPTED = 0, 1, 2, 130


class RemainingListCase(cf.CliCase):
    """Two albums of two MP3s each, all known to the fake Music, and an output folder."""

    def setUp(self) -> None:
        """Make both albums, a Music holding all four tracks, and an output folder."""
        super().setUp()
        self.first = self.album("Quartet/First Album", "01 a.mp3", "02 b.mp3")
        self.second = self.album("Trio/Second Album", "01 c.mp3", "02 d.mp3")
        self.music = cf.FakeMusic(
            tracks=[
                cf.Track(11, cf.pid(11), "First Album", self.first[0]),
                cf.Track(12, cf.pid(12), "First Album", self.first[1]),
                cf.Track(21, cf.pid(21), "Second Album", self.second[0]),
                cf.Track(22, cf.pid(22), "Second Album", self.second[1]),
            ]
        )
        (self.root / "out").mkdir()
        self.target = self.root / "out" / "remaining.txt"

    def run_albums(self, *extra: str) -> cf.Outcome:
        """Run explicit mode over both albums with *extra* options."""
        argv = [
            "--album",
            str(self.first[0].parent),
            "--album",
            str(self.second[0].parent),
            *extra,
        ]
        return cf.run_main(argv, cf.wiring(self.music))


class RemainingListTest(RemainingListCase):
    """What the file holds on finish, timeout, Ctrl-C, and refusals."""

    def test_a_completed_run_writes_an_empty_remaining_list(self) -> None:
        self.target.write_bytes(b"stale\n")
        result = self.run_albums("--remaining-list", str(self.target))
        self.assertEqual(result.code, _OK)
        self.assertEqual(self.target.read_bytes(), b"")

    def test_a_timeout_writes_the_mp3s_of_every_stopped_album(self) -> None:
        for kind in (cf.LOOKUP, cf.REFRESH_IDS):
            with self.subTest(kind=kind):
                self.music = cf.FakeMusic(
                    tracks=self.music.tracks, answers={(kind, 2): cf.killed()}
                )
                result = self.run_albums("--remaining-list", str(self.target))
                self.assertEqual(result.code, _PARTIAL)
                self.assertEqual(
                    self.target.read_bytes(),
                    f"{self.second[0]}\n{self.second[1]}\n".encode(),
                )

    def test_ctrl_c_writes_the_mp3s_of_every_stopped_album(self) -> None:
        self.music.answers = {(cf.LOOKUP, 2): KeyboardInterrupt()}
        result = self.run_albums("--remaining-list", str(self.target))
        self.assertEqual(result.code, _INTERRUPTED)
        self.assertEqual(
            self.target.read_bytes(),
            f"{self.second[0]}\n{self.second[1]}\n".encode(),
        )

    def test_a_target_inside_a_working_tree_is_refused_before_any_call(self) -> None:
        (self.root / "repo" / ".git").mkdir(parents=True)
        target = self.root / "repo" / "remaining.txt"
        result = self.run_albums("--remaining-list", str(target))
        self.assertEqual(result.code, _USAGE)
        self.assertEqual(self.music.calls, [])
        self.assertIn("git working tree", result.stderr)

    def test_the_whole_library_mode_refuses_the_option(self) -> None:
        argv = ["--whole-library", "--remaining-list", str(self.target)]
        result = cf.run_main(argv, cf.wiring(self.music))
        self.assertEqual(result.code, _USAGE)
        self.assertIn("--remaining-list", result.stderr)
        self.assertEqual(self.music.calls, [])

    def test_a_failed_write_is_reported_and_exits_one(self) -> None:
        with mock.patch.object(
            amr.report_file, "write_atomically", side_effect=OSError("invented")
        ):
            result = self.run_albums("--remaining-list", str(self.target))
        self.assertEqual(result.code, _PARTIAL)
        self.assertIn("cannot write the remaining list", result.stderr)

    def test_a_target_refused_when_the_run_ends_is_not_written(self) -> None:
        with mock.patch.object(
            amr.report_file, "refusal", side_effect=[None, "invented refusal"]
        ) as refusal:
            result = self.run_albums("--remaining-list", str(self.target))
        self.assertEqual(result.code, _PARTIAL)
        self.assertIn("--remaining-list: invented refusal", result.stderr)
        self.assertEqual(refusal.call_count, 2)
        self.assertFalse(self.target.exists())

    def test_a_path_holding_a_linefeed_is_reported_not_written(self) -> None:
        self.touch("Trio/Second Album/03 line\nfeed.mp3")
        self.music.answers = {(cf.LOOKUP, 2): cf.killed()}
        result = self.run_albums("--remaining-list", str(self.target))
        self.assertEqual(result.code, _PARTIAL)
        written = self.target.read_bytes()
        self.assertNotIn(b"line\nfeed", written)
        self.assertEqual(written.count(b"\n"), 2)
        self.assertIn("holds a linefeed", result.stderr)


if __name__ == "__main__":
    unittest.main()
