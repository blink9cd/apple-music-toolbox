"""Option pairing and mode dispatch for `menubar.py`.

Invalid option/mode combinations exit 2 with one `ERROR:` line; build, signing, launchd,
and filesystem failures exit 1. `switch`, `enable`, and `disable` print a single outcome
line on stdout for the Swift app to display and exit 0 (switched) or 2 (could not switch).
`kickstart` prints one outcome line and exits 0 (kickstarted), 1 (launchctl failed),
2 (refused), or 75 (launchctl ran out of time).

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
import amt_config
import amt_install
import amt_layout
import amt_lifecycle
import amt_refused
import amt_set_aside
import amt_status
import amt_switch
import amt_workflows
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
_REFUSALS: Final = (
    mk_bundle.Refused,
    mk_layout.LayoutError,
    amt_config.ConfigError,
    amt_workflows.WorkflowError,
    amt_lifecycle.LifecycleError,
)

#: The modes that act on refused plays: one (`--entry`) or every one (`--all`).
_REFUSED_ACTIONS: Final = ("refused-retry", "refused-set-aside", "refused-put-back")

#: Lazy host builder, invoked only by modes that touch the machine.
HostSource = Callable[[], app_host.Host]
#: Switch callback taking the resolved host and layout.
SwitchCall = Callable[[app_host.Host, mk_layout.Layout], int]


class UsageError(Exception):
    """An option given with a mode it does not belong to, or a missing required option."""


def _reject_nul_options(args: argparse.Namespace) -> None:
    """Refuse any string or Path CLI option containing a NUL byte."""
    for value in vars(args).values():
        if isinstance(value, (str, Path)) and "\x00" in str(value):
            raise UsageError("CLI options must not contain NUL bytes")


def check_pairing(args: argparse.Namespace) -> None:
    """Refuse options paired with the wrong mode or missing mode-required options."""
    _reject_nul_options(args)
    portable_formula = getattr(args, "portable_formula", None)
    secure_timestamp = bool(getattr(args, "secure_timestamp", False))
    notarize_profile = getattr(args, "notarize_profile", None)
    signing_config = getattr(args, "signing_config", None)
    if args.mode == "build" and args.out_dir is None:
        raise UsageError("--mode build needs --out-dir")
    if args.mode != "build" and (
        args.out_dir is not None
        or args.sign is not None
        or portable_formula is not None
        or secure_timestamp
        or notarize_profile is not None
        or signing_config is not None
    ):
        raise UsageError(
            "--out-dir, --sign/--no-sign, --portable-formula, --secure-timestamp, "
            "--notarize-profile, and --signing-config are for --mode build only"
        )
    if args.mode == "build" and notarize_profile is not None:
        if args.sign is False or not secure_timestamp:
            raise UsageError(
                "--notarize-profile requires signing and --secure-timestamp"
            )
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
    if (
        args.mode
        not in (
            "install",
            "refresh",
            "run-workflow",
            "manage-component",
            "repair-settings",
        )
        and args.python is not None
    ):
        raise UsageError(
            "--python is for install, refresh, run-workflow, manage-component, "
            "or repair-settings only"
        )
    if args.mode != "refresh" and args.state_dir is not None:
        raise UsageError("--state-dir is for --mode refresh only")
    entry = getattr(args, "entry", None)
    retry_all = bool(getattr(args, "all", False))
    target = getattr(args, "target", None)
    config_json = getattr(args, "config_json", None)
    workflow = getattr(args, "workflow", None)
    workflow_args = getattr(args, "workflow_args", None)
    if args.mode in _REFUSED_ACTIONS:
        if (entry is None and not retry_all) or (entry is not None and retry_all):
            raise UsageError(f"--mode {args.mode} needs either --entry or --all")
    elif entry is not None or retry_all:
        raise UsageError(
            f"--entry and --all are for --mode {', '.join(_REFUSED_ACTIONS)} only"
        )
    if args.mode in ("config-get", "config-set") and target is None:
        raise UsageError(f"--mode {args.mode} needs --target")
    if args.mode not in ("config-get", "config-set") and target is not None:
        raise UsageError("--target is for --mode config-get or --mode config-set only")
    if args.mode == "config-set" and config_json is None:
        raise UsageError("--mode config-set needs --config-json")
    if args.mode != "config-set" and config_json is not None:
        raise UsageError("--config-json is for --mode config-set only")
    if args.mode == "run-workflow" and workflow is None:
        raise UsageError("--mode run-workflow needs --workflow")
    if args.mode != "run-workflow" and (
        workflow is not None or workflow_args is not None
    ):
        raise UsageError(
            "--workflow and --workflow-args are for --mode run-workflow only"
        )
    component = getattr(args, "component", None)
    action = getattr(args, "action", None)
    if args.mode == "manage-component" and (component is None or action is None):
        raise UsageError("--mode manage-component needs --component and --action")
    if args.mode != "manage-component" and (
        component is not None or action is not None
    ):
        raise UsageError(
            "--component and --action are for --mode manage-component only"
        )


def _state_summary_row(state_file: Path) -> mk_status.Row | None:
    """Return a `("state", ...)` summary row when `state_file` exists, else None."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            state_file, max_bytes=amt_collect.STATE_MAX_BYTES
        ).data
        doc = json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return ("state", "unreadable")
    fmt = doc.get("format") if isinstance(doc, dict) else None
    if (
        not isinstance(doc, dict)
        or type(fmt) is not int
        or fmt != amt_collect.STATE_FORMAT
    ):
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


