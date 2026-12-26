"""Unit tests for `amt_config`: guided read/validate/atomic write for job configs.

Entry point assumptions: imported by `test_menubar.py` or run directly; uses a temporary
home folder and never touches the user's real Application Support directory.
"""

from __future__ import annotations

import errno
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _amt_fixtures  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_config


class BackupConfigTest(unittest.TestCase):
    """`get_config` and `set_config` for `backup_check`."""

    def test_get_returns_defaults_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = amt_config.get_config(Path(tmp), "backup_check")
            self.assertEqual(result["target"], "backup_check")
            self.assertFalse(result["exists"])
            cfg = result["config"]
            assert isinstance(cfg, dict)
            self.assertEqual(cfg["paths"], [])
            self.assertEqual(cfg["hour"], 7)
            self.assertEqual(cfg["minute"], 30)

    def test_set_and_get_round_trips_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            music_a = home / "Music"
            music_b = home / "Archive"
            music_a.mkdir()
            music_b.mkdir()
            payload = {
                "paths": [str(music_a), str(music_b)],
                "max_backup_age_days": 14,
                "max_status_age_days": 3,
                "hour": 8,
                "minute": 15,
            }
            saved = amt_config.set_config(home, "backup_check", payload)
            self.assertTrue(saved["saved"])
            loaded = amt_config.get_config(home, "backup_check")
            self.assertTrue(loaded["exists"])
            self.assertEqual(loaded["config"], payload)
            if sys.platform != "win32":
                mode = Path(str(loaded["path"])).stat().st_mode & 0o777
                self.assertEqual(mode, 0o600)

    def test_set_rejects_missing_and_symlink_backup_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            real = home / "real_music"
            real.mkdir()
            link = home / "link_music"
            link.symlink_to(real, target_is_directory=True)
            not_a_dir = home / "file.txt"
            not_a_dir.write_text("x", encoding="utf-8", newline="\n")
            for bad_path in (str(home / "missing"), str(link), str(not_a_dir)):
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(
                        home,
                        "backup_check",
                        {
                            "paths": [bad_path],
                            "max_backup_age_days": 7,
                            "max_status_age_days": 2,
                            "hour": 7,
                            "minute": 30,
                        },
                    )

    def test_set_rejects_invalid_backup_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            base: dict[str, object] = {
                "paths": ["/Volumes/Music"],
                "max_backup_age_days": 7,
                "max_status_age_days": 2,
                "hour": 7,
                "minute": 30,
            }
            bad_cases: list[dict[str, object]] = [
                {**base, "paths": []},
                {**base, "paths": "not-a-list"},
                {**base, "paths": ["relative/path"]},
                {**base, "paths": ["-dash"]},
                {**base, "paths": ["/bad\npath"]},
                {**base, "max_backup_age_days": -1},
                {**base, "max_backup_age_days": True},
                {**base, "max_status_age_days": 0},
                {**base, "hour": 24},
                {**base, "minute": 60},
            ]
            for case in bad_cases:
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(home, "backup_check", case)


