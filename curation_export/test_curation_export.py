"""Entry-point bootstrap tests and unittest aggregator for curation_export.

A runner that runs only each folder's top-level test file reaches the suites in
``tests/`` through `load_tests` below, which folds every ``tests/test_*.py`` module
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

import curation_export  # noqa: E402 - import follows the sys.path bootstrap above

#: Timeout for the isolated interpreter bootstrap probe.
_PROBE_TIMEOUT_S = 60
#: tag_refresh run modules that importing curation_export must never load.
_NOT_LOADED = ("refresh_report", "refresh_run")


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
    """Importing curation_export resolves src/, tag_refresh/src/, and shared utilities."""

    def test_private_src_and_seam_paths(self) -> None:
        self.assertEqual(curation_export.SRC_DIR, _TOOL_ROOT / "src")
        self.assertEqual(
            curation_export.SEAM_DIR, _TOOL_ROOT.parent / "tag_refresh" / "src"
        )

    def test_entry_point_alone_makes_every_module_importable(self) -> None:
        found = _probe(
            "import sys, pathlib; sys.path.insert(0, sys.argv[1]); "
            "import curation_export, curation_calls, curation_rows, curation_map, "
            "curation_store, curation_schedule, music_calls, report_file, "
            "stdio_utf8, help_formatter, bounded_run, atomic_write, launchd_agent; "
            "pathlib.Path(sys.argv[2]).write_text("
            "'\\n'.join((curation_rows.__file__, music_calls.__file__)), "
            "encoding='utf-8')"
        )
        own, seam = found.splitlines()
        self.assertEqual(Path(own).parent, curation_export.SRC_DIR)
        self.assertEqual(Path(seam).parent, curation_export.SEAM_DIR)

    def test_calls_module_finds_the_same_seam_alone(self) -> None:
        found = _probe(
            "import sys, pathlib; sys.path.insert(0, sys.argv[1] + '/src'); "
            "import curation_calls, music_calls; "
            "pathlib.Path(sys.argv[2]).write_text(music_calls.__file__, encoding='utf-8')"
        )
        self.assertEqual(Path(found).parent, curation_export.SEAM_DIR)

    def test_importing_loads_no_tag_refresh_run_modules(self) -> None:
        loaded = _probe(
            "import sys, pathlib; sys.path.insert(0, sys.argv[1]); "
            "import curation_export, curation_calls; "
            "pathlib.Path(sys.argv[2]).write_text("
            "'\\n'.join(sorted(set(sys.modules) & set(sys.argv[3:]))), "
            "encoding='utf-8')",
            *_NOT_LOADED,
        )
        self.assertEqual(loaded, "")

    def test_grouped_suites_are_discovered(self) -> None:
        self.assertGreater(_grouped_suite().countTestCases(), 0)


def load_tests(
    _loader: unittest.TestLoader, tests: unittest.TestSuite, _pattern: str | None
) -> unittest.TestSuite:
    """Fold every suite under ``tests/`` beside this module's bootstrap tests."""
    return unittest.TestSuite([tests, _grouped_suite()])


if __name__ == "__main__":
    unittest.main()
