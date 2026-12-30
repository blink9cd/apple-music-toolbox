"""`status` and `locate`: is the runner app installed and intact, and may a job use it.

Both judge the installed bundle more strictly than the app judges itself: its signature
must verify strictly AND meet the designated requirement `install` recorded
(`run_signer`), so a bundle another identity signed is caught, and only then is the
allowlist in its Info.plist read. codesign's exit tells the two failures apart: a valid
signature that does not meet the requirement exits `REQUIREMENT_UNMET_EXIT`, anything
else nonzero is a signature that does not verify. Neither codesign's output nor the
recorded requirement is ever shown, since both name the signing certificate.

`status` prints a verdict line and its reasons, and exits 2 when the app is not
installed, 1 when the bundle cannot be trusted (its signer was never recorded or the
record cannot be read, its signature fails, another identity signed it, codesign cannot
run, or its allowlist is unreadable) or an earlier copy remains in the data folder, 75
when only codesign running out of time stopped it judging, and 0 otherwise, listing what
the app may start.

`locate` is what a scheduled job's installer asks before it writes the app into its own
agent: given the interpreter and the script the job will pass, it prints the installed
executable's absolute path on one line. Every reason it cannot is `Refused` (exit 2):
not installed, a signer record missing or unreadable, a signature that does not verify,
another identity's signature, or a path that is not in the installed bundle's
allowlist. A codesign that ran out of time is `CheckTimedOut` (exit 75) instead: it says
nothing about the bundle.

Entry point assumptions: imported by the runner's modules, with `src/`, signed_app's
``src/`` and the shared libraries on `sys.path`.
"""

from __future__ import annotations

import json
import plistlib
import re
import stat
import subprocess
from pathlib import Path
from typing import Final
from xml.parsers.expat import ExpatError

import app_location
import atomic_write
import launchd_agent
import run_allowlist
import run_signer
from app_bundle import (
    CODESIGN_TIMEOUT_S,
    REQUIREMENT_UNMET_EXIT,
    Refused,
    bundle_executable,
    verify_argv,
)
from app_host import Host
from run_layout import RunLayout, RunPaths

#: status's exit codes.
EXIT_HEALTHY: Final = 0
EXIT_ATTENTION: Final = 1
EXIT_NOT_INSTALLED: Final = 2
#: The runner app's own words for a bundle whose signature fails.
SIGNATURE_FAILED: Final = "the runner's own signature does not verify"
#: The bundle's property list, inside the bundle.
_INFO_PLIST: Final = Path("Contents") / "Info.plist"


class CheckTimedOut(Exception):
    """codesign ran out of time, so the installed bundle's signature was not judged."""


class _Untrusted(Exception):
    """The installed bundle cannot be trusted; its message says why, with no secret."""


