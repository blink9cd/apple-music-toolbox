"""curation_schedule: config persistence, runner lookup, LaunchAgent wiring, and status.

Every test uses temporary directories and injected fakes for subprocesses and launchd.
No test invokes real ``launchctl``, real ``runner.py``, or touches ``~/Applications``.
"""

from __future__ import annotations

import json
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent / "src")]

import curation_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import curation_map as cm  # noqa: E402 - import follows the sys.path bootstrap above
import curation_schedule as sched  # noqa: E402 - import follows the sys.path bootstrap above
import curation_status  # noqa: E402 - import follows the sys.path bootstrap above
import curation_store as store  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - curation_schedule puts utilities on sys.path

_TODAY = date(2026, 12, 12)
_EXPORTED_AT = "2026-12-12T12:00:00Z"


def _sample_document() -> dict[str, object]:
    """Return a valid v1 snapshot document built from invented fixtures."""
    doc, _ = cm.build_document(
        [fx.INVENTED_TRACK],
        [fx.INVENTED_PLAYLIST],
        {fx.INVENTED_PLAYLIST.persistent_id: [fx.INVENTED_TRACK.persistent_id]},
        exported_at=_EXPORTED_AT,
    )
    return doc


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


def _cfg_bytes(root: Path, **overrides: object) -> bytes:
    """Serialize a config JSON dict with *overrides* applied."""
    data: dict[str, object] = {
        "output_dir": str(root),
        "keep": 30,
        "max_age_days": 7,
        "hour": 7,
        "minute": 0,
    }
    data.update(overrides)
    return json.dumps(data).encode("utf-8")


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


def _install(
    root: Path,
    cfg: sched.ScheduleConfig,
    ctl: launchd_agent.Launchctl,
    *,
    config_path: Path | None = None,
    agents_dir: Path | None = None,
) -> Path:
    """Invoke `install_schedule` with synthetic paths under *root*."""
    return sched.install_schedule(
        cfg,
        config_path=config_path or (root / "config.json"),
        runner_exe=root / "Runner",
        python_exe=root / "python",
        script_path=root / "curation_export.py",
        agents_dir=agents_dir or (root / "LaunchAgents"),
        run_launchctl=ctl,
    )


def _uninstall(
    config_path: Path,
    agents_dir: Path,
    ctl: launchd_agent.Launchctl,
    *,
    remove_config: bool = False,
) -> None:
    """Invoke `uninstall_schedule`."""
    sched.uninstall_schedule(
        config_path=config_path,
        agents_dir=agents_dir,
        remove_config=remove_config,
        run_launchctl=ctl,
    )


def _status(
    config_path: Path, *, check_runner: Callable[[], str | None] = lambda: None
) -> curation_status.StatusResult:
    """Invoke `evaluate_status` on `_TODAY`."""
    return curation_status.evaluate_status(
        config_path=config_path, today=_TODAY, check_runner=check_runner
    )


