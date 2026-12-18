"""A tray's health as rows and reasons, as text or as JSON, and the checks that build them.

A `StatusReport` holds a tool's rows and its reasons, or is marked off: an agent the user
switched off reports exit 0 with the verdict `off` and no reasons (`off_report`). A
`Reason` is "needs attention" (exit 1, something a person should act on) or "cannot
judge" (exit 2, which outranks it: a check got no answer), and a report's exit code
follows its worst reason. `report_json` prints the report as the one JSON object a
client (the tray itself, say) reads, one line of ASCII with its keys always in the same
order, and `format_lines` as the text form, its verdict line led by the tool's name or by
the `stem` an app passes.

The checks are small and each returns its rows and reasons, so an app composes them with
its own: `check_switch` (the agent's switch in launchd's override record; an agent
switched off is the off report, ahead of every other check), `check_agent` (the agent's
state, its process, and its launch constraint), and `check_app` (the installed bundle and
its strict signature, which must also meet the designated requirement an app recorded at
install when it passes one, so an app re-signed by another identity reads
`SIGNER_MISMATCH`). A loaded agent's process is read from `launchctl print` through
`launchd_agent.print_fields`. A running app is healthy, and so is one not running whose
last exit was 0 or that has not exited yet: Quit exits 0 and keeps the app closed until
the next login. One whose last exit code was not 0, or that a signal ended (a crash),
needs attention. The print's text is an undocumented format, so a print these fields
cannot be read from shows "unknown" and adds no reason: the agent's loaded state, read
from launchctl's exit code, is the documented signal. The launch constraint is shown as a
row and never a reason: install already warned about a cdhash one.

Entry point assumptions: imported by the kit's modules, with `src/`, signed_app's
``src/`` and the shared libraries on `sys.path`, as `menubar_kit.py` arranges. Standard
library plus `launchd_agent` and signed_app's `Host` and `app_bundle`.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import app_bundle
import app_location
import launchd_agent
from app_host import Host

#: The version of the status JSON object `report_json` builds.
JSON_FORMAT: Final = 1
NEEDS_ATTENTION: Final = "needs attention"
CANNOT_JUDGE: Final = "cannot judge"
EXIT_HEALTHY, EXIT_ATTENTION, EXIT_CANNOT_JUDGE = 0, 1, 2
#: The verdict each exit code prints as; a reason's kind is the verdict of its code.
_VERDICTS: Final = {
    EXIT_HEALTHY: "healthy",
    EXIT_ATTENTION: NEEDS_ATTENTION,
    EXIT_CANNOT_JUDGE: CANNOT_JUDGE,
}
#: The verdict and summary of an agent the user switched off; its exit code is 0.
OFF_VERDICT: Final = "off"
OFF_SUMMARY: Final = "off (switched off)"
#: The bound on one codesign --verify of the installed app.
VERIFY_TIMEOUT_S: Final = 10.0
#: launchctl print's state for a running process; any other is shown as printed.
RUNNING: Final = "running"
#: The process row when the print has no state field.
PROCESS_UNKNOWN: Final = "unknown"
#: The row of a switch that cannot be read.
SWITCH_UNREADABLE_ROW: Final = ("switch", "unreadable")
#: The app row of a valid signature by another signer than the requirement names.
SIGNER_MISMATCH: Final = "signer does not match"

Row = tuple[str, str]


@dataclass(frozen=True)
class Reason:
    """One thing wrong: its kind (`NEEDS_ATTENTION` or `CANNOT_JUDGE`) and its text."""

    kind: str
    text: str

    def __post_init__(self) -> None:
        """Refuse any kind the JSON does not name."""
        if self.kind not in (NEEDS_ATTENTION, CANNOT_JUDGE):
            raise ValueError(f"reason kind must be one of two, not {self.kind!r}")


@dataclass(frozen=True)
class StatusReport:
    """What a tool's status shows: whose it is, the rows, the reasons, and whether off.

    `off` marks an agent the user switched off on purpose: it exits 0 with the verdict
    `off`, and carries no reasons, since nothing is wrong with a choice.
    """

    tool: str
    rows: tuple[Row, ...]
    reasons: tuple[Reason, ...]
    off: bool = False

    def __post_init__(self) -> None:
        """Refuse an off report with reasons: its exit code would contradict its verdict."""
        if self.off and self.reasons:
            raise ValueError("an off report carries no reasons")

    @property
    def exit_code(self) -> int:
        """2 when any reason cannot judge, else 1 when any needs attention, else 0."""
        kinds = {reason.kind for reason in self.reasons}
        if CANNOT_JUDGE in kinds:
            return EXIT_CANNOT_JUDGE
        return EXIT_ATTENTION if kinds else EXIT_HEALTHY

    @property
    def verdict(self) -> str:
        """``off`` for a switched-off agent, else the verdict its exit code names."""
        return OFF_VERDICT if self.off else _VERDICTS[self.exit_code]


def off_report(tool: str, rows: tuple[Row, ...] = ()) -> StatusReport:
    """The report of an agent the user switched off: exit 0, verdict ``off``."""
    return StatusReport(tool, rows, (), off=True)


def _summary(report: StatusReport) -> str:
    """`OFF_SUMMARY` when off, else the first reason's text, else the verdict."""
    if report.off:
        return OFF_SUMMARY
    return report.reasons[0].text if report.reasons else report.verdict


