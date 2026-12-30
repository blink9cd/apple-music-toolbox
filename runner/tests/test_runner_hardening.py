"""Regression tests for runner allowlist symlink escape and symlinked app bundle status."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _run_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import run_allowlist  # noqa: E402 - on sys.path once _run_fixtures is imported
import run_status  # noqa: E402 - on sys.path once _run_fixtures is imported
from app_bundle import (  # noqa: E402 - on sys.path once _run_fixtures is imported
    Refused,
)


class RunnerHardeningTest(unittest.TestCase):
    def test_script_path_refuses_symlink_resolving_outside_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            root.mkdir()
            outside = Path(td) / "outside.py"
            outside.write_text("print(1)\n", encoding="utf-8", newline="\n")
            fake_script = root / "tool.py"
            with mock.patch.object(
                Path,
                "resolve",
                autospec=True,
                side_effect=lambda p: outside if p == fake_script else root,
            ):
                with self.assertRaisesRegex(Refused, "resolves outside"):
                    run_allowlist._script_path("tool.py", root, lambda _p: True)

    def test_script_path_wraps_resolve_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(Path, "resolve", side_effect=OSError("loop")):
                with self.assertRaisesRegex(Refused, "could not be resolved"):
                    run_allowlist._script_path("tool.py", root, lambda _p: True)

    def test_bundle_lstat_detects_missing_and_link_like_and_oserror(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "nope.app"
            self.assertEqual(run_status._bundle_lstat(missing), (False, False))
            reg = Path(td) / "file.app"
            reg.write_text("x", encoding="utf-8", newline="\n")
            self.assertEqual(run_status._bundle_lstat(reg), (True, True))
            real_dir = Path(td) / "real.app"
            real_dir.mkdir()
            self.assertEqual(run_status._bundle_lstat(real_dir), (True, False))
            with mock.patch.object(
                Path, "lstat", side_effect=PermissionError("denied")
            ):
                self.assertEqual(run_status._bundle_lstat(real_dir), (True, False))

    def test_locate_refuses_symlinked_or_non_directory_app_bundle(self) -> None:
        kit = fx.make_kit(self)
        bundle = kit.paths.app_bundle
        bundle.parent.mkdir(parents=True, exist_ok=True)
        bundle.write_text("not a bundle\n", encoding="utf-8", newline="\n")
        with self.assertRaises(Refused) as caught:
            run_status.locate(
                kit.host,
                kit.layout,
                python=sys.executable,
                script=str(kit.probe),
            )
        self.assertEqual(
            str(caught.exception),
            "the runner app bundle is a symbolic link or not a directory",
        )
        self.assertNotIn(str(bundle), str(caught.exception))
        self.assertNotIn(str(kit.host.home), str(caught.exception))
        self.assertEqual(kit.tools.calls, [])

    def test_locate_allowlist_refusal_omits_paths(self) -> None:
        kit = fx.make_kit(self)
        kit.install_app()
        bad_python = str(kit.host.home / "secret_venv" / "python")
        with self.assertRaises(Refused) as py_caught:
            run_status.locate(
                kit.host,
                kit.layout,
                python=bad_python,
                script=str(kit.probe),
            )
        self.assertEqual(
            str(py_caught.exception),
            "the interpreter is not in the runner's allowlist",
        )
        self.assertNotIn(bad_python, str(py_caught.exception))
        self.assertNotIn("secret_venv", str(py_caught.exception))

        bad_script = str(kit.host.home / "secret_scripts" / "other.py")
        with self.assertRaises(Refused) as script_caught:
            run_status.locate(
                kit.host,
                kit.layout,
                python=sys.executable,
                script=bad_script,
            )
        self.assertEqual(
            str(script_caught.exception),
            "the script is not in the runner's allowlist",
        )
        self.assertNotIn(bad_script, str(script_caught.exception))
        self.assertNotIn("secret_scripts", str(script_caught.exception))

    def test_status_reports_non_directory_app_bundle(self) -> None:
        kit = fx.make_kit(self)
        bundle = kit.paths.app_bundle
        bundle.parent.mkdir(parents=True, exist_ok=True)
        bundle.write_text("not a bundle\n", encoding="utf-8", newline="\n")
        code = run_status.status(kit.host, kit.layout)
        self.assertEqual(code, run_status.EXIT_ATTENTION)
        self.assertIn("is a symbolic link or not a directory", kit.out.getvalue())


if __name__ == "__main__":
    unittest.main()
