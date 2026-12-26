"""`refused-set-aside` and `refused-put-back`: the scrobbler's own tool does the moving."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path

import _amt_fixtures as fx
import _mk_fixtures as mkfx
import amt_refused
import amt_set_aside
import menubar

_ENTRY = "1700000000-example-001.json"
_MOVED = {"moved": [_ENTRY], "failed": [], "set_aside_count": 1}


class SetAsideTest(unittest.TestCase):
    """The two modes over a scripted scrobbler tool."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.answer: BaseException | tuple[int, str, str] = (0, json.dumps(_MOVED), "")
        self.argvs: list[list[str]] = []
        self.kit.host = dataclasses.replace(self.kit.host, run=self._run)

    def _run(
        self, argv: Sequence[str], *, cwd: Path, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        del cwd
        self.assertEqual(timeout, amt_set_aside.MOVE_TIMEOUT_S)
        self.argvs.append(list(argv))
        if isinstance(self.answer, BaseException):
            raise self.answer
        code, out, err = self.answer
        return mkfx.done(argv, code, out=out, err=err)

    def run_mode(self, mode: str, *options: str) -> int:
        """Run one mode through the entry point."""
        return menubar.main(["--mode", mode, *options], host=self.kit.host)

    def test_each_mode_runs_the_scrobblers_command(self) -> None:
        self.assertEqual(self.run_mode("refused-set-aside", "--entry", _ENTRY), 0)
        self.assertEqual(json.loads(self.kit.out.getvalue()), _MOVED)
        self.assertEqual(self.run_mode("refused-put-back", "--all"), 0)
        self.assertEqual(
            [argv[2:] for argv in self.argvs],
            [["set-aside", f"--entry={_ENTRY}"], ["put-back", "--all"]],
        )
        self.assertTrue(
            Path(self.argvs[0][1]).as_posix().endswith("scrobbler/scrobbler.py")
        )

    def test_a_name_that_starts_with_a_dash_or_holds_an_odd_space_is_passed_on(
        self,
    ) -> None:
        for entry in ("-x.json", "a\u00a0b.json"):
            with self.subTest(entry=entry):
                code = self.run_mode("refused-set-aside", f"--entry={entry}")
                self.assertEqual(code, 0)
                self.assertEqual(self.argvs[-1][-1], f"--entry={entry}")

    def test_a_record_that_would_not_move_exits_1_with_the_outcome(self) -> None:
        failed = {
            "moved": [],
            "failed": [{"filename": _ENTRY, "error": "no such record"}],
            "set_aside_count": 0,
        }
        self.answer = (1, json.dumps(failed), "")
        self.assertEqual(self.run_mode("refused-set-aside", "--all"), 1)
        self.assertEqual(json.loads(self.kit.out.getvalue()), failed)

    def test_running_out_of_time_exits_75(self) -> None:
        for answer in (
            subprocess.TimeoutExpired(["scrobbler"], 60.0),
            (75, "", "ERROR: another move of refused plays is still running\n"),
        ):
            with self.subTest(answer=answer):
                self.answer = answer
                self.assertEqual(self.run_mode("refused-set-aside", "--all"), 75)
        self.assertIn("another move", self.kit.err.getvalue())

    def test_a_tool_that_fails_says_why(self) -> None:
        for answer, code, words in (
            ((2, "", "ERROR: not a refused record's name\n"), 2, "not a refused"),
            ((1, "", ""), 1, "exited 1"),
            ((0, "[]", ""), 1, "exited 0"),
            (ValueError("embedded null"), 2, "embedded null"),
            (OSError("no interpreter"), 1, "no interpreter"),
        ):
            with self.subTest(words=words):
                self.answer = answer
                self.assertEqual(self.run_mode("refused-put-back", "--all"), code)
                self.assertIn(words, self.kit.err.getvalue())

    def test_each_mode_needs_one_play_or_all(self) -> None:
        for mode in ("refused-retry", "refused-set-aside", "refused-put-back"):
            self.assertEqual(self.run_mode(mode), 2)
            self.assertEqual(self.run_mode(mode, "--entry", _ENTRY, "--all"), 2)
        self.assertEqual(self.argvs, [])

    def test_entry_with_nul_byte_is_refused(self) -> None:
        code = amt_set_aside.move(
            self.kit.host,
            python=str(self.kit.python),
            toolbox_root=self.kit.host.script.resolve().parents[1],
            entry="bad\x00name",
            back=False,
        )
        self.assertEqual(code, 2)
        self.assertIn("NUL", self.kit.err.getvalue())
        self.assertEqual(self.argvs, [])

    def test_refused_retry_delegates_to_scrobblers_locked_retry_command(self) -> None:
        retried = {"retried": [_ENTRY], "failed": []}
        self.answer = (0, json.dumps(retried), "")
        self.assertEqual(self.run_mode("refused-retry", "--entry", _ENTRY), 0)
        self.assertEqual(json.loads(self.kit.out.getvalue()), retried)
        self.kit.out.seek(0)
        self.kit.out.truncate(0)
        self.assertEqual(self.run_mode("refused-retry", "--all"), 0)
        self.assertEqual(
            [argv[2:] for argv in self.argvs],
            [["retry", f"--entry={_ENTRY}"], ["retry", "--all"]],
        )
        self.assertTrue(
            Path(self.argvs[0][1]).as_posix().endswith("scrobbler/scrobbler.py")
        )
        self.assertFalse(hasattr(amt_refused, "retry_refused"))
        self.answer = (
            75,
            "",
            "ERROR: another move of refused plays is still running\n",
        )
        self.assertEqual(self.run_mode("refused-retry", "--all"), 75)

    def test_nul_byte_in_entry_returns_exit_2_without_raising(self) -> None:
        self.assertEqual(self.run_mode("refused-retry", "--entry", "bad\x00.json"), 2)
        self.assertEqual(self.argvs, [])

    def test_recursion_error_on_stdout_json_is_handled(self) -> None:
        from unittest import mock

        self.answer = (0, '{"deep":1}', "")
        real_loads = json.loads

        def fail_deep(text: str) -> object:
            if text == '{"deep":1}':
                raise RecursionError("deep")
            return real_loads(text)

        with mock.patch.object(amt_set_aside.json, "loads", side_effect=fail_deep):
            self.assertEqual(self.run_mode("refused-retry", "--all"), 1)


class LiveSetAsideTest(unittest.TestCase):
    """The real scrobbler tool, in its own process, over a temporary home."""

    @unittest.skipIf(sys.platform != "darwin", "the scrobbler needs macOS")
    def test_a_play_is_set_aside_counted_and_put_back(self) -> None:
        kit = fx.make_kit(self)
        real_root = Path(__file__).resolve().parents[2]
        folder = amt_refused.refused_dir(kit.home)
        folder.mkdir(parents=True)
        (folder / _ENTRY).write_text("{}", encoding="utf-8", newline="\n")

        def run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            # reliability: ignore[RL005] a leaf: the scrobbler's moves start no process
            return subprocess.run(
                argv,
                cwd=cwd,
                timeout=timeout,
                env={"HOME": str(kit.home), "PATH": "/usr/bin:/bin"},
                capture_output=True,
                encoding="utf-8",
                check=False,
            )

        kit.host = dataclasses.replace(kit.host, run=run)
        for back, left in ((False, 1), (True, 0)):
            code = amt_set_aside.move(
                kit.host,
                python=sys.executable,
                toolbox_root=real_root,
                entry=_ENTRY,
                back=back,
            )
            self.assertEqual(code, 0, kit.err.getvalue())
            listed = amt_refused.list_refused(kit.home)
            self.assertEqual(listed["set_aside_count"], left)
            aside = Path(str(listed["set_aside_dir"]))
            self.assertEqual((aside / _ENTRY).exists(), not back)
            self.assertEqual((folder / _ENTRY).exists(), back)

        # Retry moves the record from refused/ into queue/ via scrobbler.py retry.
        sidecar = folder / (_ENTRY.removesuffix(".json") + ".why.json")
        sidecar.write_text('{"findings": ["err"]}', encoding="utf-8", newline="\n")
        code = amt_set_aside.retry(
            kit.host,
            python=sys.executable,
            toolbox_root=real_root,
            entry=_ENTRY,
        )
        self.assertEqual(code, 0, kit.err.getvalue())
        self.assertFalse((folder / _ENTRY).exists())
        self.assertFalse(sidecar.exists())
        self.assertTrue((folder.parent / "queue" / _ENTRY).is_file())


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
