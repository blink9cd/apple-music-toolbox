"""A codesign that runs out of time says nothing about the bundle: exit 75, not 1 or 2.

codesign is the kit's `FakeTools` behind a host whose codesign call outlives its bound, so
the timeout arrives as the exception the real bounded run raises, never as text.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _run_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import launchd_agent  # noqa: E402 - on sys.path once _run_fixtures is imported
import runner  # noqa: E402 - import follows the sys.path bootstrap above


def _late(
    argv: Sequence[str],
    *,
    cwd: Path,
    timeout: float,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """A command that is still running at its bound."""
    raise subprocess.TimeoutExpired(list(argv), timeout)


class SlowCodesignTest(unittest.TestCase):
    """`status` and `locate` through the command line, with codesign late."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.install_app()
        self.host = dataclasses.replace(self.kit.host, run=_late)

    def test_status_exits_75_naming_the_check(self) -> None:
        self.assertEqual(runner.main(["status"], host=self.host), 75)
        self.assertEqual(
            self.kit.out.getvalue().splitlines(),
            [
                "Apple Music Toolbox Runner: TIMED OUT (exit 75)",
                "- codesign did not answer in time",
            ],
        )

    def test_a_real_reason_beside_it_keeps_exit_1(self) -> None:
        self.kit.install_legacy()
        self.assertEqual(runner.main(["status"], host=self.host), 1)
        lines = self.kit.out.getvalue().splitlines()
        self.assertIn("NEEDS ATTENTION (exit 1)", lines[0])
        self.assertIn("an earlier copy remains", lines[1])
        self.assertEqual(lines[2], "- codesign did not answer in time")

    def test_locate_exits_75_with_one_error_line_and_no_path(self) -> None:
        argv = ["locate", "--python", sys.executable, "--script", str(self.kit.probe)]
        code = runner.main(argv, host=self.host)
        self.assertEqual(code, launchd_agent.EXIT_TIMED_OUT)
        self.assertEqual(self.kit.out.getvalue(), "")
        self.assertEqual(
            self.kit.err.getvalue(), "ERROR: codesign did not answer in time\n"
        )

    def test_a_late_codesign_never_hides_an_unusable_allowlist(self) -> None:
        self.kit.install_app(info={})
        self.assertEqual(runner.main(["status"], host=self.host), 1)
        lines = self.kit.out.getvalue().splitlines()
        self.assertEqual(
            lines[1:],
            [
                "- the runner's allowlist is missing or malformed",
                "- codesign did not answer in time",
            ],
        )

    def test_a_late_codesign_never_hides_a_script_locate_refuses(self) -> None:
        argv = ["locate", "--python", sys.executable, "--script", "/opt/other.py"]
        self.assertEqual(runner.main(argv, host=self.host), 2)
        self.assertIn("not in the runner's allowlist", self.kit.err.getvalue())

    def test_locate_caps_codesign_as_its_caller_asks(self) -> None:
        bounds: list[float] = []

        def run(
            argv: Sequence[str],
            *,
            cwd: Path,
            timeout: float,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            bounds.append(timeout)
            return _late(argv, cwd=cwd, timeout=timeout, env=env)

        host = dataclasses.replace(self.kit.host, run=run)
        argv = ["locate", "--python", sys.executable, "--script", str(self.kit.probe)]
        for extra in ([], ["--codesign-timeout", "7"]):
            self.assertEqual(runner.main([*argv, *extra], host=host), 75)
        self.assertEqual(bounds, [60.0, 7.0])


if __name__ == "__main__":
    unittest.main()
