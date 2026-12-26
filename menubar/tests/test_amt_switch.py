"""Tests for `amt_switch`: strict job allowlists, kickstart, and own-agent switch."""

from __future__ import annotations

import contextlib
import io
import subprocess
import unittest

import _amt_fixtures as fx
import amt_switch
import launchd_agent

SCROBBLER = "local.listensmith.scrobbler"
CURATION = "local.music-curation-export.daily"
BACKUP = "local.music-backup-check.daily"
BASELINE = "local.music-play-count-baseline.daily"


class SwitchJobTest(unittest.TestCase):
    """Verify `switch_job` strictly allowlists the four toolbox job labels."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_switches_all_four_allowlisted_jobs_off_and_on(self) -> None:
        for label in (SCROBBLER, CURATION, BACKUP, BASELINE):
            with self.subTest(label=label):
                self.kit.put_plist(label)
                self.assertEqual(
                    amt_switch.switch_job(
                        self.kit.host, self.kit.layout, label=label, on=False
                    ),
                    0,
                )
                self.assertEqual(
                    amt_switch.switch_job(
                        self.kit.host, self.kit.layout, label=label, on=True
                    ),
                    0,
                )
        out = self.kit.out.getvalue()
        for label in (SCROBBLER, CURATION, BACKUP, BASELINE):
            self.assertIn(f"{amt_switch.SWITCH_TOOL}: switched off {label}", out)
            self.assertIn(f"{amt_switch.SWITCH_TOOL}: switched on {label}", out)

    def test_refuses_unknown_label_without_touching_launchd(self) -> None:
        other = "local.other-agent"
        self.kit.put_plist(other)
        code = amt_switch.switch_job(
            self.kit.host, self.kit.layout, label=other, on=True
        )
        self.assertEqual(code, 2)
        first = self.kit.out.getvalue().splitlines()[0]
        self.assertTrue(
            first.startswith(f"{amt_switch.SWITCH_TOOL}: could not switch on: "), first
        )
        self.assertIn("ERROR:", self.kit.err.getvalue())
        self.assertEqual(self.kit.switch_calls, [])

    def test_refuses_own_label_without_touching_launchd(self) -> None:
        self.kit.put_app()
        code = amt_switch.switch_job(
            self.kit.host,
            self.kit.layout,
            label=self.kit.layout.launchd_label,
            on=False,
        )
        self.assertEqual(code, 2)
        self.assertEqual(self.kit.switch_calls, [])

    def test_refuses_missing_plist(self) -> None:
        code = amt_switch.switch_job(
            self.kit.host, self.kit.layout, label=CURATION, on=False
        )
        self.assertEqual(code, 2)
        self.assertIn("no plist", self.kit.out.getvalue())
        self.assertEqual(self.kit.switch_calls, [])


class KickstartJobTest(unittest.TestCase):
    """Verify `kickstart_job` strictly allowlists scheduled jobs and bounds launchctl."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_kickstarts_scheduled_jobs_with_launchd_agents_own_limit(self) -> None:
        uid = self.kit.host.launchctl.uid
        for label in (CURATION, BACKUP, BASELINE):
            with self.subTest(label=label):
                self.kit.put_plist(label)
                code = amt_switch.kickstart_job(
                    self.kit.host, self.kit.layout, label=label
                )
                self.assertEqual(code, 0)
        self.assertEqual(
            self.kit.kickstarts,
            [
                ["/bin/launchctl", "kickstart", f"gui/{uid}/{CURATION}"],
                ["/bin/launchctl", "kickstart", f"gui/{uid}/{BACKUP}"],
                ["/bin/launchctl", "kickstart", f"gui/{uid}/{BASELINE}"],
            ],
        )
        self.assertEqual(
            self.kit.kickstart_timeouts, [launchd_agent.LAUNCHCTL_TIMEOUT_S] * 3
        )
        self.assertEqual(
            self.kit.out.getvalue(),
            f"{amt_switch.SWITCH_TOOL}: kickstarted {CURATION}\n"
            f"{amt_switch.SWITCH_TOOL}: kickstarted {BACKUP}\n"
            f"{amt_switch.SWITCH_TOOL}: kickstarted {BASELINE}\n",
        )

    def test_refuses_scrobbler_label_without_touching_launchd(self) -> None:
        self.kit.put_plist(SCROBBLER)
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=SCROBBLER)
        self.assertEqual(code, 2)
        self.assertIn("could not kickstart", self.kit.out.getvalue())
        self.assertIn("ERROR:", self.kit.err.getvalue())
        self.assertEqual(self.kit.kickstarts, [])

    def test_refuses_unknown_label_without_touching_launchd(self) -> None:
        code = amt_switch.kickstart_job(
            self.kit.host, self.kit.layout, label="local.other.job"
        )
        self.assertEqual(code, 2)
        self.assertEqual(self.kit.kickstarts, [])

    def test_refuses_missing_plist_without_touching_launchd(self) -> None:
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=CURATION)
        self.assertEqual(code, 2)
        self.assertIn("no plist", self.kit.out.getvalue())
        self.assertEqual(self.kit.kickstarts, [])

    def test_kickstart_nonzero_exit_with_stderr_returns_1(self) -> None:
        self.kit.put_plist(CURATION)
        self.kit.kickstart_rc = 3
        self.kit.kickstart_err = "Could not find service\n"
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=CURATION)
        self.assertEqual(code, 1)
        self.assertIn("Could not find service", self.kit.out.getvalue())
        self.assertIn("ERROR:", self.kit.err.getvalue())

    def test_kickstart_nonzero_exit_without_stderr_returns_1(self) -> None:
        self.kit.put_plist(BACKUP)
        self.kit.kickstart_rc = 1
        self.kit.kickstart_err = ""
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=BACKUP)
        self.assertEqual(code, 1)
        self.assertIn("exited 1", self.kit.out.getvalue())

    def test_kickstart_timeout_returns_75(self) -> None:
        self.kit.put_plist(CURATION)
        self.kit.kickstart_answer = subprocess.TimeoutExpired(["/bin/launchctl"], 30.0)
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=CURATION)
        self.assertEqual(code, launchd_agent.EXIT_TIMED_OUT)
        self.assertIn("timed out", self.kit.out.getvalue())

    def test_kickstart_oserror_returns_1(self) -> None:
        self.kit.put_plist(BACKUP)
        self.kit.kickstart_answer = OSError("no launchctl")
        code = amt_switch.kickstart_job(self.kit.host, self.kit.layout, label=BACKUP)
        self.assertEqual(code, 1)
        self.assertIn("could not run", self.kit.out.getvalue())


class SwitchOwnTest(unittest.TestCase):
    """Verify `switch_own` and `report_unbuilt`."""

    def setUp(self) -> None:
        self.kit = fx.make_kit(self)

    def test_switch_own_disables_and_enables_tray(self) -> None:
        self.kit.put_app()
        self.assertEqual(
            amt_switch.switch_own(self.kit.host, self.kit.layout, on=False), 0
        )
        self.assertEqual(
            amt_switch.switch_own(self.kit.host, self.kit.layout, on=True), 0
        )
        self.assertEqual(
            self.kit.out.getvalue(),
            f"{amt_switch.SWITCH_TOOL}: switched off\n"
            f"{amt_switch.SWITCH_TOOL}: switched on\n",
        )

    def test_report_unbuilt_prints_could_not_line(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = amt_switch.report_unbuilt(on=True, error=OSError("no launchctl"))
        self.assertEqual(code, 2)
        self.assertEqual(
            out.getvalue(),
            f"{amt_switch.SWITCH_TOOL}: could not switch on: no launchctl\n",
        )
        self.assertEqual(err.getvalue(), "ERROR: no launchctl\n")


if __name__ == "__main__":
    unittest.main()