def report_json(report: StatusReport) -> str:
    """`report` as one line of ASCII JSON; the summary is the first reason, or the verdict.

    An off report's summary is `OFF_SUMMARY`. ASCII escapes keep any text's line breaks
    and non-ASCII letters inside the one line.
    """
    reasons = [{"kind": reason.kind, "text": reason.text} for reason in report.reasons]
    made = {
        "format": JSON_FORMAT,
        "tool": report.tool,
        "exit_code": report.exit_code,
        "verdict": report.verdict,
        "summary": _summary(report),
        "rows": [[label, value] for label, value in report.rows],
        "reasons": reasons,
    }
    return json.dumps(made, ensure_ascii=True)


def format_lines(report: StatusReport, *, stem: str | None = None) -> list[str]:
    """What the text form prints: the verdict, each reason, then the rows.

    The verdict line starts with `stem`, or with the report's tool name when no stem is
    given; an app whose command line is not its tool name passes the words it prints.
    """
    code = report.exit_code
    verdict = OFF_SUMMARY if report.off else _VERDICTS[code]
    lines = [f"{report.tool if stem is None else stem}: {verdict} (exit {code})"]
    lines += [f"- {reason.kind}: {reason.text}" for reason in report.reasons]
    lines += ["", "| Item | State |", "| --- | --- |"]
    lines += [f"| {label} | {value} |" for label, value in report.rows]
    return lines


def process_judgment(fields: launchd_agent.PrintFields) -> tuple[str, str | None]:
    """The process row's value, and the problem with it or None, from a loaded print.

    A failed exit or a signal is a problem; exit 0, no exit yet, and a print with no
    state field are not.
    """
    if fields.state is None:
        return PROCESS_UNKNOWN, None
    if fields.state == RUNNING:
        return RUNNING, None
    # Any other state is shown as launchd says it ("not running", "spawn scheduled").
    if fields.last_signal is not None:
        return fields.state, f"the app was last ended by a signal: {fields.last_signal}"
    if fields.last_exit_code:
        return fields.state, f"the app last exited {fields.last_exit_code}"
    return fields.state, None


def check_agent(host: Host, label: str) -> tuple[list[Row], list[Reason]]:
    """The agent's, its process's and its launch constraint's rows, and any reasons.

    Absent or a failed app needs attention; an unexpected answer cannot judge.
    """
    reading = launchd_agent.print_service(host.launchctl, label)
    state = reading.state
    if state is launchd_agent.AgentState.UNKNOWN:
        return [("agent", state.value)], [
            Reason(CANNOT_JUDGE, "launchctl gave an unexpected answer")
        ]
    if state is not launchd_agent.AgentState.LOADED:
        return [("agent", state.value)], [
            Reason(NEEDS_ATTENTION, f"the agent is {state.value}, not loaded")
        ]
    process, problem = process_judgment(launchd_agent.print_fields(reading.stdout))
    rows = [
        ("agent", state.value),
        ("process", process),
        ("launch constraint", launchd_agent.lwcr_key(reading.stdout).value),
    ]
    reasons = [] if problem is None else [Reason(NEEDS_ATTENTION, problem)]
    return rows, reasons


