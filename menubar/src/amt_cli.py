"""Option pairing and mode dispatch for `menubar.py`.

Invalid option/mode combinations exit 2 with one `ERROR:` line; build, signing, launchd,
and filesystem failures exit 1. `switch`, `enable`, and `disable` print a single outcome
line on stdout for the Swift app to display and exit 0 (switched) or 2 (could not switch).
`kickstart` prints one outcome line and exits 0 (kickstarted), 1 (launchctl failed), or
2 (refused).

Entry point assumptions: imported by `menubar.py` after `amt_libs.install` has placed the
shared libraries on `sys.path`.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Final, TextIO

import amt_bundle
import amt_collect
import amt_install
import amt_layout
import amt_status
import amt_switch
import app_host
import atomic_write
import launchd_agent
import mk_bundle
import mk_layout
import mk_status

#: Exit code for a build, signing, launchd, or filesystem failure.
EXIT_FAILED: Final = 1
#: Exit code for a usage error, refusal, or switch failure.
EXIT_CANNOT: Final = 2
_FAILURES: Final = (mk_bundle.BuildFailed, launchd_agent.LaunchdError, OSError)
_REFUSALS: Final = (mk_bundle.Refused, mk_layout.LayoutError)
#: Maximum accepted size (64 KiB) when reading `state.json` for a status summary.
_STATE_MAX_BYTES: Final = 64 * 1024

#: Lazy host builder, invoked only by modes that touch the machine.
HostSource = Callable[[], app_host.Host]
#: Switch callback taking the resolved host and layout.
SwitchCall = Callable[[app_host.Host, mk_layout.Layout], int]


class UsageError(Exception):
    """An option given with a mode it does not belong to, or a missing required option."""


def check_pairing(args: argparse.Namespace) -> None:
    """Refuse options paired with the wrong mode or missing mode-required options."""
    if args.mode == "build" and args.out_dir is None:
        raise UsageError("--mode build needs --out-dir")
    if args.mode != "build" and (args.out_dir is not None or args.sign is not None):
        raise UsageError("--out-dir and --sign/--no-sign are for --mode build only")
    if args.mode != "status" and args.format != "table":
        raise UsageError(f"--format {args.format} is for --mode status only")
    if args.mode == "switch" and (args.agent is None or args.state is None):
        raise UsageError("--mode switch needs --agent and --state")
    if args.mode != "switch" and args.state is not None:
        raise UsageError("--state is for --mode switch only")
    if args.mode == "kickstart" and args.agent is None:
        raise UsageError("--mode kickstart needs --agent")
    if args.mode not in ("switch", "kickstart") and args.agent is not None:
        raise UsageError("--agent is for --mode switch or --mode kickstart only")
    if args.mode not in ("install", "refresh") and args.python is not None:
        raise UsageError("--python is for --mode install or --mode refresh only")
    if args.mode != "refresh" and args.state_dir is not None:
        raise UsageError("--state-dir is for --mode refresh only")


def _state_summary_row(state_file: Path) -> mk_status.Row | None:
    """Return a `("state", ...)` summary row when `state_file` exists, else None."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            state_file, max_bytes=_STATE_MAX_BYTES
        ).data
        doc = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return ("state", "unreadable")
    if not isinstance(doc, dict) or doc.get("format") != amt_collect.STATE_FORMAT:
        return ("state", "unsupported format")
    generated = doc.get("generated_at")
    jobs = doc.get("jobs")
    installed = (
        sum(1 for j in jobs if isinstance(j, dict) and j.get("installed") is True)
        if isinstance(jobs, list)
        else 0
    )
    stamp = generated if isinstance(generated, str) and generated else "unknown"
    return ("state", f"{installed} installed job(s), updated {stamp}")


