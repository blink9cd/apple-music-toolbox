"""`--mode status`: health check of scheduled play_count_baseline, as text or JSON.

Every check runs regardless of what earlier checks found, so one fault never hides
another. Each problem carries a `topic` and a stable `cause` (`<topic>: <fault>`) so a
tray client can track acknowledgments across days even as an age count advances.
Topics that could not be inspected are listed in `unchecked`.

Exit codes follow `status_report`:
- 0: healthy
- 1: needs attention (stale `last_success_at`, non-empty `pending/` backlog, never
     submitted, or runner allowlist mismatch)
- 2: cannot judge (not installed / missing or invalid config, or unreadable pending dir)
- 75: runner locate timed out and nothing else is wrong
"""

from __future__ import annotations

import json
import re
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

# Importing baseline_schedule first populates sys.path with atomic_write & status_report.
import baseline_schedule  # noqa: I001 - populates sys.path before shared-library imports
import atomic_write  # noqa: E402, I001 - on sys.path once baseline_schedule is imported
import status_report  # noqa: E402, I001 - on sys.path once baseline_schedule is imported
from status_report import CANNOT_JUDGE, NEEDS_ATTENTION  # noqa: E402, I001

#: The tool's name in the JSON object.
TOOL_NAME: Final[str] = "play_count_baseline"
#: Status topics, each also the prefix of its causes.
CONFIG: Final[str] = "config"
RUNNER: Final[str] = "runner"
SNAPSHOT: Final[str] = "snapshot"
PENDING: Final[str] = "pending"
_LATE: Final[str] = "runner check timed out"
#: The runner's own word on what to do, and what the JSON says in its place.
_INSTALL_COMMAND: Final = re.compile(r"\brun \S+ install( again)?$")
_INSTALL_PLAIN: Final[str] = "reinstall the Runner from the Toolbox app"
#: Byte cap for careful reads of ``state.json``.
_MAX_STATE_BYTES: Final[int] = 64 * 1024
#: Seconds in one day for staleness calculations.
_SECONDS_PER_DAY: Final[int] = 86400


@dataclass(frozen=True)
class Problem:
    """One thing wrong: severity, text, topic, and stable cause identifier."""

    kind: str
    text: str
    topic: str
    cause: str


@dataclass(frozen=True)
class StatusResult:
    """What status found: problems, unchecked topics, timeout flag, and healthy line."""

    problems: tuple[Problem, ...]
    unchecked: frozenset[str] = frozenset()
    #: Whether the runner lookup only ran out of time.
    late: bool = False
    healthy: str = ""

    def as_json(self) -> dict[str, object]:
        """Return the structured JSON object shared with tray / status consumers."""
        plain = tuple(
            replace(p, text=_INSTALL_COMMAND.sub(_INSTALL_PLAIN, p.text))
            for p in self.problems
        )
        return replace(self, problems=plain)._object()

    def _object(self) -> dict[str, object]:
        """Build the status report object with every problem in its own words."""
        reasons = [status_report.Reason(p.kind, p.text) for p in self.problems]
        listed: list[dict[str, object]] = [asdict(p) for p in self.problems]
        if self.late:
            reasons.append(status_report.Reason(CANNOT_JUDGE, _LATE, timed_out=True))
            listed.append(
                {
                    "kind": CANNOT_JUDGE,
                    "text": _LATE,
                    "topic": RUNNER,
                    "cause": f"{RUNNER}: {_LATE}",
                    "timed_out": True,
                }
            )
        report = status_report.StatusReport(TOOL_NAME, (), tuple(reasons))
        made: dict[str, object] = json.loads(status_report.report_json(report))
        if not reasons:
            made["summary"] = self.healthy
        return made | {"reasons": listed, "unchecked": sorted(self.unchecked)}

    @property
    def exit_code(self) -> int:
        """0, 1, 2, or 75, by `status_report`'s rule."""
        code = self._object()["exit_code"]
        assert isinstance(code, int)
        return code

    @property
    def line(self) -> str:
        """The words of the first deciding problem, or the healthy summary."""
        return str(self._object()["summary"])


def _problem(kind: str, topic: str, text: str, fault: str | None = None) -> Problem:
    """Build a `Problem` of *topic*, keyed by *fault* (or *text* when constant)."""
    shown = baseline_schedule.single_line(text)
    return Problem(kind, shown, topic, f"{topic}: {shown if fault is None else fault}")