class DefaultPathAndConfigTest(unittest.TestCase):
    """`default_config_path`, `save_config`, and `load_config` validate and persist."""

    def test_default_config_path_under_application_support(self) -> None:
        self.assertEqual(
            sched.default_config_path().parts[-5:],
            (
                "Library",
                "Application Support",
                "apple_music_toolbox",
                "curation_export",
                "config.json",
            ),
        )

    def test_save_and_load_round_trip_with_private_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_dir = root / "nested" / "cfg"
            config_path = config_dir / "config.json"
            cfg = sched.ScheduleConfig(
                output_dir=root / "backups", keep=14, max_age_days=5, hour=6, minute=30
            )
            sched.save_config(config_path, cfg)
            self.assertEqual(stat.S_IMODE(config_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(config_path.stat().st_mode), 0o600)
            self.assertEqual(sched.load_config(config_path), cfg)

    def test_save_config_tightens_loose_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_dir = root / "loose"
            config_dir.mkdir(mode=0o755)
            config_dir.chmod(0o755)
            sched.save_config(
                config_dir / "config.json", sched.ScheduleConfig(root / "backups")
            )
            self.assertEqual(stat.S_IMODE(config_dir.stat().st_mode), 0o700)

    def test_save_config_rejects_invalid_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config.json"
            bad_configs = (
                sched.ScheduleConfig(root, keep=-1),
                sched.ScheduleConfig(root, max_age_days=0),
                sched.ScheduleConfig(root, hour=24),
                sched.ScheduleConfig(root, minute=60),
                sched.ScheduleConfig(root, keep=True),
                sched.ScheduleConfig(Path("")),
            )
            for bad in bad_configs:
                with self.assertRaises(sched.ScheduleError):
                    sched.save_config(config_path, bad)
            self.assertFalse(config_path.exists())

    def test_save_config_wraps_oserror_on_dir_and_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blocker = root / "not_a_dir"
            blocker.write_text("x", encoding="utf-8", newline="\n")
            cfg = sched.ScheduleConfig(root)
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(blocker / "config.json", cfg)
            with (
                mock.patch.object(
                    sched.atomic_write, "replace_text", side_effect=OSError("disk full")
                ),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.save_config(root / "config.json", cfg)

    def test_load_config_refuses_missing_and_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(sched.ScheduleError):
                sched.load_config(root / "missing.json")
            real = root / "real.json"
            sched.save_config(real, sched.ScheduleConfig(root))
            link = root / "link.json"
            link.symlink_to(real)
            with self.assertRaises(sched.ScheduleError):
                sched.load_config(link)

    def test_load_config_rejects_malformed_json_and_bad_types(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_payloads = (
                b"\xff\xfe",
                b"{not json",
                b"[]",
                _cfg_bytes(root, output_dir=""),
                _cfg_bytes(root, output_dir=123),
                _cfg_bytes(root, keep=True),
                _cfg_bytes(root, max_age_days=False),
                _cfg_bytes(root, hour=-1),
            )
            for index, raw in enumerate(bad_payloads):
                path = root / f"bad-{index}.json"
                path.write_bytes(raw)
                with self.assertRaises(sched.ScheduleError):
                    sched.load_config(path)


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

            runner_script, python_exe = root / "runner.py", root / "python"
            script_path = root / "curation_export.py"
            found = sched.locate_runner(
                runner_script, python_exe, script_path, run=fake_run
            )
            self.assertEqual(found, runner_exe)
            expected_argv = [
                str(python_exe), str(runner_script), "locate", "--python",
                str(python_exe), "--script", str(script_path), "--codesign-timeout", "50",
            ]  # fmt: skip
            self.assertEqual(seen, [expected_argv])

    def test_locate_runner_errors_on_failure_timeout_oserror_and_bad_output(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = (root / "runner.py", root / "python", root / "curation_export.py")
            cases: tuple[tuple[sched.Runner, str], ...] = (
                (_static_runner(2, err="ERROR: not in allowlist\n"), "allowlist"),
                (_static_runner(1), "exit 1"),
                (_static_runner(0, out="/a\n/b\n"), "2 lines"),
                (_static_runner(0, out=f"{root / 'absent'}\n"), "does not exist"),
                (
                    _raising_runner(lambda argv, t: subprocess.TimeoutExpired(argv, t)),
                    "timed out",
                ),
                (_raising_runner(lambda _a, _t: OSError("cannot exec")), "cannot run"),
            )
            for runner, pattern in cases:
                with self.assertRaisesRegex(sched.ScheduleError, pattern):
                    sched.locate_runner(*args, run=runner)


class InstallAndUninstallScheduleTest(unittest.TestCase):
    """`install_schedule` and `uninstall_schedule` manage config and LaunchAgent."""

    def test_install_schedule_writes_config_and_plist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            config_path = root / "cfg" / "config.json"
            agents_dir = root / "LaunchAgents"
            cfg = sched.ScheduleConfig(
                output_dir=output_dir, keep=21, max_age_days=5, hour=8, minute=15
            )
            ctl, calls = _fake_launchctl()
            plist_path = _install(
                root, cfg, ctl, config_path=config_path, agents_dir=agents_dir
            )
            self.assertEqual(plist_path, agents_dir / f"{sched.AGENT_LABEL}.plist")
            self.assertTrue(plist_path.is_file())
            self.assertEqual(sched.load_config(config_path), cfg)
            plist = plistlib.loads(plist_path.read_bytes())
            self.assertEqual(plist["Label"], sched.AGENT_LABEL)
            expected_cmd = [
                str(root / "Runner"), "--python", str(root / "python"),
                "--script", str(root / "curation_export.py"), "--",
                "--mode", "export", "--use-config", "--if-running",
            ]  # fmt: skip
            self.assertEqual(plist["ProgramArguments"], expected_cmd)
            self.assertEqual(plist["StartCalendarInterval"], {"Hour": 8, "Minute": 15})
            self.assertFalse(plist["RunAtLoad"])
            self.assertIn("bootstrap", [cmd[1] for cmd in calls])

    def test_install_schedule_refuses_missing_dir_and_git_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctl, calls = _fake_launchctl()
            repo_out = root / "repo" / "out"
            (root / "repo" / ".git").mkdir(parents=True)
            repo_out.mkdir()
            for target_dir, pattern in (
                (root / "missing", "does not exist"),
                (repo_out, "git working tree"),
            ):
                with self.assertRaisesRegex(sched.ScheduleError, pattern):
                    _install(root, sched.ScheduleConfig(target_dir), ctl)
            self.assertEqual(calls, [])
            self.assertFalse((root / "config.json").exists())

    def test_install_schedule_wraps_launchd_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            ctl, _ = _fake_launchctl(fail_on_verb="print")
            with self.assertRaisesRegex(sched.ScheduleError, "cannot install"):
                _install(root, sched.ScheduleConfig(output_dir), ctl)

    def test_uninstall_schedule_keeps_snapshots_and_optionally_removes_config(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            snapshot, _ = store.write_dated_snapshot(
                output_dir, _sample_document(), on_date=_TODAY, keep=30
            )
            config_path, agents_dir = root / "config.json", root / "LaunchAgents"
            ctl, _ = _fake_launchctl()
            plist_path = _install(
                root,
                sched.ScheduleConfig(output_dir),
                ctl,
                config_path=config_path,
                agents_dir=agents_dir,
            )
            _uninstall(config_path, agents_dir, ctl, remove_config=False)
            self.assertFalse(plist_path.exists())
            self.assertTrue(config_path.exists())
            self.assertTrue(snapshot.exists())
            _uninstall(config_path, agents_dir, ctl, remove_config=True)
            self.assertFalse(config_path.exists())
            self.assertTrue(snapshot.exists())

    def test_uninstall_schedule_wraps_launchd_and_config_unlink_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctl_fail, _ = _fake_launchctl(fail_on_verb="print")
            with self.assertRaisesRegex(sched.ScheduleError, "cannot uninstall"):
                _uninstall(root / "config.json", root / "LaunchAgents", ctl_fail)
            ctl_ok, _ = _fake_launchctl()
            config_dir = root / "config_is_dir"
            config_dir.mkdir()
            with self.assertRaisesRegex(sched.ScheduleError, "cannot remove config"):
                _uninstall(
                    config_dir, root / "LaunchAgents", ctl_ok, remove_config=True
                )


class EvaluateStatusTest(unittest.TestCase):
    """`evaluate_status` returns exit 0, 1, or 2 with a concise, PII-free line."""

    def test_status_healthy_exit_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            store.write_dated_snapshot(
                output_dir, _sample_document(), on_date=date(2026, 12, 10), keep=30
            )
            config_path = root / "config.json"
            sched.save_config(
                config_path, sched.ScheduleConfig(output_dir, max_age_days=7)
            )
            result = _status(config_path)
            self.assertEqual(result.exit_code, 0)
            self.assertLess(len(result.line), 200)
            self.assertNotIn("\n", result.line)
            self.assertNotIn(str(root), result.line)

    def test_status_exit_2_on_missing_config_missing_dir_or_scan_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_cfg = _status(root / "absent.json")
            self.assertEqual(missing_cfg.exit_code, 2)
            self.assertLess(len(missing_cfg.line), 200)
            config_path = root / "config.json"
            sched.save_config(config_path, sched.ScheduleConfig(root / "missing_dir"))
            self.assertEqual(_status(config_path).exit_code, 2)

            output_dir = root / "backups"
            output_dir.mkdir()
            sched.save_config(config_path, sched.ScheduleConfig(output_dir))
            with mock.patch.object(
                store, "latest_snapshot", side_effect=store.StoreError("io fail")
            ):
                self.assertEqual(_status(config_path).exit_code, 2)

    def test_status_exit_1_on_runner_mismatch_and_long_message_trimmed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            config_path = root / "config.json"
            sched.save_config(config_path, sched.ScheduleConfig(output_dir))
            long_reason = "runner mismatch\n" + ("x" * 260)
            result = _status(config_path, check_runner=lambda: long_reason)
            self.assertEqual(result.exit_code, 1)
            self.assertLess(len(result.line), 200)
            self.assertNotIn("\n", result.line)

    def test_status_exit_1_on_no_snapshots_stale_invalid_or_symlinked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "backups"
            output_dir.mkdir()
            config_path = root / "config.json"
            sched.save_config(
                config_path, sched.ScheduleConfig(output_dir, max_age_days=7)
            )
            self.assertEqual(_status(config_path).exit_code, 1)

            store.write_dated_snapshot(
                output_dir, _sample_document(), on_date=date(2026, 12, 2), keep=30
            )
            self.assertEqual(_status(config_path).exit_code, 1)

            bad_path = output_dir / store.snapshot_filename(_TODAY)
            bad_path.write_text(
                '{"schema_version": 999}\n', encoding="utf-8", newline="\n"
            )
            self.assertEqual(_status(config_path).exit_code, 1)

            outside = root / "outside.json"
            outside.write_text(
                json.dumps(_sample_document()), encoding="utf-8", newline="\n"
            )
            link_path = output_dir / store.snapshot_filename(date(2026, 12, 13))
            link_path.symlink_to(outside)
            with mock.patch.object(
                store,
                "latest_snapshot",
                return_value=store.SnapshotInfo(link_path, date(2026, 12, 13)),
            ):
                self.assertEqual(_status(config_path).exit_code, 1)


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