def _status(host: app_host.Host, form: str) -> int:
    """Print the health report in `form` and return its exit code."""
    layout = amt_layout.load_layout()
    report = amt_status.gather_status(host, layout)
    extra = _state_summary_row(
        layout.paths(host.home).data_dir / amt_collect.STATE_FILE_NAME
    )
    if extra is not None:
        report = dataclasses.replace(report, rows=(*report.rows, extra))
    if form == "json":
        print(mk_status.report_json(report), file=host.out)
    else:
        for line in mk_status.format_lines(report):
            print(line, file=host.out)
    return report.exit_code


def _switching(source: HostSource, call: SwitchCall, *, on: bool) -> int:
    """Run a switch call; a host or layout that cannot be built prints one line."""
    try:
        host = source()
        layout = amt_layout.load_layout()
    except (ValueError, launchd_agent.LaunchdError, OSError) as error:
        return amt_switch.report_unbuilt(on=on, error=error)
    return call(host, layout)


def _run_switch(args: argparse.Namespace, source: HostSource) -> int:
    """Dispatch `switch`, `enable`, and `disable`."""
    if args.mode == "switch":
        on = args.state == "on"
        label: str = args.agent
        return _switching(
            source,
            lambda host, layout: amt_switch.switch_job(
                host, layout, label=label, on=on
            ),
            on=on,
        )
    on = args.mode == "enable"
    return _switching(
        source,
        lambda host, layout: amt_switch.switch_own(host, layout, on=on),
        on=on,
    )


def _run_hosted(args: argparse.Namespace, host: app_host.Host, interpreter: str) -> int:
    """Dispatch `build`, `install`, `uninstall`, `status`, `kickstart`, and `refresh`."""
    layout = amt_layout.load_layout()
    python = interpreter if args.python is None else str(args.python)
    if args.mode == "build":
        sign = True if args.sign is None else bool(args.sign)
        return amt_bundle.run_build(host, layout, args.out_dir, sign=sign)
    if args.mode == "install":
        return amt_install.install(host, layout, python)
    if args.mode == "uninstall":
        return amt_install.uninstall(host, layout)
    if args.mode == "kickstart":
        return amt_switch.kickstart_job(host, layout, label=args.agent)
    if args.mode == "refresh":
        if (
            any(ord(ch) < 32 or ord(ch) == 127 for ch in python)
            or not Path(python).is_absolute()
        ):
            raise UsageError(
                "--python must be an absolute path without control characters"
            )
        toolbox_root = host.script.resolve().parents[1]
        return amt_collect.refresh(
            host,
            layout,
            python=python,
            toolbox_root=toolbox_root,
            state_dir=args.state_dir,
        )
    return _status(host, args.format)


def run_mode(
    args: argparse.Namespace, source: HostSource, *, interpreter: str, out: TextIO
) -> int:
    """Execute the parsed CLI mode, building the host only when needed."""
    if args.mode == "version":
        print(amt_layout.load_layout().version, file=out)
        return 0
    if args.mode in ("switch", "enable", "disable"):
        return _run_switch(args, source)
    return _run_hosted(args, source(), interpreter)


def _report(
    error: Exception,
    built: list[app_host.Host],
    given: app_host.Host | None,
    code: int,
) -> int:
    """Print `error` as one ERROR line on stderr and return `code`."""
    owner_host = built[0] if built else given
    print(
        f"ERROR: {error}",
        file=owner_host.err if owner_host is not None else sys.stderr,
    )
    return code


def run_args(
    args: argparse.Namespace,
    *,
    host: app_host.Host | None,
    default_host: HostSource,
    interpreter: str,
    out: TextIO,
) -> int:
    """Validate `args`, run one mode, and return its exit code."""
    built: list[app_host.Host] = []

    def source() -> app_host.Host:
        built.append(host if host is not None else default_host())
        return built[-1]

    try:
        check_pairing(args)
        return run_mode(args, source, interpreter=interpreter, out=out)
    except (UsageError, *_REFUSALS) as error:
        return _report(error, built, host, EXIT_CANNOT)
    except _FAILURES as error:
        return _report(error, built, host, EXIT_FAILED)
