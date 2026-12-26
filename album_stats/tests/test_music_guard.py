"""Tests for album_stats' pinned `/usr/bin/osascript` and Music.app non-launch guard.

Every test drives a fake `run`: nothing spawns `osascript` or touches Music.app.
Reached through `test_album_stats.load_tests`.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from album_stats import AlbumFacts, album_facts  # noqa: E402 - import follows sys.path bootstrap above

#: The pinned system osascript binary path.
_PINNED_OSASCRIPT = "/usr/bin/osascript"
#: The separate `tell`-free probe asked before any `tell application "Music"` script.
_PROBE_SCRIPT = 'application "Music" is running'
_PROBE_ARGV = [_PINNED_OSASCRIPT, "-e", _PROBE_SCRIPT]


class OsascriptAndGuardTest(unittest.TestCase):
    """`album_facts` pins `/usr/bin/osascript` and probes Music.app without `tell` first."""

    def test_album_facts_probes_music_without_tell_before_querying(self) -> None:
        seen: list[list[str]] = []

        def run(args: list[str], _timeout: float) -> subprocess.CompletedProcess[str]:
            seen.append(list(args))
            if args[-1] == _PROBE_SCRIPT:
                return subprocess.CompletedProcess(
                    args=args, returncode=0, stdout="true\n", stderr=""
                )
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout="1\t0\t2000\n", stderr=""
            )

        facts = album_facts(artist="Fictionals", album="Blue", run=run)
        self.assertEqual(facts, AlbumFacts(tracks=1, favorited=0, year=2000))
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], _PROBE_ARGV)
        self.assertNotIn("tell", seen[0][-1])
        self.assertEqual(seen[1][0], _PINNED_OSASCRIPT)
        self.assertIn('tell application "Music"', seen[1][-1])

    def test_closed_music_never_invokes_tell_script(self) -> None:
        outcomes: list[tuple[str, int, str]] = [
            ("false", 0, "false\n"),
            ("empty", 0, ""),
            ("nonzero", 1, "true\n"),
        ]
        for min_stars in (None, 4):
            for label, rc, out in outcomes:
                with self.subTest(min_stars=min_stars, outcome=label):
                    seen: list[list[str]] = []

                    def run(
                        args: list[str],
                        _timeout: float,
                        rc: int = rc,
                        out: str = out,
                    ) -> subprocess.CompletedProcess[str]:
                        seen.append(list(args))
                        return subprocess.CompletedProcess(
                            args=args, returncode=rc, stdout=out, stderr=""
                        )

                    result = album_facts(
                        artist="Fictionals",
                        album="Blue",
                        run=run,
                        min_stars=min_stars,
                    )
                    self.assertIsNone(result)
                    self.assertEqual(seen, [_PROBE_ARGV])

    def test_query_errors_after_running_probe_return_none(self) -> None:
        errors: list[Exception] = [
            OSError("osascript missing"),
            subprocess.TimeoutExpired(cmd=_PINNED_OSASCRIPT, timeout=1.0),
            ValueError("embedded null byte"),
        ]
        for exc in errors:
            with self.subTest(exc=type(exc).__name__):

                def run(
                    args: list[str], _timeout: float, exc: Exception = exc
                ) -> subprocess.CompletedProcess[str]:
                    if args[-1] == _PROBE_SCRIPT:
                        return subprocess.CompletedProcess(
                            args=args, returncode=0, stdout="true\n", stderr=""
                        )
                    raise exc

                self.assertIsNone(
                    album_facts(artist="Fictionals", album="Blue", run=run)
                )


if __name__ == "__main__":
    unittest.main()
