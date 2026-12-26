"""``--mode status --format json``: every problem, each with what names its failure.

The Apple Music Toolbox tray keeps a problem acknowledged by its cause, so it must be the same
while the failure lasts, and another for the next one. Every snapshot here is invented.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import curation_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import curation_status  # noqa: E402 - import follows sys.path bootstrap
import curation_store as store  # noqa: E402 - import follows sys.path bootstrap
import test_curation_cli as cli  # noqa: E402 - import follows sys.path bootstrap
from test_curation_schedule import _TODAY, _sample_document  # noqa: E402 - as above


def _late() -> str | None:
    """A runner check that only ran out of time."""
    raise sched.RunnerTimeout("invented")


class StatusCase(unittest.TestCase):
    """A scheduled export whose snapshots each test writes."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "backups"
        self.out.mkdir()
        self.config = self.root / "config.json"
        sched.save_config(self.config, sched.ScheduleConfig(self.out, max_age_days=7))

    def snapshot(self, on: date) -> Path:
        """Write a good snapshot taken `on`."""
        store.write_dated_snapshot(self.out, _sample_document(), on_date=on, keep=30)
        return self.out / store.snapshot_filename(on)

    def status(
        self, today: date = _TODAY, runner: Callable[[], str | None] = lambda: None
    ) -> Any:  # noqa: ANN401 - decoded JSON
        """What the tray is told."""
        return curation_status.evaluate_status(
            config_path=self.config, today=today, check_runner=runner
        ).as_json()

    def causes(self, today: date = _TODAY) -> list[str]:
        """What names each problem told."""
        return [reason["cause"] for reason in self.status(today)["reasons"]]


class CauseTest(StatusCase):
    """The same while the failure lasts, and another for the next one."""

    def test_an_old_snapshot_is_one_problem_however_old_it_gets(self) -> None:
        self.snapshot(_TODAY - timedelta(days=8))
        first = self.status()
        later = self.status(_TODAY + timedelta(days=1))
        self.assertNotEqual(first["summary"], later["summary"])
        cause = first["reasons"][0]["cause"]
        self.assertEqual(cause, later["reasons"][0]["cause"])
        self.snapshot(_TODAY - timedelta(days=1))
        self.assertEqual(self.causes(), [])
        (another,) = self.causes(_TODAY + timedelta(days=9))
        self.assertNotEqual(another, cause)

    def test_each_fault_has_a_cause_of_its_own(self) -> None:
        causes = self.causes()
        path = self.snapshot(_TODAY)
        path.write_text("{}", encoding="utf-8", newline="\n")
        causes += self.causes()
        path.unlink()
        path.mkdir()
        with mock.patch.object(
            store, "latest_snapshot", return_value=store.SnapshotInfo(path, _TODAY)
        ):
            causes += self.causes()
        self.assertEqual(
            causes,
            [
                "snapshot: no snapshots found",
                f"snapshot: latest snapshot {_TODAY} failed validation",
                f"snapshot: latest snapshot {_TODAY} is unreadable or symlinked",
            ],
        )


class EveryProblemTest(StatusCase):
    """No problem hides another, and what was not looked at is named."""

    def test_a_runner_fault_leaves_the_snapshots_problem_told(self) -> None:
        before = self.causes()
        made = self.status(runner=lambda: "not in the allowlist")
        self.assertEqual(
            [reason["cause"] for reason in made["reasons"]],
            ["runner: runner check failed: not in the allowlist", *before],
        )
        self.assertEqual((made["exit_code"], made["unchecked"]), (1, []))

    def test_a_runner_to_reinstall_is_something_to_ask_for(self) -> None:
        # Only the JSON, which a tray shows: the text form keeps its command.
        self.snapshot(_TODAY)
        fault = "the app's signer was never recorded; run runner.py install again"
        made = self.status(runner=lambda: fault)
        (reason,) = made["reasons"]
        self.assertEqual(
            reason["text"],
            "runner check failed: the app's signer was never recorded; "
            "reinstall the Runner from the Toolbox app",
        )
        self.assertEqual(made["summary"], reason["text"])
        self.assertEqual(reason["cause"], f"runner: runner check failed: {fault}")
        result = curation_status.evaluate_status(
            config_path=self.config, today=_TODAY, check_runner=lambda: fault
        )
        self.assertIn("run runner.py install again", result.line)

    def test_a_late_runner_drops_no_problem_and_is_unchecked(self) -> None:
        before = self.causes()
        made = self.status(runner=_late)
        self.assertEqual(made["reasons"][0]["cause"], before[0])
        self.assertTrue(made["reasons"][1]["timed_out"])
        self.assertEqual((made["exit_code"], made["unchecked"]), (1, ["runner"]))

    def test_a_missing_folder_leaves_the_snapshots_unchecked(self) -> None:
        self.out.rmdir()
        made = self.status(runner=lambda: "not in the allowlist")
        self.assertEqual(
            [reason["cause"].split(":")[0] for reason in made["reasons"]],
            ["runner", "folder"],
        )
        self.assertEqual((made["exit_code"], made["unchecked"]), (2, ["snapshot"]))
        self.assertEqual(made["summary"], "output directory is missing")

    def test_a_folder_that_cannot_be_scanned_leaves_them_unchecked(self) -> None:
        with mock.patch.object(
            store, "latest_snapshot", side_effect=store.StoreError("io fail")
        ):
            self.assertEqual(self.status()["unchecked"], ["snapshot"])

    def test_a_config_that_cannot_be_read_leaves_all_unchecked(self) -> None:
        self.config.unlink()
        made = self.status()
        self.assertTrue(made["reasons"][0]["cause"].startswith("config: config error"))
        self.assertEqual(made["unchecked"], ["folder", "runner", "snapshot"])


class CommandTest(cli.CliCase):
    """The option, through the entry point."""

    def test_json_exits_with_the_same_code_as_the_line(self) -> None:
        sched.save_config(self.config_path, sched.ScheduleConfig(self.out_dir))
        code, line, _err, _calls = self.run_cli(
            ["--mode", "status"], runner_fn=self.locate_ok
        )
        told, text, _err, _calls = self.run_cli(
            ["--mode", "status", "--format", "json"], runner_fn=self.locate_ok
        )
        made = json.loads(text)
        self.assertEqual(code, told)
        self.assertEqual((made["tool"], made["exit_code"]), ("curation_export", code))
        self.assertEqual(line, f"{made['summary']}\n")


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
