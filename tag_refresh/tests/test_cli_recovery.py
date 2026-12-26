"""Timeout recovery: poll Music's ready probe on escalating waits, then retry once.

Every run goes through `main` with a `cli_fixtures.FakeMusic` runner and a no-op sleep;
nothing reaches Music.app and nothing actually waits.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent)]

import cli_fixtures as cf  # noqa: E402 - import follows the sys.path bootstrap above
import music_calls  # noqa: E402 - import follows the sys.path bootstrap above
import refresh_run  # noqa: E402 - import follows the sys.path bootstrap above

_OK, _PARTIAL, _INTERRUPTED = 0, 1, 130


class RecoveryTest(cf.CliCase):
    """Transient timeouts recover once Music answers the ready probe; persistent ones stop."""

    def setUp(self) -> None:
        """Make two albums, both known to Music, and patch sleep to record delays."""
        super().setUp()
        self.first = self.album("Quartet/First Album", "01 a.mp3")
        self.second = self.album("Trio/Second Album", "01 b.mp3")
        self.tracks = [
            cf.Track(11, cf.pid(11), "First Album", self.first[0]),
            cf.Track(21, cf.pid(21), "Second Album", self.second[0]),
        ]
        self.sleeps: list[float] = []
        patcher = mock.patch.object(
            refresh_run.time, "sleep", side_effect=self.sleeps.append
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _argv(self) -> list[str]:
        return [
            "--album",
            str(self.first[0].parent),
            "--album",
            str(self.second[0].parent),
        ]

    def test_transient_lookup_timeout_recovers_after_probe_answers(self) -> None:
        music = cf.FakeMusic(
            tracks=self.tracks,
            responsive=True,
            answers={
                (cf.LOOKUP, 1): cf.completed(returncode=1, stderr=cf.TIMED_OUT_STDERR),
                (cf.READY_PROBE, 1): cf.killed(),
            },
        )
        result = cf.run_main(self._argv(), cf.wiring(music))
        self.assertEqual(result.code, _OK)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 2)
        self.assertEqual(self.sleeps, list(refresh_run.RECOVERY_WAIT_SECONDS[:2]))
        self.assertIn(
            "refreshed 2, not in Music 0, stale 0, errors 0, stopped 0", result.stdout
        )

    def test_transient_refresh_ids_timeout_recovers_after_probe_answers(self) -> None:
        music = cf.FakeMusic(
            tracks=self.tracks,
            responsive=True,
            answers={(cf.REFRESH_IDS, 1): cf.killed()},
        )
        result = cf.run_main(self._argv(), cf.wiring(music))
        self.assertEqual(result.code, _OK)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 1)
        self.assertIn(
            "refreshed 2, not in Music 0, stale 0, errors 0, stopped 0", result.stdout
        )

    def test_transient_whole_library_timeout_recovers_after_probe_answers(self) -> None:
        music = cf.FakeMusic(
            file_tracks=150,
            responsive=True,
            answers={(cf.REFRESH_RANGE, 1): cf.killed()},
        )
        result = cf.run_main(["--whole-library"], cf.wiring(music))
        self.assertEqual(result.code, _OK)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 1)
        self.assertIn("refreshed 150 of 150 file tracks in 2 batches", result.stdout)

    def test_timeout_that_repeats_on_retry_stops_the_run(self) -> None:
        music = cf.FakeMusic(
            tracks=self.tracks,
            responsive=True,
            answers={(cf.LOOKUP, 1): cf.killed(), (cf.LOOKUP, 2): cf.killed()},
        )
        result = cf.run_main(self._argv(), cf.wiring(music))
        self.assertEqual(result.code, _PARTIAL)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 1)
        self.assertIn("stopped at a timeout:", result.stdout)

    def test_ctrl_c_during_recovery_wait_reports_and_exits_130(self) -> None:
        music = cf.FakeMusic(
            tracks=self.tracks,
            answers={(cf.LOOKUP, 2): cf.killed()},
        )
        with mock.patch.object(
            refresh_run.time, "sleep", side_effect=KeyboardInterrupt
        ):
            result = cf.run_main(self._argv(), cf.wiring(music))
        self.assertEqual(result.code, _INTERRUPTED)
        self.assertIn("stopped: interrupted (Ctrl-C)", result.stdout)

    def test_is_responsive_returns_true_on_ok_and_false_on_failure_or_timeout(
        self,
    ) -> None:
        for answer, expected in (
            (cf.completed("stopped\n"), True),
            (cf.failed(), False),
            (cf.killed(), False),
        ):
            with self.subTest(expected=expected):

                def _run(argv: list[str], _timeout: float) -> object:
                    if argv[2] == music_calls.IS_RUNNING_SCRIPT:
                        return cf.completed("true\n")
                    if isinstance(answer, BaseException):
                        raise answer
                    return answer

                self.assertIs(music_calls.is_responsive(run=_run), expected)  # type: ignore[arg-type]

    def test_music_quit_mid_run_is_non_recoverable_and_does_not_relaunch(self) -> None:
        music = cf.FakeMusic(
            tracks=self.tracks,
            responsive=True,
            answers={
                (cf.LOOKUP, 1): cf.killed(),
                (cf.IS_RUNNING, 2): cf.completed("false\n"),
            },
        )
        result = cf.run_main(self._argv(), cf.wiring(music))
        self.assertEqual(result.code, _PARTIAL)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 0)
        self.assertEqual(self.sleeps, [])
        self.assertIn("stopped at a timeout:", result.stdout)

    def test_music_quit_during_recovery_sleep_aborts_before_probe(self) -> None:
        music = cf.FakeMusic(
            file_tracks=150,
            responsive=True,
            answers={
                (cf.REFRESH_RANGE, 1): cf.killed(),
                (cf.IS_RUNNING, 3): cf.completed("false\n"),
            },
        )
        result = cf.run_main(["--whole-library"], cf.wiring(music))
        self.assertEqual(result.code, _PARTIAL)
        self.assertEqual(music.kinds().count(cf.READY_PROBE), 0)
        self.assertEqual(self.sleeps, [refresh_run.RECOVERY_WAIT_SECONDS[0]])

    def test_is_running_probe_error_during_recovery_continues_polling(self) -> None:
        for answer in (cf.failed(), cf.killed()):
            with self.subTest(answer=answer):
                self.sleeps.clear()
                music = cf.FakeMusic(
                    file_tracks=150,
                    responsive=True,
                    answers={
                        (cf.REFRESH_RANGE, 1): cf.killed(),
                        (cf.IS_RUNNING, 2): answer,
                    },
                )
                result = cf.run_main(["--whole-library"], cf.wiring(music))
                self.assertEqual(result.code, _OK)
                self.assertEqual(music.kinds().count(cf.READY_PROBE), 1)

    def test_recovery_avoids_double_is_running_probe_and_fails_fast_on_fatal_error(
        self,
    ) -> None:
        music = cf.FakeMusic(
            file_tracks=150,
            responsive=True,
            answers={(cf.REFRESH_RANGE, 1): cf.killed()},
        )
        result = cf.run_main(["--whole-library"], cf.wiring(music))
        self.assertEqual(result.code, _OK)
        # Startup check + pre-sleep check + post-sleep check = 3 (no 4th inside is_responsive).
        self.assertEqual(music.kinds().count(cf.IS_RUNNING), 3)

        for code in (-1743, -1744):
            with self.subTest(stage="ready_probe", code=code):
                self.sleeps.clear()
                denied = cf.FakeMusic(
                    file_tracks=150,
                    responsive=True,
                    answers={
                        (cf.REFRESH_RANGE, 1): cf.killed(),
                        (cf.READY_PROBE, 1): cf.completed(
                            returncode=1,
                            stderr=f"Not authorized to send Apple events to Music. ({code})",
                        ),
                    },
                )
                res_denied = cf.run_main(["--whole-library"], cf.wiring(denied))
                self.assertEqual(res_denied.code, _PARTIAL)
                self.assertEqual(self.sleeps, [refresh_run.RECOVERY_WAIT_SECONDS[0]])

            with self.subTest(stage="is_running", code=code):
                self.sleeps.clear()
                denied_running = cf.FakeMusic(
                    file_tracks=150,
                    responsive=True,
                    answers={
                        (cf.REFRESH_RANGE, 1): cf.killed(),
                        (cf.IS_RUNNING, 2): cf.completed(
                            returncode=1,
                            stderr=f"Not authorized to send Apple events to Music. ({code})",
                        ),
                    },
                )
                res_running = cf.run_main(
                    ["--whole-library"], cf.wiring(denied_running)
                )
                self.assertEqual(res_running.code, _PARTIAL)
                self.assertEqual(self.sleeps, [])
                self.assertIn("permission denied", res_running.stderr.lower())


if __name__ == "__main__":
    unittest.main()
