"""Unit tests for `amt_lifecycle`: component allowlists and installer dispatch."""

from __future__ import annotations

import dataclasses
import subprocess
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_config
import amt_lifecycle


class ManageComponentTest(unittest.TestCase):
    """`manage_component` enforces allowlists and dispatches sibling installers."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.toolbox_root = self.kit.host.script.resolve().parents[1]

    def _recording_host(
        self, calls: list[list[str]], *, rc: int = 0, out: str = "done\n", err: str = ""
    ) -> object:
        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            calls.append(list(argv))
            return subprocess.CompletedProcess(list(argv), rc, stdout=out, stderr=err)

        return dataclasses.replace(self.kit.host, run=fake_run)

    def test_rejects_unknown_component_or_action_or_bad_retire_target(self) -> None:
        for comp, act in (
            ("unknown", "install"),
            ("runner", "wipe"),
            ("backup_check", "retire-legacy"),
            ("curation_export", "retire-legacy"),
            ("play_count_baseline", "retire-legacy"),
        ):
            with self.assertRaises(amt_lifecycle.LifecycleError):
                amt_lifecycle.manage_component(
                    self.kit.host,
                    self.kit.layout,
                    python=str(self.kit.python),
                    toolbox_root=self.toolbox_root,
                    component=comp,
                    action=act,
                )

    def test_runner_and_scrobbler_install_reinstall_uninstall(self) -> None:
        calls: list[list[str]] = []
        host = self._recording_host(calls)
        assert isinstance(host, type(self.kit.host))
        for comp in ("runner", "scrobbler"):
            for act in ("install", "reinstall", "uninstall"):
                res = amt_lifecycle.manage_component(
                    host,
                    self.kit.layout,
                    python=str(self.kit.python),
                    toolbox_root=self.toolbox_root,
                    component=comp,
                    action=act,
                )
                self.assertTrue(res["ok"])
                expected_verb = "uninstall" if act == "uninstall" else "install"
                self.assertEqual(calls[-1][2], expected_verb)

    def test_scheduled_jobs_pass_saved_config_args_on_install(self) -> None:
        calls: list[list[str]] = []
        host = self._recording_host(calls)
        assert isinstance(host, type(self.kit.host))
        music_dir = self.kit.home / "Music"
        music_dir.mkdir()
        curation_dir = self.kit.home / "Curation"
        curation_dir.mkdir()
        amt_config.set_config(
            self.kit.home,
            "backup_check",
            {
                "paths": [str(music_dir)],
                "max_backup_age_days": 5,
                "max_status_age_days": 2,
                "hour": 8,
                "minute": 10,
            },
        )
        amt_config.set_config(
            self.kit.home,
            "curation_export",
            {
                "output_dir": str(curation_dir),
                "keep": 14,
                "max_age_days": 3,
                "hour": 9,
                "minute": 20,
            },
        )
        amt_config.set_config(
            self.kit.home,
            "play_count_baseline",
            {"max_age_days": 4, "hour": 6, "minute": 30},
        )
        res_b = amt_lifecycle.manage_component(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            component="backup_check",
            action="install",
        )
        self.assertTrue(res_b["ok"])
        self.assertIn("--path", calls[-1])
        self.assertIn(str(music_dir), calls[-1])

        res_c = amt_lifecycle.manage_component(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            component="curation_export",
            action="reinstall",
        )
        self.assertTrue(res_c["ok"])
        self.assertIn(f"--output-dir={curation_dir}", calls[-1])

        res_p = amt_lifecycle.manage_component(
            host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            component="play_count_baseline",
            action="install",
        )
        self.assertTrue(res_p["ok"])
        self.assertIn("--max-age-days", calls[-1])

        for comp in ("backup_check", "curation_export", "play_count_baseline"):
            res_u = amt_lifecycle.manage_component(
                host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                component=comp,
                action="uninstall",
            )
            self.assertTrue(res_u["ok"])
            self.assertEqual(calls[-1][2:4], ["--mode", "uninstall"])

    def test_scheduled_job_install_fails_without_configured_paths(self) -> None:
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle.manage_component(
                self.kit.host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                component="backup_check",
                action="install",
            )
        with self.assertRaises(amt_lifecycle.LifecycleError):
            amt_lifecycle.manage_component(
                self.kit.host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                component="curation_export",
                action="install",
            )

    def test_menubar_install_uninstall_and_retire_legacy(self) -> None:
        with (
            mock.patch.object(amt_lifecycle.amt_install, "install", return_value=0),
            mock.patch.object(amt_lifecycle.amt_install, "uninstall", return_value=0),
        ):
            res_in = amt_lifecycle.manage_component(
                self.kit.host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                component="menubar",
                action="reinstall",
            )
            self.assertTrue(res_in["ok"])
            res_un = amt_lifecycle.manage_component(
                self.kit.host,
                self.kit.layout,
                python=str(self.kit.python),
                toolbox_root=self.toolbox_root,
                component="menubar",
                action="uninstall",
            )
            self.assertTrue(res_un["ok"])

        # Absent legacy copy reports ok / no copy found.
        res_retire = amt_lifecycle.manage_component(
            self.kit.host,
            self.kit.layout,
            python=str(self.kit.python),
            toolbox_root=self.toolbox_root,
            component="menubar",
            action="retire-legacy",
        )
        self.assertTrue(res_retire["ok"])
        self.assertIn("No earlier copy", str(res_retire["summary"]))


if __name__ == "__main__":
    unittest.main()
