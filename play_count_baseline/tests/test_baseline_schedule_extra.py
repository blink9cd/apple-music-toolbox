"""Additional behavioral tests for `baseline_schedule` and CLI install/uninstall errors."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_TOOL_ROOT = _HERE.parent
sys.path[:0] = [str(_HERE), str(_TOOL_ROOT), str(_TOOL_ROOT / "src")]

import baseline_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import launchd_agent  # noqa: E402 - baseline_schedule puts utilities on sys.path
import play_count_baseline as pcb  # noqa: E402 - import follows sys.path bootstrap


def _failing_launchctl(fail_on_verb: str) -> launchd_agent.Launchctl:
    """Build a fake `Launchctl` that fails on *fail_on_verb*."""

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        del timeout
        cmd = list(argv)
        verb = cmd[1] if len(cmd) > 1 else ""
        if verb == fail_on_verb:
            return subprocess.CompletedProcess(cmd, 1, "", "simulated failure\n")
        if verb == "print":
            return subprocess.CompletedProcess(
                cmd, launchd_agent.PRINT_ABSENT_RC, "", ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    now = [0.0]
    return launchd_agent.Launchctl(
        run=run,
        uid=501,
        clock=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )


class ScheduleEdgeCasesTest(unittest.TestCase):
    """Covers `agent_environment`, `single_line`, config write errors, and launchd failures."""

    def test_agent_environment_none_and_fstab(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(sched.agent_environment(root, None), {})
            empty_fstab = root / "fstab"
            empty_fstab.write_text("", encoding="utf-8", newline="\n")
            self.assertEqual(sched.agent_environment(root, empty_fstab), {})

    def test_single_line_truncates_overlong_text(self) -> None:
        long_text = "x" * (sched.STATUS_LINE_LIMIT + 50)
        trimmed = sched.single_line(long_text)
        self.assertEqual(len(trimmed), sched.STATUS_LINE_LIMIT)
        self.assertTrue(trimmed.endswith("..."))

    def test_save_config_wraps_replace_text_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            with (
                mock.patch.object(
                    sched.atomic_write,
                    "replace_text",
                    side_effect=OSError(28, "No space left"),
                ),
                self.assertRaisesRegex(sched.ScheduleError, "cannot write config file"),
            ):
                sched.save_config(cfg_path, sched.ScheduleConfig())

    def test_install_and_uninstall_wrap_launchd_and_unlink_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            agents_dir = root / "LaunchAgents"
            with self.assertRaisesRegex(
                sched.ScheduleError, "cannot install launchd agent"
            ):
                sched.install_schedule(
                    sched.ScheduleConfig(),
                    config_path=cfg_path,
                    runner_exe=root / "Runner",
                    python_exe=Path("/opt/toolbox/python"),
                    script_path=Path("/opt/toolbox/play_count_baseline.py"),
                    agents_dir=agents_dir,
                    run_launchctl=_failing_launchctl("bootstrap"),
                    environment={},
                )

            with self.assertRaisesRegex(
                sched.ScheduleError, "cannot uninstall launchd agent"
            ):
                sched.uninstall_schedule(
                    config_path=cfg_path,
                    agents_dir=agents_dir,
                    remove_config=False,
                    run_launchctl=_failing_launchctl("print"),
                )

            # remove_config=True wraps OSError when config_path cannot be unlinked.
            dir_as_cfg = root / "config_dir"
            dir_as_cfg.mkdir()
            with self.assertRaisesRegex(
                sched.ScheduleError, "cannot remove config file"
            ):
                sched.uninstall_schedule(
                    config_path=dir_as_cfg,
                    agents_dir=agents_dir,
                    remove_config=True,
                    run_launchctl=_failing_launchctl("never"),
                )

    def test_cli_install_and_uninstall_schedule_errors_exit_cannot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            out, err = io.StringIO(), io.StringIO()

            def fail_locate(
                argv: list[str], timeout: float
            ) -> subprocess.CompletedProcess[str]:
                del timeout
                return subprocess.CompletedProcess(argv, 1, "", "ERROR: not found\n")

            wiring = pcb.Wiring(
                run=fail_locate,
                now=lambda: 1793100000.0,
                stderr=err,
                stdout=out,
                platform="darwin",
                home=home,
                agents_dir=root / "LaunchAgents",
                runner_script=root / "runner.py",
                python_exe=Path("/opt/toolbox/python"),
                script_path=Path("/opt/toolbox/play_count_baseline.py"),
                launchctl_factory=lambda: _failing_launchctl("print"),
                environment={},
            )
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code_install = pcb.main(["--mode", "install"], wiring=wiring)
                code_uninstall = pcb.main(["--mode", "uninstall"], wiring=wiring)
            self.assertEqual(code_install, pcb.EXIT_CANNOT)
            self.assertEqual(code_uninstall, pcb.EXIT_CANNOT)
            self.assertIn("runner locate failed", err.getvalue())
            self.assertIn("cannot uninstall launchd agent", err.getvalue())


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
