"""Unit tests for `amt_lifecycle`: repair, token permissions, and schedule reapply."""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_config
import amt_lifecycle


class RepairAndTokenFixTest(unittest.TestCase):
    """`repair_settings`, `fix_token_permissions`, and `maybe_reapply_schedule`."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.toolbox_root = self.kit.host.script.resolve().parents[1]

    def test_repair_settings_writes_format_1_and_refuses_symlink(self) -> None:
        res = amt_lifecycle.repair_settings(
            self.kit.host, self.kit.layout, python=str(self.kit.python)
        )
        self.assertTrue(res["ok"])
        doc = json.loads(self.kit.paths.settings_file.read_text(encoding="utf-8"))
        self.assertEqual(doc["format"], 1)
        self.assertEqual(doc["python"], str(self.kit.python))

        real = self.kit.home / "real.json"
        real.write_text("{}", encoding="utf-8", newline="\n")
        self.kit.paths.settings_file.unlink()
        self.kit.paths.settings_file.symlink_to(real)
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle.repair_settings(
                self.kit.host, self.kit.layout, python=str(self.kit.python)
            )

    def test_fix_token_permissions_posix_and_win32(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            token = home / ".config" / "listensmith" / "token"
            token.parent.mkdir(parents=True)
            token.write_text("secret-never-read\n", encoding="utf-8", newline="\n")
            if sys.platform == "win32":
                res = amt_lifecycle.fix_token_permissions(home)
                self.assertFalse(res["ok"])
                return
            token.chmod(0o644)
            res = amt_lifecycle.fix_token_permissions(home)
            self.assertTrue(res["ok"])
            self.assertEqual(stat.S_IMODE(token.stat().st_mode), 0o600)
            self.assertEqual(token.read_text(encoding="utf-8"), "secret-never-read\n")

            # Refuses symlink.
            link_home = home / "linked"
            link_tok = link_home / ".config" / "listensmith" / "token"
            link_tok.parent.mkdir(parents=True)
            os.symlink(token, link_tok)
            res_link = amt_lifecycle.fix_token_permissions(link_home)
            self.assertFalse(res_link["ok"])

            # Refuses non-regular file (directory at token path).
            dir_home = home / "dir_token"
            (dir_home / ".config" / "listensmith" / "token").mkdir(parents=True)
            res_dir = amt_lifecycle.fix_token_permissions(dir_home)
            self.assertFalse(res_dir["ok"])
            self.assertIn("regular file", str(res_dir["summary"]))

            # Refuses file owned by another user.
            with mock.patch("os.getuid", return_value=os.getuid() + 1):
                res_uid = amt_lifecycle.fix_token_permissions(home)
            self.assertFalse(res_uid["ok"])
            self.assertIn("another user", str(res_uid["summary"]))

            # Surfaces OSError from fchmod cleanly.
            with mock.patch("os.fchmod", side_effect=PermissionError("denied")):
                res_err = amt_lifecycle.fix_token_permissions(home)
            self.assertFalse(res_err["ok"])
            self.assertIn("Cannot update token permissions", str(res_err["summary"]))

    def test_maybe_reapply_schedule_triggers_only_when_needed(self) -> None:
        calls: list[list[str]] = []

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            calls.append(list(argv))
            return subprocess.CompletedProcess(list(argv), 0, stdout="ok\n", stderr="")

        host = dataclasses.replace(self.kit.host, run=fake_run)
        # Non-scheduled target -> no reinstall triggered.
        res_other = amt_lifecycle.maybe_reapply_schedule(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            target="runner",
            previous=None,
            updated={},
        )
        self.assertFalse(res_other["agent_updated"])
        # No plist installed -> no reinstall triggered.
        out_dir = self.kit.home / "Curation"
        out_dir.mkdir()
        saved = {
            "output_dir": str(out_dir),
            "keep": 30,
            "max_age_days": 7,
            "hour": 7,
            "minute": 0,
        }
        amt_config.set_config(self.kit.home, "curation_export", saved)
        res_none = amt_lifecycle.maybe_reapply_schedule(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            target="curation_export",
            previous=saved,
            updated=saved,
        )
        self.assertFalse(res_none["agent_updated"])
        self.assertEqual(calls, [])

        # Plist exists without --use-config in ProgramArguments -> reinstall triggered.
        plist = (
            self.kit.layout.paths(self.kit.home).launch_agents_dir
            / f"{self.kit.layout.extras['curation_label']}.plist"
        )
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_bytes(
            plistlib.dumps(
                {
                    "Label": "local.music-curation-export.daily--use-config",
                    "ProgramArguments": [
                        "python3",
                        "curation_export.py",
                        "--output-dir",
                    ],
                }
            )
        )
        res_old = amt_lifecycle.maybe_reapply_schedule(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            target="curation_export",
            previous=saved,
            updated=saved,
        )
        self.assertTrue(res_old["agent_updated"])
        self.assertEqual(len(calls), 1)

        # Plist with --use-config in ProgramArguments and unchanged schedule -> no reinstall.
        plist.write_bytes(
            plistlib.dumps(
                {
                    "ProgramArguments": [
                        "python3",
                        "curation_export.py",
                        "--mode",
                        "export",
                        "--use-config",
                    ]
                }
            )
        )
        res_same = amt_lifecycle.maybe_reapply_schedule(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            target="curation_export",
            previous=saved,
            updated=saved,
        )
        self.assertFalse(res_same["agent_updated"])

        # Corrupt XML, non-dict plist, missing ProgramArguments, and symlink/ELOOP need reinstall.
        for bad_plist in (
            b"<plist><broken",
            plistlib.dumps(["--use-config"]),
            plistlib.dumps({"Label": "--use-config"}),
        ):
            plist.write_bytes(bad_plist)
            self.assertTrue(amt_lifecycle._plist_needs_use_config(plist))
        with mock.patch.object(
            amt_lifecycle.atomic_write,
            "read_bytes_nofollow",
            side_effect=OSError(errno.ELOOP, "Too many levels of symbolic links"),
        ):
            self.assertTrue(amt_lifecycle._plist_needs_use_config(plist))
        with mock.patch.object(
            amt_lifecycle.atomic_write,
            "read_bytes_nofollow",
            side_effect=amt_lifecycle.atomic_write.ReadRefused("symlink"),
        ):
            self.assertTrue(amt_lifecycle._plist_needs_use_config(plist))
        real_plist = self.kit.home / "real.plist"
        real_plist.write_bytes(
            plistlib.dumps({"ProgramArguments": ["py", "--use-config"]})
        )
        symlink_plist = self.kit.home / "link.plist"
        symlink_plist.symlink_to(real_plist)
        self.assertTrue(amt_lifecycle._plist_needs_use_config(symlink_plist))
        plist.write_bytes(plistlib.dumps({"ProgramArguments": ["py", "--use-config"]}))

        # Schedule hour changed -> reinstall triggered.
        res_changed = amt_lifecycle.maybe_reapply_schedule(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            target="curation_export",
            previous=saved,
            updated={**saved, "hour": 9},
        )
        self.assertTrue(res_changed["agent_updated"])
        self.assertEqual(len(calls), 2)

        # Unreadable plist and failing/raising reinstall are surfaced cleanly.
        with mock.patch.object(
            amt_lifecycle.atomic_write, "read_bytes_nofollow", side_effect=OSError("io")
        ):
            self.assertFalse(amt_lifecycle._plist_needs_use_config(plist))
        with mock.patch.object(
            amt_lifecycle,
            "manage_component",
            side_effect=amt_lifecycle.LifecycleError("no dir"),
        ):
            err_res = amt_lifecycle.maybe_reapply_schedule(
                host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                target="curation_export",
                previous=saved,
                updated={**saved, "hour": 10},
            )
        self.assertFalse(err_res["agent_updated"])
        self.assertEqual(err_res["agent_error"], "no dir")
        with mock.patch.object(
            amt_lifecycle,
            "manage_component",
            return_value={"ok": False, "summary": "failed"},
        ):
            fail_res = amt_lifecycle.maybe_reapply_schedule(
                host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                target="curation_export",
                previous=saved,
                updated={**saved, "hour": 11},
            )
        self.assertFalse(fail_res["agent_updated"])
        self.assertEqual(fail_res["agent_error"], "failed")

    def test_extra_branches_errors_legacy_and_repair_failures(self) -> None:
        self.assertEqual(amt_lifecycle._first_line("   \n\t\n"), "")
        self.assertIn("truncated", amt_lifecycle._clip("a" * 17_000))

        def timeout_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd
            raise subprocess.TimeoutExpired(list(argv), timeout)

        def os_err_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del argv, cwd, timeout
            raise OSError("boom")

        for runner, needle in (
            (timeout_run, "timed out"),
            (os_err_run, "could not start"),
        ):
            res = amt_lifecycle._run_argv(
                dataclasses.replace(self.kit.host, run=runner),
                ["cmd"],
                cwd=self.toolbox_root,
                component="runner",
                action="install",
            )
            self.assertFalse(res["ok"])
            self.assertIn(needle, str(res["summary"]))

        # Corrupt config raises LifecycleError in _scheduled_install_argv.
        bad_cfg = amt_config.config_path(self.kit.home, "backup_check")
        bad_cfg.parent.mkdir(parents=True, exist_ok=True)
        bad_cfg.write_text("{bad", encoding="utf-8", newline="\n")
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle._scheduled_install_argv(
                self.kit.home, str(self.kit.python), self.toolbox_root, "backup_check"
            )

        # Component legacy layout parsing: valid, missing, non-dict, incomplete.
        comp_dir = self.toolbox_root / "runner"
        comp_dir.mkdir(parents=True, exist_ok=True)
        layout_file = comp_dir / "layout.json"
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle._component_legacy_info(
                self.kit.host, self.kit.layout, self.toolbox_root, "runner"
            )
        layout_file.write_text("[]", encoding="utf-8", newline="\n")
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle._component_legacy_info(
                self.kit.host, self.kit.layout, self.toolbox_root, "runner"
            )
        layout_file.write_text('{"data_dir":"x"}', encoding="utf-8", newline="\n")
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle._component_legacy_info(
                self.kit.host, self.kit.layout, self.toolbox_root, "runner"
            )
        layout_file.write_text(
            json.dumps(
                {
                    "data_dir": "d",
                    "app_name": "Runner.app",
                    "bundle_id": "local.runner",
                    "launch_agents_dir": "Library/LaunchAgents",
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        legacy, bid, _agents = amt_lifecycle._component_legacy_info(
            self.kit.host, self.kit.layout, self.toolbox_root, "runner"
        )
        self.assertEqual(bid, "local.runner")
        self.assertEqual(legacy.name, "Runner.app")
        for bad_layout in (
            {
                "data_dir": "../escape",
                "app_name": "Runner.app",
                "bundle_id": "local.runner",
                "launch_agents_dir": "Library/LaunchAgents",
            },
            {
                "data_dir": "/abs/path",
                "app_name": "Runner.app",
                "bundle_id": "local.runner",
                "launch_agents_dir": "Library/LaunchAgents",
            },
            {
                "data_dir": "d",
                "app_name": "sub/Runner.app",
                "bundle_id": "local.runner",
                "launch_agents_dir": "Library/LaunchAgents",
            },
            {
                "data_dir": "d",
                "app_name": "..",
                "bundle_id": "local.runner",
                "launch_agents_dir": "Library/LaunchAgents",
            },
            {
                "data_dir": "d",
                "app_name": "Runner.app",
                "bundle_id": "local.runner",
                "launch_agents_dir": "Library/../escape",
            },
        ):
            layout_file.write_text(
                json.dumps(bad_layout), encoding="utf-8", newline="\n"
            )
            with self.assertRaises(amt_lifecycle.LifecycleError):
                amt_lifecycle._component_legacy_info(
                    self.kit.host, self.kit.layout, self.toolbox_root, "runner"
                )

        # Retire outcomes: RETIRED and KEPT.
        for outcome_obj, expected_ok in (
            (
                amt_lifecycle.app_location.Retirement(
                    amt_lifecycle.app_location.RETIRED
                ),
                True,
            ),
            (
                amt_lifecycle.app_location.Retirement(
                    amt_lifecycle.app_location.KEPT, "still used"
                ),
                False,
            ),
        ):
            with mock.patch.object(
                amt_lifecycle.app_location, "retire_legacy", return_value=outcome_obj
            ):
                ret = amt_lifecycle._retire_legacy(
                    self.kit.host, self.kit.layout, self.toolbox_root, "menubar"
                )
            self.assertIs(ret["ok"], expected_ok)

        # repair_settings error arms.
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle.repair_settings(self.kit.host, self.kit.layout, python="rel")
        with (
            mock.patch.object(
                amt_lifecycle.app_install,
                "refuse_linked_worktree",
                side_effect=amt_lifecycle.app_bundle.Refused("worktree"),
            ),
            self.assertRaises(amt_lifecycle.LifecycleError),
        ):
            amt_lifecycle.repair_settings(
                self.kit.host, self.kit.layout, python=str(self.kit.python)
            )
        with (
            mock.patch.object(
                amt_lifecycle.amt_config,
                "ensure_private_dir",
                side_effect=OSError("no perms"),
            ),
            self.assertRaises(amt_lifecycle.LifecycleError),
        ):
            amt_lifecycle.repair_settings(
                self.kit.host, self.kit.layout, python=str(self.kit.python)
            )
        self.kit.paths.settings_file.unlink(missing_ok=True)
        for bad_bytes in (b'{"format":99}', b"{bad json", b"\xff\xfe", b"[]"):
            with (
                mock.patch.object(
                    amt_lifecycle.atomic_write,
                    "read_bytes_nofollow",
                    return_value=mock.Mock(data=bad_bytes),
                ),
                self.assertRaises(amt_lifecycle.LifecycleError),
            ):
                amt_lifecycle.repair_settings(
                    self.kit.host, self.kit.layout, python=str(self.kit.python)
                )


if __name__ == "__main__":
    unittest.main()
