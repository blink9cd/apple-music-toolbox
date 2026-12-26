"""scrob_refused: refused records moved out of the count, and back, with nothing deleted.

Every record here is invented, in a temporary data folder; the real one is never touched.
"""

from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if sys.platform == "win32":
    # POSIX only, as the scrobbler is; also lets the win32 type-check skip fcntl.flock.
    raise unittest.SkipTest("the scrobbler runs on macOS only")  # pragma: only-on win32

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import scrob_refused  # noqa: E402 - the subject, on sys.path once _scrob_fixtures is
import scrobbler  # noqa: E402 - on sys.path once _scrob_fixtures is imported

_FIRST = "1700000000-00000000-0000-4000-8000-000000000001-001.json"
_SECOND = "1700000100-00000000-0000-4000-8000-000000000002-001.json"


def _why(name: str) -> str:
    """The findings file's name beside the record `name`."""
    return name.removesuffix(".json") + ".why.json"


class RefusedCase(unittest.TestCase):
    """A temporary data folder with a refused folder in it."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.refused = Path(folder.name).resolve() / "refused"
        self.aside = self.refused.parent / "refused_set_aside"
        self.refused.mkdir()

    def put(self, name: str, text: str = "{}", *, folder: Path | None = None) -> None:
        """Write the record `name`, and its findings, into `folder`."""
        target = self.refused if folder is None else folder
        target.mkdir(exist_ok=True)
        (target / name).write_text(text, encoding="utf-8", newline="\n")
        (target / _why(name)).write_text(f"why {text}", encoding="utf-8", newline="\n")

    def set_aside(self, entry: str | None = None) -> scrob_refused.Moved:
        """Move `entry`, or every record, out of the refused folder."""
        return scrob_refused.move(self.refused, self.aside, entry)

    def names(self, folder: Path) -> list[str]:
        """What `folder` holds, sorted."""
        return sorted(child.name for child in folder.iterdir())


class MoveTest(RefusedCase):
    """Records and their findings move together, whole, and are never overwritten."""

    def test_one_record_and_its_findings_move(self) -> None:
        self.put(_FIRST)
        self.put(_SECOND)
        moved = self.set_aside(_FIRST)
        self.assertEqual((moved.moved, moved.failed), ((_FIRST,), ()))
        self.assertEqual(self.names(self.refused), sorted([_SECOND, _why(_SECOND)]))
        self.assertEqual(self.names(self.aside), sorted([_FIRST, _why(_FIRST)]))
        self.assertEqual(self.aside.stat().st_mode & 0o777, 0o700)

    def test_all_records_move_and_come_back(self) -> None:
        self.put(_FIRST, "one")
        self.put(_SECOND, "two")
        self.assertEqual(self.set_aside().moved, (_FIRST, _SECOND))
        self.assertEqual(self.names(self.refused), [])
        self.assertEqual(scrob_refused.move(self.aside, self.refused, None).failed, ())
        self.assertEqual((self.refused / _FIRST).read_text(encoding="utf-8"), "one")
        self.assertEqual(len(self.names(self.refused)), 4)
        self.assertEqual(self.names(self.aside), [])

    def test_a_name_clash_keeps_both_records_with_their_own_findings(self) -> None:
        self.put(_FIRST, "old", folder=self.aside)
        self.put(_FIRST, "new")
        moved = self.set_aside()
        self.assertEqual(moved.moved, (_FIRST,))
        second = _FIRST.removesuffix(".json") + "-2.json"
        self.assertEqual((self.aside / _FIRST).read_text(encoding="utf-8"), "old")
        self.assertEqual((self.aside / second).read_text(encoding="utf-8"), "new")
        self.assertEqual(
            (self.aside / _why(second)).read_text(encoding="utf-8"), "why new"
        )

    def test_a_left_over_findings_file_is_a_clash_too(self) -> None:
        self.aside.mkdir()
        (self.aside / _why(_FIRST)).write_text("old", encoding="utf-8", newline="\n")
        self.put(_FIRST, "new")
        self.set_aside()
        self.assertEqual((self.aside / _why(_FIRST)).read_text(encoding="utf-8"), "old")

    def test_a_record_without_findings_moves_alone(self) -> None:
        self.put(_FIRST)
        (self.refused / _why(_FIRST)).unlink()
        self.assertEqual(self.set_aside().moved, (_FIRST,))
        self.assertEqual(self.names(self.aside), [_FIRST])

    def test_a_link_the_app_counts_is_moved_itself_never_followed(self) -> None:
        outside = self.refused.parent / "outside.json"
        outside.write_text("kept", encoding="utf-8", newline="\n")
        (self.refused / _FIRST).symlink_to(outside)
        self.assertEqual(self.set_aside().moved, (_FIRST,))
        self.assertTrue((self.aside / _FIRST).is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), "kept")

    def test_folders_findings_and_hidden_files_are_not_records(self) -> None:
        (self.refused / "folder.json").mkdir()
        (self.refused / ".hidden.json").touch()
        (self.refused / _why(_FIRST)).touch()
        self.assertEqual(self.set_aside().moved, ())
        self.assertEqual(self.set_aside("folder.json").failed[0][1], "no such record")

    def test_a_record_already_gone_is_reported(self) -> None:
        self.assertEqual(self.set_aside(_FIRST).failed, ((_FIRST, "no such record"),))

    def test_an_absent_source_folder_holds_nothing(self) -> None:
        self.refused.rmdir()
        self.assertEqual(self.set_aside(), scrob_refused.Moved((), ()))
        self.assertEqual(self.set_aside(_FIRST).failed, ((_FIRST, "no such record"),))

    def test_a_name_that_is_not_a_records_is_refused(self) -> None:
        for name in (
            "",
            "../x.json",
            "a.txt",
            _why(_FIRST),
            ".a.json",
            "a\n.json",
            "a\x85.json",
        ):
            with self.subTest(name=name), self.assertRaises(scrob_refused.BadEntry):
                self.set_aside(name)

    def test_an_odd_name_the_app_counts_is_moved(self) -> None:
        for name in ("-x.json", "a\u00a0b.json"):
            with self.subTest(name=name):
                self.put(name)
                self.assertEqual(self.set_aside(name).moved, (name,))

    def test_a_linked_folder_is_refused(self) -> None:
        self.put(_FIRST)
        self.aside.symlink_to(self.refused.parent)
        with self.assertRaises(OSError):
            self.set_aside()
        self.assertTrue((self.refused / _FIRST).exists())

    def test_a_failed_rename_is_one_failure_and_the_rest_go_on(self) -> None:
        self.put(_FIRST)
        self.put(_SECOND)
        real = os.rename

        def rename(source: Path, target: Path) -> None:
            if source.name == _FIRST:
                raise PermissionError(13, "Permission denied")
            real(source, target)

        with mock.patch.object(scrob_refused.os, "rename", side_effect=rename):
            moved = self.set_aside()
        self.assertEqual(moved.moved, (_SECOND,))
        self.assertEqual(moved.failed, ((_FIRST, "Permission denied"),))
        self.assertTrue((self.refused / _why(_FIRST)).exists())

    def test_two_moves_wait_for_each_other_and_a_long_wait_gives_up(self) -> None:
        self.put(_FIRST)
        self.aside.mkdir()
        holder = os.open(self.aside, os.O_RDONLY)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_EX)
        waits: list[float] = []
        with self.assertRaises(scrob_refused.MoveInProgress):
            scrob_refused.move(self.refused, self.aside, None, sleep=waits.append)
        self.assertGreater(len(waits), 1)
        self.assertTrue((self.refused / _FIRST).exists())

        def release(_seconds: float) -> None:
            fcntl.flock(holder, fcntl.LOCK_UN)

        fcntl.flock(holder, fcntl.LOCK_EX)
        moved = scrob_refused.move(self.refused, self.aside, None, sleep=release)
        self.assertEqual(moved.moved, (_FIRST,))


class RejoinTest(RefusedCase):
    """Findings an interrupted move left behind join their record at the next move."""

    def interrupt(self, name: str) -> None:
        """Set `name` aside, stopped once the record has moved."""
        with (
            mock.patch.object(scrob_refused, "_findings_name", return_value="absent"),
            mock.patch.object(scrob_refused, "_rejoin"),
        ):
            self.set_aside(name)
        self.assertTrue((self.refused / _why(name)).exists())
        self.assertFalse((self.aside / _why(name)).exists())

    def test_the_next_move_either_way_rejoins_them(self) -> None:
        self.put(_FIRST, "one")
        self.interrupt(_FIRST)
        self.set_aside()
        self.assertEqual(self.names(self.aside), sorted([_FIRST, _why(_FIRST)]))
        self.assertEqual(self.names(self.refused), [])

        self.set_aside()
        self.assertEqual(scrob_refused.move(self.aside, self.refused, None).failed, ())
        self.interrupt(_FIRST)
        scrob_refused.move(self.aside, self.refused, None)
        self.assertEqual(self.names(self.refused), sorted([_FIRST, _why(_FIRST)]))
        self.assertEqual(self.names(self.aside), [])

    def test_they_join_the_record_that_was_given_a_number(self) -> None:
        self.put(_FIRST, "old", folder=self.aside)
        self.put(_FIRST, "new")
        moved = _FIRST.removesuffix(".json") + "-2.json"
        os.rename(self.refused / _FIRST, self.aside / moved)
        self.set_aside()
        text = (self.aside / _why(moved)).read_text(encoding="utf-8")
        self.assertEqual(text, "why new")

    def test_findings_whose_record_is_not_plain_stay_where_they_are(self) -> None:
        # No record anywhere: the app writes the findings first, and may be about to move it.
        (self.refused / _why(_FIRST)).touch()
        # Two records could own these.
        self.aside.mkdir()
        (self.refused / _why(_SECOND)).touch()
        for suffix in (".json", "-2.json"):
            (self.aside / (_SECOND.removesuffix(".json") + suffix)).touch()
        before = self.names(self.refused)
        self.set_aside()
        self.assertEqual(self.names(self.refused), before)

    def test_findings_that_cannot_be_moved_stop_nothing(self) -> None:
        self.put(_FIRST)
        self.interrupt(_FIRST)
        self.put(_SECOND)
        real = os.rename

        def rename(source: Path, target: Path) -> None:
            if source.name == _why(_FIRST):
                raise PermissionError(13, "Permission denied")
            real(source, target)

        with mock.patch.object(scrob_refused.os, "rename", side_effect=rename):
            self.assertEqual(self.set_aside().moved, (_SECOND,))
        self.assertTrue((self.refused / _why(_FIRST)).exists())


class RefusalsTest(RefusedCase):
    """When each play was refused, which tells one refusal from the next."""

    def test_they_are_the_times_of_the_findings_newest_first(self) -> None:
        self.put(_FIRST)
        self.put(_SECOND)
        os.utime(self.refused / _why(_FIRST), ns=(5, 5))
        os.utime(self.refused / _why(_SECOND), ns=(9, 9))
        folders = (self.refused, self.aside)
        self.assertEqual(scrob_refused.refusals(*folders), ((9, 5), True))
        # Setting a play aside is no new refusal, the newest one included.
        for name in (_FIRST, _SECOND):
            self.set_aside(name)
            self.assertEqual(scrob_refused.refusals(*folders), ((9, 5), True))

    def test_there_are_none_with_no_findings_or_no_folder(self) -> None:
        absent = self.refused / "absent"
        self.assertEqual(scrob_refused.refusals(self.refused, absent), ((), True))

    def test_a_folder_that_cannot_be_listed_leaves_some_out(self) -> None:
        self.put(_FIRST)
        os.utime(self.refused / _why(_FIRST), ns=(5, 5))
        self.aside.mkdir(mode=0)
        self.addCleanup(self.aside.chmod, 0o700)
        self.assertEqual(
            scrob_refused.refusals(self.aside, self.refused), ((5,), False)
        )

    def test_only_the_newest_are_listed(self) -> None:
        self.refused.mkdir(exist_ok=True)
        most = scrob_refused.MOST_REFUSALS
        for number in range(1, most + 2):
            findings = self.refused / _why(f"{number}.json")
            findings.touch()
            os.utime(findings, ns=(number, number))
        times, whole = scrob_refused.refusals(self.refused)
        self.assertEqual((len(times), times[0], times[-1]), (most, most + 1, 2))
        self.assertTrue(whole)


class RetryTest(RefusedCase):
    """`retry` moves regular refused records into `queue/` under lock, never overwriting."""

    def setUp(self) -> None:
        super().setUp()
        self.queue = self.refused.parent / "queue"

    def test_retry_moves_record_drops_sidecar_and_never_moves_findings(self) -> None:
        self.put(_FIRST, "one")
        self.put(_SECOND, "two")
        done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual((done.moved, done.failed), ((_FIRST,), ()))
        self.assertEqual(self.names(self.queue), [_FIRST])
        self.assertEqual((self.queue / _FIRST).read_text(encoding="utf-8"), "one")
        self.assertEqual(self.names(self.refused), sorted([_SECOND, _why(_SECOND)]))

    def test_retry_all_without_sidecar_and_with_name_clash_keeps_both(self) -> None:
        self.queue.mkdir()
        (self.queue / _FIRST).write_text("queued", encoding="utf-8", newline="\n")
        self.put(_FIRST, "retried")
        (self.refused / _why(_FIRST)).unlink()
        done = scrob_refused.retry(self.refused, self.queue, None)
        self.assertEqual((done.moved, done.failed), ((_FIRST,), ()))
        second = _FIRST.removesuffix(".json") + "-2.json"
        self.assertEqual((self.queue / _FIRST).read_text(encoding="utf-8"), "queued")
        self.assertEqual((self.queue / second).read_text(encoding="utf-8"), "retried")

    def test_retry_refuses_symlink_entry_and_symlink_queue_and_keeps_symlink_sidecar(
        self,
    ) -> None:
        outside = self.refused.parent / "outside.json"
        outside.write_text("secret", encoding="utf-8", newline="\n")
        (self.refused / _FIRST).symlink_to(outside)
        done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, ())
        self.assertEqual(done.failed, ((_FIRST, "entry is a symbolic link"),))
        self.assertEqual(self.names(self.queue), [])

        (self.refused / _SECOND).write_text("ok", encoding="utf-8", newline="\n")
        (self.refused / _why(_SECOND)).symlink_to(outside)
        done2 = scrob_refused.retry(self.refused, self.queue, _SECOND)
        self.assertEqual((done2.moved, done2.failed), ((_SECOND,), ()))
        self.assertTrue((self.refused / _why(_SECOND)).is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), "secret")

        link_queue = self.refused.parent / "link_queue"
        link_queue.symlink_to(self.refused.parent)
        with self.assertRaises(OSError):
            scrob_refused.retry(self.refused, link_queue, None)

    def test_retry_reports_link_oserror_and_continues_other_records(self) -> None:
        self.put(_FIRST)
        self.put(_SECOND)
        real_link = os.link

        def fail_first(src: Path, dst: Path, *, follow_symlinks: bool = True) -> None:
            if src.name == _FIRST:
                raise FileExistsError(17, "File exists")
            real_link(src, dst, follow_symlinks=follow_symlinks)

        with mock.patch.object(scrob_refused.os, "link", side_effect=fail_first):
            done = scrob_refused.retry(self.refused, self.queue, None)
        self.assertEqual(done.moved, (_SECOND,))
        self.assertEqual(done.failed, ((_FIRST, "File exists"),))
        self.assertTrue((self.refused / _FIRST).exists())
        self.assertTrue((self.refused / _why(_FIRST)).exists())

    def test_retry_refuses_non_regular_file_and_lstat_oserror(self) -> None:
        os.mkfifo(self.refused / _FIRST)
        self.put(_SECOND, "ok")
        done = scrob_refused.retry(self.refused, self.queue, None)
        self.assertEqual(done.moved, (_SECOND,))
        self.assertEqual(done.failed, ((_FIRST, "entry is not a regular file"),))
        self.assertEqual(self.names(self.queue), [_SECOND])

        (self.refused / _FIRST).unlink()
        self.put(_FIRST, "a")
        real_lstat = os.lstat

        def fail_lstat(path: Path) -> os.stat_result:
            if Path(path).name == _FIRST:
                raise PermissionError(13, "Permission denied")
            return real_lstat(path)

        with mock.patch.object(scrob_refused.os, "lstat", side_effect=fail_lstat):
            done2 = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done2.moved, ())
        self.assertEqual(done2.failed, ((_FIRST, "Permission denied"),))
        self.assertTrue((self.refused / _FIRST).exists())

    def test_retry_unlink_failure_names_kept_and_keeps_queued_copy(self) -> None:
        self.queue.mkdir()
        (self.queue / _FIRST).write_text("existing", encoding="utf-8", newline="\n")
        self.put(_FIRST, "retried")
        kept = _FIRST.removesuffix(".json") + "-2.json"
        real_unlink = os.unlink

        def fail_unlink(path: Path) -> None:
            if Path(path) == self.refused / _FIRST:
                raise PermissionError(13, "Permission denied")
            real_unlink(path)

        with mock.patch.object(scrob_refused.os, "unlink", side_effect=fail_unlink):
            done = scrob_refused.retry(self.refused, self.queue, _FIRST)
        self.assertEqual(done.moved, ())
        self.assertEqual(len(done.failed), 1)
        self.assertEqual(done.failed[0][0], _FIRST)
        self.assertIn(kept, done.failed[0][1])
        self.assertIn("Permission denied", done.failed[0][1])
        self.assertEqual((self.queue / kept).read_text(encoding="utf-8"), "retried")
        self.assertTrue((self.refused / _FIRST).exists())
        self.assertTrue((self.refused / _why(_FIRST)).exists())


class CommandTest(unittest.TestCase):
    """`set-aside`, `put-back`, and `retry`, through the entry point."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.paths.refused_dir.mkdir(parents=True)
        (self.kit.paths.refused_dir / _FIRST).write_text(
            "{}", encoding="utf-8", newline="\n"
        )

    def run_cli(self, *argv: str) -> tuple[int, dict[str, object]]:
        """The exit code and the JSON object one command prints."""
        self.kit.out.seek(0)
        self.kit.out.truncate()
        code = scrobbler.main(argv, host=self.kit.host)
        text = self.kit.out.getvalue()
        return code, json.loads(text) if text else {}

    def test_set_aside_and_put_back_say_what_moved(self) -> None:
        code, made = self.run_cli("set-aside", "--entry", _FIRST)
        self.assertEqual(code, 0)
        self.assertEqual(made, {"moved": [_FIRST], "failed": [], "set_aside_count": 1})
        self.assertTrue((self.kit.paths.set_aside_dir / _FIRST).exists())
        code, made = self.run_cli("put-back", "--all")
        self.assertEqual(
            (code, made), (0, {"moved": [_FIRST], "failed": [], "set_aside_count": 0})
        )
        self.assertTrue((self.kit.paths.refused_dir / _FIRST).exists())

    def test_with_no_folders_at_all_nothing_moves(self) -> None:
        (self.kit.paths.refused_dir / _FIRST).unlink()
        self.kit.paths.refused_dir.rmdir()
        code, made = self.run_cli("set-aside", "--all")
        self.assertEqual(
            (code, made), (0, {"moved": [], "failed": [], "set_aside_count": 0})
        )

    def test_an_entry_that_starts_with_a_dash_is_taken_after_an_equals_sign(
        self,
    ) -> None:
        (self.kit.paths.refused_dir / "-x.json").touch()
        self.assertEqual(self.run_cli("set-aside", "--entry=-x.json")[0], 0)

    def test_a_failure_exits_1_and_names_the_record(self) -> None:
        code, made = self.run_cli("set-aside", "--entry", _SECOND)
        self.assertEqual(code, 1)
        self.assertEqual(
            made["failed"], [{"filename": _SECOND, "error": "no such record"}]
        )

    def test_a_bad_name_exits_2_and_a_held_lock_75(self) -> None:
        self.assertEqual(self.run_cli("set-aside", "--entry", "../x.json")[0], 2)
        with mock.patch.object(
            scrob_refused, "move", side_effect=scrob_refused.MoveInProgress("busy")
        ):
            self.assertEqual(self.run_cli("set-aside", "--all")[0], 75)

    def test_retry_cli_moves_record_to_queue_and_reports_failures(self) -> None:
        code, made = self.run_cli("retry", "--entry", _FIRST)
        self.assertEqual((code, made), (0, {"retried": [_FIRST], "failed": []}))
        self.assertTrue((self.kit.paths.queue_dir / _FIRST).exists())
        code, made = self.run_cli("retry", "--entry", _SECOND)
        self.assertEqual(code, 1)
        self.assertEqual(
            made,
            {
                "retried": [],
                "failed": [{"filename": _SECOND, "error": "no such record"}],
            },
        )
        self.assertEqual(self.run_cli("retry", "--entry", "../x.json")[0], 2)
        with mock.patch.object(
            scrob_refused, "retry", side_effect=scrob_refused.MoveInProgress("busy")
        ):
            self.assertEqual(self.run_cli("retry", "--all")[0], 75)


if __name__ == "__main__":  # pragma: no cover - the suite's direct entry point
    unittest.main()
