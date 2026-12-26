"""run_status: `status`'s three verdicts and what each prints.

codesign is the kit's `FakeTools`, and the installed app is one the kit writes under its
temporary home.
"""

from __future__ import annotations

import dataclasses
import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _run_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import run_status  # noqa: E402 - on sys.path once _run_fixtures is imported


class StatusTest(unittest.TestCase):
    """2 not installed, 1 a bundle that cannot be trusted, 0 otherwise."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def status(self) -> tuple[int, list[str]]:
        """Run status against the kit; its exit code and the lines it printed."""
        code = run_status.status(self.kit.host, self.kit.layout)
        self.assertEqual(self.kit.err.getvalue(), "")
        return code, self.kit.out.getvalue().splitlines()

    def test_no_bundle_is_exit_2(self) -> None:
        self.assertEqual(
            self.status(), (2, ["Apple Music Toolbox Runner: NOT INSTALLED (exit 2)"])
        )
        self.assertEqual(self.kit.tools.calls, [])

    def test_a_verified_bundle_is_exit_0_listing_what_it_may_start(self) -> None:
        self.kit.install_app()
        code, lines = self.status()
        allowed = self.kit.allowlist()
        self.assertEqual(code, 0)
        self.assertEqual(
            lines,
            [
                "Apple Music Toolbox Runner: HEALTHY (exit 0)",
                f"- app: {self.kit.paths.app_bundle}",
                "- signature: verifies, by the identity it was installed with",
                f"- interpreter: {allowed['python']}",
                *[f"- script: {script}" for script in allowed["scripts"]],
            ],
        )

    def test_the_signature_is_checked_strictly_against_the_recorded_signer(
        self,
    ) -> None:
        self.kit.install_app()
        self.status()
        self.assertEqual(
            self.kit.tools.calls,
            [
                [
                    "codesign",
                    "--verify",
                    "--strict",
                    "--verbose=2",
                    f"-R={fx.FAKE_REQUIREMENT}",
                    str(self.kit.paths.app_bundle),
                ]
            ],
        )

    def test_a_signature_that_does_not_verify_is_exit_1(self) -> None:
        self.kit.install_app()
        self.kit.tools.verify_rc = 1
        self.kit.tools.verify_output = f"{fx.FAKE_IDENTITY}: invented failure\n"
        code, lines = self.status()
        self.assertEqual(code, 1)
        self.assertEqual(
            lines,
            [
                "Apple Music Toolbox Runner: NEEDS ATTENTION (exit 1)",
                "- the app fails codesign --verify --strict (exit 1)",
            ],
        )
        # codesign's own output names the signing certificate, so none of it is shown.
        self.assertNotIn(fx.FAKE_NAME, self.kit.output())

    def test_a_codesign_that_cannot_run_is_exit_1(self) -> None:
        self.kit.install_app()
        self.kit.tools.missing.add("codesign")
        code, lines = self.status()
        self.assertEqual(code, 1)
        self.assertEqual(lines[1], "- codesign could not run (FileNotFoundError)")

    def test_a_bundle_with_no_allowlist_is_exit_1(self) -> None:
        self.kit.install_app(info={"CFBundleExecutable": "runner"})
        code, lines = self.status()
        self.assertEqual(code, 1)
        self.assertEqual(lines[1], "- the runner's allowlist is missing or malformed")

    def test_a_legacy_copy_in_the_data_folder_needs_attention(self) -> None:
        self.kit.install_app()
        legacy = self.kit.install_legacy()
        code, lines = self.status()
        self.assertEqual(code, 1)
        self.assertEqual(
            lines[0], "Apple Music Toolbox Runner: NEEDS ATTENTION (exit 1)"
        )
        self.assertEqual(
            lines[1],
            f"- an earlier copy remains at {legacy}; "
            "nothing names it: run install again to retire it",
        )

    def test_a_legacy_copy_named_by_an_agent_names_that_agent(self) -> None:
        self.kit.install_app()
        legacy = self.kit.install_legacy()
        self.kit.write_agent_plist(
            "local.example.job", legacy / "Contents" / "MacOS" / "runner"
        )
        code, lines = self.status()
        self.assertEqual(code, 1)
        self.assertIn("local.example.job", lines[1])

    def test_a_layout_without_app_dir_does_not_flag_the_installed_bundle_as_legacy(
        self,
    ) -> None:
        layout = dataclasses.replace(self.kit.layout, app_dir=None)
        paths = layout.paths(self.kit.home)
        self.kit.write_record()
        exe = paths.app_bundle / "Contents" / "MacOS" / layout.executable
        exe.parent.mkdir(parents=True)
        exe.write_bytes(fx.BUILT_BYTES)
        (paths.app_bundle / "Contents" / "Info.plist").write_bytes(
            plistlib.dumps({"AMTRunnerAllowlist": dict(self.kit.allowlist())})
        )
        code = run_status.status(self.kit.host, layout)
        self.assertEqual(code, 0)
        self.assertIn("HEALTHY (exit 0)", self.kit.out.getvalue())

    def test_installed_allowlist_refuses_symlink_info_plist(self) -> None:
        bundle = self.kit.paths.app_bundle
        contents = bundle / "Contents"
        contents.mkdir(parents=True, exist_ok=True)
        real = self.kit.home / "real.plist"
        real.write_bytes(
            plistlib.dumps({"AMTRunnerAllowlist": dict(self.kit.allowlist())})
        )
        (contents / "Info.plist").symlink_to(real)
        with self.assertRaises(run_status.Refused):
            run_status.installed_allowlist(bundle)

    def test_status_json_reports_healthy_not_installed_attention_and_timeout(
        self,
    ) -> None:
        import json

        # Not installed -> exit 2 JSON with plain reason.
        code_ni = run_status.status(
            self.kit.host, self.kit.layout, output_format="json"
        )
        self.assertEqual(code_ni, 2)
        doc_ni = json.loads(self.kit.out.getvalue())
        self.assertEqual(doc_ni["verdict"], "not_installed")
        self.assertEqual(doc_ni["exit_code"], 2)
        self.assertFalse(doc_ni["installed"])
        self.assertEqual(len(doc_ni["reasons"]), 1)
        self.assertNotIn("runner.py", doc_ni["reasons"][0]["text"])
        self.assertNotIn("Claude", doc_ni["reasons"][0]["text"])

        # Healthy -> exit 0 JSON.
        self.kit.out.seek(0)
        self.kit.out.truncate()
        self.kit.install_app()
        code_ok = run_status.status(
            self.kit.host, self.kit.layout, output_format="json"
        )
        self.assertEqual(code_ok, 0)
        doc_ok = json.loads(self.kit.out.getvalue())
        self.assertEqual(doc_ok["verdict"], "healthy")
        self.assertTrue(doc_ok["installed"])
        self.assertEqual(doc_ok["reasons"], [])
        self.assertEqual(doc_ok["unchecked"], [])

        # Attention with multiple reasons (bad signature + legacy copy) preserves all.
        self.kit.out.seek(0)
        self.kit.out.truncate()
        self.kit.tools.verify_rc = 1
        self.kit.install_legacy()
        code_att = run_status.status(
            self.kit.host, self.kit.layout, output_format="json"
        )
        self.assertEqual(code_att, 1)
        doc_att = json.loads(self.kit.out.getvalue())
        self.assertEqual(doc_att["verdict"], "attention")
        self.assertEqual(len(doc_att["reasons"]), 2)
        for reason in doc_att["reasons"]:
            self.assertNotIn("run install", reason["text"])
        self.assertIn("Retire Legacy", doc_att["reasons"][1]["text"])
        self.assertNotIn("Claude", json.dumps(doc_att))

        # Timed out alongside legacy -> exit 1 JSON, unchecked signature.
        import shutil
        import subprocess
        from collections.abc import Mapping, Sequence

        def late_run(
            argv: Sequence[str],
            *,
            cwd: Path,
            timeout: float,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            del cwd, env
            raise subprocess.TimeoutExpired(list(argv), timeout)

        slow_host = dataclasses.replace(self.kit.host, run=late_run)
        self.kit.out.seek(0)
        self.kit.out.truncate()
        code_both = run_status.status(slow_host, self.kit.layout, output_format="json")
        self.assertEqual(code_both, 1)
        doc_both = json.loads(self.kit.out.getvalue())
        self.assertEqual(doc_both["unchecked"], ["runner"])
        self.assertTrue(doc_both["reasons"][-1]["timed_out"])

        # Timed out alone -> exit 75 JSON.
        self.kit.out.seek(0)
        self.kit.out.truncate()
        shutil.rmtree(self.kit.paths.legacy_bundle)
        code_to = run_status.status(slow_host, self.kit.layout, output_format="json")
        self.assertEqual(code_to, 75)
        doc_to = json.loads(self.kit.out.getvalue())
        self.assertEqual(doc_to["verdict"], "timed_out")
        self.assertTrue(doc_to["reasons"][0]["timed_out"])
        self.assertEqual(doc_to["unchecked"], ["runner"])


if __name__ == "__main__":
    unittest.main()
