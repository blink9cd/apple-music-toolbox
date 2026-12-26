"""Unit tests for `amt_workflows`: backup_check, curation_export, and album_stats.

Entry point assumptions: imported by `test_menubar.py` or run directly; uses fake hosts
and never invokes real Music.app or sibling scripts.
"""

from __future__ import annotations

import dataclasses
import subprocess
import unittest
from collections.abc import Sequence
from pathlib import Path

import _amt_fixtures as fx
import amt_workflows


class RunExtraWorkflowTest(unittest.TestCase):
    """Validate and dispatch `backup_check`, `curation_export`, and `album_stats`."""

    def test_backup_check_curation_export_and_album_stats_workflows(self) -> None:
        kit = fx.make_kit(self)
        seen: list[list[str]] = []

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            seen.append(list(argv))
            code = 1 if "backup_check.py" in argv[1] else 0
            return subprocess.CompletedProcess(
                list(argv), code, stdout="ok\n", stderr=""
            )

        host = dataclasses.replace(kit.host, run=fake_run)
        toolbox_root = host.script.resolve().parents[1]

        res_b = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="backup_check",
            args={
                "use_config": False,
                "paths": [str(kit.home / "Music")],
                "max_backup_age_days": 7,
                "record_status": True,
                "format": "json",
            },
        )
        self.assertFalse(res_b["ok"])
        self.assertTrue(res_b["has_findings"])
        self.assertIn("--record-status", seen[-1])

        res_c = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="curation_export",
            args={
                "output_dir": str(kit.home / "Backups"),
                "keep": 14,
                "if_running": True,
            },
        )
        self.assertTrue(res_c["ok"])
        self.assertEqual(res_c["output_path"], str(kit.home / "Backups"))
        self.assertIn("--if-running", seen[-1])

        res_a = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="album_stats",
            args={"artist": "-Artist", "album": "Album", "favorite_min_stars": 4},
        )
        self.assertTrue(res_a["ok"])
        self.assertIn("--artist=-Artist", seen[-1])
        self.assertIn("--album=Album", seen[-1])
        self.assertIn("--favorite-min-stars", seen[-1])

        for wf, bad in (
            (
                "tag_refresh",
                {"whole_library": True, "missing_list": str(kit.home / "m.txt")},
            ),
            ("tag_refresh", {"albums": [str(kit.home / "Music")], "batch_size": 10}),
            ("tag_refresh", {"whole_library": True, "batch_size": 0}),
            ("tag_refresh", {"whole_library": True, "batch_size": True}),
            ("backup_check", {"use_config": True, "paths": [str(kit.home / "Music")]}),
            ("backup_check", {"use_config": False, "paths": []}),
            ("backup_check", {"use_config": True, "format": "html"}),
            (
                "curation_export",
                {
                    "output": str(kit.home / "a.json"),
                    "output_dir": str(kit.home / "dir"),
                },
            ),
            ("curation_export", {}),
            ("album_stats", {"artist": "", "album": "A"}),
            ("album_stats", {"artist": "bad\nname", "album": "A"}),
            ("album_stats", {"artist": "A", "album": "B", "favorite_min_stars": 6}),
            ("album_stats", {"artist": "A", "album": "B", "timeout": True}),
            ("album_stats", {"artist": "A", "album": "B", "timeout": -1}),
            ("album_stats", {"artist": "A", "album": "B", "timeout": float("inf")}),
            ("album_stats", {"artist": "A", "album": "B", "timeout": 10**400}),
        ):
            with self.assertRaises(amt_workflows.WorkflowError):
                amt_workflows.run_workflow(
                    host,
                    python=str(kit.python),
                    toolbox_root=toolbox_root,
                    workflow=wf,
                    args=bad,
                )

        # Also cover use_config on backup_check/curation_export, single output file,
        # and finite positive timeout on album_stats.
        for wf, ok_args in (
            ("backup_check", {"use_config": True, "format": "text"}),
            (
                "backup_check",
                {"use_config": False, "paths": [str(kit.home / "Music")]},
            ),
            ("curation_export", {"use_config": True}),
            ("curation_export", {"output": str(kit.home / "one.json")}),
            ("curation_export", {"output_dir": str(kit.home / "dir2")}),
            ("album_stats", {"artist": "A", "album": "B", "timeout": 15.0}),
        ):
            ok_res = amt_workflows.run_workflow(
                host,
                python=str(kit.python),
                toolbox_root=toolbox_root,
                workflow=wf,
                args=ok_args,
            )
            self.assertEqual(ok_res["workflow"], wf)


if __name__ == "__main__":
    unittest.main()
