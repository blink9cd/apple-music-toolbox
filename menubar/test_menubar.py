"""Aggregator for the tray's grouped suites in `tests/`, plus the entry point's own.

The real suites live in the sibling `tests/` folder, each named for the module under `src/`
it tests, with the `amt_` prefix so no stem collides with another folder's in a single
mypy batch. `load_tests` runs them all under this module, so one coverage run measures
them together. The guard below fails when a suite file yields fewer tests than its
floor, so a suite that stops loading cannot pass unseen.

Entry point assumptions: run bare, or by a test runner from this folder.
The entry point's tests run `main` against fake seams: nothing here reaches a real agent,
`launchctl`, or the real home folder.
"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
_SUITE_DIR = _HERE / "tests"
# import-alone: tests
sys.path.insert(0, str(_HERE / "src"))
sys.path.insert(0, str(_SUITE_DIR))

import amt_libs  # noqa: E402 - the bootstrap, after the sys.path lines above

amt_libs.install()

import launchd_agent  # noqa: E402 - on sys.path once amt_libs.install has run
import menubar  # noqa: E402 - the subject

#: Minimum number of test methods each grouped file under tests/ must yield.
_MIN_GROUPED_TESTS_BY_FILE: dict[str, int] = {
    "test_amt_libs.py": 6,
    "test_amt_layout.py": 5,
    "test_amt_bundle.py": 6,
    "test_amt_install.py": 9,
    "test_amt_switch.py": 14,
    "test_amt_status.py": 13,
    "test_amt_collect.py": 8,
    "test_amt_collect_held.py": 1,
    "test_amt_snapshots.py": 3,
    "test_amt_slow.py": 15,
    "test_amt_lock.py": 4,
    "test_amt_limits.py": 4,
    "test_amt_status_html.py": 10,
    "test_amt_refused.py": 8,
    "test_amt_config.py": 6,
    "test_amt_doctor.py": 3,
    "test_amt_workflows.py": 8,
    "test_amt_workflows_extra.py": 1,
    "test_amt_cli.py": 20,
    "test_amt_cli_hardening.py": 3,
    "test_amt_cli_lifecycle.py": 3,
    "test_amt_lifecycle.py": 5,
    "test_amt_lifecycle_extra.py": 4,
    "test_amt_samples.py": 4,
    "test_amt_problems.py": 10,
    "test_amt_set_aside.py": 7,
}


def _grouped_suite() -> unittest.TestSuite:
    """Every `test_*.py` under `tests/`, loaded as top-level modules."""
    loader = unittest.TestLoader()
    return loader.discover(str(_SUITE_DIR), top_level_dir=str(_SUITE_DIR))


def _tests_by_module(suite: unittest.TestSuite) -> dict[str, int]:
    """Flatten a nested test suite into a per-module test count."""
    counts: dict[str, int] = {}
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            for module, count in _tests_by_module(item).items():
                counts[module] = counts.get(module, 0) + count
        else:
            filename = f"{type(item).__module__}.py"
            counts[filename] = counts.get(filename, 0) + 1
    return counts


def load_tests(
    loader: unittest.TestLoader, standard_tests: unittest.TestSuite, pattern: str | None
) -> unittest.TestSuite:
    """Run this module's own tests and every grouped suite (the `load_tests` protocol)."""
    del loader, pattern
    standard_tests.addTests(_grouped_suite())
    return standard_tests


class GroupedSuiteGuardTest(unittest.TestCase):
    """No grouped suite file may quietly yield fewer tests than its floor."""

    def test_every_suite_file_meets_its_floor(self) -> None:
        counts = _tests_by_module(_grouped_suite())
        for filename, floor in _MIN_GROUPED_TESTS_BY_FILE.items():
            self.assertGreaterEqual(counts.get(filename, 0), floor, filename)

    def test_no_suite_file_is_unlisted(self) -> None:
        listed = set(_MIN_GROUPED_TESTS_BY_FILE)
        for filename in _tests_by_module(_grouped_suite()):
            self.assertIn(filename, listed)


class MainTest(unittest.TestCase):
    """The entry point's own surface."""

    def test_help_names_prerequisites_and_exit_codes(self) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()) as shown,
            self.assertRaises(SystemExit),
        ):
            menubar.build_parser().parse_args(["--help"])
        text = " ".join(shown.getvalue().split())
        self.assertIn("Prerequisites:", text)
        self.assertIn("Exit codes:", text)
        self.assertNotIn("(default: False)", text)
        defaults = menubar.build_parser().parse_args(["--mode", "version"])
        self.assertIsNone(defaults.secure_timestamp)
        self.assertIsNone(defaults.all)


class RealHostTest(unittest.TestCase):
    """The real host hands `amt_install.LIVE_FSTAB` to `app_host.real_host`."""

    @unittest.skipIf(sys.platform == "win32", "a signed app needs macOS")
    def test_real_host_uses_live_fstab(self) -> None:
        with mock.patch.object(launchd_agent, "real_launchctl"):
            host = menubar.real_host()
        self.assertEqual(host.fstab, menubar.amt_install.LIVE_FSTAB)


if __name__ == "__main__":
    unittest.main()