def runner_check(
    runner_script: Path,
    python_exe: Path,
    script_path: Path,
    run: baseline_schedule.Runner,
) -> Callable[[], str | None]:
    """Return a check of the installed runner: fault message, None, or `RunnerTimeout`."""

    def check() -> str | None:
        try:
            baseline_schedule.locate_runner(
                runner_script, python_exe, script_path, run=run
            )
        except baseline_schedule.RunnerTimeout:
            raise
        except baseline_schedule.ScheduleError as error:
            return str(error)
        return None

    return check


def _check_snapshot(
    state_dir: Path, config: baseline_schedule.ScheduleConfig, now: float
) -> tuple[tuple[Problem, ...], str]:
    """Inspect ``state_dir/state.json`` for `last_success_at` freshness."""
    state_path = state_dir / "state.json"
    if not state_path.exists() and not state_path.is_symlink():
        return (
            (_problem(NEEDS_ATTENTION, SNAPSHOT, "no baseline submitted yet"),),
            "",
        )
    try:
        raw = atomic_write.read_bytes_nofollow(
            state_path, max_bytes=_MAX_STATE_BYTES
        ).data
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return (
            (
                _problem(
                    NEEDS_ATTENTION,
                    SNAPSHOT,
                    "state file is unreadable or invalid",
                ),
            ),
            "",
        )
    if not isinstance(parsed, dict):
        return (
            (_problem(NEEDS_ATTENTION, SNAPSHOT, "state file is invalid"),),
            "",
        )
    last_success = parsed.get("last_success_at")
    if isinstance(last_success, bool) or not isinstance(last_success, int):
        return (
            (
                _problem(
                    NEEDS_ATTENTION, SNAPSHOT, "state file missing last_success_at"
                ),
            ),
            "",
        )
    age_seconds = max(0.0, now - float(last_success))
    age_days = int(age_seconds // _SECONDS_PER_DAY)
    try:
        taken = datetime.fromtimestamp(last_success, tz=UTC).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return (
            (_problem(NEEDS_ATTENTION, SNAPSHOT, "state file is invalid"),),
            "",
        )
    most = config.max_age_days
    if age_seconds > most * _SECONDS_PER_DAY:
        text = f"last baseline submission {taken} is {age_days}d old (max {most}d)"
        return (
            (_problem(NEEDS_ATTENTION, SNAPSHOT, text, f"stale since {taken}"),),
            "",
        )
    healthy = f"ok: last baseline submission {taken} ({age_days}d old, max {most}d)"
    return (), healthy


def _check_pending(state_dir: Path) -> tuple[tuple[Problem, ...], frozenset[str]]:
    """Inspect ``state_dir/pending/`` for spooled snapshots awaiting store drain."""
    pending_dir = state_dir / "pending"
    try:
        mode = pending_dir.lstat().st_mode
    except FileNotFoundError:
        return (), frozenset()
    except OSError:
        return (
            (_problem(CANNOT_JUDGE, PENDING, "cannot inspect pending directory"),),
            frozenset({PENDING}),
        )
    if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
        return (
            (_problem(CANNOT_JUDGE, PENDING, "pending path is not a directory"),),
            frozenset({PENDING}),
        )
    try:
        count = sum(1 for _ in pending_dir.glob("*.json"))
    except OSError:
        return (
            (_problem(CANNOT_JUDGE, PENDING, "cannot scan pending directory"),),
            frozenset({PENDING}),
        )
    if count > 0:
        text = f"{count} pending baseline snapshot(s) waiting for store"
        return (
            (_problem(NEEDS_ATTENTION, PENDING, text, "pending backlog"),),
            frozenset(),
        )
    return (), frozenset()


def check_status(
    *,
    config_path: Path,
    state_dir: Path,
    now: float,
    check_runner: Callable[[], str | None],
) -> StatusResult:
    """Evaluate config, state freshness, pending backlog, and runner health."""
    try:
        config = baseline_schedule.load_config(config_path)
    except baseline_schedule.ScheduleError as error:
        found = _problem(CANNOT_JUDGE, CONFIG, f"config error: {error}")
        return StatusResult((found,), frozenset({PENDING, RUNNER, SNAPSHOT}))

    snapshot_problems, healthy = _check_snapshot(state_dir, config, now)
    pending_problems, unchecked = _check_pending(state_dir)

    runner_problems: tuple[Problem, ...] = ()
    late = False
    try:
        if (why := check_runner()) is not None:
            runner_problems = (
                _problem(NEEDS_ATTENTION, RUNNER, f"runner check failed: {why}"),
            )
    except baseline_schedule.RunnerTimeout:
        unchecked = unchecked | {RUNNER}
        late = True

    return StatusResult(
        (*runner_problems, *snapshot_problems, *pending_problems),
        unchecked,
        late,
        healthy,
    )
