"""Hand-run verification for samples/README.md against samples/fake_bin/osascript.

Runs the README's bash block from ``samples/`` with a mirrored ``PATH`` containing no
real ``osascript`` and asserts that the written JSON matches ``expected-curation.json``
except for ``exported_at``, and that stdout and stderr match the README verbatim.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE.parent / "src")]

import curation_export  # noqa: E402, F401 - puts shared utilities on sys.path
import bounded_run  # noqa: E402 - curation_export put bounded_run on sys.path

_SAMPLES = _HERE.parent / "samples"
_README = _SAMPLES / "README.md"
_FAKE = _SAMPLES / "fake_bin" / "osascript"
_EXPECTED = _SAMPLES / "expected-curation.json"
#: The one top-level key whose value changes between runs.
_VARYING = "exported_at"
#: Guard message emitted when run outside the samples directory.
_WRONG_FOLDER = "run this from the samples folder"
#: Commands mirrored onto the isolated PATH for the shell block.
_MIRRORED = ("bash", "mktemp", "grep", "diff")
#: Bound for one run of the sample block.
_RUN_TIMEOUT_S = 120

COMMAND = f"""\
test -x fake_bin/osascript || echo "{_WRONG_FOLDER}: fake_bin/osascript is not here" >&2
out="$(mktemp -d "${{TMPDIR:-/tmp}}/curation_export.XXXXXX")/curation.json"
test -x fake_bin/osascript && python -c 'import dataclasses, pathlib, sys; sys.path.insert(0, ".."); import curation_export, bounded_run; fake = str(pathlib.Path("fake_bin/osascript").resolve()); w = curation_export.real_wiring(); run = lambda a, t: bounded_run.run_bounded([fake, *a[1:]] if a and a[0] == "/usr/bin/osascript" else a, timeout=t); sys.exit(curation_export.main(["--mode", "export", "--output", sys.argv[1]], wiring=dataclasses.replace(w, run=run)))' "$out"
test -f "$out" && diff <(grep -v '"{_VARYING}"' expected-curation.json) <(grep -v '"{_VARYING}"' "$out") && echo "matches expected-curation.json except for {_VARYING}"
"""

STDOUT = f"matches expected-curation.json except for {_VARYING}\n"

STDERR = """\
tracks 1-4 of 4
library tracks scanned: 4
tracks exported: 3
tracks rated: 1
tracks favorited: 1
tracks disliked: 1
playlists exported: 2
folders exported: 1
smart playlists exported: 1
"""


def _fenced(body: str, language: str) -> str:
    """Wrap *body* in a Markdown fenced code block with *language*."""
    return f"```{language}\n{body}```\n"


def _mirror(folder: Path) -> Path:
    """Create a ``PATH`` directory with only `_MIRRORED` tools and a ``python`` wrapper."""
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


def _without_varying(document: dict[str, object]) -> dict[str, object]:
    """Return *document* without its `_VARYING` key."""
    return {key: value for key, value in document.items() if key != _VARYING}


class ScratchCase(unittest.TestCase):
    """Scratch workspace holding the mirrored ``PATH`` and isolated ``TMPDIR``."""

    def setUp(self) -> None:
        """Prepare the mirrored bin directory and temporary output root."""
        super().setUp()
        holder = TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.scratch = Path(holder.name).resolve()
        self.temp = self.scratch / "tmp"
        self.temp.mkdir()
        self.path = _mirror(self.scratch / "bin")

    def run_block(self, cwd: Path) -> bounded_run.subprocess.CompletedProcess[str]:
        """Run the README's shell block from *cwd* on the mirrored ``PATH``."""
        return bounded_run.run_bounded(
            [str(self.path / "bash"), "-c", COMMAND],
            timeout=_RUN_TIMEOUT_S,
            cwd=str(cwd),
            env={"PATH": str(self.path), "TMPDIR": str(self.temp)},
        )

    def written_path(self) -> Path:
        """Return the single ``curation.json`` produced under the scratch ``TMPDIR``."""
        found = list(self.temp.rglob("curation.json"))
        self.assertEqual(len(found), 1, found)
        return found[0]


class AnywhereTest(ScratchCase):
    """Checks that hold on every platform: README blocks, wrong-folder guard, and fake."""

    def test_every_block_appears_in_readme_as_written(self) -> None:
        text = _README.read_text(encoding="utf-8")
        for body, language in ((COMMAND, "bash"), (STDOUT, "text"), (STDERR, "text")):
            with self.subTest(block=body.splitlines()[0]):
                self.assertIn(_fenced(body, language), text)

    def test_wrong_folder_writes_nothing(self) -> None:
        result = self.run_block(self.scratch)
        self.assertIn(_WRONG_FOLDER, result.stderr)
        self.assertNotIn("command not found", result.stderr)
        self.assertEqual(list(self.temp.rglob("curation.json")), [])
        self.assertNotEqual(result.returncode, 0)

    def test_fake_refuses_unknown_script_and_playlist(self) -> None:
        bad_script = bounded_run.run_bounded(
            [str(self.path / "bash"), str(_FAKE), "-e", "anything else"],
            timeout=_RUN_TIMEOUT_S,
            env={"PATH": str(self.path)},
        )
        self.assertEqual(bad_script.returncode, 1)
        self.assertIn("not a script this sample answers", bad_script.stderr)

        bad_playlist = bounded_run.run_bounded(
            [
                str(self.path / "bash"),
                str(_FAKE),
                "-e",
                "persistent ID of every track of ceTargetPlaylist",
                "--",
                "9999",
                "FFFFFFFFFFFFFFFF",
            ],
            timeout=_RUN_TIMEOUT_S,
            env={"PATH": str(self.path)},
        )
        self.assertEqual(bad_playlist.returncode, 1)
        self.assertIn("unknown playlist persistent ID", bad_playlist.stderr)

    def test_fake_is_executable(self) -> None:
        self.assertTrue(os.access(_FAKE, os.X_OK))


@unittest.skipUnless(sys.platform == "darwin", "the tool runs only on macOS")
class SamplesTest(ScratchCase):
    """Checks that run the sample command on macOS and compare the written JSON."""

    def test_block_writes_expected_snapshot_and_prints_summary(self) -> None:
        result = self.run_block(_SAMPLES)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, STDOUT)
        self.assertEqual(result.stderr, STDERR)
        expected = json.loads(_EXPECTED.read_text(encoding="utf-8"))
        written = json.loads(self.written_path().read_text(encoding="utf-8"))
        assert isinstance(written, dict)
        self.assertIn(_VARYING, written)
        self.assertEqual(_without_varying(written), _without_varying(expected))

    def test_expected_file_matches_byte_for_byte_except_exported_at(self) -> None:
        result = self.run_block(_SAMPLES)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = _EXPECTED.read_text(encoding="utf-8").splitlines()
        written = self.written_path().read_text(encoding="utf-8").splitlines()
        differing = [pair for pair in zip(expected, written) if pair[0] != pair[1]]
        self.assertEqual(len(expected), len(written))
        self.assertEqual(len(differing), 1)
        self.assertIn(f'"{_VARYING}"', differing[0][0])


if __name__ == "__main__":
    unittest.main()
