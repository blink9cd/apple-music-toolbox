"""Tests for `amt_install`: settings contract, install refusals, and uninstall."""

from __future__ import annotations

import json
import plistlib
import stat
import sys
import unittest
from pathlib import Path

import _amt_fixtures as fx
import amt_install
import mk_bundle

SCRIPT = Path("/checkout/projects/apple_music_toolbox/menubar/menubar.py")
PYTHON = "/venv/bin/python3"


class SettingsTest(unittest.TestCase):
    """Verify format-1 settings schema, path derivation, and serialization."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_build_settings_holds_contract_keys(self) -> None:
        home = self.kit.home
        document = amt_install.build_settings(
            self.kit.host, self.kit.layout, PYTHON, SCRIPT
        )
        data_dir = (
            home / "Library" / "Application Support" / "apple_music_toolbox" / "menubar"
        )
        self.assertEqual(
            document,
            {
                "format": 1,
                "python": PYTHON,
                "menubar_script": str(SCRIPT),
                "state_file": str(data_dir / "state.json"),
                "status_html": str(data_dir / "status.html"),
                "scrobbler_log": str(
                    home
                    / "Library"
                    / "Application Support"
                    / "listensmith"
                    / "scrobbler"
                    / "logs"
                    / "err.log"
                ),
                "watch_paths": [
                    str(
                        home
                        / "Library"
                        / "Application Support"
                        / "listensmith"
                        / "scrobbler"
                        / "state"
                        / "status.json"
                    ),
                    str(
                        home
                        / "Library"
                        / "Application Support"
                        / "apple_music_toolbox"
                        / "backup_check"
                        / "status.json"
                    ),
                    str(
                        home
                        / "Library"
                        / "Application Support"
                        / "apple_music_toolbox"
                        / "curation_export"
                        / "config.json"
                    ),
                    str(
                        home
                        / "Library"
                        / "Application Support"
                        / "apple_music_toolbox"
                        / "play_count_baseline"
                        / "state.json"
                    ),
                ],
            },
        )

    def test_document_bytes_are_sorted_json_with_one_newline(self) -> None:
        data = amt_install.document_bytes({"b": 1, "a": [2]})
        self.assertEqual(data, b'{\n  "a": [\n    2\n  ],\n  "b": 1\n}\n')

    def test_agent_environment_returns_empty_when_fstab_is_none(self) -> None:
        self.assertEqual(amt_install.agent_environment(self.kit.home, None), {})


@unittest.skipIf(sys.platform == "win32", "installing a macOS tray needs POSIX")
class InstallTest(unittest.TestCase):
    """Verify install writes settings and plist with empty env and refuses bad state."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)
        self.kit.write_identity()

    def _install(
        self, python: str | None = None, entry_script: Path | None = None
    ) -> int:
        chosen = str(self.kit.python) if python is None else python
        return amt_install.install(self.kit.host, self.kit.layout, chosen, entry_script)

    def _nothing_written(self) -> None:
        self.assertFalse(self.kit.paths.settings_file.exists())
        self.assertFalse(self.kit.paths.launch_agent_plist.exists())
        self.assertNotIn("bootstrap", self.kit.log)

    def test_install_writes_settings_at_mode_0600_and_empty_extra_env(self) -> None:
        self.assertEqual(self._install(), 0)
        script = self.kit.host.script.resolve()
        expected = amt_install.build_settings(
            self.kit.host, self.kit.layout, str(self.kit.python), script
        )
        self.assertEqual(json.loads(self.kit.settings_text()), expected)
        mode = stat.S_IMODE(self.kit.paths.settings_file.stat().st_mode)
        self.assertEqual(mode, 0o600)
        plist = plistlib.loads(self.kit.paths.launch_agent_plist.read_bytes())
        executable = mk_bundle.bundle_executable(
            self.kit.paths.app_bundle, self.kit.layout
        )
        self.assertEqual(plist["ProgramArguments"], [str(executable)])
        self.assertEqual(set(plist.get("EnvironmentVariables", {}).keys()), {"PATH"})
        self.assertIn("loaded it under launchd", self.kit.out.getvalue())

    def test_install_uses_explicit_entry_script_when_provided(self) -> None:
        alt = self.kit.host.script.parent / "alt_menubar.py"
        alt.write_text("", encoding="utf-8", newline="\n")
        self.assertEqual(self._install(entry_script=alt), 0)
        saved = json.loads(self.kit.settings_text())
        self.assertEqual(saved["menubar_script"], str(alt.resolve()))

    def test_refuses_linked_worktree_before_anything_is_written(self) -> None:
        self.kit.tools.git_dir = ".git/worktrees/x"
        with self.assertRaisesRegex(mk_bundle.Refused, "linked git worktree"):
            self._install()
        self._nothing_written()

    def test_refuses_relative_interpreter_before_anything_is_written(self) -> None:
        with self.assertRaisesRegex(mk_bundle.Refused, "not an absolute path"):
            self._install(python="python3")
        self._nothing_written()

    @unittest.skipIf(sys.platform == "win32", "installing a macOS tray needs POSIX")
    def test_missing_signing_setting_falls_back_to_adhoc_with_warning(self) -> None:
        self.kit.paths.signing_config.unlink()
        self.assertEqual(self._install(), 0)
        (sign_call,) = [call for call in self.kit.tools.calls if "--sign" in call]
        self.assertEqual(sign_call[sign_call.index("--sign") + 1], "-")
        self.assertIn("ad-hoc", self.kit.err.getvalue())

    def test_refuses_malformed_signing_setting_before_anything_is_written(self) -> None:
        self.kit.paths.signing_config.write_text(
            "not toml = [\n", encoding="utf-8", newline="\n"
        )
        with self.assertRaises(mk_bundle.Refused):
            self._install()
        self._nothing_written()

    def test_refuses_symlinked_settings_before_anything_is_written(self) -> None:
        self.kit.paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
        self.kit.paths.settings_file.symlink_to(self.kit.home / "elsewhere")
        with self.assertRaises(mk_bundle.Refused):
            self._install()
        self.assertFalse(self.kit.paths.launch_agent_plist.exists())


class UninstallTest(unittest.TestCase):
    """Verify uninstall removes the agent plist and keeps the app and settings."""

    def test_uninstall_removes_agent_and_returns_zero(self) -> None:
        kit = fx.make_kit(self)
        kit.put_app()
        code = amt_install.uninstall(kit.host, kit.layout)
        self.assertEqual(code, 0)
        self.assertFalse(kit.paths.launch_agent_plist.exists())
        self.assertTrue(kit.paths.settings_file.is_file())
        self.assertEqual(kit.launchd.loaded, set())


if __name__ == "__main__":
    unittest.main()
