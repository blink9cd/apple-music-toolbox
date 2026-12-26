"""Each limit in the tray's `Commands.swift` holds the limits of the work inside it."""

from __future__ import annotations

import math
import re
import unittest
from pathlib import Path

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_collect
import amt_lifecycle
import amt_switch
import amt_workflows
import launchd_agent

_COMMANDS = (
    Path(__file__).resolve().parents[1] / "app/Sources/ToolboxCore/Commands.swift"
)
#: What a command needs beside its bounded calls on a busy machine: Python's own start,
#: the kills, and the writes.
_OVERHEAD_S = 60.0
_PROBES = 5


def _swift_limit(name: str) -> float:
    """The number `Commands.swift` gives the constant `name`."""
    found = re.search(rf"let {name}: Double = (\d+)\n", _COMMANDS.read_text("utf-8"))
    assert found is not None, name
    return float(found.group(1))


class LimitsTest(unittest.TestCase):
    """An outer limit that ends first would turn a slow answer into a lost one."""

    def test_refresh_holds_every_probe(self) -> None:
        rounds = math.ceil(_PROBES / amt_collect.PROBES_AT_ONCE)
        inside = rounds * amt_collect.COMMAND_TIMEOUT_S
        self.assertGreaterEqual(
            _swift_limit("refreshTimeoutSeconds"), inside + _OVERHEAD_S
        )

    def test_kickstart_holds_one_launchctl_call(self) -> None:
        self.assertEqual(
            amt_switch.KICKSTART_TIMEOUT_S, launchd_agent.LAUNCHCTL_TIMEOUT_S
        )
        self.assertGreaterEqual(
            _swift_limit("kickstartTimeoutSeconds"),
            amt_switch.KICKSTART_TIMEOUT_S + _OVERHEAD_S,
        )

    def test_a_workflow_holds_its_run_and_its_import(self) -> None:
        inside = amt_workflows.WORKFLOW_TIMEOUT_S + amt_workflows.IMPORT_TIMEOUT_S
        self.assertGreaterEqual(
            _swift_limit("workflowTimeoutSeconds"), inside + _OVERHEAD_S
        )

    def test_the_interactive_modes_hold_a_slow_start(self) -> None:
        self.assertGreaterEqual(
            _swift_limit("interactiveTimeoutSeconds"), 2 * _OVERHEAD_S
        )

    def test_lifecycle_holds_its_bounded_run(self) -> None:
        self.assertGreaterEqual(
            _swift_limit("lifecycleTimeoutSeconds"),
            amt_lifecycle.LIFECYCLE_TIMEOUT_S + _OVERHEAD_S,
        )


if __name__ == "__main__":
    unittest.main()
