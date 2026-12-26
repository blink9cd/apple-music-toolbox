"""What names each reason's failure: the same while it lasts, another for the next one.

The Apple Music Toolbox tray acknowledges a reason by its cause, so one that held an age
would come back by itself, and one that said too little would hide the next failure.
"""

from __future__ import annotations

import os
import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_refused  # noqa: E402 - on sys.path once _scrob_fixtures is imported
import scrob_status  # noqa: E402 - the subject, on sys.path once _scrob_fixtures is
import scrob_status_json  # noqa: E402 - on sys.path once _scrob_fixtures is imported


class StatusCase(unittest.TestCase):
    """An installed app whose status file each test words."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.install_app()
        self.start = self.kit.clock.wall
        self.folder = self.kit.paths.refused_dir

    def document(self) -> dict[str, object]:
        """What `status --json` prints for the files as they are."""
        report = scrob_status.gather_status(self.kit.host, self.kit.layout)
        return scrob_status_json.report_json(report)

    def unchecked(self, **fields: object) -> list[object]:
        """The topics left unchecked with `fields` in the status file."""
        self.kit.write_status(**fields)
        topics = self.document()["unchecked"]
        assert isinstance(topics, list)
        return topics

    def reasons(self) -> list[dict[str, object]]:
        """The reasons `status --json` gives for the files as they are."""
        reasons = self.document()["reasons"]
        assert isinstance(reasons, list)
        return reasons


class CauseTest(StatusCase):
    """Each moving reason of `status --json`, read twice."""

    def refuse_at(self, *times: int) -> None:
        """One refused play for each of `times`, its findings written then."""
        self.kit.refuse(len(times))
        for number, when in enumerate(times):
            os.utime(self.folder / f"170000000{number}.why.json", ns=(when, when))

    def reason(self, later: float = 0, **fields: object) -> dict[str, object]:
        """The one reason given `later` seconds after the start, the app still beating."""
        self.kit.clock.wall = self.start + later
        self.kit.write_status(**{"heartbeat_at": self.kit.clock.wall, **fields})
        (only,) = self.reasons()
        return only

    def assert_moves_but_stays(self, name: str, value: float, text: str) -> None:
        """The reason for `name` at `value` rewords itself with time, and its cause does not.

        A later value is another failure, with another cause.
        """
        first = self.reason(**{name: value})
        second = self.reason(600, **{name: value})
        self.assertIn(text, str(first["text"]))
        self.assertNotEqual(first["text"], second["text"])
        self.assertEqual(first["cause"], second["cause"])
        self.assertNotEqual(
            first["cause"], self.reason(600, **{name: value + 60})["cause"]
        )

    def test_a_stopped_heartbeat(self) -> None:
        self.assert_moves_but_stays("heartbeat_at", self.start - 200, "heartbeat is")

    def test_music_not_answering(self) -> None:
        self.assert_moves_but_stays(
            "automation_asked_at", self.start - 100, "Music has not answered"
        )

    def test_a_queue_that_is_stuck(self) -> None:
        self.assert_moves_but_stays(
            "oldest_queued_at", self.start - 7200, "the oldest queued play"
        )
        # The last send error is in the words, and moves: the app forgets it at a restart,
        # and the next try may fail another way.
        stuck = self.start - 7200
        causes = {
            self.reason(oldest_queued_at=stuck, last_send_error=error)["cause"]
            for error in ("store unreachable", "store answered 500", None)
        }
        self.assertEqual(len(causes), 1)

    def test_refused_plays_are_counted_in_their_folder(self) -> None:
        for count, words in ((1, "1 play the store"), (2, "2 plays the store")):
            self.kit.refuse(count)
            self.assertIn(words, str(self.reason(refused_count=count)["text"]))
        # The app counts at its heartbeat, so its count outlives a play set aside.
        scrob_refused.move(self.folder, self.kit.paths.set_aside_dir, None)
        self.kit.write_status(refused_count=2)
        self.assertEqual(self.reasons(), [])

    def test_refused_plays(self) -> None:
        self.refuse_at(5, 9)
        two = self.reason(refused_count=2)
        self.assertIn("2 plays the store refused", str(two["text"]))
        self.assertEqual(two["cause"], self.reason(600, refused_count=1)["cause"])
        os.utime(self.folder / "1700000000.why.json", ns=(12, 12))
        self.assertNotEqual(two["cause"], self.reason(refused_count=2)["cause"])

    def test_setting_the_newest_refused_play_aside_is_no_new_refusal(self) -> None:
        self.refuse_at(5, 9)
        two = self.reason(refused_count=2)
        scrob_refused.move(self.folder, self.kit.paths.set_aside_dir, "1700000001.json")
        one = self.reason(refused_count=2)
        self.assertIn("1 play the store refused", str(one["text"]))
        self.assertEqual(two["cause"], one["cause"])

    def causes(self, count: int) -> set[object]:
        """What names each refusal of the one reason, with `count` plays refused."""
        listed = self.reason(refused_count=count)["causes"]
        assert isinstance(listed, list)
        return set(listed)

    def test_each_refusal_is_a_cause(self) -> None:
        self.refuse_at(5, 9)
        self.assertEqual(self.causes(2), {"5", "9"})
        # Set aside, it was refused all the same, and is no new refusal when put back.
        scrob_refused.move(self.folder, self.kit.paths.set_aside_dir, "1700000001.json")
        self.assertEqual(self.causes(1), {"5", "9"})
        # One retried or deleted goes, and one refused anew comes.
        (self.kit.paths.set_aside_dir / "1700000001.why.json").unlink()
        self.assertEqual(self.causes(1), {"5"})
        self.refuse_at(5, 12)
        self.assertEqual(self.causes(2), {"5", "12"})

    def test_plays_set_aside_that_cannot_be_listed_leave_refusals_unchecked(
        self,
    ) -> None:
        self.refuse_at(5)
        self.kit.paths.set_aside_dir.mkdir(mode=0)
        self.addCleanup(self.kit.paths.set_aside_dir.chmod, 0o700)
        self.assertEqual(self.causes(1), {"5"})
        self.assertIn("refused", self.unchecked(refused_count=1))

    def test_refused_plays_with_no_findings_go_by_their_count(self) -> None:
        causes = []
        for count in (1, 2):
            self.kit.refuse(count)
            for findings in self.folder.glob("*.why.json"):
                findings.unlink()
            told = self.reason(refused_count=count)
            self.assertNotIn("causes", told)
            causes.append(told["cause"])
        self.assertNotEqual(causes[0], causes[1])

    def test_a_refused_folder_that_cannot_be_listed_leaves_refusals_unchecked(
        self,
    ) -> None:
        self.kit.refuse(1)
        self.folder.chmod(0)
        self.addCleanup(self.folder.chmod, 0o700)
        self.assertIn("the store refused", str(self.reason(refused_count=1)["text"]))
        self.assertIn("refused", self.unchecked(refused_count=1))

    def test_a_reason_that_never_moves_is_named_by_its_topic(self) -> None:
        self.assertEqual(
            self.reason(automation_denied=True)["cause"], "automation: denied"
        )
        self.assertEqual(
            self.reason(last_send_error="token refused")["cause"], "send: token refused"
        )

    def test_every_cause_starts_with_a_topic(self) -> None:
        now = self.start
        self.kit.refuse(1)
        self.kit.launchd.loaded.clear()
        self.kit.write_status(
            heartbeat_at=now,
            automation_denied=True,
            automation_asked_at=now - 100,
            refused_count=1,
            last_send_error="token refused",
            oldest_queued_at=now - 7200,
        )
        topics = {str(r["cause"]).split(":")[0] for r in self.reasons()}
        self.assertEqual(
            topics, {"agent", "automation", "music", "refused", "send", "queue"}
        )


class UncheckedTest(StatusCase):
    """What an answer could not look at, so a silence about it is no recovery."""

    def test_a_fresh_start_has_tried_no_send_and_asked_music_nothing(self) -> None:
        self.assertEqual(self.unchecked(playing=False), ["automation", "send"])

    def test_only_a_send_that_succeeded_checks_sending(self) -> None:
        sent = self.start - 50
        self.assertEqual(self.unchecked(last_sent_at=sent), [])
        for error in ("store unreachable", "store answered 500", "token refused"):
            with self.subTest(error=error):
                told = self.unchecked(last_sent_at=sent, last_send_error=error)
                self.assertEqual(told, ["send"])

    def test_only_a_grant_checks_automation(self) -> None:
        sent = self.start - 50
        # The app reads Music every second while it plays, and asks first when not granted.
        self.assertEqual(self.unchecked(last_sent_at=sent, playing=True), [])
        self.assertEqual(
            self.unchecked(last_sent_at=sent, automation_asked_at=self.start),
            ["automation"],
        )
        self.assertEqual(
            self.unchecked(last_sent_at=sent, automation_denied=True), ["automation"]
        )

    def test_a_stopped_app_says_nothing_of_a_request_still_open(self) -> None:
        old = self.start - 500
        told = self.unchecked(
            last_sent_at=old, heartbeat_at=old, automation_asked_at=old
        )
        self.assertEqual(told, ["automation", "music"])

    def test_an_unreadable_status_file_checks_nothing_it_would_have_said(self) -> None:
        self.kit.paths.status_file.parent.mkdir(parents=True)
        self.kit.paths.status_file.write_text("{", encoding="utf-8", newline="\n")
        self.assertEqual(
            self.document()["unchecked"],
            ["automation", "heartbeat", "music", "queue", "refused", "send"],
        )

    def test_the_reason_for_an_unreadable_status_file_is_partial(self) -> None:
        # The Listensmith Monitor reads this mark, and keeps an acknowledged refusal by it.
        self.kit.refuse(1)
        self.kit.write_status(refused_count=1)
        (refused,) = self.reasons()
        self.assertNotIn("partial", refused)
        self.kit.paths.status_file.write_text("{", encoding="utf-8", newline="\n")
        (unreadable,) = self.reasons()
        self.assertIn("status file", str(unreadable["text"]))
        self.assertIs(unreadable["partial"], True)
        self.kit.paths.status_file.unlink()
        self.assertIs(self.reasons()[0]["partial"], True)

    def test_a_check_that_gave_no_answer_is_named(self) -> None:
        self.kit.write_status(last_sent_at=self.start)
        self.kit.launchd.unknown.add(self.kit.layout.launchd_label)
        self.kit.tools.missing.add("codesign")
        self.assertEqual(self.document()["unchecked"], ["agent", "app"])


class PlainTest(StatusCase):
    """The JSON's readers are apps, which never send anyone to a terminal."""

    def test_an_earlier_copy_is_told_without_a_command(self) -> None:
        self.kit.write_status(last_sent_at=self.start)
        contents = self.kit.paths.legacy_bundle / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": self.kit.layout.bundle_id})
        )
        # An agent that names the installed app, so nothing holds the earlier copy.
        program = str(self.kit.paths.app_bundle / "Contents" / "MacOS" / "scrobbler")
        self.kit.paths.launch_agent_plist.write_bytes(
            plistlib.dumps({"ProgramArguments": [program]})
        )
        report = scrob_status.gather_status(self.kit.host, self.kit.layout)
        self.assertIn("run install again", "\n".join(scrob_status.format_lines(report)))
        made = scrob_status_json.report_json(report)
        (reason,) = self.reasons()
        self.assertIn("an earlier copy", str(reason["text"]))
        self.assertIn("Toolbox app", str(reason["text"]))
        self.assertNotIn("Claude", str(reason["text"]))
        self.assertEqual(made["summary"], reason["text"])
        self.assertNotIn("run install", str(made))


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
