"""`status`: the scrobbler's health as rows and reasons, and the session-start lines.

`gather_status` checks: the agent's plist (absent is "not installed", exit 2), the
agent's launchd state, the installed app and its signature, any legacy copy left in the
data folder, and the app's `status.json`. Each check adds rows and, when wrong, a reason:
"needs attention" (exit 1), or "cannot judge" (exit 2, which outranks it). A launchctl or
codesign call that only ran out of time is marked `timed_out`: alone it gives exit 75, and
any other reason decides the code without it, by the shared `status_report`'s rule.

A `status.json` that cannot be read (`scrob_status_file`) needs attention. So does a
heartbeat > 90 s, denied Automation, a pending `automation_asked_at` > `PROMPT_LIMIT_S`
(unless the heartbeat is stale), refused plays, an unrecoverable send error, and a queued
play > 1 hour old. What an answer could not check is listed beside them (`scrob_topics`).

`session_lines` is the session-start hook's view: nothing when the plist is absent, one
line per reason otherwise with the home folder written as `$HOME`, and one line naming
only the exception's type, never a traceback, when the check itself fails. Every
launchctl and codesign call is clamped to what remains of `SESSION_BUDGET_S`, and each
launchctl call to the shorter session limit (`scrob_budget`).

Entry point assumptions: imported by the scrobbler's modules, with `src/` and the shared
libraries on `sys.path`.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import app_location
import launchd_agent
import scrob_bundle
import scrob_refused
import scrob_topics
import status_report
from scrob_budget import Budget as Budget  # part of this module's surface
from scrob_budget import budgeted, session_host
from scrob_host import Host
from scrob_layout import Layout, ScrobPaths
from scrob_status_file import AppStatus as AppStatus  # part of this module's surface
from scrob_status_file import StatusFileError as StatusFileError
from scrob_status_file import parse_app_status as parse_app_status
from scrob_status_file import read_app_status as read_app_status

# The reason, its kinds, and the exit codes are the ones every tray and listensmith share.
from status_report import CANNOT_JUDGE as CANNOT_JUDGE
from status_report import NEEDS_ATTENTION as NEEDS_ATTENTION
from status_report import Reason as Reason
from status_report import Row as Row

if sys.platform == "win32":
    # The modules imported above refuse win32 themselves; this arm lets a win32 type-check
    # treat the module below as unreachable.
    raise ImportError("the scrobbler needs macOS")  # pragma: only-on win32

SESSION_BUDGET_S: Final = 20.0
#: The whole time `status --json` may spend on its calls: under the 60 s the Listensmith
#: Monitor gives the command, so a busy machine's answer still arrives and says what was late.
#: The one launchctl call takes at most `scrob_budget.BUDGETED_CALL_TIMEOUT_S` (10 s), which
#: leaves codesign 35 s.
JSON_BUDGET_S: Final = 45.0
#: The bound on the status check's one codesign call, which reads the whole bundle and so is
#: slow on a busy machine.
VERIFY_TIMEOUT_S: Final = 60.0
#: The oldest heartbeat that is still healthy.
HEARTBEAT_LIMIT_S: Final = 90.0
#: The longest a request for Automation may wait and still be healthy. A grant or a denial
#: already decided answers in milliseconds, so a longer wait is a prompt on the screen
#: that nobody has answered, or a request that hung.
PROMPT_LIMIT_S: Final = 10.0
#: The oldest queued play that is still healthy.
QUEUE_LIMIT_S: Final = 3600.0
HOME_TOKEN: Final = "$HOME"
#: The command a session line points the reader at.
DETAILS: Final = "scrobbler.py status"
#: The prefix of every line the scrobbler prints about itself.
STEM: Final = "Listensmith Scrobbler"
#: The last send errors a retry cannot cure: a person has to fix the token, the config or
#: the queue folder itself.
_STUCK_ERRORS: Final = ("token refused", "queue unreadable", "queue unwritable")
_STUCK_PREFIXES: Final = ("token unreadable: ", "config refused: ")
_SECONDS_PER_MINUTE: Final = 60
_NONE: Final = "none"
#: What an app's reader, who is never sent to a terminal, is told of an earlier copy.
_LEGACY_PLAIN: Final = (
    f"an earlier copy of {STEM}.app remains in its old folder; "
    "use Retire Legacy in the Toolbox app"
)


@dataclass(frozen=True)
class StatusReport:
    """What status shows: the rows, then the reasons.

    `causes` names the failure behind a reason, by the reason's text. A cause stays the same
    while the failure lasts, and the next failure has another. `each` lists, for a reason that
    counts failures, what names every one of them. `unchecked` holds the topics
    (`scrob_topics`) nothing was learned about, so none of their causes is known to be over.
    `partial` holds the texts of the reasons that left checks out, and `plain` what the JSON
    says in place of a text that names a command.
    """

    rows: tuple[Row, ...]
    reasons: tuple[Reason, ...]
    causes: Mapping[str, str] = field(default_factory=dict)
    each: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    unchecked: frozenset[str] = frozenset()
    partial: frozenset[str] = frozenset()
    plain: Mapping[str, str] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        """`status_report`'s code: 2, 1, or 0, or 75 when only timeouts are wrong."""
        return self.framed(STEM).exit_code

    def framed(self, tool: str) -> status_report.StatusReport:
        """This report as the shared library's, for `tool`."""
        return status_report.StatusReport(tool, self.rows, self.reasons)


