"""``--mode status --format json``: every problem, each with what names its failure.

The Apple Music Toolbox tray keeps a problem acknowledged by its cause, so an unchanged one
must keep it from one daily run to the next, and a new one must have another.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent), str(_HERE.parent / "src")]

import backup_problems as bp  # noqa: E402 - import follows the sys.path bootstrap above
import backup_schedule as sched  # noqa: E402 - import follows the bootstrap above
import test_backup_cli as cli  # noqa: E402 - import follows the bootstrap above

import backup_check as bc  # noqa: E402 - import follows the sys.path bootstrap above

_DAY = timedelta(days=1)


class StatusCase(cli.CliTestBase):
    """A scheduled check, run and asked about by the command line."""

    def setUp(self) -> None:
        super().setUp()
        sched.save_config(self.config_path, sched.ScheduleConfig((self.lib,)))

    def main(self, *argv: str, run: sched.Runner | None, now: datetime) -> str:
        """What one command prints."""
        self.stdout.seek(0)
        self.stdout.truncate()
        self.code = bc.main(argv, wiring=self.wiring(run=run, now=now))
        return self.stdout.getvalue()

    def check(self, run: sched.Runner | None = None, now: datetime = cli._NOW) -> None:
        """The day's scheduled check."""
        self.main(
            "--mode", "check", "--use-config", "--record-status", run=run, now=now
        )

    def status(self, run: sched.Runner | None = None, now: datetime = cli._NOW) -> Any:  # noqa: ANN401 - decoded JSON
        """What the tray is told."""
        return json.loads(
            self.main("--mode", "status", "--format", "json", run=run, now=now)
        )

    def causes(self, now: datetime = cli._NOW) -> list[str]:
        """What names each problem told, by its cause."""
        return [reason["cause"] for reason in self.status(now=now)["reasons"]]

    def offload(self, count: int) -> None:
        """Leave `count` invented files offloaded in the watched folder."""
        for number in range(count):
            (self.lib / f".{number}.mp3.icloud").touch()

    def mismatched(
        self, argv: list[str], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """A runner whose lookup fails."""
        del timeout
        return subprocess.CompletedProcess(argv, 1, "", "ERROR: not in the allowlist")

    def late(self, argv: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        """A runner whose lookup is still running at its bound."""
        raise subprocess.TimeoutExpired(argv, timeout)


class CauseTest(StatusCase):
    """The same while the failure lasts, and another for the next one."""

    def test_an_unchanged_problem_keeps_its_cause_from_run_to_run(self) -> None:
        self.offload(2)
        self.check()
        first = self.status()
        self.assertEqual(first["exit_code"], 1)
        self.assertEqual(first["summary"], "2 offloaded file(s)")
        self.assertEqual(
            [r["cause"] for r in first["reasons"]], ["offloaded: 2 offloaded file(s)"]
        )
        self.check(now=cli._NOW + _DAY)
        self.assertEqual(self.status(now=cli._NOW + _DAY), first)
        self.offload(3)
        self.check(now=cli._NOW + _DAY)
        self.assertNotEqual(self.causes(cli._NOW + _DAY), self.causes()[:0])
        self.assertEqual(
            self.causes(cli._NOW + _DAY), ["offloaded: 3 offloaded file(s)"]
        )

    def test_a_backup_a_day_older_is_the_same_problem(self) -> None:
        def run(day: str) -> sched.Runner:
            made = f"/Volumes/Backup/{day}-080000.backup\n"
            return cli._make_tm_runner(latest_stdout=made, runner_exe=self.runner_exe)

        told = []
        for now in (cli._NOW, cli._NOW + _DAY):
            self.check(run("2026-12-01"), now)
            told.append(self.status(now=now)["reasons"][0])
        self.assertNotEqual(told[0]["text"], told[1]["text"])
        self.assertEqual(told[0]["cause"], told[1]["cause"])
        self.check(run("2026-12-02"), cli._NOW + _DAY)
        self.assertNotEqual(
            self.causes(cli._NOW + _DAY),
            [told[0]["cause"]],
            "a newer backup went stale",
        )

    def test_a_run_that_gave_no_reasons_is_named_by_its_time(self) -> None:
        # A file from an older check, or a damaged one, holds no problems.
        for code, kind in ((1, bp.ATTENTION), (2, bp.CANNOT_JUDGE)):
            taken = f"2026-12-13T07:30:0{code}Z"
            sched.save_status(
                self.status_path, sched.RecordedStatus(taken, code, "invented")
            )
            (reason,) = self.status()["reasons"]
            self.assertEqual(
                reason, {"kind": kind, "text": "invented", "cause": f"run: {taken}"}
            )

    def test_a_damaged_record_of_problems_is_read_as_none(self) -> None:
        good = {"kind": bp.ATTENTION, "text": "a", "cause": "b"}
        self.assertEqual(bp.read([good]), (bp.Problem(bp.ATTENTION, "a", "b"),))
        for bad in (
            "x",
            ["x"],
            [good, good | {"kind": "fine"}],
            [good | {"text": ""}],
            [good | {"cause": 3}],
            [good | {"causes": "x"}],
            [good | {"causes": ["x", 3]}],
        ):
            with self.subTest(bad=bad):
                self.assertEqual(bp.read(bad), ())


class CausesTest(StatusCase):
    """A count's causes: one for each file or folder counted, so a swap is a new failure."""

    def watch(self, *names: str) -> None:
        """Watch the folders `names`, the only ones there."""
        paths = tuple(self.root / name for name in names)
        sched.save_config(self.config_path, sched.ScheduleConfig(paths))

    def named(self, topic: str, run: sched.Runner | None = None) -> set[str]:
        """The causes of the one problem of `topic` that a check now finds."""
        self.check(run)
        made = self.status()
        (found,) = (r for r in made["reasons"] if r["cause"].startswith(f"{topic}: "))
        self.assertNotIn(topic, made["unchecked"], "every one of them was looked at")
        for name in found["causes"]:
            self.assertRegex(name, r"\A[0-9a-f]{16}\Z")
        return set(found["causes"])

    def test_another_offloaded_file_is_another_cause(self) -> None:
        self.offload(3)
        three = self.named(bp.OFFLOADED)
        (self.lib / ".0.mp3.icloud").unlink()
        two = self.named(bp.OFFLOADED)
        self.assertEqual((len(three), len(two)), (3, 2))
        self.assertLess(two, three)
        (self.lib / ".1.mp3.icloud").rename(self.lib / ".9.mp3.icloud")
        swapped = self.named(bp.OFFLOADED)
        self.assertEqual((len(swapped), len(swapped - three)), (2, 1))

    def test_each_watched_folder_at_fault_is_a_cause(self) -> None:
        for name in ("c", "d"):
            (self.root / name).mkdir()
        for name in ("l", "m"):
            (self.root / name).symlink_to(self.lib)
        shut = cli._make_tm_runner(
            excluded={str(self.root / "c"), str(self.root / "d")}
        )
        for topic, first, other, run in (
            (bp.FOLDERS, "a", "b", None),
            (bp.EXCLUDED, "c", "d", shut),
            (bp.LINKED, "l", "m", None),
        ):
            with self.subTest(topic=topic):
                self.watch(first)
                one = self.named(topic, run)
                self.watch(other)
                two = self.named(topic, run)
                self.assertEqual((len(one), len(two)), (1, 1))
                self.assertNotEqual(one, two)
                self.watch(first, other)
                self.assertEqual(self.named(topic, run), one | two)

    def test_a_folder_that_cannot_be_listed_is_a_cause(self) -> None:
        for name in ("e", "f"):
            (self.root / name).mkdir(mode=0)
            self.addCleanup((self.root / name).chmod, 0o700)
            (self.lib / name).mkdir(mode=0)
            self.addCleanup((self.lib / name).chmod, 0o700)
        self.assertEqual(len(self.named(bp.UNREADABLE)), 2)
        self.watch("e", "f")
        self.assertEqual(len(self.named(bp.SCAN)), 2)

    def test_missing_and_linked_folders_are_problems_of_their_own(self) -> None:
        (self.root / "l").symlink_to(self.lib)
        self.watch("l", "absent")
        self.check()
        made = self.status()
        self.assertEqual(
            [r["cause"].split(": ")[0] for r in made["reasons"]],
            [bp.LINKED, bp.FOLDERS],
        )
        self.assertEqual(made["unchecked"], sorted(bp.AFTER_FOLDERS))

    def test_no_name_is_recorded(self) -> None:
        self.offload(1)
        self.check()
        self.assertNotIn("0.mp3", self.status_path.read_text(encoding="utf-8"))

    def test_too_many_to_list_go_by_their_count(self) -> None:
        for count, listed in ((bp.MOST_CAUSES, True), (bp.MOST_CAUSES + 1, False)):
            with self.subTest(count=count):
                self.offload(count)
                self.check()
                (reason,) = self.status()["reasons"]
                self.assertEqual("causes" in reason, listed)
                self.assertEqual(
                    reason["cause"], f"offloaded: {count} offloaded file(s)"
                )

    def test_the_longest_record_can_be_read_back(self) -> None:
        causes = tuple(f"{number:016x}" for number in range(bp.MOST_CAUSES))
        problems = tuple(
            bp.Problem(bp.ATTENTION, "x" * 200, f"{topic}: x", causes)
            for topic in (bp.UNREADABLE, bp.OFFLOADED, bp.EXCLUDED)
        )
        made = sched.RecordedStatus("2026-12-13T07:30:00Z", 1, "invented", problems)
        sched.save_status(self.status_path, made)
        self.assertEqual(sched.load_status(self.status_path), made)


class PlainWordsTest(StatusCase):
    """The JSON's words, which a tray shows, never send anyone to a terminal."""

    def told(self, run: sched.Runner | None) -> tuple[str, str, str]:
        """The one reason's text and cause, and the text form's line."""
        made = self.status(run)
        (reason,) = made["reasons"]
        self.assertEqual(made["summary"], reason["text"])
        line = self.main("--mode", "status", run=run, now=cli._NOW)
        return reason["text"], reason["cause"], line

    def test_full_disk_access_is_granted_in_system_settings(self) -> None:
        self.check(
            cli._make_tm_runner(latest_rc=1, latest_stderr="requires Full Disk Access")
        )
        text, cause, line = self.told(None)
        self.assertEqual(text, bp.FULL_DISK_ACCESS_PLAIN)
        self.assertIn("System Settings", text)
        self.assertIn("Apple Music Toolbox Runner", text)
        self.assertEqual(cause, f"latest backup: {bp.FULL_DISK_ACCESS}")
        self.assertIn("--max-backup-age-days 0", line)

    def test_a_runner_to_reinstall_is_something_to_ask_for(self) -> None:
        self.check()
        for fault, plain in (
            ("the app's signer was never recorded; run runner.py install again", True),
            ("The Runner is not installed; run runner.py install", True),
            ("not in the runner's allowlist: x", False),
        ):
            with self.subTest(fault=fault):
                run = cli._make_tm_runner(runner_rc=1, runner_stderr=f"ERROR: {fault}")
                text, cause, line = self.told(run)
                self.assertNotIn("runner.py", text)
                self.assertEqual(
                    text.endswith("; reinstall the Runner from the Toolbox app"), plain
                )
                self.assertTrue(cause.endswith(fault))
                self.assertIn(fault, line)


class EveryProblemTest(StatusCase):
    """No problem hides another, and what was not looked at is named."""

    def test_a_runner_fault_leaves_the_last_checks_problems_told(self) -> None:
        self.offload(2)
        self.check()
        before = self.causes()
        made = self.status(self.mismatched)
        self.assertEqual(
            [r["cause"] for r in made["reasons"]],
            [
                "runner: runner check failed: runner locate failed (exit 1): "
                "not in the allowlist",
                *before,
            ],
        )
        self.assertEqual((made["exit_code"], made["unchecked"]), (1, []))

    def test_a_late_runner_drops_no_problem_and_is_unchecked(self) -> None:
        self.offload(2)
        self.check()
        before = self.causes()
        made = self.status(self.late)
        self.assertEqual(made["reasons"][0]["cause"], before[0])
        self.assertTrue(made["reasons"][1]["timed_out"])
        self.assertEqual((made["exit_code"], made["unchecked"]), (1, ["runner"]))

    def test_the_line_and_the_code_are_the_worst_problems(self) -> None:
        self.check(cli._make_tm_runner(fail_stage="destinationinfo"))
        text = self.main("--mode", "status", run=self.mismatched, now=cli._NOW)
        self.assertEqual(self.code, 2)
        self.assertTrue(text.startswith("cannot judge: Time Machine destination"))

    def test_an_overdue_check_is_told_beside_what_it_found(self) -> None:
        self.offload(2)
        self.check()
        before = self.causes()
        later = cli._NOW + 4 * _DAY
        made = self.status(now=later)
        self.assertEqual(made["exit_code"], 2)
        self.assertIn("4d old", made["summary"])
        self.assertEqual([r["cause"] for r in made["reasons"]][1:], before)
        # A day later it is the same overdue check.
        self.assertEqual(self.causes(later), self.causes(later + _DAY))

    def test_a_check_that_could_not_judge_still_tells_the_rest(self) -> None:
        self.offload(2)
        self.check(cli._make_tm_runner(fail_stage="isexcluded"))
        made = self.status()
        self.assertEqual(
            [r["cause"].split(":")[0] for r in made["reasons"]],
            ["excluded", "offloaded"],
        )
        self.assertEqual(made["unchecked"], ["excluded"])

    def test_a_missing_folder_leaves_everything_after_it_unchecked(self) -> None:
        sched.save_config(
            self.config_path, sched.ScheduleConfig((self.root / "absent",))
        )
        self.check()
        self.assertEqual(self.status()["unchecked"], sorted(bp.AFTER_FOLDERS))

    def test_two_folders_that_fail_alike_are_one_problem(self) -> None:
        other = self.root / "other"
        other.mkdir()
        sched.save_config(self.config_path, sched.ScheduleConfig((self.lib, other)))
        self.check(cli._make_tm_runner(fail_stage="isexcluded"))
        self.assertEqual(len(self.causes()), 1)

    def test_an_unreadable_record_or_config_leaves_the_rest_unchecked(self) -> None:
        made = self.status()
        self.assertTrue(made["reasons"][0]["cause"].startswith("schedule: status unav"))
        self.assertEqual(made["unchecked"], sorted(bp.RUN_TOPICS))
        os.unlink(self.config_path)
        made = self.status()
        self.assertTrue(made["reasons"][0]["cause"].startswith("config: config error"))
        self.assertEqual(
            made["unchecked"], sorted(("run", "runner", "schedule", *bp.RUN_TOPICS))
        )

    def test_a_healthy_job_says_so_in_its_own_words(self) -> None:
        self.check()
        made = self.status()
        self.assertEqual((made["exit_code"], made["reasons"]), (0, []))
        self.assertTrue(made["summary"].startswith("ok: 1 folder(s)"))


if __name__ == "__main__":
    unittest.main()