class CurationConfigTest(unittest.TestCase):
    """`get_config` and `set_config` for `curation_export`."""

    def test_get_returns_defaults_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = amt_config.get_config(Path(tmp), "curation_export")
            self.assertEqual(result["target"], "curation_export")
            self.assertFalse(result["exists"])
            cfg = result["config"]
            assert isinstance(cfg, dict)
            self.assertEqual(cfg["output_dir"], "")
            self.assertEqual(cfg["keep"], 30)
            self.assertEqual(cfg["max_age_days"], 7)

    def test_set_and_get_round_trips_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            out_dir = home / "music-curation"
            out_dir.mkdir()
            payload = {
                "output_dir": str(out_dir),
                "keep": 45,
                "max_age_days": 5,
                "hour": 6,
                "minute": 45,
            }
            saved = amt_config.set_config(home, "curation_export", payload)
            self.assertTrue(saved["saved"])
            loaded = amt_config.get_config(home, "curation_export")
            self.assertTrue(loaded["exists"])
            self.assertEqual(loaded["config"], payload)

    def test_set_rejects_missing_symlink_and_git_curation_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            real = home / "real_out"
            real.mkdir()
            link = home / "link_out"
            link.symlink_to(real, target_is_directory=True)
            repo = home / "repo"
            (repo / ".git").mkdir(parents=True)
            repo_out = repo / "out"
            repo_out.mkdir()
            for bad_dir in (str(home / "absent"), str(link), str(repo_out)):
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(
                        home,
                        "curation_export",
                        {
                            "output_dir": bad_dir,
                            "keep": 30,
                            "max_age_days": 7,
                            "hour": 7,
                            "minute": 0,
                        },
                    )

    def test_set_rejects_invalid_curation_fields_and_unknown_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            base: dict[str, object] = {
                "output_dir": "/Volumes/Backups/music-curation",
                "keep": 30,
                "max_age_days": 7,
                "hour": 7,
                "minute": 0,
            }
            bad_cases: list[dict[str, object]] = [
                {**base, "output_dir": ""},
                {**base, "output_dir": "relative/dir"},
                {**base, "output_dir": "/bad\x00dir"},
                {**base, "keep": -1},
                {**base, "max_age_days": 0},
                {**base, "hour": -1},
                {**base, "minute": 99},
            ]
            for case in bad_cases:
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(home, "curation_export", case)
            with self.assertRaises(amt_config.ConfigError):
                amt_config.get_config(home, "unknown")
            with self.assertRaises(amt_config.ConfigError):
                amt_config.set_config(home, "unknown", base)

    def test_get_raises_on_corrupt_existing_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cfg_path = amt_config.config_path(home, "curation_export")
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text("{corrupt", encoding="utf-8", newline="\n")
            with self.assertRaises(amt_config.ConfigError):
                amt_config.get_config(home, "curation_export")
            cfg_path.write_text(
                json.dumps(["not-a-dict"]), encoding="utf-8", newline="\n"
            )
            with self.assertRaises(amt_config.ConfigError):
                amt_config.get_config(home, "curation_export")

    def test_get_handles_recursion_error_and_set_refuses_symlink_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cfg_path = amt_config.config_path(home, "curation_export")
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text("{}", encoding="utf-8", newline="\n")
            with (
                mock.patch.object(
                    amt_config.json, "loads", side_effect=RecursionError("deep")
                ),
                self.assertRaises(amt_config.ConfigError),
            ):
                amt_config.get_config(home, "curation_export")
            real = home / "real"
            real.mkdir()
            backup_cfg = amt_config.config_path(home, "backup_check")
            backup_cfg.parent.parent.mkdir(parents=True, exist_ok=True)
            backup_cfg.parent.symlink_to(real, target_is_directory=True)
            with self.assertRaises(amt_config.ConfigError):
                amt_config.set_config(
                    home,
                    "backup_check",
                    {
                        "paths": [str(real)],
                        "max_backup_age_days": 7,
                        "max_status_age_days": 2,
                        "hour": 8,
                        "minute": 0,
                    },
                )

    @unittest.skipUnless(sys.platform == "win32", "Windows ancestor walk check only")
    def test_ensure_private_dir_refuses_link_ancestor_and_normalizes_mkdir(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            link_parent = root / "link_parent"
            nested = link_parent / "child"
            fake_link_stat = os.stat_result((0o120777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
            real_lstat = Path.lstat

            def link_ancestor_lstat(path_self: Path) -> os.stat_result:
                if path_self == link_parent:
                    return fake_link_stat
                return real_lstat(path_self)

            with (
                mock.patch.object(Path, "lstat", link_ancestor_lstat),
                self.assertRaises(OSError) as cm,
            ):
                amt_config._ensure_private_dir(nested)
            self.assertEqual(cm.exception.errno, errno.ELOOP)

            raw = root / "link" / ".." / "out"
            expected = Path(os.path.abspath(raw))
            seen: list[Path] = []
            real_mkdir = Path.mkdir

            def record_mkdir(
                path_self: Path,
                mode: int = 0o777,
                parents: bool = False,
                exist_ok: bool = False,
            ) -> None:
                seen.append(path_self)
                real_mkdir(path_self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", record_mkdir):
                amt_config._ensure_private_dir(raw)
            self.assertEqual(seen, [expected])


class BaselineConfigTest(unittest.TestCase):
    """`get_config` and `set_config` for `play_count_baseline`."""

    def test_get_returns_defaults_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = amt_config.get_config(Path(tmp), "play_count_baseline")
            self.assertEqual(result["target"], "play_count_baseline")
            self.assertFalse(result["exists"])
            cfg = result["config"]
            assert isinstance(cfg, dict)
            self.assertEqual(cfg, {"max_age_days": 7, "hour": 7, "minute": 15})

    def test_set_and_get_round_trips_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            payload = {"max_age_days": 10, "hour": 6, "minute": 45}
            saved = amt_config.set_config(home, "play_count_baseline", payload)
            self.assertTrue(saved["saved"])
            loaded = amt_config.get_config(home, "play_count_baseline")
            self.assertTrue(loaded["exists"])
            self.assertEqual(loaded["config"], payload)

    def test_set_rejects_invalid_baseline_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            base: dict[str, object] = {"max_age_days": 7, "hour": 7, "minute": 15}
            bad_cases: list[dict[str, object]] = [
                {**base, "max_age_days": 0},
                {**base, "max_age_days": True},
                {**base, "hour": -1},
                {**base, "hour": 24},
                {**base, "minute": -1},
                {**base, "minute": 60},
            ]
            for case in bad_cases:
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(home, "play_count_baseline", case)


class ScrobblerConfigTest(unittest.TestCase):
    """`get_config` and `set_config` for `scrobbler` (`scrobbler.json`)."""

    def test_round_trip_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            default = amt_config.get_config(home, "scrobbler")
            self.assertFalse(default["exists"])
            self.assertEqual(
                default["config"], {"store_port": 47831, "relay_port": 47832}
            )
            payload = {"store_port": 48100, "relay_port": 48101}
            saved = amt_config.set_config(home, "scrobbler", payload)
            self.assertTrue(saved["saved"])
            loaded = amt_config.get_config(home, "scrobbler")
            self.assertTrue(loaded["exists"])
            self.assertEqual(loaded["config"], payload)
            for bad in (
                {"store_port": 80, "relay_port": 47832},
                {"store_port": 47831, "relay_port": 47831},
                {"store_port": 47831, "relay_port": 70000},
                {"store_port": True, "relay_port": 47832},
                {"store_port": 47831, "relay_port": 47832, "extra": 1},
            ):
                with self.assertRaises(amt_config.ConfigError):
                    amt_config.set_config(home, "scrobbler", bad)


if __name__ == "__main__":
    unittest.main()
