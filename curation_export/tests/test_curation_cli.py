"""End-to-end CLI tests for curation_export.py using injected Wiring fakes.

Covers all four modes (export, install, uninstall, status), all exit codes
(0, 1, 2, 130), non-macOS refusal, mid-run library changes, short batches, unparsed
rows, --if-running quiet skip, read-back validation failure, and privacy (raw
osascript stderr never leaks to CLI stderr).
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import curation_calls  # noqa: E402 - import follows sys.path bootstrap
import curation_export as ce  # noqa: E402 - import follows sys.path bootstrap
import curation_fixtures as fx  # noqa: E402 - import follows sys.path bootstrap
import curation_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import curation_store as store  # noqa: E402 - import follows sys.path bootstrap
import help_formatter  # noqa: E402 - curation_export puts utilities on sys.path
import launchd_agent  # noqa: E402 - curation_export puts utilities on sys.path
import report_file  # noqa: E402 - curation_export puts tag_refresh/src on sys.path

_NOW = datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC)
_TODAY = date(2026, 12, 12)


def _fake_launchctl(
    *, fail_verb: str | None = None
) -> tuple[launchd_agent.Launchctl, list[list[str]]]:
    """Return a fake Launchctl handle and its recorded command list."""
    calls: list[list[str]] = []
    loaded = [False]

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        del timeout
        cmd = list(argv)
        calls.append(cmd)
        verb = cmd[1] if len(cmd) > 1 else ""
        if fail_verb is not None and verb == fail_verb:
            return subprocess.CompletedProcess(cmd, 1, "", "simulated failure\n")
        if verb == "bootout":
            loaded[0] = False
        elif verb == "bootstrap":
            loaded[0] = True
        elif verb == "print":
            rc = 0 if loaded[0] else launchd_agent.PRINT_ABSENT_RC
            return subprocess.CompletedProcess(cmd, rc, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    clock = [0.0]
    ctl = launchd_agent.Launchctl(
        run=run,
        uid=501,
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
    )
    return ctl, calls


class CliCase(unittest.TestCase):
    """Base test case providing scratch dirs and a configurable Wiring builder."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        self.out_dir = self.root / "snapshots"
        self.out_dir.mkdir()
        self.config_path = self.root / "cfg" / "config.json"
        self.agents_dir = self.root / "launch_agents"
        self.agents_dir.mkdir()
        self.runner_exe = self.root / "RunnerApp"
        self.runner_exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        self.runner_script = self.root / "runner.py"
        self.script_path = self.root / "curation_export.py"
        self.python_exe = Path(sys.executable)

    def make_wiring(
        self,
        run: fx.FakeMusic | None = None,
        *,
        platform: str = "darwin",
        today: date = _TODAY,
        fail_launchctl: str | None = None,
        runner_fn: sched.Runner | None = None,
    ) -> tuple[ce.Wiring, io.StringIO, io.StringIO, list[list[str]]]:
        """Build a Wiring with captured stdout/stderr and fake host seams."""
        stdout, stderr = io.StringIO(), io.StringIO()
        ctl, launchctl_calls = _fake_launchctl(fail_verb=fail_launchctl)
        music = run or fx.FakeMusic(
            tracks=(fx.INVENTED_TRACK, fx.UNCURATED_TRACK),
            playlists=(
                fx.INVENTED_PLAYLIST,
                fx.INVENTED_FOLDER,
                fx.INVENTED_SMART_PLAYLIST,
            ),
            playlist_tracks={
                fx.INVENTED_PLAYLIST.persistent_id: (
                    fx.INVENTED_TRACK.persistent_id,
                    fx.UNCURATED_TRACK.persistent_id,
                ),
                fx.INVENTED_SMART_PLAYLIST.persistent_id: (
                    fx.INVENTED_TRACK.persistent_id,
                ),
            },
        )
        wiring = ce.Wiring(
            run=runner_fn if runner_fn is not None else music,
            now=lambda: _NOW,
            today=lambda: today,
            stdout=stdout,
            stderr=stderr,
            platform=platform,
            config_path=self.config_path,
            agents_dir=self.agents_dir,
            runner_script=self.runner_script,
            python_exe=self.python_exe,
            script_path=self.script_path,
            launchctl_factory=lambda: ctl,
        )
        return wiring, stdout, stderr, launchctl_calls

    def run_cli(
        self,
        argv: Sequence[str],
        *,
        music: fx.FakeMusic | None = None,
        platform: str = "darwin",
        fail_launchctl: str | None = None,
        runner_fn: sched.Runner | None = None,
    ) -> tuple[int, str, str, list[list[str]]]:
        """Invoke `ce.main` with a fresh fake `Wiring` and return results."""
        wiring, out, err, calls = self.make_wiring(
            music,
            platform=platform,
            fail_launchctl=fail_launchctl,
            runner_fn=runner_fn,
        )
        code = ce.main(list(argv), wiring=wiring)
        return code, out.getvalue(), err.getvalue(), calls

    def locate_ok(
        self, argv: list[str], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        del timeout
        return subprocess.CompletedProcess(argv, 0, f"{self.runner_exe}\n", "")

    def locate_fail(
        self, argv: list[str], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        del timeout
        return subprocess.CompletedProcess(argv, 2, "", "ERROR: allowlist mismatch\n")


class ParserAndPlatformTest(CliCase):
    """Parser formatter, real_wiring(), and non-macOS refusal."""

    def test_parser_wiring_and_non_macos(self) -> None:
        parser = ce.build_parser()
        self.assertIs(parser.formatter_class, help_formatter.RawNoneHidingFormatter)
        help_text = parser.format_help()
        self.assertIn("--mode", help_text)
        self.assertNotIn("(default: False)", help_text)
        parsed = parser.parse_args([])
        self.assertIsNone(parsed.use_config)
        self.assertIsNone(parsed.if_running)
        self.assertIsNone(parsed.remove_config)
        real = ce.real_wiring()
        self.assertEqual(real.script_path, Path(ce.__file__).resolve())
        self.assertEqual(real.config_path, sched.default_config_path())
        code, _out, err, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "out.json")],
            platform="linux",
        )
        self.assertEqual(code, ce.EXIT_CANNOT)
        self.assertIn("macOS", err)


