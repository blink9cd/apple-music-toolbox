"""backup_schedule: config and status persistence, runner lookup, LaunchAgent, and status.

Every test uses temporary directories and injected fakes for subprocesses and launchd.
No test invokes real ``launchctl`` or real ``runner.py``.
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
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent / "src")]

import backup_schedule as sched  # noqa: E402 - import follows the sys.path bootstrap above
import backup_status  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - backup_schedule puts utilities on sys.path

_NOW = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
_FRESH = "2026-12-12T07:30:00Z"


def _fake_launchctl(
    *, fail_on_verb: str | None = None
) -> tuple[launchd_agent.Launchctl, list[list[str]]]:
    """Build a fake ``Launchctl`` that records argv and simulates state transitions."""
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
        "paths": [str(root)], "max_backup_age_days": 7,
        "max_status_age_days": 2, "hour": 7, "minute": 30,
    }  # fmt: skip
    data.update(overrides)
    return json.dumps(data).encode("utf-8")


def _status_bytes(**overrides: object) -> bytes:
    """Serialize a status JSON dict with *overrides* applied."""
    data: dict[str, object] = {
        "checked_at": _FRESH, "exit_code": 0,
        "line": "ok: 0 offloaded, Time Machine active (1d old)",
    }  # fmt: skip
    data.update(overrides)
    return json.dumps(data).encode("utf-8")


def _static_runner(rc: int, out: str = "", err: str = "") -> sched.Runner:
    """Return a fake subprocess runner replying with *(rc, out, err)*."""
    return lambda argv, _t: subprocess.CompletedProcess(argv, rc, out, err)


def _raising_runner(factory: Callable[[list[str], float], Exception]) -> sched.Runner:
    """Return a fake subprocess runner raising the exception from *factory*."""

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
    """Invoke ``install_schedule`` with synthetic paths under *root*."""
    return sched.install_schedule(
        cfg,
        config_path=config_path or (root / "config.json"),
        runner_exe=root / "Runner",
        python_exe=root / "python",
        script_path=root / "backup_check.py",
        agents_dir=agents_dir or (root / "LaunchAgents"),
        run_launchctl=ctl,
    )


def _uninstall(
    cfg_path: Path, st_path: Path, agents_dir: Path, ctl: launchd_agent.Launchctl,
    *, remove_config: bool = False,
) -> None:  # fmt: skip
    """Invoke ``uninstall_schedule``."""
    sched.uninstall_schedule(
        config_path=cfg_path, status_path=st_path, agents_dir=agents_dir,
        remove_config=remove_config, run_launchctl=ctl,
    )  # fmt: skip


def _eval_status(
    cfg_path: Path,
    st_path: Path,
    *,
    now: datetime = _NOW,
    check_runner: Callable[[], str | None] = lambda: None,
) -> backup_status.StatusResult:
    """Invoke ``evaluate_status`` with test defaults."""
    return backup_status.evaluate_status(
        config_path=cfg_path, status_path=st_path, now=now, check_runner=check_runner
    )


class DefaultPathsAndConfigTest(unittest.TestCase):
    """Default paths, ``save_config``, and ``load_config`` validate and persist."""

    def test_default_paths_under_application_support(self) -> None:
        base = ("Library", "Application Support", "apple_music_toolbox", "backup_check")
        self.assertEqual(sched.default_config_path().parts[-5:], (*base, "config.json"))
        self.assertEqual(sched.default_status_path().parts[-5:], (*base, "status.json"))

    def test_save_and_load_config_round_trip_and_tighten_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "nested" / "cfg"
            cfg_path = cfg_dir / "config.json"
            cfg = sched.ScheduleConfig((root / "a", root / "b"), 0, 3, 6, 45)
            sched.save_config(cfg_path, cfg)
            self.assertEqual(stat.S_IMODE(cfg_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)
            self.assertEqual(sched.load_config(cfg_path), cfg)
            loose = root / "loose"
            loose.mkdir(mode=0o755)
            loose.chmod(0o755)
            sched.save_config(loose / "config.json", sched.ScheduleConfig((root,)))
            self.assertEqual(stat.S_IMODE(loose.stat().st_mode), 0o700)

    def test_save_config_rejects_invalid_fields_and_wraps_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            bad_configs = (
                sched.ScheduleConfig(()), sched.ScheduleConfig((Path(""),)),
                sched.ScheduleConfig((Path("."),)),
                sched.ScheduleConfig((Path("-flag"),)),
                sched.ScheduleConfig((Path("relative/dir"),)),
                sched.ScheduleConfig((Path("/tmp/bad\x00dir"),)),
                sched.ScheduleConfig((root,), max_backup_age_days=-1),
                sched.ScheduleConfig((root,), max_backup_age_days=True),
                sched.ScheduleConfig((root,), max_status_age_days=0),
                sched.ScheduleConfig((root,), max_status_age_days=False),
                sched.ScheduleConfig((root,), hour=24),
                sched.ScheduleConfig((root,), minute=60),
            )  # fmt: skip
            for bad in bad_configs:
                with self.assertRaises(sched.ScheduleError):
                    sched.save_config(cfg_path, bad)
            self.assertFalse(cfg_path.exists())
            blocker = root / "not_a_dir"
            blocker.write_text("x", encoding="utf-8", newline="\n")
            cfg = sched.ScheduleConfig((root,))
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(blocker / "config.json", cfg)
            target_dir = root / "real_dir"
            target_dir.mkdir(mode=0o755)
            target_dir.chmod(0o755)
            link_dir = root / "link_dir"
            link_dir.symlink_to(target_dir)
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(link_dir / "config.json", cfg)
            self.assertEqual(stat.S_IMODE(target_dir.stat().st_mode), 0o755)
            with (
                mock.patch.object(
                    sched.atomic_write, "replace_text", side_effect=OSError("disk full")
                ),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.save_config(cfg_path, cfg)

    def test_load_config_refuses_missing_symlink_and_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(sched.ScheduleError):
                sched.load_config(root / "missing.json")
            real = root / "real.json"
            sched.save_config(real, sched.ScheduleConfig((root,)))
            link = root / "link.json"
            link.symlink_to(real)
            with self.assertRaises(sched.ScheduleError):
                sched.load_config(link)
            bad_payloads = (
                b"\xff\xfe", b"{not json", b"[]",
                _cfg_bytes(root, paths=[]), _cfg_bytes(root, paths="not-a-list"),
                _cfg_bytes(root, paths=[123]), _cfg_bytes(root, paths=[""]),
                _cfg_bytes(root, paths=["."]), _cfg_bytes(root, paths=["-x"]),
                _cfg_bytes(root, paths=["rel/path"]),
                _cfg_bytes(root, paths=["/tmp/a\x00b"]),
                _cfg_bytes(root, paths=["/tmp/a\nb"]),
                _cfg_bytes(root, max_backup_age_days=True),
                _cfg_bytes(root, max_status_age_days=False),
                _cfg_bytes(root, hour=-1), _cfg_bytes(root, minute=60),
            )  # fmt: skip
            for index, raw in enumerate(bad_payloads):
                path = root / f"bad-{index}.json"
                path.write_bytes(raw)
                with self.assertRaises(sched.ScheduleError):
                    sched.load_config(path)


class StatusPersistenceTest(unittest.TestCase):
    """``save_status`` and ``load_status`` persist and validate ``status.json``."""

    def test_save_and_load_status_round_trip_and_sanitize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st_dir = root / "nested" / "st"
            st_path = st_dir / "status.json"
            record = sched.RecordedStatus(_FRESH, 1, "attention: 2 offloaded files")
            sched.save_status(st_path, record)
            self.assertEqual(stat.S_IMODE(st_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(st_path.stat().st_mode), 0o600)
            self.assertEqual(sched.load_status(st_path), record)
            sched.save_status(
                st_path, sched.RecordedStatus(_FRESH, 0, "ok:\n" + ("a" * 240))
            )
            loaded = sched.load_status(st_path)
            self.assertLessEqual(len(loaded.line), sched.STATUS_LINE_LIMIT)
            self.assertNotIn("\n", loaded.line)

    def test_save_status_rejects_invalid_fields_and_wraps_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_records = (
                sched.RecordedStatus("", 0, "ok"),
                sched.RecordedStatus("not-a-date", 0, "ok"),
                sched.RecordedStatus("2026-12-12T07:30:00", 0, "ok"),
                sched.RecordedStatus(_FRESH, 3, "ok"),
                sched.RecordedStatus(_FRESH, True, "ok"),
                sched.RecordedStatus(_FRESH, 0, "   \n\t "),
            )
            for bad in bad_records:
                with self.assertRaises(sched.ScheduleError):
                    sched.save_status(root / "bad.json", bad)
            rec = sched.RecordedStatus(_FRESH, 0, "ok")
            with (
                mock.patch.object(
                    sched.atomic_write, "replace_text", side_effect=OSError("io error")
                ),
                self.assertRaises(sched.ScheduleError),
            ):
                sched.save_status(root / "status.json", rec)

    def test_load_status_refuses_missing_symlink_and_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(sched.ScheduleError):
                sched.load_status(root / "missing.json")
            real = root / "real.json"
            sched.save_status(real, sched.RecordedStatus(_FRESH, 0, "ok"))
            link = root / "link.json"
            link.symlink_to(real)
            with self.assertRaises(sched.ScheduleError):
                sched.load_status(link)
            bad_payloads = (
                b"\xff\xfe", b"{bad", b"[]",
                _status_bytes(checked_at=123),
                _status_bytes(checked_at="2026-12-12T07:30:00"),
                _status_bytes(exit_code=False), _status_bytes(exit_code=-1),
                _status_bytes(line=99), _status_bytes(line="  "),
            )  # fmt: skip
            for index, raw in enumerate(bad_payloads):
                path = root / f"bad-status-{index}.json"
                path.write_bytes(raw)
                with self.assertRaises(sched.ScheduleError):
                    sched.load_status(path)


class LocateRunnerTest(unittest.TestCase):
    """``locate_runner`` invokes ``runner.py locate`` and validates its reply."""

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
            script_path = root / "backup_check.py"
            found = sched.locate_runner(
                runner_script, python_exe, script_path, run=fake_run
            )
            self.assertEqual(found, runner_exe)
            expected_argv = [
                str(python_exe), str(runner_script), "locate",
                "--python", str(python_exe), "--script", str(script_path),
                "--codesign-timeout", "50",
            ]  # fmt: skip
            self.assertEqual(seen, [expected_argv])

    def test_locate_runner_errors_on_failure_timeout_oserror_and_bad_output(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = (root / "runner.py", root / "python", root / "backup_check.py")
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
    """``install_schedule`` and ``uninstall_schedule`` manage config and LaunchAgent."""

    def test_install_schedule_writes_config_and_plist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dir_a, dir_b = root / "music_a", root / "music_b"
            dir_a.mkdir()
            dir_b.mkdir()
            cfg_path = root / "cfg" / "config.json"
            agents_dir = root / "LaunchAgents"
            cfg = sched.ScheduleConfig((dir_a, dir_b), 5, 2, 8, 15)
            ctl, calls = _fake_launchctl()
            plist_path = _install(
                root, cfg, ctl, config_path=cfg_path, agents_dir=agents_dir
            )
            self.assertEqual(plist_path, agents_dir / f"{sched.AGENT_LABEL}.plist")
            self.assertEqual(sched.load_config(cfg_path), cfg)
            plist = plistlib.loads(plist_path.read_bytes())
            self.assertEqual(plist["Label"], sched.AGENT_LABEL)
            expected_cmd = [
                str(root / "Runner"), "--python", str(root / "python"),
                "--script", str(root / "backup_check.py"), "--",
                "--mode", "check", "--use-config", "--record-status",
            ]  # fmt: skip
            self.assertEqual(plist["ProgramArguments"], expected_cmd)
            self.assertEqual(plist["StartCalendarInterval"], {"Hour": 8, "Minute": 15})
            self.assertFalse(plist["RunAtLoad"])
            self.assertEqual(
                plist["AssociatedBundleIdentifiers"], [sched.RUNNER_BUNDLE_ID]
            )
            self.assertIn("bootstrap", [cmd[1] for cmd in calls])

    def test_install_refuses_missing_path_and_wraps_launchd_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctl, calls = _fake_launchctl()
            not_a_dir = root / "file.txt"
            not_a_dir.write_text("x", encoding="utf-8", newline="\n")
            for bad_path in (root / "missing", not_a_dir):
                with self.assertRaisesRegex(sched.ScheduleError, "does not exist"):
                    _install(root, sched.ScheduleConfig((bad_path,)), ctl)
            self.assertEqual(calls, [])
            watched = root / "library"
            watched.mkdir()
            ctl_fail, _ = _fake_launchctl(fail_on_verb="print")
            with self.assertRaisesRegex(sched.ScheduleError, "cannot install"):
                _install(root, sched.ScheduleConfig((watched,)), ctl_fail)

    def test_uninstall_removes_agent_optional_state_and_wraps_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            watched = root / "library"
            watched.mkdir()
            cfg_path, st_path = root / "config.json", root / "status.json"
            agents_dir = root / "LaunchAgents"
            ctl, _ = _fake_launchctl()
            plist_path = _install(
                root, sched.ScheduleConfig((watched,)), ctl,
                config_path=cfg_path, agents_dir=agents_dir,
            )  # fmt: skip
            sched.save_status(st_path, sched.RecordedStatus(_FRESH, 0, "ok"))
            _uninstall(cfg_path, st_path, agents_dir, ctl, remove_config=False)
            self.assertFalse(plist_path.exists())
            self.assertTrue(cfg_path.exists() and st_path.exists())
            _uninstall(cfg_path, st_path, agents_dir, ctl, remove_config=True)
            self.assertFalse(cfg_path.exists() or st_path.exists())
            ctl_fail, _ = _fake_launchctl(fail_on_verb="print")
            with self.assertRaisesRegex(sched.ScheduleError, "cannot uninstall"):
                _uninstall(cfg_path, st_path, agents_dir, ctl_fail)
            cfg_dir = root / "config_is_dir"
            cfg_dir.mkdir()
            with self.assertRaisesRegex(sched.ScheduleError, "cannot remove"):
                _uninstall(cfg_dir, st_path, agents_dir, ctl, remove_config=True)


class EvaluateStatusTest(unittest.TestCase):
    """``evaluate_status`` returns exit 0, 1, or 2 with a concise single-line summary."""

    def test_status_returns_recorded_exit_codes_when_fresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path, st_path = root / "config.json", root / "status.json"
            sched.save_config(
                cfg_path, sched.ScheduleConfig((root,), max_status_age_days=2)
            )
            for code, line in (
                (0, "ok: 0 offloaded, Time Machine current"),
                (1, "attention: 3 offloaded files"),
                (2, "cannot judge: Full Disk Access required"),
            ):
                sched.save_status(st_path, sched.RecordedStatus(_FRESH, code, line))
                result = _eval_status(cfg_path, st_path)
                told = line if code == 0 else f"{line}; finished {_FRESH}"
                self.assertEqual((result.exit_code, result.line), (code, told))
                self.assertLess(len(result.line), 200)

    def test_status_exit_2_on_missing_config_or_missing_or_stale_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path, st_path = root / "config.json", root / "status.json"
            self.assertEqual(_eval_status(cfg_path, st_path).exit_code, 2)
            sched.save_config(
                cfg_path, sched.ScheduleConfig((root,), max_status_age_days=2)
            )
            self.assertEqual(_eval_status(cfg_path, st_path).exit_code, 2)
            sched.save_status(
                st_path, sched.RecordedStatus("2026-12-09T07:30:00Z", 0, "ok: old")
            )
            stale = _eval_status(cfg_path, st_path)
            self.assertEqual(stale.exit_code, 2)
            self.assertIn("3d old", stale.line)
            self.assertIn("last check, 2026-12-09T07:30:00Z,", stale.line)

    def test_status_exit_1_on_runner_error_and_accepts_naive_utc_now(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path, st_path = root / "config.json", root / "status.json"
            sched.save_config(cfg_path, sched.ScheduleConfig((root,)))
            sched.save_status(st_path, sched.RecordedStatus(_FRESH, 0, "ok"))
            long_reason = "runner mismatch\n" + ("x" * 260)
            result = _eval_status(cfg_path, st_path, check_runner=lambda: long_reason)
            self.assertEqual(result.exit_code, 1)
            self.assertLess(len(result.line), 200)
            self.assertNotIn("\n", result.line)
            naive = _eval_status(cfg_path, st_path, now=datetime(2026, 12, 12, 12, 0))
            self.assertEqual(naive.exit_code, 0)


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
