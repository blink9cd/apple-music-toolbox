"""Tests for play_count_baseline daily LaunchAgent schedule, config, and allowlist.

All tests use temporary directories and injected fakes for subprocesses and launchd.
No test invokes real ``launchctl`` or real ``runner.py``. POSIX mode assertions are
guarded by ``os.name == "posix"`` so the suite runs on Windows and macOS.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Sequence
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_TOOL_ROOT = _HERE.parent
_PROJECT_ROOT = _TOOL_ROOT.parent
sys.path[:0] = [str(_HERE), str(_TOOL_ROOT), str(_TOOL_ROOT / "src")]

import baseline_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import launchd_agent  # noqa: E402 - baseline_schedule puts utilities on sys.path
import play_count_baseline as pcb  # noqa: E402 - import follows sys.path bootstrap


def _fake_launchctl(
    *, fail_on_verb: str | None = None
) -> tuple[launchd_agent.Launchctl, list[list[str]]]:
    """Build a fake `Launchctl` that records every argv and simulates state transitions."""
    calls: list[list[str]] = []
    state = {"loaded": False}

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        del timeout
        cmd = list(argv)
        calls.append(cmd)
        verb = cmd[1] if len(cmd) > 1 else ""
        if fail_on_verb is not None and verb == fail_on_verb:
            return subprocess.CompletedProcess(cmd, 1, "", "simulated failure\n")
        if verb == "bootout":
            state["loaded"] = False
        elif verb == "bootstrap":
            state["loaded"] = True
        elif verb == "print":
            rc = 0 if state["loaded"] else launchd_agent.PRINT_ABSENT_RC
            return subprocess.CompletedProcess(cmd, rc, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    now = [0.0]
    ctl = launchd_agent.Launchctl(
        run=run,
        uid=501,
        clock=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    return ctl, calls


def _static_runner(rc: int, out: str = "", err: str = "") -> sched.Runner:
    """Return a fake subprocess runner that always replies with *(rc, out, err)*."""

    def run(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        del timeout
        return subprocess.CompletedProcess(argv, rc, out, err)

    return run


def _raising_runner(factory: Callable[[list[str], float], Exception]) -> sched.Runner:
    """Return a fake subprocess runner that raises the exception from *factory*."""

    def run(argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        raise factory(argv, timeout)

    return run


class ConfigAndPathTest(unittest.TestCase):
    """`config_path`, `save_config`, and `load_config` validate and persist safely."""

    def test_config_path_under_application_support(self) -> None:
        home = Path("/fake/home")
        self.assertEqual(
            sched.config_path(home),
            home
            / "Library"
            / "Application Support"
            / "apple_music_toolbox"
            / "play_count_baseline"
            / "config.json",
        )

    def test_save_and_load_round_trip_with_private_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "nested" / "cfg"
            cfg_path = cfg_dir / "config.json"
            cfg = sched.ScheduleConfig(hour=6, minute=45, max_age_days=5)
            sched.save_config(cfg_path, cfg)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(cfg_dir.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)
            self.assertEqual(sched.load_config(cfg_path), cfg)

    @unittest.skipUnless(sys.platform == "win32", "Windows ancestor walk check only")
    def test_ensure_private_dir_normalizes_path_before_mkdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "link" / ".." / "out"
            expected = Path(os.path.abspath(raw))
            seen: list[Path] = []
            real_mkdir = Path.mkdir

            def record_mkdir(
                path_self: Path,
                mode: int = 0o777,
                parents: bool = False,
                exist_ok: bool = False,
            ) -> None:
                seen.append(path_self)
                real_mkdir(path_self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", record_mkdir):
                sched._ensure_private_dir(raw)
            self.assertEqual(seen, [expected])

    def test_save_config_rejects_invalid_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            bad_configs = (
                sched.ScheduleConfig(hour=-1, minute=0, max_age_days=7),
                sched.ScheduleConfig(hour=24, minute=0, max_age_days=7),
                sched.ScheduleConfig(hour=7, minute=60, max_age_days=7),
                sched.ScheduleConfig(hour=7, minute=15, max_age_days=0),
                sched.ScheduleConfig(hour=True, minute=15, max_age_days=7),
            )
            for bad in bad_configs:
                with self.assertRaises(sched.ScheduleError):
                    sched.save_config(cfg_path, bad)
            self.assertFalse(cfg_path.exists())

    def test_load_config_rejects_missing_and_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(sched.ScheduleError):
                sched.load_config(root / "missing.json")
            for idx, payload in enumerate(
                (
                    b"{not json",
                    b"[]",
                    json.dumps(
                        {"hour": 7, "minute": 15, "max_age_days": False}
                    ).encode(),
                    json.dumps({"hour": 99, "minute": 15, "max_age_days": 7}).encode(),
                )
            ):
                bad_path = root / f"bad-{idx}.json"
                bad_path.write_bytes(payload)
                with self.assertRaises(sched.ScheduleError):
                    sched.load_config(bad_path)

    def test_load_config_rejects_deeply_nested_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deep.json"
            path.write_bytes(b"{}")
            with (
                mock.patch.object(
                    sched.json, "loads", side_effect=RecursionError("deep")
                ),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.load_config(path)

    def test_save_config_refuses_symlinked_parent_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            link = root / "link"
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(link / "config.json", sched.ScheduleConfig())

    @unittest.skipIf(sys.platform == "win32", "POSIX uid check only")
    def test_save_config_refuses_foreign_owned_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "foreign"
            cfg_dir.mkdir()
            with (
                mock.patch.object(os, "getuid", return_value=-1),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.save_config(cfg_dir / "config.json", sched.ScheduleConfig())

    def test_reads_back_valid_refuses_symlink_and_recursion_error(self) -> None:
        import baseline_export

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.json"
            real.write_bytes(b"{}")
            link = root / "link.json"
            link.symlink_to(real)
            self.assertFalse(baseline_export._reads_back_valid(link))
            with mock.patch.object(
                baseline_export.json, "loads", side_effect=RecursionError("deep")
            ):
                self.assertFalse(baseline_export._reads_back_valid(real))


class LocateRunnerTest(unittest.TestCase):
    """`locate_runner` invokes `runner.py locate` and validates its reply."""

    def test_locate_runner_parses_path_and_passes_expected_argv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner_exe = root / "Runner"
            runner_exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
            seen: list[list[str]] = []

            def fake_run(
                argv: list[str], timeout: float
            ) -> subprocess.CompletedProcess[str]:
                del timeout
                seen.append(argv)
                return subprocess.CompletedProcess(argv, 0, f"{runner_exe}\n", "")

            runner_script = root / "runner.py"
            python_exe = root / "python"
            script_path = root / "play_count_baseline.py"
            found = sched.locate_runner(
                runner_script, python_exe, script_path, run=fake_run
            )
            self.assertEqual(found, runner_exe)
            expected_argv = [
                str(python_exe),
                str(runner_script),
                "locate",
                "--python",
                str(python_exe),
                "--script",
                str(script_path),
                "--codesign-timeout",
                sched.CODESIGN_SECONDS,
            ]
            self.assertEqual(seen, [expected_argv])

    def test_locate_runner_timeout_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = (
                root / "runner.py",
                root / "python",
                root / "play_count_baseline.py",
            )
            with self.assertRaises(sched.RunnerTimeout):
                sched.locate_runner(
                    *args,
                    run=_raising_runner(
                        lambda argv, t: subprocess.TimeoutExpired(argv, t)
                    ),
                )
            with self.assertRaises(sched.RunnerTimeout):
                sched.locate_runner(
                    *args, run=_static_runner(launchd_agent.EXIT_TIMED_OUT)
                )
            with self.assertRaises(sched.ScheduleError) as absent_ctx:
                sched.locate_runner(
                    *args, run=_static_runner(0, out=f"{root / 'absent'}\n")
                )
            self.assertIn("does not exist", str(absent_ctx.exception))
            self.assertNotIn(str(root), str(absent_ctx.exception))

            for runner, pattern in (
                (_static_runner(2, err="ERROR: not in allowlist\n"), "allowlist"),
                (_static_runner(1), "exit 1"),
                (_static_runner(0, out="/a\n/b\n"), "2 lines"),
                (_raising_runner(lambda _a, _t: OSError("cannot exec")), "cannot run"),
            ):
                with self.assertRaisesRegex(sched.ScheduleError, pattern):
                    sched.locate_runner(*args, run=runner)


class InstallAndUninstallTest(unittest.TestCase):
    """`install_schedule` and `uninstall_schedule` manage config and LaunchAgent."""

    def test_install_writes_config_and_loads_daily_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "cfg"
            cfg_path = cfg_dir / "config.json"
            agents_dir = root / "LaunchAgents"
            runner_exe = root / "Apple Music Toolbox Runner"
            python_exe = Path("/opt/toolbox/python")
            script_path = Path("/opt/toolbox/play_count_baseline.py")
            cfg = sched.ScheduleConfig(
                hour=sched.DEFAULT_HOUR,
                minute=sched.DEFAULT_MINUTE,
                max_age_days=sched.DEFAULT_MAX_AGE_DAYS,
            )
            ctl, calls = _fake_launchctl()
            plist_path = sched.install_schedule(
                cfg,
                config_path=cfg_path,
                runner_exe=runner_exe,
                python_exe=python_exe,
                script_path=script_path,
                agents_dir=agents_dir,
                run_launchctl=ctl,
                environment={},
            )
            self.assertEqual(plist_path, agents_dir / f"{sched.AGENT_LABEL}.plist")
            self.assertEqual(sched.AGENT_LABEL, "local.music-play-count-baseline.daily")
            self.assertTrue(plist_path.is_file())
            self.assertTrue(cfg_path.is_file())
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(cfg_dir.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)
            self.assertEqual(sched.load_config(cfg_path), cfg)

            plist = plistlib.loads(plist_path.read_bytes())
            self.assertEqual(plist["Label"], sched.AGENT_LABEL)
            self.assertEqual(
                plist["ProgramArguments"],
                [
                    str(runner_exe),
                    "--python",
                    str(python_exe),
                    "--script",
                    str(script_path),
                    "--",
                    "--mode",
                    "export",
                    "--submit",
                    "--if-running",
                ],
            )
            self.assertEqual(plist["StartCalendarInterval"], {"Hour": 7, "Minute": 15})
            self.assertFalse(plist["RunAtLoad"])
            self.assertEqual(
                plist["AssociatedBundleIdentifiers"], [sched.RUNNER_BUNDLE_ID]
            )
            self.assertIn("bootstrap", [cmd[1] for cmd in calls])

    def test_uninstall_removes_agent_and_preserves_config_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            agents_dir = root / "LaunchAgents"
            ctl, _ = _fake_launchctl()
            plist_path = sched.install_schedule(
                sched.ScheduleConfig(),
                config_path=cfg_path,
                runner_exe=root / "Runner",
                python_exe=Path("/opt/toolbox/python"),
                script_path=Path("/opt/toolbox/play_count_baseline.py"),
                agents_dir=agents_dir,
                run_launchctl=ctl,
                environment={},
            )
            sched.uninstall_schedule(
                config_path=cfg_path,
                agents_dir=agents_dir,
                remove_config=False,
                run_launchctl=ctl,
            )
            self.assertFalse(plist_path.exists())
            self.assertTrue(cfg_path.exists())

            sched.uninstall_schedule(
                config_path=cfg_path,
                agents_dir=agents_dir,
                remove_config=True,
                run_launchctl=ctl,
            )
            self.assertFalse(cfg_path.exists())

    def test_install_schedule_uses_injected_home_for_agent_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom_home = root / "isolated_home"
            seen_homes: list[Path] = []

            def fake_agent_env(home: Path, fstab: Path | None) -> dict[str, str]:
                del fstab
                seen_homes.append(home)
                return {}

            ctl, _ = _fake_launchctl()
            with mock.patch.object(
                sched, "agent_environment", side_effect=fake_agent_env
            ):
                sched.install_schedule(
                    sched.ScheduleConfig(),
                    config_path=root / "config.json",
                    runner_exe=root / "Runner",
                    python_exe=Path("/opt/toolbox/python"),
                    script_path=Path("/opt/toolbox/play_count_baseline.py"),
                    agents_dir=root / "LaunchAgents",
                    run_launchctl=ctl,
                    home=custom_home,
                )
            self.assertEqual(seen_homes, [custom_home])


class CliScheduleTest(unittest.TestCase):
    """`--mode install` and `--mode uninstall` through `play_count_baseline.main`."""

    def test_cli_install_and_uninstall_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            agents_dir = root / "LaunchAgents"
            runner_exe = root / "Runner"
            runner_exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
            ctl, calls = _fake_launchctl()
            out, err = io.StringIO(), io.StringIO()
            wiring = pcb.Wiring(
                run=_static_runner(0, out=f"{runner_exe}\n"),
                now=lambda: 1793100000.0,
                stderr=err,
                stdout=out,
                platform="darwin",
                home=home,
                agents_dir=agents_dir,
                runner_script=root / "runner.py",
                python_exe=Path("/opt/toolbox/python"),
                script_path=Path("/opt/toolbox/play_count_baseline.py"),
                launchctl_factory=lambda: ctl,
                environment={},
            )
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = pcb.main(
                    [
                        "--mode",
                        "install",
                        "--hour",
                        "8",
                        "--minute",
                        "30",
                        "--max-age-days",
                        "5",
                    ],
                    wiring=wiring,
                )
            self.assertEqual(code, 0)
            cfg_path = sched.config_path(home)
            self.assertEqual(
                sched.load_config(cfg_path),
                sched.ScheduleConfig(hour=8, minute=30, max_age_days=5),
            )
            plist_path = agents_dir / f"{sched.AGENT_LABEL}.plist"
            self.assertTrue(plist_path.is_file())
            self.assertIn("bootstrap", [c[1] for c in calls])

            code_u1 = pcb.main(["--mode", "uninstall"], wiring=wiring)
            self.assertEqual(code_u1, 0)
            self.assertFalse(plist_path.exists())
            self.assertTrue(cfg_path.exists())

            code_u2 = pcb.main(
                ["--mode", "uninstall", "--remove-config"], wiring=wiring
            )
            self.assertEqual(code_u2, 0)
            self.assertFalse(cfg_path.exists())


class AllowlistTest(unittest.TestCase):
    """`runner/allowlist.json` ships only the grant probe entry."""

    def test_allowlist_ships_only_grant_probe(self) -> None:
        allowlist_path = _PROJECT_ROOT / "runner" / "allowlist.json"
        data = json.loads(allowlist_path.read_text(encoding="utf-8"))
        self.assertEqual(
            data["scripts"],
            ["runner/grant_probe/grant_probe.py"],
        )


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