class ExportModeTest(CliCase):
    """Export mode success, validation, refusals, interrupts, and privacy."""

    def test_export_output_and_output_dir_success(self) -> None:
        target = self.root / "one.json"
        code, _out, err, _ = self.run_cli(["--mode", "export", "--output", str(target)])
        self.assertEqual(code, ce.EXIT_OK, err)
        doc = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["exported_at"], "2026-12-12T12:00:00Z")
        self.assertEqual(doc["summary"]["tracks_exported"], 2)
        self.assertNotIn(fx.INVENTED_TRACK.name, err)
        self.assertNotIn(fx.INVENTED_PLAYLIST.name, err)

        old = self.out_dir / "music-curation-2026-12-01.json"
        old.write_text("{}", encoding="utf-8", newline="\n")
        code2, _out2, err2, _ = self.run_cli(
            ["--mode", "export", "--output-dir", str(self.out_dir), "--keep", "1"]
        )
        self.assertEqual(code2, ce.EXIT_OK, err2)
        self.assertTrue((self.out_dir / "music-curation-2026-12-12.json").is_file())
        self.assertFalse(old.exists())

    def test_export_empty_library_and_multi_batch(self) -> None:
        target = self.root / "empty.json"
        code, _o, err, _ = self.run_cli(
            ["--mode", "export", "--output", str(target)], music=fx.FakeMusic()
        )
        self.assertEqual(code, ce.EXIT_OK, err)
        self.assertEqual(json.loads(target.read_text())["tracks"], [])

        target2 = self.root / "batched.json"
        with mock.patch.object(curation_calls, "BATCH_TRACKS", 1):
            code2, _o2, err2, _ = self.run_cli(
                ["--mode", "export", "--output", str(target2)]
            )
        self.assertEqual(code2, ce.EXIT_OK, err2)
        self.assertIn("tracks 1-1 of 2", err2)
        self.assertIn("tracks 2-2 of 2", err2)

    def test_export_target_validation_refusals_exit_2(self) -> None:
        existing = self.root / "exists.json"
        existing.write_text("x", encoding="utf-8", newline="\n")
        git_dir = self.root / "repo"
        (git_dir / ".git").mkdir(parents=True)
        bad_argvs = (
            ["--mode", "export"],
            [
                "--mode",
                "export",
                "--output",
                str(self.root / "a.json"),
                "--output-dir",
                str(self.out_dir),
            ],
            ["--mode", "export", "--output", str(existing)],
            ["--mode", "export", "--output", str(git_dir / "out.json")],
            ["--mode", "export", "--output-dir", str(self.out_dir), "--keep", "-1"],
            ["--mode", "export", "--output-dir", str(self.root / "missing")],
            ["--mode", "export", "--output-dir", str(git_dir)],
        )
        for argv in bad_argvs:
            with self.subTest(argv=argv):
                code, _o, _e, _ = self.run_cli(argv)
                self.assertEqual(code, ce.EXIT_CANNOT)

    def test_music_not_running_with_and_without_if_running(self) -> None:
        code, _o, err, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "a.json")],
            music=fx.FakeMusic(running=False),
        )
        self.assertEqual(code, ce.EXIT_CANNOT)
        self.assertIn("Music.app", err)

        code2, _o2, err2, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "b.json"), "--if-running"],
            music=fx.FakeMusic(running=False),
        )
        self.assertEqual(code2, ce.EXIT_OK)
        self.assertIn("skipped", err2)
        self.assertFalse((self.root / "b.json").exists())

    def test_mid_run_count_change_short_batch_and_unparsed_exit_1(self) -> None:
        cases = (
            (
                "recount_changed",
                fx.FakeMusic(
                    tracks=(fx.INVENTED_TRACK,),
                    answers={(fx.COUNT, 2): fx.completed("2\n")},
                ),
            ),
            (
                "short_batch",
                fx.FakeMusic(
                    tracks=(fx.INVENTED_TRACK, fx.UNCURATED_TRACK),
                    answers={
                        (fx.TRACKS, 1): fx.completed(
                            fx.track_row_of(fx.INVENTED_TRACK) + "\n"
                        )
                    },
                ),
            ),
            (
                "unparsed_track",
                fx.FakeMusic(
                    tracks=(fx.INVENTED_TRACK,),
                    answers={(fx.TRACKS, 1): fx.completed("not-a-valid-row\n\n")},
                ),
            ),
            (
                "unparsed_playlist",
                fx.FakeMusic(
                    tracks=(fx.INVENTED_TRACK,),
                    answers={(fx.PLAYLISTS, 1): fx.completed("bad-playlist\n\n")},
                ),
            ),
            (
                "unparsed_playlist_track",
                fx.FakeMusic(
                    tracks=(fx.INVENTED_TRACK,),
                    playlists=(fx.INVENTED_PLAYLIST,),
                    answers={(fx.PLAYLIST_TRACKS, 1): fx.completed("bad-pid\n\n")},
                ),
            ),
        )
        for label, fake in cases:
            with self.subTest(case=label):
                code, _o, _e, _ = self.run_cli(
                    ["--mode", "export", "--output", str(self.root / f"{label}.json")],
                    music=fake,
                )
                self.assertEqual(code, ce.EXIT_REFUSED)

    def test_store_error_exit_codes_and_interrupts(self) -> None:
        with mock.patch.object(
            store,
            "write_single_file",
            side_effect=store.ReadBackError("snapshot failed read-back validation"),
        ):
            code, _o, _e, _ = self.run_cli(
                ["--mode", "export", "--output", str(self.root / "rb.json")]
            )
        self.assertEqual(code, ce.EXIT_REFUSED)

        with mock.patch.object(
            store, "write_single_file", side_effect=store.StoreError("disk full")
        ):
            code2, _o2, _e2, _ = self.run_cli(
                ["--mode", "export", "--output", str(self.root / "full.json")]
            )
        self.assertEqual(code2, ce.EXIT_CANNOT)

        code3, _o3, err3, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "ki.json")],
            music=fx.FakeMusic(answers={(fx.COUNT, 1): KeyboardInterrupt()}),
        )
        self.assertEqual(code3, ce.EXIT_INTERRUPTED)
        self.assertIn("interrupted", err3)

        with mock.patch.object(
            store, "write_single_file", side_effect=report_file.InterruptedAfterPublish
        ):
            code4, _o4, err4, _ = self.run_cli(
                ["--mode", "export", "--output", str(self.root / "pub.json")]
            )
        self.assertEqual(code4, ce.EXIT_INTERRUPTED)
        self.assertIn("not confirmed", err4)

    def test_osascript_error_never_leaks_raw_stderr_text(self) -> None:
        sentinel = "Private Track Title /music/hidden/track.mp3"
        fake = fx.FakeMusic(
            answers={
                (fx.COUNT, 1): fx.completed(
                    returncode=1,
                    stderr=f'execution error: Can\'t get "{sentinel}". (-1728)\n',
                )
            }
        )
        code, _o, err, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "priv.json")], music=fake
        )
        self.assertEqual(code, ce.EXIT_CANNOT)
        self.assertIn("error -1728", err)
        self.assertNotIn(sentinel, err)

        timed_out = fx.FakeMusic(
            answers={(fx.COUNT, 1): subprocess.TimeoutExpired(["osascript"], 35.0)}
        )
        code2, _o2, err2, _ = self.run_cli(
            ["--mode", "export", "--output", str(self.root / "to.json")],
            music=timed_out,
        )
        self.assertEqual(code2, ce.EXIT_CANNOT)
        self.assertIn("timed out", err2)
        self.assertIn("no error number", err2)


