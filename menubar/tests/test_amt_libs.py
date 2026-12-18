"""Tests for `amt_libs`: the bounded library lookup and its failures."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import amt_libs  # noqa: E402 - after the src/ path insert


class InstallTest(unittest.TestCase):
    """Verify idempotent installation, importability, and bounded failure."""

    def test_a_second_install_adds_nothing(self) -> None:
        amt_libs.install()
        before = list(sys.path)
        amt_libs.install()
        self.assertEqual(sys.path, before)

    def test_install_inserts_kit_src_when_missing(self) -> None:
        amt_libs.install()
        kit_src = str(amt_libs._kit_src(Path(amt_libs.__file__).resolve()))  # noqa: SLF001 - testing branch
        saved = list(sys.path)
        try:
            sys.path[:] = [entry for entry in sys.path if entry != kit_src]
            amt_libs.install()
            self.assertIn(kit_src, sys.path)
        finally:
            sys.path[:] = saved

    def test_every_library_is_importable_after_install(self) -> None:
        amt_libs.install()
        for name in (
            "stdio_utf8",
            "help_formatter",
            "atomic_write",
            "launchd_agent",
            "signed_app",
            "inkscape_locate",
            "status_page_kit",
            "mk_layout",
        ):
            with self.subTest(name=name):
                __import__(name)

    def test_libraries_omit_scratch_layout(self) -> None:
        self.assertNotIn("scratch_layout", amt_libs.LIBRARIES)

    def test_a_missing_kit_is_an_import_error_naming_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            start = Path(tmp) / "a" / "b" / "c" / "src" / "amt_libs.py"
            with self.assertRaisesRegex(ImportError, "menubar_kit"):
                amt_libs.install(start)

    def test_a_missing_kit_changes_nothing(self) -> None:
        before = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ImportError):
            amt_libs.install(Path(tmp) / "x" / "amt_libs.py")
        self.assertEqual(sys.path, before)


if __name__ == "__main__":
    unittest.main()