class _Found:
    """The rows and reasons gathered so far."""

    def __init__(self) -> None:
        self.rows: list[Row] = []
        self.reasons: list[Reason] = []
        self.causes: dict[str, str] = {}
        self.each: dict[str, tuple[str, ...]] = {}
        self.unchecked: set[str] = set()
        self.partial: set[str] = set()
        self.plain: dict[str, str] = {}

    def row(self, label: str, value: str, attention: str | None = None) -> None:
        """Add a row, and a needs-attention reason when `attention` is given.

        A row that has one is labeled with its topic.
        """
        self.rows.append((label, value))
        if attention is not None:
            self.attention(attention, scrob_topics.cause(label, value))

    def attention(self, text: str, cause: str | None = None) -> None:
        """Add a needs-attention reason, with the `cause` that names its failure."""
        self.reasons.append(Reason(NEEDS_ATTENTION, text))
        if cause is not None:
            self.causes[text] = cause

    def cannot(
        self, topic: str, value: str, why: str, *, timed_out: bool = False
    ) -> None:
        """Add a row and a cannot-judge reason for a `topic` that was not checked.

        The reason is marked when the check only ran late.
        """
        self.rows.append((topic, value))
        self.reasons.append(Reason(CANNOT_JUDGE, why, timed_out=timed_out))
        self.unchecked.add(topic)

    def report(self) -> StatusReport:
        """Everything found."""
        return StatusReport(
            tuple(self.rows),
            tuple(self.reasons),
            self.causes,
            self.each,
            frozenset(self.unchecked),
            frozenset(self.partial),
            self.plain,
        )


def age_text(at: float | None, now: float) -> str:
    """How long ago `at` was, in whole seconds; "none" when unknown."""
    if at is None:
        return _NONE
    return f"{max(0, int(now - at))} s ago"


def check_agent(found: _Found, host: Host, layout: Layout) -> None:
    """The agent's row; absent needs attention, a late or unexpected answer cannot judge."""
    reading = launchd_agent.print_service(host.launchctl, layout.launchd_label)
    state = reading.state
    if reading.timed_out:
        why = "the agent was not checked: launchctl ran out of time"
        found.cannot("agent", state.value, why, timed_out=True)
        return
    if state is launchd_agent.AgentState.UNKNOWN:
        found.cannot("agent", state.value, "launchctl gave an unexpected answer")
        return
    loaded = state is launchd_agent.AgentState.LOADED
    problem = None if loaded else f"the agent is {state.value}, not loaded"
    found.row("agent", state.value, problem)


