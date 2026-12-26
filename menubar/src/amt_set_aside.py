"""Set refused plays aside, put them back, or retry them through the scrobbler's own tool.

`scrobbler.py set-aside`, `put-back`, and `retry` own the records, the folders they move
between, and the `O_NOFOLLOW` folder lock their moves share; these modes run one and pass
its JSON object on.

Entry point assumptions: imported after `amt_libs.install` has placed the shared libraries
on `sys.path`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Final

import amt_layout
import launchd_agent
from amt_answers import first_line
from app_host import Host

#: How long one move may run: far past the 10 s the tool itself waits for another move.
MOVE_TIMEOUT_S: Final = 60.0
_EXIT_FAILED: Final = 1


def _failed(host: Host, message: str, code: int) -> int:
    """Print `message` as one ERROR line and return `code`."""
    print(f"ERROR: {message.removeprefix('ERROR: ')}", file=host.err)
    return code


def _run_command(
    host: Host, *, python: str, toolbox_root: Path, command: str, entry: str | None
) -> int:
    """Run `scrobbler.py <command>` for one play or all, printing its JSON outcome."""
    if entry is not None and "\x00" in entry:
        return _failed(host, "entry name must not contain a NUL byte", 2)
    script = amt_layout.sibling_tool(toolbox_root, "scrobbler", "scrobbler.py")
    which = "--all" if entry is None else f"--entry={entry}"
    try:
        done = host.run(
            [python, str(script), command, which],
            cwd=toolbox_root,
            timeout=MOVE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        late = f"{command} did not finish in {MOVE_TIMEOUT_S:g} s"
        return _failed(host, late, launchd_agent.EXIT_TIMED_OUT)
    except ValueError as error:
        return _failed(host, f"{command} could not run: {error}", 2)
    except OSError as error:
        return _failed(host, f"{command} could not run: {error}", _EXIT_FAILED)
    try:
        outcome = json.loads(done.stdout)
    except (ValueError, RecursionError):
        outcome = None
    if not isinstance(outcome, dict):
        why = first_line(done.stderr) or f"{command} exited {done.returncode}"
        return _failed(host, why, done.returncode or _EXIT_FAILED)
    print(json.dumps(outcome, indent=2, sort_keys=True), file=host.out)
    return done.returncode


def move(
    host: Host, *, python: str, toolbox_root: Path, entry: str | None, back: bool
) -> int:
    """Set the play `entry` aside, or every one when None; with `back`, put it back.

    Prints the tool's outcome. Returns 0, 1 when a play could not be moved or the tool
    failed, 2 for a name that is no play's, and 75 when only time ran out.
    """
    command = "put-back" if back else "set-aside"
    return _run_command(
        host, python=python, toolbox_root=toolbox_root, command=command, entry=entry
    )


def retry(host: Host, *, python: str, toolbox_root: Path, entry: str | None) -> int:
    """Move refused play `entry` (or every regular one when None) back into `queue/`.

    Delegates to `scrobbler.py retry`, sharing its `O_NOFOLLOW` folder lock and
    non-overwriting semantics. Returns 0, 1, 2, or 75 as `move` does.
    """
    return _run_command(
        host, python=python, toolbox_root=toolbox_root, command="retry", entry=entry
    )