class ScheduleModesTest(CliCase):
    """Install, uninstall, and status CLI modes."""

    def test_install_uninstall_and_status_lifecycle(self) -> None:
        code, _o, err, calls = self.run_cli(
            [
                "--mode",
                "install",
                "--output-dir",
                str(self.out_dir),
                "--hour",
                "6",
                "--minute",
                "30",
                "--keep",
                "14",
                "--max-age-days",
                "3",
            ],
            runner_fn=self.locate_ok,
        )
        self.assertEqual(code, ce.EXIT_OK, err)
        self.assertTrue(self.config_path.is_file())
        self.assertTrue(any("bootstrap" in cmd for cmd in calls))

        code_s1, out_s1, _e, _ = self.run_cli(
            ["--mode", "status"], runner_fn=self.locate_ok
        )
        self.assertEqual(code_s1, ce.EXIT_REFUSED)
        self.assertIn("no snapshots", out_s1)

        code_exp, _o, _e, _ = self.run_cli(
            ["--mode", "export", "--output-dir", str(self.out_dir)]
        )
        self.assertEqual(code_exp, ce.EXIT_OK)

        code_s2, out_s2, _e, _ = self.run_cli(
            ["--mode", "status"], runner_fn=self.locate_ok
        )
        self.assertEqual(code_s2, ce.EXIT_OK)
        self.assertTrue(out_s2.startswith("ok:"))

        code_s3, out_s3, _e, _ = self.run_cli(
            ["--mode", "status"], runner_fn=self.locate_fail
        )
        self.assertEqual(code_s3, ce.EXIT_REFUSED)
        self.assertIn("runner check failed", out_s3)

        code_un, _o, err_un, _ = self.run_cli(
            ["--mode", "uninstall", "--remove-config"], runner_fn=self.locate_ok
        )
        self.assertEqual(code_un, ce.EXIT_OK, err_un)
        self.assertFalse(self.config_path.exists())

        code_s4, out_s4, _e, _ = self.run_cli(
            ["--mode", "status"], runner_fn=self.locate_ok
        )
        self.assertEqual(code_s4, ce.EXIT_CANNOT)
        self.assertIn("config error", out_s4)

    def test_install_and_uninstall_errors_exit_2(self) -> None:
        self.assertEqual(
            self.run_cli(["--mode", "install"], runner_fn=self.locate_ok)[0],
            ce.EXIT_CANNOT,
        )
        self.assertEqual(
            self.run_cli(
                ["--mode", "install", "--output-dir", str(self.out_dir)],
                runner_fn=self.locate_fail,
            )[0],
            ce.EXIT_CANNOT,
        )
        self.assertEqual(
            self.run_cli(["--mode", "uninstall"], fail_launchctl="print")[0],
            ce.EXIT_CANNOT,
        )


if __name__ == "__main__":
    unittest.main()