def check_app(found: _Found, host: Host, layout: Layout, paths: ScrobPaths) -> None:
    """The app's row: missing, or failing its strict signature check, needs attention.

    A codesign that ran late, or could not run, cannot judge.
    """
    bundle = paths.app_bundle
    if not scrob_bundle.bundle_executable(bundle, layout).is_file():
        found.row("app", "missing", f"the app is missing: {bundle}")
        return
    try:
        done = host.run(
            scrob_bundle.verify_argv(bundle),
            cwd=paths.data_dir,
            timeout=VERIFY_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        why = "the app was not checked: codesign ran out of time"
        found.cannot("app", "unchecked", why, timed_out=True)
        return
    except OSError as error:
        found.cannot(
            "app", "unchecked", f"codesign could not run ({type(error).__name__})"
        )
        return
    # codesign's own output is not shown: it names the signing certificate.
    problem = None
    if done.returncode != 0:
        problem = f"the app fails codesign --verify --strict (exit {done.returncode})"
    found.row("app", "signed" if problem is None else "signature fails", problem)


def _send_error_problem(error: str | None) -> str | None:
    """The reason a last send error gives, when only a person can cure it."""
    if error is None:
        return None
    if error in _STUCK_ERRORS or error.startswith(_STUCK_PREFIXES):
        return f"the last send failed and will not cure itself: {error}"
    return None


def judge_app_status(
    found: _Found, status: AppStatus, paths: ScrobPaths, now: float
) -> None:
    """The app's rows, and a reason for each problem its status names."""
    found.row("backlog", str(status.queue_backlog))
    found.row("refused", str(status.refused_count))
    found.row("newest queued", age_text(status.last_queued_at, now))
    found.row("last sent", age_text(status.last_sent_at, now))
    found.row("version", status.version or _NONE)
    beat = status.heartbeat_at
    stopped = beat is None or now - beat > HEARTBEAT_LIMIT_S
    if beat is None:
        found.attention(
            "the app has written no heartbeat",
            scrob_topics.cause(scrob_topics.HEARTBEAT, "never"),
        )
    elif stopped:
        found.attention(
            f"the app's heartbeat is {int(now - beat)} s old",
            scrob_topics.cause(scrob_topics.HEARTBEAT, f"none since {int(beat)}"),
        )
    if status.automation_denied:
        found.attention(
            "Automation of Music is denied: allow it in System Settings, Privacy & "
            "Security, Automation",
            scrob_topics.cause(scrob_topics.AUTOMATION, "denied"),
        )
    # A stopped app's pending time is stale, and its heartbeat reason says what is wrong.
    # The app cannot tell an unanswered prompt from a Music that has hung (a stalled Music
    # leaves the request waiting just the same), so the reason names both.
    asked = status.automation_asked_at
    if not stopped and asked is not None and now - asked > PROMPT_LIMIT_S:
        found.attention(
            f"Music has not answered for {int(now - asked)} s: a permission prompt may "
            "be waiting on screen, or Music may be stuck (bring it to the front)",
            scrob_topics.cause(scrob_topics.MUSIC, f"no answer since {int(asked)}"),
        )
    _judge_refused(found, status, paths)
    _judge_queue(found, status, now)
    found.unchecked |= scrob_topics.unchecked(status, stopped=stopped)


def _judge_refused(found: _Found, status: AppStatus, paths: ScrobPaths) -> None:
    """A reason for the refused plays, named by each refusal, or by their count.

    The folder is counted, not the app's word: the app counts at its heartbeat, so its count
    outlives a play that was set aside. Its word stands in for a folder it alone can list.
    """
    try:
        count = len(scrob_refused.records(paths.refused_dir))
    except OSError:
        count = status.refused_count
    # Over both folders, so setting the newest aside does not read as another refusal.
    times, whole = scrob_refused.refusals(paths.refused_dir, paths.set_aside_dir)
    if not whole:
        found.unchecked.add(scrob_topics.REFUSED)
    if count == 0:
        return
    noun = "play" if count == 1 else "plays"
    text = f"{count} {noun} the store refused wait in {paths.refused_dir}"
    # A reader that knows one cause alone gets the newest refusal.
    newest = str(times[0]) if times else f"{count} {noun}"
    found.attention(text, scrob_topics.cause(scrob_topics.REFUSED, newest))
    if times:
        found.each[text] = tuple(map(str, times))


def _judge_queue(found: _Found, status: AppStatus, now: float) -> None:
    """Reasons for a stuck send error, and for an old queued play."""
    stuck = _send_error_problem(status.last_send_error)
    if stuck is not None:
        found.attention(
            stuck, scrob_topics.cause(scrob_topics.SEND, str(status.last_send_error))
        )
    oldest = status.oldest_queued_at
    if oldest is not None and now - oldest > QUEUE_LIMIT_S:
        minutes = int(now - oldest) // _SECONDS_PER_MINUTE
        found.attention(
            f"the oldest queued play is {minutes} minutes old (last send error: "
            f"{status.last_send_error or _NONE})",
            # Not the error: the app forgets it at a restart, and learns it again.
            scrob_topics.cause(scrob_topics.QUEUE, f"stuck since {int(oldest)}"),
        )


def check_app_status(found: _Found, host: Host, paths: ScrobPaths) -> None:
    """The status file's rows and reasons; one that cannot be read needs attention."""
    try:
        status = read_app_status(paths.status_file)
    except StatusFileError as error:
        why = f"the app's status file: {error}"
        found.row("status file", "unreadable", why)
        found.partial.add(why)
        found.unchecked |= scrob_topics.STATUS_FILE_TOPICS
        return
    judge_app_status(found, status, paths, host.now())


def gather_status(
    host: Host, layout: Layout, *, budget_s: float | None = None
) -> StatusReport:
    """Every check, each adding rows and, when wrong, a reason."""
    paths = layout.paths(host.home)
    if not paths.launch_agent_plist.exists():
        return StatusReport(
            (("agent", "not installed"),), (Reason(CANNOT_JUDGE, "not installed"),)
        )
    found = _Found()
    host = budgeted(host, Budget(host.clock, budget_s))
    check_agent(found, host, layout)
    check_app(found, host, layout, paths)
    if paths.legacy_bundle != paths.app_bundle:
        plists = app_location.agent_plists(paths.launch_agents_dir)
        legacy = app_location.legacy_reason(
            paths.legacy_bundle, layout.bundle_id, plists
        )
        if legacy is not None:
            found.attention(legacy)
            found.plain[legacy] = _LEGACY_PLAIN
    check_app_status(found, host, paths)
    return found.report()


def format_lines(report: StatusReport) -> list[str]:
    """What `status` prints: the verdict, each reason, then the rows as a table."""
    framed = report.framed(STEM)
    lines = [f"{STEM}: {framed.verdict.upper()} (exit {framed.exit_code})"]
    lines += [f"- {reason.kind}: {reason.text}" for reason in report.reasons]
    lines += ["", "| Item | State |", "| --- | --- |"]
    lines += [f"| {label} | {value} |" for label, value in report.rows]
    return lines


def redact_home(text: str, home: Path) -> str:
    """`text` with the home folder written as `$HOME`."""
    return text.replace(str(home), HOME_TOKEN)


def session_lines(host: Host, layout: Layout) -> list[str]:
    """One line per reason, home redacted; none when not installed; never raises."""
    try:
        if not layout.paths(host.home).launch_agent_plist.exists():
            return []
        report = gather_status(session_host(host), layout, budget_s=SESSION_BUDGET_S)
        return [
            redact_home(
                f"{STEM}: {reason.kind} -- {reason.text}; details: {DETAILS}", host.home
            )
            for reason in report.reasons
        ]
    # Broad on purpose: a hook's failure must be one line, never a traceback, and the
    # line names the type alone, so no value a message might hold is ever printed.
    except Exception as error:  # noqa: BLE001 - reported as the one failure line
        return [f"{STEM}: session check failed -- unexpected {type(error).__name__}"]
