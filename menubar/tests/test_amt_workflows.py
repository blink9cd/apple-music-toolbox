"""Unit tests for `amt_workflows`: one-click workflow actions and doctor preflight.

Entry point assumptions: imported by `test_menubar.py` or run directly; uses fake hosts
and never invokes real Music.app, `afcclient`, or `listensmith`.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_workflows


class RunWorkflowTest(unittest.TestCase):
    """`run_workflow` validates arguments, runs sibling tools, and structures output."""

    def test_tag_refresh_whole_library_and_explicit(self) -> None:
        kit = fx.make_kit(self)
        seen: list[list[str]] = []

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            seen.append(list(argv))
            return subprocess.CompletedProcess(
                list(argv), 0, stdout="refreshed 10\n", stderr=""
            )

        host = dataclasses.replace(kit.host, run=fake_run)
        toolbox_root = host.script.resolve().parents[1]

        res = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="tag_refresh",
            args={"whole_library": True, "dry_run": True},
        )
        self.assertTrue(res["ok"])
        self.assertIn("--whole-library", seen[0])
        self.assertIn("--dry-run", seen[0])

        res_batch = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="tag_refresh",
            args={"whole_library": True, "batch_size": 50},
        )
        self.assertTrue(res_batch["ok"])
        self.assertIn("--batch-size", seen[1])
        self.assertIn("50", seen[1])

        res2 = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="tag_refresh",
            args={
                "albums": ["/Music/Album"],
                "tracks": ["/Music/01.mp3"],
                "tracks_from": "/tmp/changed.txt",
                "missing_list": "/tmp/missing.txt",
                "remaining_list": "/tmp/remaining.txt",
            },
        )
        self.assertTrue(res2["ok"])
        self.assertIn("--album", seen[2])
        self.assertIn("--track", seen[2])
        self.assertIn("--tracks-from", seen[2])
        self.assertIn("--missing-list", seen[2])
        self.assertIn("--remaining-list", seen[2])

    def test_library_audit_and_phone_audit_argv(self) -> None:
        kit = fx.make_kit(self)
        seen: list[list[str]] = []

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            seen.append(list(argv))
            return subprocess.CompletedProcess(
                list(argv), 0, stdout="x" * 20_000, stderr=""
            )

        host = dataclasses.replace(kit.host, run=fake_run)
        toolbox_root = host.script.resolve().parents[1]

        lib_res = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="library_audit",
            args={
                "library": "/Music",
                "format": "html",
                "report": "/tmp/lib.html",
                "decode": True,
            },
        )
        self.assertTrue(lib_res["ok"])
        self.assertEqual(lib_res["output_path"], "/tmp/lib.html")
        self.assertIn("(truncated)", str(lib_res["stdout"]))
        self.assertIn("--decode", seen[0])

        lib_res_no_decode = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="library_audit",
            args={"library": "/Music"},
        )
        self.assertTrue(lib_res_no_decode["ok"])
        self.assertNotIn("--decode", seen[1])

        phone_res = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="phone_audit",
            args={"format": "json", "report": "/tmp/phone.json", "udid": "ABC123"},
        )
        self.assertTrue(phone_res["ok"])
        self.assertFalse(phone_res["has_findings"])
        self.assertIn("--udid", seen[2])

        def findings_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            return subprocess.CompletedProcess(
                list(argv), 1, stdout="2 findings\n", stderr=""
            )

        audit_findings = amt_workflows.run_workflow(
            dataclasses.replace(kit.host, run=findings_run),
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="phone_audit",
            args={"format": "html", "report": "/tmp/phone-findings.html"},
        )
        self.assertFalse(audit_findings["ok"])
        self.assertTrue(audit_findings["has_findings"])
        self.assertEqual(audit_findings["output_path"], "/tmp/phone-findings.html")

    def test_play_count_baseline_with_optional_listensmith_auto_import(self) -> None:
        kit = fx.make_kit(self)
        seen: list[list[str]] = []

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            seen.append(list(argv))
            return subprocess.CompletedProcess(list(argv), 0, stdout="", stderr="")

        host = dataclasses.replace(kit.host, run=fake_run)
        toolbox_root = host.script.resolve().parents[1]
        fake_bin_dir = kit.home / "bin"
        fake_bin_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        fake_listensmith = fake_bin_dir / "listensmith"
        fake_listensmith.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
        fake_listensmith.chmod(0o755)

        res = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="play_count_baseline",
            args={"output": "/tmp/baseline.json", "auto_import": True},
            which=lambda name: str(fake_listensmith) if name == "listensmith" else None,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["summary"], "Completed")
        self.assertEqual(len(seen), 2)
        self.assertEqual(
            seen[1],
            [
                str(fake_listensmith),
                "store",
                "import",
                "--path",
                "/tmp/baseline.json",
            ],
        )
        imp = res["import_result"]
        assert isinstance(imp, dict)
        self.assertTrue(imp["ok"])

        # Sibling listensmith fallback when not on PATH.
        sibling = toolbox_root.parent / "listensmith" / "listensmith.py"
        sibling.parent.mkdir(parents=True, exist_ok=True)
        sibling.write_text("# stub\n", encoding="utf-8", newline="\n")
        res_sib = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="play_count_baseline",
            args={"output": "/tmp/baseline2.json", "auto_import": True},
            which=lambda _name: None,
        )
        self.assertTrue(res_sib["ok"])
        self.assertEqual(seen[-1][1], str(sibling))

    def test_play_count_baseline_auto_import_when_listensmith_missing(self) -> None:
        kit = fx.make_kit(self)

        def fake_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd, timeout
            return subprocess.CompletedProcess(
                list(argv), 0, stdout="\n  ok\n", stderr=""
            )

        host = dataclasses.replace(kit.host, run=fake_run)
        toolbox_root = host.script.resolve().parents[1]

        res = amt_workflows.run_workflow(
            host,
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="play_count_baseline",
            args={"output": "/tmp/baseline.json", "auto_import": True},
            which=lambda _name: None,
        )
        self.assertFalse(res["ok"])
        self.assertTrue(res["export_ok"])
        imp = res["import_result"]
        assert isinstance(imp, dict)
        self.assertFalse(imp["ok"])

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions check only")
    def test_find_listensmith_argv_rejects_world_writable_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "listensmith"
            exe.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
            exe.chmod(0o777)
            result = amt_workflows._find_listensmith_argv(
                "/usr/bin/python3",
                root / "toolbox",
                "/tmp/out.json",
                lambda _name: str(exe),
            )
            self.assertIsNone(result)

    def test_is_trusted_file_checks_owner_group_write_and_both_parents(self) -> None:
        def _st(mode: int, uid: int) -> os.stat_result:
            return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            untrusted, trusted = root / "untrusted", root / "trusted"
            exe, alias = trusted / "listensmith", untrusted / "listensmith"
            ok_dir = _st(0o040755, 501)
            ok_file = _st(0o100755, 501)
            cases = [
                ("non_regular", _st(0o040755, 501), ok_dir, ok_dir, ok_dir, False),
                ("foreign_owner", _st(0o100755, 999), ok_dir, ok_dir, ok_dir, False),
                ("group_writable", _st(0o100775, 501), ok_dir, ok_dir, ok_dir, False),
                (
                    "bad_parent_lstat",
                    ok_file,
                    _st(0o120755, 999),
                    ok_dir,
                    ok_dir,
                    False,
                ),
                (
                    "world_writable_parent_lstat",
                    ok_file,
                    _st(0o040777, 501),
                    ok_dir,
                    ok_dir,
                    False,
                ),
                ("bad_parent", ok_file, ok_dir, _st(0o040777, 501), ok_dir, False),
                ("bad_resolved", ok_file, ok_dir, ok_dir, _st(0o040755, 999), False),
                (
                    "trusted_symlink_parent",
                    ok_file,
                    _st(0o120777, 501),
                    ok_dir,
                    ok_dir,
                    True,
                ),
                ("trusted_all", ok_file, ok_dir, ok_dir, ok_dir, True),
            ]
            for name, file_st, direct_lstat, direct_st, resolved_st, expected in cases:
                stat_map = {alias: file_st, untrusted: direct_st, trusted: resolved_st}
                lstat_map = {untrusted: direct_lstat}
                with (
                    self.subTest(case=name),
                    mock.patch.object(amt_workflows.sys, "platform", "darwin"),
                    mock.patch.object(
                        amt_workflows.os, "getuid", return_value=501, create=True
                    ),
                    mock.patch.object(Path, "stat", lambda p, m=stat_map: m[p]),
                    mock.patch.object(Path, "lstat", lambda p, m=lstat_map: m[p]),
                    mock.patch.object(Path, "resolve", return_value=exe),
                ):
                    self.assertIs(amt_workflows._is_trusted_file(alias), expected)
            with (
                mock.patch.object(amt_workflows.sys, "platform", "darwin"),
                mock.patch.object(
                    amt_workflows.os, "getuid", return_value=501, create=True
                ),
                mock.patch.object(Path, "stat", return_value=ok_file),
                mock.patch.object(Path, "lstat", side_effect=OSError("parent gone")),
            ):
                self.assertIs(amt_workflows._is_trusted_file(alias), False)

    def test_play_count_baseline_defaults_auto_import_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit = fx.make_kit(self)
            seen: list[list[str]] = []

            def fake_run(
                argv: Sequence[str], *, cwd: Path, timeout: float
            ) -> subprocess.CompletedProcess[str]:
                del cwd, timeout
                seen.append(list(argv))
                return subprocess.CompletedProcess(
                    list(argv), 0, stdout="written\n", stderr=""
                )

            host = dataclasses.replace(kit.host, run=fake_run)
            toolbox_root = host.script.resolve().parents[1]
            out_path = str(Path(tmp) / "baseline.json")

            res = amt_workflows.run_workflow(
                host,
                python=str(kit.python),
                toolbox_root=toolbox_root,
                workflow="play_count_baseline",
                args={"output": out_path},
                which=lambda _name: None,
            )
            self.assertTrue(res["ok"])
            self.assertIsNone(res["import_result"])
            self.assertEqual(len(seen), 1)

    def test_validation_errors_timeouts_and_oserror(self) -> None:
        kit = fx.make_kit(self)
        toolbox_root = kit.host.script.resolve().parents[1]
        for wf, bad_args in (
            ("unknown", {}),
            ("tag_refresh", {}),
            ("tag_refresh", {"whole_library": "yes"}),
            ("tag_refresh", {"albums": "not-a-list"}),
            ("tag_refresh", {"whole_library": True, "albums": ["/Music"]}),
            ("tag_refresh", {"tracks": ["/bad\npath"]}),
            ("library_audit", {"library": ""}),
            ("library_audit", {"library": "/Music", "format": "yaml"}),
            ("library_audit", {"library": "/Music", "format": "html"}),
            ("phone_audit", {"format": "html"}),
            ("phone_audit", {"udid": "-bad"}),
            ("play_count_baseline", {"output": "relative.json"}),
        ):
            with self.assertRaises(amt_workflows.WorkflowError):
                amt_workflows.run_workflow(
                    kit.host,
                    python=str(kit.python),
                    toolbox_root=toolbox_root,
                    workflow=wf,
                    args=bad_args,
                )

        def timeout_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del cwd
            raise subprocess.TimeoutExpired(list(argv), timeout)

        timed = amt_workflows.run_workflow(
            dataclasses.replace(kit.host, run=timeout_run),
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="phone_audit",
            args={},
        )
        self.assertFalse(timed["ok"])
        self.assertIn("timed out", str(timed["summary"]))

        def os_err_run(
            argv: Sequence[str], *, cwd: Path, timeout: float
        ) -> subprocess.CompletedProcess[str]:
            del argv, cwd, timeout
            raise OSError("missing binary")

        errored = amt_workflows.run_workflow(
            dataclasses.replace(kit.host, run=os_err_run),
            python=str(kit.python),
            toolbox_root=toolbox_root,
            workflow="phone_audit",
            args={},
        )
        self.assertFalse(errored["ok"])
        self.assertIn("could not start", str(errored["summary"]))


if __name__ == "__main__":
    unittest.main()