def _verify_exit(
    host: Host, paths: RunPaths, timeout: float = CODESIGN_TIMEOUT_S
) -> int:
    """The exit code of codesign's strict check of the installed bundle's recorded signer.

    Refused when the signer record is missing, unreadable or malformed, before codesign
    runs, and when codesign cannot run at all, so no two cases ever read as one.
    CheckTimedOut when it was still running after `timeout` seconds.
    """
    requirement = run_signer.recorded_signer(host, paths)
    try:
        done = host.run(
            verify_argv(paths.app_bundle, requirement),
            cwd=paths.data_dir,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise CheckTimedOut("codesign did not answer in time") from None
    except OSError as error:
        raise Refused(f"codesign could not run ({type(error).__name__})") from None
    return done.returncode


#: Maximum bytes accepted for the installed bundle's Info.plist (1 MiB).
_MAX_INFO_PLIST_BYTES: Final = 1024 * 1024


def installed_allowlist(bundle: Path) -> run_allowlist.Allowlist:
    """The allowlist in `bundle`'s Info.plist; Refused when missing or malformed."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            bundle / _INFO_PLIST, max_bytes=_MAX_INFO_PLIST_BYTES
        ).data
        info = plistlib.loads(raw)
    except (OSError, ValueError, ExpatError):
        # A file that is absent, is not a property list, or is damaged XML.
        raise Refused(run_allowlist.UNREADABLE) from None
    value = info.get(run_allowlist.INFO_KEY) if isinstance(info, dict) else None
    allowlist = run_allowlist.from_info_value(value)
    if allowlist is None:
        raise Refused(run_allowlist.UNREADABLE)
    return allowlist


def _trusted_allowlist(host: Host, paths: RunPaths) -> run_allowlist.Allowlist:
    """The installed bundle's allowlist, read only once its signature has verified."""
    try:
        code = _verify_exit(host, paths)
        if code == REQUIREMENT_UNMET_EXIT:
            raise _Untrusted(run_signer.NOT_INSTALLED_SIGNER)
        if code != 0:
            raise _Untrusted(f"the app fails codesign --verify --strict (exit {code})")
        return installed_allowlist(paths.app_bundle)
    except Refused as error:
        raise _Untrusted(str(error)) from None


#: Exit code when only codesign timed out.
_TIMEOUT_EXIT: Final = launchd_agent.EXIT_TIMED_OUT
#: Pattern matching CLI install guidance rewritten in JSON output for GUI callers.
_INSTALL_CMD_RE: Final = re.compile(r"\brun (?:\S+ )?install(?: again)?$")
#: Replacement guidance for JSON status output so the tray never sends users to a CLI.
_INSTALL_PLAIN: Final = "reinstall the Runner from the Toolbox app"
_RETIRE_CMD_RE: Final = re.compile(r"\brun (?:\S+ )?install(?: again)? to retire it$")
_RETIRE_PLAIN: Final = "use Retire Legacy in the Toolbox app"


def _plain_runner_reason(text: str) -> str:
    """Rewrite CLI install prompts into plain GUI wording for JSON status output."""
    rewritten = _RETIRE_CMD_RE.sub(_RETIRE_PLAIN, text)
    return _INSTALL_CMD_RE.sub(_INSTALL_PLAIN, rewritten)


def _emit_status(
    host: Host,
    *,
    output_format: str,
    verdict: str,
    code: int,
    installed: bool,
    app_path: Path,
    summary: str,
    reasons: list[dict[str, object]],
    unchecked: list[str],
    allowlist: run_allowlist.Allowlist | None = None,
    text_lines: list[str],
) -> int:
    """Print status as text lines or one format-1 JSON object and return `code`."""
    if output_format == "json":
        payload: dict[str, object] = {
            "format": 1,
            "tool": "runner",
            "exit_code": code,
            "verdict": verdict,
            "installed": installed,
            "summary": summary,
            "app_path": str(app_path),
            "reasons": reasons,
            "unchecked": unchecked,
        }
        if allowlist is not None:
            payload["interpreter"] = allowlist["python"]
            payload["scripts"] = list(allowlist["scripts"])
        print(json.dumps(payload), file=host.out)
    else:
        print("\n".join(text_lines), file=host.out)
    return code


def _bundle_lstat(path: Path) -> tuple[bool, bool]:
    """Return ``(exists, is_link_or_not_dir)`` for *path* without following links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False, False
    except OSError:
        # Treat unreadable or non-ENOENT stat errors as present so status proceeds
        # to the signer/codesign check instead of reporting the runner not installed.
        return True, False
    is_link = atomic_write.is_link_like(
        info.st_mode, getattr(info, "st_file_attributes", 0) or 0
    )
    return True, is_link or not stat.S_ISDIR(info.st_mode)


def status(host: Host, layout: RunLayout, *, output_format: str = "text") -> int:
    """Print the installed app's verdict; 2 not installed, 1 attention, 75 late, or 0."""
    paths = layout.paths(host.home)
    name = layout.display_name
    bundle_exists, bundle_not_real_dir = _bundle_lstat(paths.app_bundle)
    if not bundle_exists:
        msg = "Runner is not installed; install it from the Toolbox app"
        return _emit_status(
            host,
            output_format=output_format,
            verdict="not_installed",
            code=EXIT_NOT_INSTALLED,
            installed=False,
            app_path=paths.app_bundle,
            summary=msg,
            reasons=[
                {"kind": "cannot judge", "text": msg, "cause": "runner: not installed"}
            ],
            unchecked=[],
            text_lines=[f"{name}: NOT INSTALLED (exit {EXIT_NOT_INSTALLED})"],
        )
    reasons: list[str] = []
    late: list[str] = []
    allowlist: run_allowlist.Allowlist | None = None
    if bundle_not_real_dir:
        reasons.append(f"{paths.app_bundle} is a symbolic link or not a directory")
    else:
        try:
            allowlist = _trusted_allowlist(host, paths)
        except _Untrusted as error:
            reasons.append(str(error))
        except CheckTimedOut as error:
            late.append(str(error))
            # Read only to refuse: a list no job could start by is wrong whoever signed it,
            # so a slow codesign must not hide it. Nothing in it is trusted or shown.
            try:
                installed_allowlist(paths.app_bundle)
            except Refused as refusal:
                reasons.append(str(refusal))
    if paths.legacy_bundle != paths.app_bundle:
        legacy = app_location.legacy_reason(
            paths.legacy_bundle,
            layout.bundle_id,
            app_location.agent_plists(
                host.home / "Library" / "LaunchAgents", (paths.grant_plist,)
            ),
        )
        if legacy is not None:
            reasons.append(legacy)
    if reasons:
        json_reasons: list[dict[str, object]] = [
            {
                "kind": "needs attention",
                "text": _plain_runner_reason(item),
                "cause": f"runner: {item}",
            }
            for item in reasons
        ]
        json_reasons.extend(
            {"kind": "cannot judge", "text": item, "timed_out": True} for item in late
        )
        summary = str(json_reasons[0]["text"])
        return _emit_status(
            host,
            output_format=output_format,
            verdict="attention",
            code=EXIT_ATTENTION,
            installed=True,
            app_path=paths.app_bundle,
            summary=summary,
            reasons=json_reasons,
            unchecked=["runner"] if late else [],
            text_lines=[
                f"{name}: NEEDS ATTENTION (exit {EXIT_ATTENTION})",
                *[f"- {item}" for item in (*reasons, *late)],
            ],
        )
    if late:
        return _emit_status(
            host,
            output_format=output_format,
            verdict="timed_out",
            code=_TIMEOUT_EXIT,
            installed=True,
            app_path=paths.app_bundle,
            summary=late[0],
            reasons=[
                {"kind": "cannot judge", "text": item, "timed_out": True}
                for item in late
            ],
            unchecked=["runner"],
            text_lines=[
                f"{name}: TIMED OUT (exit {_TIMEOUT_EXIT})",
                *[f"- {item}" for item in late],
            ],
        )
    assert allowlist is not None
    lines = [
        f"{name}: HEALTHY (exit {EXIT_HEALTHY})",
        f"- app: {paths.app_bundle}",
        "- signature: verifies, by the identity it was installed with",
        f"- interpreter: {allowlist['python']}",
        *[f"- script: {script}" for script in allowlist["scripts"]],
    ]
    return _emit_status(
        host,
        output_format=output_format,
        verdict="healthy",
        code=EXIT_HEALTHY,
        installed=True,
        app_path=paths.app_bundle,
        summary="Runner signed and ready",
        reasons=[],
        unchecked=[],
        allowlist=allowlist,
        text_lines=lines,
    )


def locate(
    host: Host,
    layout: RunLayout,
    *,
    python: str,
    script: str,
    codesign_timeout: float = CODESIGN_TIMEOUT_S,
) -> int:
    """Print the installed executable's path for a job running `script` under `python`.

    Refused when the app is not installed, its signer record cannot be used, its
    signature does not verify or is another identity's, or either path is not in the
    installed bundle's allowlist. CheckTimedOut when codesign outlived
    `codesign_timeout`, which a caller sets below its own bound on the whole command, and
    the allowlist, still checked then, holds nothing against the two paths.
    """
    paths = layout.paths(host.home)
    bundle_exists, bundle_not_real_dir = _bundle_lstat(paths.app_bundle)
    if not bundle_exists:
        raise Refused(
            f"{layout.display_name} is not installed; run {host.script.name} install"
        )
    if bundle_not_real_dir:
        raise Refused("the runner app bundle is a symbolic link or not a directory")
    try:
        code = _verify_exit(host, paths, codesign_timeout)
    except CheckTimedOut:
        # An unverified list may refuse, never approve.
        allowlist = installed_allowlist(paths.app_bundle)
        run_allowlist.check(allowlist, python=python, script=script)
        raise
    if code == REQUIREMENT_UNMET_EXIT:
        raise Refused(run_signer.NOT_INSTALLED_SIGNER)
    if code != 0:
        raise Refused(SIGNATURE_FAILED)
    allowlist = installed_allowlist(paths.app_bundle)
    run_allowlist.check(allowlist, python=python, script=script)
    print(bundle_executable(paths.app_bundle, layout), file=host.out)
    return 0