def _has_executable(bundle: Path) -> bool:
    """Whether `bundle` holds any file in `Contents/MacOS`, where its executable sits."""
    macos = bundle / "Contents" / "MacOS"
    return macos.is_dir() and any(path.is_file() for path in macos.iterdir())


def _executable_missing(bundle: Path, executable: str | None) -> bool:
    """Whether `bundle` lacks the named `executable`, or with no name, any executable."""
    if executable is not None:
        return not (bundle / "Contents" / "MacOS" / executable).is_file()
    return not _has_executable(bundle)


def _signature_row(
    code: int, requirement: str | None, unpinned: str | None
) -> tuple[Row, Reason | None]:
    """The app row, and its reason or None, from codesign --verify's exit `code`.

    With a `requirement`, `REQUIREMENT_UNMET_EXIT` is a valid signature by another signer;
    without one, a good signature shows `unpinned` when the app passes it.
    """
    if requirement is not None and code == app_bundle.REQUIREMENT_UNMET_EXIT:
        problem = "the app is not signed by the signer install recorded; reinstall it"
        return ("app", SIGNER_MISMATCH), Reason(NEEDS_ATTENTION, problem)
    if code != 0:
        problem = f"the app fails codesign --verify --strict (exit {code})"
        return ("app", "signature fails"), Reason(NEEDS_ATTENTION, problem)
    if requirement is None and unpinned is not None:
        return ("app", unpinned), None
    return ("app", "signed"), None


def _check_bundle(
    host: Host,
    bundle: Path,
    executable: str | None,
    requirement: str | None,
    unpinned: str | None,
) -> tuple[list[Row], list[Reason]]:
    """The app bundle's row and reason: missing, unchecked, or verified."""
    if _executable_missing(bundle, executable):
        return [("app", "missing")], [
            Reason(NEEDS_ATTENTION, f"the app is missing: {bundle}")
        ]
    try:
        done = host.run(
            app_bundle.verify_argv(bundle, requirement),
            cwd=bundle.parent,
            timeout=VERIFY_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return [("app", "unchecked")], [
            Reason(
                CANNOT_JUDGE, f"codesign did not finish within {VERIFY_TIMEOUT_S:g} s"
            )
        ]
    except OSError as error:
        return [("app", "unchecked")], [
            Reason(CANNOT_JUDGE, f"codesign could not run: {error}")
        ]
    # codesign's own output is not shown: it names the signing certificate.
    row, reason = _signature_row(done.returncode, requirement, unpinned)
    return [row], [] if reason is None else [reason]


def check_app(
    host: Host,
    bundle: Path,
    *,
    executable: str | None = None,
    requirement: str | None = None,
    unpinned: str | None = None,
    legacy: tuple[Path, str, Sequence[Path]] | None = None,
) -> tuple[list[Row], list[Reason]]:
    """The app's row: missing, failing its strict signature, or another signer's.

    `executable` names the file `Contents/MacOS` must hold (any file will do without
    it). `requirement` is the designated requirement the app recorded at install, which
    the signature must then meet too; `unpinned` is the row for a good signature checked
    with no requirement, ``signed`` when not given. `legacy`, when given as
    ``(legacy_bundle, bundle_id, plists)``, appends an attention reason if an earlier
    copy still sits at `legacy_bundle`.
    """
    rows, reasons = _check_bundle(host, bundle, executable, requirement, unpinned)
    if legacy is not None:
        left = app_location.legacy_reason(*legacy)
        if left is not None:
            reasons.append(Reason(NEEDS_ATTENTION, left))
    return rows, reasons


def check_switch(host: Host, label: str) -> tuple[bool, list[Row], list[Reason]]:
    """Whether the agent is switched off, with the rows and reasons of reading that.

    A switch that cannot be read needs attention and is taken as on, so the checks after
    it still run and say what they find, rather than the report becoming "cannot judge".
    """
    try:
        return launchd_agent.is_disabled(host.launchctl, label), [], []
    except launchd_agent.LaunchdError:
        reason = Reason(
            NEEDS_ATTENTION, "whether the agent is switched off cannot be read"
        )
        return False, [SWITCH_UNREADABLE_ROW], [reason]
