"""CLI pairing and dispatch tests for lifecycle, repair, and token-fix modes."""

from __future__ import annotations

import json
import unittest
from unittest import mock

import _amt_fixtures as fx
import amt_cli
import menubar


class CliLifecycleTest(unittest.TestCase):
    """Verify option pairing and dispatch for new GUI/CLI parity modes."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_pairing_refuses_bad_component_and_action_combinations(self) -> None:
        bad = [
            ["--mode", "manage-component"],
            ["--mode", "manage-component", "--component", "runner"],
            ["--mode", "manage-component", "--action", "install"],
            ["--mode", "status", "--component", "runner"],
            ["--mode", "status", "--action", "install"],
        ]
        for argv in bad:
            self.assertEqual(menubar.main(argv, host=self.kit.host), 2, argv)

    def test_manage_component_repair_settings_and_fix_token_dispatch(self) -> None:
        with mock.patch.object(
            amt_cli.amt_lifecycle,
            "manage_component",
            return_value={"ok": True, "exit_code": 0, "summary": "ok"},
        ) as mocked:
            rc = menubar.main(
                [
                    "--mode",
                    "manage-component",
                    "--component",
                    "runner",
                    "--action",
                    "reinstall",
                    "--python",
                    str(self.kit.python),
                ],
                host=self.kit.host,
            )
        self.assertEqual(rc, 0)
        self.assertEqual(mocked.call_args.kwargs["component"], "runner")
        self.assertEqual(mocked.call_args.kwargs["action"], "reinstall")

        with mock.patch.object(
            amt_cli.amt_lifecycle,
            "repair_settings",
            return_value={"ok": True, "summary": "repaired"},
        ):
            rc_rep = menubar.main(
                ["--mode", "repair-settings", "--python", str(self.kit.python)],
                host=self.kit.host,
            )
        self.assertEqual(rc_rep, 0)

        with mock.patch.object(
            amt_cli.amt_lifecycle,
            "fix_token_permissions",
            return_value={"ok": False, "summary": "denied"},
        ):
            rc_tok = menubar.main(
                ["--mode", "fix-token-permissions"], host=self.kit.host
            )
        self.assertEqual(rc_tok, 1)

    def test_config_set_scrobbler_target_and_reapply_response(self) -> None:
        payload = json.dumps({"store_port": 48001, "relay_port": 48002})
        rc = menubar.main(
            [
                "--mode",
                "config-set",
                "--target",
                "scrobbler",
                "--config-json",
                payload,
            ],
            host=self.kit.host,
        )
        self.assertEqual(rc, 0)
        out_doc = json.loads(self.kit.out.getvalue())
        self.assertEqual(out_doc["config"]["store_port"], 48001)

        # Corrupt previous config.json does not block saving a valid new one.
        import amt_config

        bad_prev = amt_config.config_path(self.kit.home, "play_count_baseline")
        bad_prev.parent.mkdir(parents=True, exist_ok=True)
        bad_prev.write_text("{corrupt", encoding="utf-8", newline="\n")
        self.kit.out.seek(0)
        self.kit.out.truncate()
        rc_fix = menubar.main(
            [
                "--mode",
                "config-set",
                "--target",
                "play_count_baseline",
                "--config-json",
                json.dumps({"max_age_days": 7, "hour": 7, "minute": 15}),
            ],
            host=self.kit.host,
        )
        self.assertEqual(rc_fix, 0)

        # Updating an existing valid config reads previous hour/minute for reapply.
        self.kit.out.seek(0)
        self.kit.out.truncate()
        rc_upd = menubar.main(
            [
                "--mode",
                "config-set",
                "--target",
                "play_count_baseline",
                "--config-json",
                json.dumps({"max_age_days": 7, "hour": 8, "minute": 15}),
            ],
            host=self.kit.host,
        )
        self.assertEqual(rc_upd, 0)


if __name__ == "__main__":
    unittest.main()
