"""Hand-run verification for samples/README.md against samples/fake_bin/tmutil.

Runs the README's bash block from ``samples/`` with a mirrored ``PATH`` containing no
real ``tmutil`` and asserts that the exit code is ``1`` (for the ``.offloaded.mp3.icloud``
placeholder) and stdout matches the README verbatim.
"""

from __future__ import annotations

import os
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE.parent / "src")]

import backup_check  # noqa: E402, F401 - puts shared utilities on sys.path
import bounded_run  # noqa: E402 - backup_check put bounded_run on sys.path

_SAMPLES = _HERE.parent / "samples"
_README = _SAMPLES / "README.md"
_FAKE = _SAMPLES / "fake_bin" / "tmutil"
#: Guard message emitted when run outside the samples directory.
_WRONG_FOLDER = "run this from the samples folder"
#: Commands mirrored onto the isolated PATH for the shell block.
_MIRRORED = ("bash", "date")
#: Bound for one run of the sample block.
_RUN_TIMEOUT_S = 120

COMMAND = f"""\
test -x fake_bin/tmutil || echo "{_WRONG_FOLDER}: fake_bin/tmutil is not here" >&2
test -x fake_bin/tmutil && python -c 'import dataclasses, pathlib, sys; sys.path.insert(0, ".."); import backup_check, bounded_run; fake = str(pathlib.Path("fake_bin/tmutil").resolve()); w = backup_check.real_wiring(); run = lambda a, t: bounded_run.run_bounded([fake, *a[1:]] if a and a[0] == "/usr/bin/tmutil" else a, timeout=t); sys.exit(backup_check.main(["--mode", "check", "--path", "library"], wiring=dataclasses.replace(w, run=run)))'
"""

STDOUT = "attention: 1 offloaded file(s)\n"


def _fenced(body: str, language: str) -> str:
    """Wrap *body* in a Markdown fenced code block with *language*."""
    return f"```{language}\n{body}```\n"


def _mirror(folder: Path) -> Path:
    """Create a ``PATH`` directory with only ``_MIRRORED`` tools and a ``python`` wrapper."""
    folder.mkdir()
    for name in _MIRRORED:
        found = shutil.which(name)
        assert found is not None, f"{name} is not on PATH"
        (folder / name).symlink_to(found)
    python = folder / "python"
    python.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8", newline="\n"
    )
    python.chmod(0o755)
    return folder


class ScratchCase(unittest.TestCase):
    """Scratch workspace holding the mirrored ``PATH``."""

    def setUp(self) -> None:
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.scratch = Path(holder.name).resolve()
        self.path = _mirror(self.scratch / "bin")

    def run_block(self, cwd: Path) -> bounded_run.subprocess.CompletedProcess[str]:
        """Run the README's shell block from *cwd* on the mirrored ``PATH``."""
        return bounded_run.run_bounded(
            [str(self.path / "bash"), "-c", COMMAND],
            timeout=_RUN_TIMEOUT_S,
            cwd=str(cwd),
            env={"PATH": str(self.path)},
        )


class AnywhereTest(ScratchCase):
    """Checks that hold on every platform: README blocks, wrong-folder guard, and fake."""

    def test_every_block_appears_in_readme_as_written(self) -> None:
        text = _README.read_text(encoding="utf-8")
        for body, language in ((COMMAND, "bash"), (STDOUT, "text")):
            with self.subTest(block=body.splitlines()[0]):
                self.assertIn(_fenced(body, language), text)

    def test_wrong_folder_emits_guard_and_exits_nonzero(self) -> None:
        result = self.run_block(self.scratch)
        self.assertIn(_WRONG_FOLDER, result.stderr)
        self.assertNotIn("command not found", result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_fake_refuses_unknown_subcommand_and_bad_flags(self) -> None:
        for args in (
            ["status"],
            ["isexcluded"],
            ["destinationinfo"],
        ):
            with self.subTest(args=args):
                bad = bounded_run.run_bounded(
                    [str(self.path / "bash"), str(_FAKE), *args],
                    timeout=_RUN_TIMEOUT_S,
                    env={"PATH": str(self.path)},
                )
                self.assertEqual(bad.returncode, 1)
                self.assertIn("fake tmutil:", bad.stderr)

    def test_fake_is_executable(self) -> None:
        self.assertTrue(os.access(_FAKE, os.X_OK))


@unittest.skipUnless(sys.platform == "darwin", "the tool runs only on macOS")
class SamplesTest(ScratchCase):
    """Checks that run the sample command on macOS and verify attention exit 1."""

    def test_block_reports_offloaded_placeholder_with_exit_1(self) -> None:
        result = self.run_block(_SAMPLES)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, STDOUT)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
