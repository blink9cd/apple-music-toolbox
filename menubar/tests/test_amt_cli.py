"""Tests for `amt_cli` and `menubar.py`: option pairing, dispatch, and exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

import _amt_fixtures as fx
import amt_cli
import amt_collect
import menubar
import mk_bundle


class CliPairingTest(unittest.TestCase):
    """Verify invalid mode/option combinations fail with exit 2."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def _run(self, argv: list[str]) -> int:
        return menubar.main(argv, host=self.kit.host)

    def test_build_requires_out_dir(self) -> None:
        self.assertEqual(self._run(["--mode", "build"]), 2)
        self.assertIn("ERROR:", self.kit.err.getvalue())

    def test_out_dir_and_sign_forbidden_outside_build(self) -> None:
        self.assertEqual(
            self._run(["--mode", "version", "--out-dir", str(self.kit.home)]), 2
        )
        self.assertEqual(self._run(["--mode", "version", "--no-sign"]), 2)

    def test_format_forbidden_outside_status(self) -> None:
        self.assertEqual(self._run(["--mode", "version", "--format", "json"]), 2)

    def test_switch_requires_agent_and_state(self) -> None:
        self.assertEqual(self._run(["--mode", "switch"]), 2)
        self.assertEqual(
            self._run(["--mode", "switch", "--agent", "local.listensmith.scrobbler"]),
            2,
        )
        self.assertEqual(self._run(["--mode", "switch", "--state", "on"]), 2)

    def test_state_forbidden_outside_switch(self) -> None:
        self.assertEqual(self._run(["--mode", "version", "--state", "on"]), 2)

    def test_kickstart_requires_agent(self) -> None:
        self.assertEqual(self._run(["--mode", "kickstart"]), 2)

    def test_agent_forbidden_outside_switch_and_kickstart(self) -> None:
        self.assertEqual(
            self._run(["--mode", "version", "--agent", "local.listensmith.scrobbler"]),
            2,
        )

    def test_python_forbidden_outside_install_and_refresh(self) -> None:
        self.assertEqual(
            self._run(["--mode", "version", "--python", str(self.kit.python)]), 2
        )

    def test_state_dir_forbidden_outside_refresh(self) -> None:
        self.assertEqual(
            self._run(["--mode", "version", "--state-dir", str(self.kit.home)]), 2
        )


