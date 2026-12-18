"""LaunchAgent TMPDIR handling in ``backup_schedule``.

Verifies that ``backup_schedule`` populates ``EnvironmentVariables.TMPDIR`` in the
generated LaunchAgent plist when an environment mapping supplies one, and omits
``TMPDIR`` otherwise.
"""

from __future__ import annotations

import plistlib
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent / "src")]

import backup_schedule as bs  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - backup_schedule puts shared libraries on sys.path


def _fake_launchctl() -> launchd_agent.Launchctl:
    """Return a fake ``launchd_agent.Launchctl`` simulating bootout/bootstrap/print."""
    state = {"loaded": False}

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        del timeout
        cmd = list(argv)
        verb = cmd[1] if len(cmd) > 1 else ""
        if verb == "bootout":
            state["loaded"] = False
        elif verb == "bootstrap":
            state["loaded"] = True
        elif verb == "print":
            rc = 0 if state["loaded"] else launchd_agent.PRINT_ABSENT_RC
            return subprocess.CompletedProcess(cmd, rc, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return launchd_agent.Launchctl(
        run=run,
        uid=501,
        clock=lambda: 0.0,
        sleep=lambda _s: None,
    )


class ScratchTmpdirTest(unittest.TestCase):
    """``agent_environment`` returns empty by default; ``install_schedule`` writes TMPDIR when given."""

    def test_agent_environment_none_fstab_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            self.assertEqual(bs.agent_environment(Path(raw), None), {})

    def test_agent_environment_routes_tmpdir_when_fstab_names_scratch(self) -> None:
        if bs.LIVE_FSTAB is None:  # pragma: no cover - no scratch routing configured
            self.skipTest("scratch_layout stripped in standalone export")
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            scratch = home / "workspace_files" / "scratch"
            fstab = home / "fstab"
            fstab.write_text(
                f"UUID=EXAMPLE-UUID {scratch} apfs rw\n",
                encoding="utf-8",
                newline="\n",
            )
            self.assertEqual(
                bs.agent_environment(home, fstab),
                {"TMPDIR": str(scratch / "tmp")},
            )

    def test_agent_environment_unrouted_when_fstab_omits_scratch(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            fstab = home / "fstab"
            fstab.write_text("# empty fstab\n", encoding="utf-8", newline="\n")
            self.assertEqual(bs.agent_environment(home, fstab), {})

    def test_install_schedule_bakes_tmpdir_into_plist_when_routed(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            watched = root / "library"
            watched.mkdir()
            agents_dir = root / "LaunchAgents"
            agents_dir.mkdir()
            config_path = root / "config" / "config.json"
            routed_tmp = str(root / "scratch" / "tmp")
            plist_path = bs.install_schedule(
                bs.ScheduleConfig(paths=(watched,)),
                config_path=config_path,
                runner_exe=root / "runner",
                python_exe=root / "python",
                script_path=root / "backup_check.py",
                agents_dir=agents_dir,
                run_launchctl=_fake_launchctl(),
                environment={"TMPDIR": routed_tmp},
            )
            parsed = plistlib.loads(plist_path.read_bytes())
            self.assertEqual(parsed["EnvironmentVariables"]["TMPDIR"], routed_tmp)

    def test_install_schedule_omits_tmpdir_when_environment_empty(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            watched = root / "library"
            watched.mkdir()
            agents_dir = root / "LaunchAgents"
            agents_dir.mkdir()
            config_path = root / "config" / "config.json"
            plist_path = bs.install_schedule(
                bs.ScheduleConfig(paths=(watched,)),
                config_path=config_path,
                runner_exe=root / "runner",
                python_exe=root / "python",
                script_path=root / "backup_check.py",
                agents_dir=agents_dir,
                run_launchctl=_fake_launchctl(),
                environment={},
            )
            parsed = plistlib.loads(plist_path.read_bytes())
            self.assertNotIn("TMPDIR", parsed.get("EnvironmentVariables", {}))


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
