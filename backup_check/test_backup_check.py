"""Entry-point bootstrap tests and unittest aggregator for backup_check.

A runner that runs only each folder's top-level test file reaches the suites in
``tests/`` through ``load_tests`` below, which folds every ``tests/test_*.py`` module
into this file's run.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_TOOL_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOL_ROOT))

import backup_check  # noqa: E402 - import follows the sys.path bootstrap above

#: Timeout for the isolated interpreter bootstrap probe.
_PROBE_TIMEOUT_S = 60


def _grouped_suite() -> unittest.TestSuite:
    """Discover every test suite under ``tests/``."""
    suite_dir = _TOOL_ROOT / "tests"
    return unittest.TestLoader().discover(
        str(suite_dir), pattern="test_*.py", top_level_dir=str(suite_dir)
    )


def _probe(code: str, *extra: str) -> str:
    """Run *code* in a fresh, isolated interpreter and return its report file text."""
    with TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.txt"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                "-c",
                code,
                str(_TOOL_ROOT),
                str(report),
                *extra,
            ],
            check=True,
            cwd=scratch,
            timeout=_PROBE_TIMEOUT_S,
        )
        return report.read_text(encoding="utf-8")


class BootstrapTest(unittest.TestCase):
    """Importing backup_check resolves src/ and shared utilities in isolation."""

    def test_private_src_and_runner_paths(self) -> None:
        self.assertEqual(backup_check.SRC_DIR, _TOOL_ROOT / "src")
        self.assertEqual(
            backup_check.RUNNER_SCRIPT, _TOOL_ROOT.parent / "runner" / "runner.py"
        )

    def test_entry_point_alone_makes_every_module_importable(self) -> None:
        found = _probe(
            "import sys, pathlib; sys.path.insert(0, sys.argv[1]); "
            "import backup_check, backup_scan, backup_tm, backup_schedule, "
            "stdio_utf8, help_formatter, bounded_run, atomic_write, "
            "launchd_agent, os_schedule_gen; "
            "pathlib.Path(sys.argv[2]).write_text("
            "'\\n'.join((backup_scan.__file__, backup_tm.__file__, "
            "backup_schedule.__file__)), encoding='utf-8')"
        )
        for line in found.splitlines():
            self.assertEqual(Path(line).parent, backup_check.SRC_DIR)

    def test_grouped_suites_are_discovered(self) -> None:
        self.assertGreater(_grouped_suite().countTestCases(), 0)


def load_tests(
    _loader: unittest.TestLoader, tests: unittest.TestSuite, _pattern: str | None
) -> unittest.TestSuite:
    """Fold every suite under ``tests/`` beside this module's bootstrap tests."""
    return unittest.TestSuite([tests, _grouped_suite()])


if __name__ == "__main__":
    unittest.main()