def _parse_json_object(raw: str, *, flag: str) -> dict[str, object]:
    """Decode `raw` as a JSON object, raising `UsageError` when invalid."""
    try:
        parsed = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise UsageError(f"{flag} is not valid JSON: {error}") from error
    if not isinstance(parsed, dict):
        raise UsageError(f"{flag} must be a JSON object")
    return parsed


def _validate_python_path(python: str) -> None:
    """Refuse a relative or control-character-bearing `--python` path."""
    if (
        any(ord(ch) < 32 or ord(ch) == 127 for ch in python)
        or not Path(python).is_absolute()
    ):
        raise UsageError("--python must be an absolute path without control characters")


def _print_json(host: app_host.Host, payload: dict[str, object]) -> None:
    """Write `payload` as formatted UTF-8 JSON to `host.out`."""
    print(json.dumps(payload, indent=2, sort_keys=True), file=host.out)


def _run_interactive_mode(
    args: argparse.Namespace,
    host: app_host.Host,
    layout: mk_layout.Layout,
    python: str,
) -> int | None:
    """Handle GUI backend JSON modes, returning an exit code or None if not handled."""
    if args.mode == "refused-list":
        _print_json(host, amt_refused.list_refused(host.home))
        return 0
    if args.mode == "refused-retry":
        return amt_set_aside.retry(
            host,
            python=python,
            toolbox_root=host.script.resolve().parents[1],
            entry=None if args.all else args.entry,
        )
    if args.mode in _REFUSED_ACTIONS:
        return amt_set_aside.move(
            host,
            python=python,
            toolbox_root=host.script.resolve().parents[1],
            entry=None if args.all else args.entry,
            back=args.mode == "refused-put-back",
        )
    if args.mode == "config-get":
        _print_json(host, amt_config.get_config(host.home, args.target))
        return 0
    if args.mode == "config-set":
        payload = _parse_json_object(args.config_json, flag="--config-json")
        previous: dict[str, object] | None = None
        if args.target != "scrobbler":
            try:
                old = amt_config.get_config(host.home, args.target)
                if old["exists"] is True and isinstance(old["config"], dict):
                    previous = old["config"]
            except amt_config.ConfigError:
                previous = None
        saved = amt_config.set_config(host.home, args.target, payload)
        cfg = saved["config"]
        assert isinstance(cfg, dict)
        reapply = amt_lifecycle.maybe_reapply_schedule(
            host,
            layout,
            python=python,
            toolbox_root=host.script.resolve().parents[1],
            target=args.target,
            previous=previous,
            updated=cfg,
        )
        _print_json(host, {**saved, **reapply})
        return 0
    if args.mode == "run-workflow":
        _validate_python_path(python)
        raw_args = getattr(args, "workflow_args", None)
        wf_args = (
            _parse_json_object(raw_args, flag="--workflow-args")
            if raw_args is not None
            else {}
        )
        toolbox_root = host.script.resolve().parents[1]
        result = amt_workflows.run_workflow(
            host,
            python=python,
            toolbox_root=toolbox_root,
            workflow=args.workflow,
            args=wf_args,
        )
        _print_json(host, result)
        return 0 if result["ok"] is True else EXIT_FAILED
    if args.mode == "doctor":
        toolbox_root = host.script.resolve().parents[1]
        report = amt_workflows.run_doctor(host, layout, toolbox_root=toolbox_root)
        _print_json(host, report)
        return 0 if report["ok"] is True else EXIT_FAILED
    if args.mode == "manage-component":
        _validate_python_path(python)
        outcome = amt_lifecycle.manage_component(
            host,
            layout,
            python=python,
            toolbox_root=host.script.resolve().parents[1],
            component=args.component,
            action=args.action,
        )
        _print_json(host, outcome)
        return 0 if outcome["ok"] is True else EXIT_FAILED
    if args.mode == "repair-settings":
        _validate_python_path(python)
        repaired = amt_lifecycle.repair_settings(host, layout, python=python)
        _print_json(host, repaired)
        return 0
    if args.mode == "fix-token-permissions":
        fixed = amt_lifecycle.fix_token_permissions(host.home)
        _print_json(host, fixed)
        return 0 if fixed["ok"] is True else EXIT_FAILED
    return None


def _run_hosted(args: argparse.Namespace, host: app_host.Host, interpreter: str) -> int:
    """Dispatch hosted CLI modes (`build`, `install`, `refresh`, interactive modes, etc.)."""
    layout = amt_layout.load_layout()
    python = interpreter if args.python is None else str(args.python)
    interactive = _run_interactive_mode(args, host, layout, python)
    if interactive is not None:
        return interactive
    if args.mode == "build":
        sign = True if args.sign is None else bool(args.sign)
        return amt_bundle.run_build(
            host,
            layout,
            args.out_dir,
            sign=sign,
            portable_formula=getattr(args, "portable_formula", None),
            secure_timestamp=bool(getattr(args, "secure_timestamp", False)),
            notarize_profile=getattr(args, "notarize_profile", None),
            signing_config=getattr(args, "signing_config", None),
        )
    if args.mode == "install":
        return amt_install.install(host, layout, python)
    if args.mode == "uninstall":
        return amt_install.uninstall(host, layout)
    if args.mode == "kickstart":
        return amt_switch.kickstart_job(host, layout, label=args.agent)
    if args.mode == "refresh":
        _validate_python_path(python)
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
