"""Regression tests for menubar hardening (lstat/is_link_like, ConfigError, future age, duplicate job IDs)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_config
import amt_snapshots
import amt_status_html
import atomic_write


class MenubarHardeningTest(unittest.TestCase):
    def test_is_real_file_dir_and_link_like_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = root / "a.txt"
            f.write_text("hi", encoding="utf-8", newline="\n")
            self.assertTrue(amt_config.is_real_file(f))
            self.assertFalse(amt_config.is_real_dir(f))
            self.assertTrue(amt_config.is_real_dir(root))
            self.assertFalse(amt_config.is_real_file(root))
            self.assertFalse(amt_config.is_real_file(root / "missing"))
            self.assertFalse(amt_config.is_real_dir(root / "missing"))
            self.assertFalse(amt_config.is_link_like_path(root / "missing"))
            self.assertFalse(amt_config.is_link_like_path(f))

            fake_link = mock.Mock(st_mode=0o120777, st_file_attributes=0)
            with mock.patch.object(Path, "lstat", return_value=fake_link):
                self.assertFalse(amt_config.is_real_file(f))
                self.assertFalse(amt_config.is_real_dir(root))
                self.assertTrue(amt_config.is_link_like_path(f))

    def test_set_config_wraps_replace_text_oserror_in_config_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            payload = {"hour": 7, "minute": 15, "max_age_days": 3}
            with mock.patch.object(
                atomic_write, "replace_text", side_effect=OSError("disk full")
            ):
                with self.assertRaisesRegex(amt_config.ConfigError, "cannot write"):
                    amt_config.set_config(home, "play_count_baseline", payload)

    def test_scan_curation_snapshots_clamps_future_age_to_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            snap = out_dir / "music-curation-2026-12-31.json"
            snap.write_text(
                '{"exported_at": "2026-12-31T00:00:00Z"}\n',
                encoding="utf-8",
                newline="\n",
            )
            info, _ = amt_snapshots.scan_curation_snapshots(
                out_dir, datetime(2026, 12, 29, tzinfo=timezone.utc)
            )
            self.assertEqual(info["latest_age_days"], 0)

    def test_render_html_deduplicates_duplicate_job_ids(self) -> None:
        state = {
            "generated_at": "2026-12-29T00:00:00Z",
            "runner": {"verdict": "healthy", "summary": "ok"},
            "jobs": [
                {
                    "id": "backup_check",
                    "title": "Backup First",
                    "verdict": "healthy",
                    "installed": True,
                },
                {
                    "id": "backup_check",
                    "title": "Backup Duplicate",
                    "verdict": "attention",
                    "installed": True,
                },
                {
                    "title": "Nameless Job",
                    "verdict": "healthy",
                    "installed": True,
                },
            ],
        }
        html = amt_status_html.render_html(state)
        self.assertIn("Backup First", html)
        self.assertNotIn("Backup Duplicate", html)
        self.assertIn("Nameless Job", html)

    def test_collect_ignores_symlinked_runner_app_and_sibling_plist(self) -> None:
        import amt_answers
        import amt_collect

        kit = fx.make_kit(self)
        app_path = kit.home.joinpath(*amt_collect.RUNNER_APP_REL)
        app_path.mkdir(parents=True, exist_ok=True)
        label = kit.layout.extras["backup_label"]
        plist_path = kit.layout.paths(kit.home).launch_agents_dir / f"{label}.plist"
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        plist_path.write_text("<plist/>\n", encoding="utf-8", newline="\n")

        fake_link = mock.Mock(st_mode=0o120777, st_file_attributes=0)
        last = amt_answers.LastState(None, amt_collect.STATE_FORMAT)
        now = datetime(2026, 12, 29, tzinfo=timezone.utc)
        with mock.patch.object(Path, "lstat", return_value=fake_link):
            runner = amt_collect._collect_runner(
                kit.host,
                python=str(kit.python),
                toolbox_root=kit.host.script.parents[1],
                now=now,
                last=last,
            )
            sibling = amt_collect._probe_sibling(
                kit.host,
                kit.layout,
                python=str(kit.python),
                toolbox_root=kit.host.script.parents[1],
                last=last,
                meta=("backup_check", "Backup Check", "daily"),
                label_key="backup_label",
            )
        self.assertFalse(runner["installed"])
        self.assertIsNone(sibling)
