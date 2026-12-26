#!/usr/bin/env python3
"""`status_page_kit`: the re-exported surface, the library lookup, and the grouped suites.

The suites for each private module live in `tests/`, grouped by concern; `load_tests`
below folds them into every run of this file, and a guard holds each to a floor.

Entry point assumptions: standalone, or discovered by the folder's gate. The insert below
reaches the subject beside this file, never the working directory.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SUITE_DIR = _HERE / "tests"
sys.path.insert(0, str(_HERE))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

#: What each grouped file must yield, floored per file and compared as a key set. An
#: empty or half-failed discovery is otherwise a passing run, and a file added with no
#: entry here fails as unfloored. Restated, not derived: a floor computed from
#: discovery would compare discovery against itself and pass for an empty suite.
_MIN_TESTS_BY_FILE: dict[str, int] = {
    "test_spk_mark.py": 5,
    "test_spk_markup.py": 21,
    "test_spk_record.py": 14,
    "test_spk_samples.py": 2,
    "test_spk_style.py": 13,
    "test_spk_words.py": 9,
}
#: The names the plan's interface table fixes, which a page producer imports from here.
PUBLIC = (
    "esc el table cell num empty item tab_rules style_hash policy check_key head "
    "warden_mark WardenTool "
    "tab_input tab_label count_tone BadgeTone replace_private BuildRecord write_build_record "
    "read_build_record BUILD_NAME FILE_MODE MAX_RECORD_BYTES utc_text age ago "
    "local_time full_time or_dash DASH TIME_UNKNOWN AGE_UNKNOWN THEME SHELL TABS CARDS "
    "ITEMS TABLES EXTRAS NARROW"
).split()


class SurfaceTest(unittest.TestCase):
    """Every public name is reachable from the kit itself."""

    def test_every_public_name_is_re_exported(self) -> None:
        for name in PUBLIC:
            with self.subTest(name=name):
                self.assertTrue(hasattr(kit, name))


class LibraryLookupTest(unittest.TestCase):
    """The bounded search finds a sibling library and nothing beyond its two ancestors."""

    def test_atomic_write_is_found_beside_the_kit(self) -> None:
        start = Path(kit.__file__).resolve()
        self.assertEqual(
            kit._nearest_library("atomic_write", start),
            start.parent.parent / "atomic_write",
        )

    def test_a_missing_library_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as holder:
            start = Path(holder) / "a" / "b" / "kit.py"
            (Path(holder) / "lib").mkdir()
            (Path(holder) / "lib" / "lib.py").write_text(
                "", encoding="utf-8", newline="\n"
            )
            # `lib` sits three folders up, past the two ancestors the search reads.
            self.assertIsNone(kit._nearest_library("lib", start))

    def test_prepend_path_inserts_at_zero_without_duplicating(self) -> None:
        paths = ["/existing/a", "/existing/b"]
        kit._prepend_path(Path("/new/lib"), paths)
        self.assertEqual(paths[0], str(Path("/new/lib")))
        kit._prepend_path(Path("/new/lib"), paths)
        self.assertEqual(paths.count(str(Path("/new/lib"))), 1)


def _tests_by_module(suite: unittest.TestSuite) -> dict[str, int]:
    """A per-file test count for a suite, however deeply discovery nested it."""
    counts: dict[str, int] = {}
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            for module, count in _tests_by_module(item).items():
                counts[module] = counts.get(module, 0) + count
        else:
            filename = f"{type(item).__module__}.py"
            counts[filename] = counts.get(filename, 0) + 1
    return counts


class GroupedSuiteTest(unittest.TestCase):
    """Fail loudly when a grouped suite is lost from a run of this file."""

    def test_loading_this_module_brings_in_every_grouped_suite(self) -> None:
        # Through `loadTestsFromModule`, which honors `load_tests` as a real run does:
        # a count taken from discovery directly would stay green with the hook deleted
        # and every grouped suite silently out of the run.
        this = sys.modules[__name__]
        loaded = _tests_by_module(unittest.TestLoader().loadTestsFromModule(this))
        self.assertGreater(loaded.pop(f"{__name__}.py"), 0)
        self.assertEqual(loaded.keys(), _MIN_TESTS_BY_FILE.keys())
        for filename, floor in _MIN_TESTS_BY_FILE.items():
            with self.subTest(filename=filename):
                self.assertGreaterEqual(loaded[filename], floor)


def load_tests(
    loader: unittest.TestLoader, standard_tests: unittest.TestSuite, pattern: str | None
) -> unittest.TestSuite:
    """unittest's own hook: fold the grouped suites in beside this file's tests."""
    standard_tests.addTests(
        loader.discover(str(_SUITE_DIR), top_level_dir=str(_SUITE_DIR))
    )
    return standard_tests


if __name__ == "__main__":  # pragma: no cover - direct execution entry point
    unittest.main()
