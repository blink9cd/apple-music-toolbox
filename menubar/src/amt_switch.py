"""`switch`, `kickstart`, `enable`, and `disable` wrappers with strict label allowlists.

`switch_job` toggles strictly the three declared toolbox jobs (`curation_label`,
`backup_label`, and `baseline_label`) and refuses any other label (including the tray's
own) with exit 2 before touching launchd. `kickstart_job` allows only the three scheduled
jobs (`curation_label`, `backup_label`, `baseline_label`),
verifies the agent's plist exists, and invokes `/bin/launchctl kickstart
gui/<uid>/<label>`, under `launchd_agent`'s own limit for one launchctl call, so Runner
TCC grants are preserved. `switch_own` toggles the tray's own launchd agent through
`menubar_kit`.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit`,
`launchd_agent`, and `signed_app` on `sys.path`.
"""

from __future__ import annotations

import subprocess
from typing import Final

import amt_config
import amt_layout
import launchd_agent
import mk_layout
import mk_switch
from app_host import Host

#: The command name every switch or kickstart outcome line starts with.
SWITCH_TOOL: Final = "apple-music-toolbox"
#: Family prefix passed to `mk_switch.switch_agent` after exact-label validation.
_LABEL_PREFIX: Final = "local."
#: Bound on one `launchctl kickstart` call, in seconds.
KICKSTART_TIMEOUT_S: Final = launchd_agent.LAUNCHCTL_TIMEOUT_S
#: Exit code for a kickstart command failure (timeout, OS error, or non-zero exit).
_EXIT_FAILED: Final = 1


def switch_job(
    host: Host,
    layout: mk_layout.Layout,
    *,
    label: str,
    on: bool,
) -> int:
    """Toggle one allowlisted toolbox job on or off; 0 switched, 2 refused."""
    allowed = amt_layout.job_labels(layout)
    if label not in allowed:
        error = ValueError(
            f"{label} is not an allowed toolbox job ({', '.join(allowed)})"
        )
        return mk_switch.report_failure(
            host.out, host.err, tool=SWITCH_TOOL, on=on, error=error
        )
    return mk_switch.switch_agent(
        host, layout, label, tool=SWITCH_TOOL, prefix=_LABEL_PREFIX, on=on
    )


def _kickstart_error(host: Host, reason: str, code: int) -> int:
    """Print the one-line kickstart failure to stdout and ERROR to stderr; return `code`."""
    print(f"{SWITCH_TOOL}: could not kickstart: {reason}", file=host.out)
    print(f"ERROR: {reason}", file=host.err)
    return code


def kickstart_job(
    host: Host,
    layout: mk_layout.Layout,
    *,
    label: str,
) -> int:
    """Kickstart an installed scheduled toolbox job (`curation`, `backup`, or `baseline`).

    Returns 0 on success, 1 on a launchctl failure, 2 when `label` is not allowlisted or
    its LaunchAgent plist is missing, and 75 when launchctl only ran out of time, so the
    job may have started.
    """
    scheduled = (
        layout.extras[amt_layout.CURATION_LABEL_KEY],
        layout.extras[amt_layout.BACKUP_LABEL_KEY],
        layout.extras[amt_layout.BASELINE_LABEL_KEY],
    )
    if label not in scheduled:
        return _kickstart_error(
            host,
            f"{label} is not a scheduled toolbox job ({', '.join(scheduled)})",
            mk_switch.EXIT_CANNOT,
        )
    plist = layout.paths(host.home).launch_agents_dir / f"{label}.plist"
    if not amt_config.is_real_file(plist):
        return _kickstart_error(
            host,
            f"{label} has no plist in the LaunchAgents folder",
            mk_switch.EXIT_CANNOT,
        )
    argv = launchd_agent.kickstart_argv(host.launchctl.uid, label)
    try:
        done = host.launchctl.run(argv, KICKSTART_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return _kickstart_error(
            host,
            f"launchctl kickstart timed out after {KICKSTART_TIMEOUT_S:g} s",
            launchd_agent.EXIT_TIMED_OUT,
        )
    except OSError as error:
        return _kickstart_error(host, f"launchctl could not run: {error}", _EXIT_FAILED)
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        detail = f": {lines[0]}" if lines else ""
        return _kickstart_error(
            host, f"launchctl kickstart exited {done.returncode}{detail}", _EXIT_FAILED
        )
    print(f"{SWITCH_TOOL}: kickstarted {label}", file=host.out)
    return 0


def switch_own(host: Host, layout: mk_layout.Layout, *, on: bool) -> int:
    """Toggle the tray's own launchd agent on or off; 0 switched, 2 could not."""
    return mk_switch.switch_own(host, layout, tool=SWITCH_TOOL, on=on)


def report_unbuilt(*, on: bool, error: BaseException) -> int:
    """Print the could-not switch line on standard streams when no host was built."""
    return mk_switch.report_unbuilt(tool=SWITCH_TOOL, on=on, error=error)
