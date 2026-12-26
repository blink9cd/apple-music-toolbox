"""Security regression tests for ``curation_schedule`` (config paths and symlinks)."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
sys.path += [str(_HERE), str(_HERE.parent / "src")]

import curation_schedule as sched  # noqa: E402 - import follows sys.path bootstrap
import curation_status  # noqa: E402 - import follows the sys.path bootstrap above

_TODAY = date(2026, 12, 14)


def _cfg_bytes(output_dir: object) -> bytes:
    """Serialize a minimal schedule config JSON payload with *output_dir*."""
    payload = {
        "hour": 7,
        "keep": 30,
        "max_age_days": 7,
        "minute": 0,
        "output_dir": output_dir,
    }
    return (json.dumps(payload) + "\n").encode("utf-8")


class ScheduleSecurityTest(unittest.TestCase):
    """Verify M2 hardening: output_dir validation, no-follow chmod, and symlink checks."""

    def test_load_config_rejects_relative_and_control_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for idx, bad in enumerate(
                (".", "relative/dir", "/tmp/bad\x00dir", "/tmp/bad\ndir")
            ):
                path = root / f"bad-{idx}.json"
                path.write_bytes(_cfg_bytes(bad))
                with self.assertRaises(sched.ScheduleError):
                    sched.load_config(path)

    def test_save_config_refuses_symlink_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "real"
            target.mkdir(mode=0o755)
            target.chmod(0o755)
            link = root / "link"
            link.symlink_to(target)
            with self.assertRaises(sched.ScheduleError):
                sched.save_config(link / "config.json", sched.ScheduleConfig(root))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_status_exit_2_on_symlink_or_file_output_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "real"
            target.mkdir()
            link = root / "link"
            link.symlink_to(target)
            config_path = root / "config.json"
            sched.save_config(config_path, sched.ScheduleConfig(link))
            res = curation_status.evaluate_status(
                config_path=config_path, today=_TODAY, check_runner=lambda: None
            )
            self.assertEqual(res.exit_code, 2)
            self.assertIn("symbolic link", res.line)

            as_file = root / "not_a_dir"
            as_file.write_text("x", encoding="utf-8", newline="\n")
            sched.save_config(config_path, sched.ScheduleConfig(as_file))
            res_file = curation_status.evaluate_status(
                config_path=config_path, today=_TODAY, check_runner=lambda: None
            )
            self.assertEqual(res_file.exit_code, 2)
            self.assertIn("missing", res_file.line)

    def test_resolve_export_target_refuses_symlink_missing_and_file_output_dir(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            link = root / "link"
            link.symlink_to(real)
            config_path = root / "config.json"
            with self.assertRaises(sched.ScheduleError) as ctx:
                sched.resolve_export_target(
                    use_config=False,
                    output=None,
                    output_dir=link,
                    keep=5,
                    config_path=config_path,
                )
            self.assertIn("symbolic link", str(ctx.exception))
            missing = root / "absent"
            with self.assertRaises(sched.ScheduleError):
                sched.resolve_export_target(
                    use_config=False,
                    output=None,
                    output_dir=missing,
                    keep=5,
                    config_path=config_path,
                )
            as_file = root / "file.txt"
            as_file.write_text("x", encoding="utf-8", newline="\n")
            with self.assertRaises(sched.ScheduleError):
                sched.resolve_export_target(
                    use_config=False,
                    output=None,
                    output_dir=as_file,
                    keep=5,
                    config_path=config_path,
                )

    @unittest.skipUnless(sys.platform == "win32", "Windows ancestor walk check only")
    def test_ensure_private_dir_normalizes_path_before_mkdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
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
                sched._ensure_private_dir(raw)
            self.assertEqual(seen, [expected])


if __name__ == "__main__":  # pragma: no cover - direct test runner
    unittest.main()