class CliDispatchTest(unittest.TestCase):
    """Verify every CLI mode dispatches cleanly and returns expected exit codes."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_version_prints_layout_version(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = menubar.main(["--mode", "version"], host=self.kit.host)
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), self.kit.layout.version)

    def test_build_signed_and_unsigned(self) -> None:
        out_dir = self.kit.home / "build-out"
        rc = menubar.main(
            ["--mode", "build", "--out-dir", str(out_dir), "--no-sign"],
            host=self.kit.host,
        )
        self.assertEqual(rc, 0, self.kit.err.getvalue())

    def test_install_and_uninstall(self) -> None:
        self.kit.write_identity()
        rc = menubar.main(
            ["--mode", "install", "--python", str(self.kit.python)],
            host=self.kit.host,
        )
        self.assertEqual(rc, 0, self.kit.err.getvalue())
        rc_un = menubar.main(["--mode", "uninstall"], host=self.kit.host)
        self.assertEqual(rc_un, 0, self.kit.err.getvalue())

    def test_status_table_and_json_with_state_file(self) -> None:
        self.kit.put_app()
        state_file = self.kit.paths.data_dir / amt_collect.STATE_FILE_NAME
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps(
                {
                    "format": 1,
                    "generated_at": "2026-12-13T16:00:00Z",
                    "jobs": [
                        {"id": "scrobbler", "installed": True, "verdict": "healthy"}
                    ],
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        rc = menubar.main(["--mode", "status"], host=self.kit.host)
        self.assertEqual(rc, 0)
        self.assertIn("state", self.kit.out.getvalue())

        self.kit.out.seek(0)
        self.kit.out.truncate(0)
        rc_json = menubar.main(
            ["--mode", "status", "--format", "json"], host=self.kit.host
        )
        self.assertEqual(rc_json, 0)
        parsed = json.loads(self.kit.out.getvalue())
        self.assertEqual(parsed["exit_code"], 0)

    def test_status_without_state_file_and_with_unsupported_format(self) -> None:
        self.kit.put_app()
        rc = menubar.main(["--mode", "status"], host=self.kit.host)
        self.assertEqual(rc, 0)
        self.assertNotIn("state", self.kit.out.getvalue())

        state_file = self.kit.paths.data_dir / amt_collect.STATE_FILE_NAME
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(
            json.dumps({"format": 99}), encoding="utf-8", newline="\n"
        )
        self.kit.out.seek(0)
        self.kit.out.truncate(0)
        rc2 = menubar.main(["--mode", "status"], host=self.kit.host)
        self.assertEqual(rc2, 0)
        self.assertIn("unsupported format", self.kit.out.getvalue())

    def test_status_with_corrupt_state_file_still_reports(self) -> None:
        self.kit.put_app()
        state_file = self.kit.paths.data_dir / amt_collect.STATE_FILE_NAME
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("{bad", encoding="utf-8", newline="\n")
        rc = menubar.main(["--mode", "status"], host=self.kit.host)
        self.assertEqual(rc, 0)
        self.assertIn("unreadable", self.kit.out.getvalue())

    def test_enable_disable_switch_and_kickstart(self) -> None:
        self.kit.put_app()
        curation = self.kit.layout.extras["curation_label"]
        self.kit.put_plist(curation)
        self.assertEqual(menubar.main(["--mode", "disable"], host=self.kit.host), 0)
        self.assertEqual(menubar.main(["--mode", "enable"], host=self.kit.host), 0)
        self.assertEqual(
            menubar.main(
                ["--mode", "switch", "--agent", curation, "--state", "off"],
                host=self.kit.host,
            ),
            0,
        )
        self.assertEqual(
            menubar.main(
                ["--mode", "kickstart", "--agent", curation], host=self.kit.host
            ),
            0,
        )

    def test_refresh_writes_state_dir(self) -> None:
        target = self.kit.home / "refresh-out"
        rc = menubar.main(
            [
                "--mode",
                "refresh",
                "--python",
                str(self.kit.python),
                "--state-dir",
                str(target),
            ],
            host=self.kit.host,
        )
        self.assertEqual(rc, 0, self.kit.err.getvalue())
        self.assertTrue((target / amt_collect.STATE_FILE_NAME).is_file())
        self.assertTrue((target / amt_collect.STATUS_HTML_NAME).is_file())

    def test_refresh_rejects_relative_or_control_python(self) -> None:
        for bad in ("python3", "rel/python", "/usr/bin/py\x01"):
            self.kit.err.truncate(0)
            self.kit.err.seek(0)
            rc = menubar.main(
                ["--mode", "refresh", "--python", bad], host=self.kit.host
            )
            self.assertEqual(rc, 2)
            self.assertIn("absolute path", self.kit.err.getvalue())

    def test_state_summary_row_refuses_symlink(self) -> None:
        target = self.kit.home / "real-state.json"
        target.write_text("{}", encoding="utf-8", newline="\n")
        link = self.kit.home / "link-state.json"
        link.symlink_to(target)
        self.assertEqual(amt_cli._state_summary_row(link), ("state", "unreadable"))

    def test_switch_unbuilt_host_returns_2(self) -> None:
        def failing_host() -> object:
            raise OSError("cannot build host")

        args = menubar.build_parser().parse_args(["--mode", "enable"])
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = amt_cli.run_args(
                args,
                host=None,
                default_host=failing_host,  # type: ignore[arg-type]
                interpreter=str(self.kit.python),
                out=out,
            )
        self.assertEqual(rc, 2)
        self.assertIn("could not switch", out.getvalue())

    def test_build_failure_returns_1(self) -> None:
        with mock.patch.object(
            mk_bundle, "run_build", side_effect=mk_bundle.BuildFailed("boom")
        ):
            rc = menubar.main(
                [
                    "--mode",
                    "build",
                    "--out-dir",
                    str(self.kit.home / "out"),
                    "--no-sign",
                ],
                host=self.kit.host,
            )
        self.assertEqual(rc, 1)
        self.assertIn("ERROR: boom", self.kit.err.getvalue())

    def test_refusal_without_built_host_writes_to_stderr(self) -> None:
        args = menubar.build_parser().parse_args(["--mode", "version"])
        err = io.StringIO()
        with (
            contextlib.redirect_stderr(err),
            mock.patch.object(
                amt_cli.amt_layout, "load_layout", side_effect=mk_bundle.Refused("nope")
            ),
        ):
            rc = amt_cli.run_args(
                args,
                host=None,
                default_host=lambda: self.kit.host,
                interpreter=str(self.kit.python),
                out=io.StringIO(),
            )
        self.assertEqual(rc, 2)
        self.assertIn("ERROR: nope", err.getvalue())

    def test_default_host_is_used_when_host_is_none(self) -> None:
        args = menubar.build_parser().parse_args(["--mode", "uninstall"])
        rc = amt_cli.run_args(
            args,
            host=None,
            default_host=lambda: self.kit.host,
            interpreter=str(self.kit.python),
            out=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertIsInstance(Path(self.kit.host.script), Path)


if __name__ == "__main__":
    unittest.main()
