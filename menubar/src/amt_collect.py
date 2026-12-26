"""Collect unified toolbox job and runner state and write `state.json` + `status.html`.

Invokes each installed job's public CLI (`scrobbler.py status --json`,
`--mode status --format json` of `curation_export.py`, `backup_check.py`, and
`play_count_baseline.py`, and `runner.py status`), `PROBES_AT_ONCE` at a time, each
under `COMMAND_TIMEOUT_S`, and reads each job's documented JSON files for five-tab status
window details. An OS error or malformed output for one job marks only that job `"error"`
without aborting the rest. A probe that ran late keeps the job's last answer from the
previous `state.json`, marked `slow` (`amt_answers`), and never counts as a failure of
its own.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit`,
`signed_app`, `atomic_write`, and `status_page_kit` on `sys.path`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

import amt_answers
import amt_layout
import amt_lock
import amt_problems
import amt_runner_entry
import amt_status_html
import launchd_agent
import mk_layout
import status_page_kit as kit
from amt_answers import COMMAND_TIMEOUT_S as COMMAND_TIMEOUT_S
from amt_scrobbler_entry import (
    SCROBBLER_ID,
    scrobbler_answer,
    scrobbler_details,
    utc_iso,
)
from amt_snapshots import (
    read_json_dict as _read_json_dict,
)
from amt_snapshots import (
    scan_baseline_state as _scan_baseline_state,
)
from amt_snapshots import (
    scan_curation_snapshots as _scan_curation_snapshots,
)
from app_host import Host

#: Format version of `state.json`.
STATE_FORMAT: Final = 1
#: How many probes run at once. Two halve the slowest refresh, to two rounds of
#: `COMMAND_TIMEOUT_S`, without adding much to the load that makes a probe slow.
PROBES_AT_ONCE: Final = 2
#: The most bytes read of the previous `state.json`; the tray's own reader allows as many.
STATE_MAX_BYTES: Final = 512 * 1024
#: Output file names inside the tray's state directory.
STATE_FILE_NAME: Final = "state.json"
STATUS_HTML_NAME: Final = "status.html"

#: Home-relative path parts to the signed runner bundle and job files.
RUNNER_APP_REL: Final = ("Applications", "Apple Music Toolbox Runner.app")
_SUP: Final = ("Library", "Application Support")
_AMT: Final = (*_SUP, "apple_music_toolbox")
SCROBBLER_STATUS_REL: Final = (
    *_SUP,
    "listensmith",
    "scrobbler",
    "state",
    "status.json",
)
SCROBBLER_LOG_REL: Final = (*_SUP, "listensmith", "scrobbler", "logs", "err.log")
CURATION_CONFIG_REL: Final = (*_AMT, "curation_export", "config.json")
BACKUP_CONFIG_REL: Final = (*_AMT, "backup_check", "config.json")
BACKUP_STATUS_REL: Final = (*_AMT, "backup_check", "status.json")
BASELINE_CONFIG_REL: Final = (*_AMT, "play_count_baseline", "config.json")
BASELINE_STATE_REL: Final = (*_AMT, "play_count_baseline", "state.json")
BASELINE_PENDING_REL: Final = (*_AMT, "play_count_baseline", "pending")
_SCROB_META: Final = (SCROBBLER_ID, "Scrobbler", "daemon")
_CURATION_META: Final = ("curation_export", "Curation Export", "scheduled")
_BACKUP_META: Final = ("backup_check", "Backup Check", "scheduled")
_BASELINE_META: Final = ("play_count_baseline", "Play Count Baseline", "scheduled")


def _extract_schedule(config: Mapping[str, object] | None) -> dict[str, int] | None:
    """Extract `{"hour": H, "minute": M}` from `config` when both are plain ints."""
    if config is None:
        return None
    hour, minute = config.get("hour"), config.get("minute")
    if (
        isinstance(hour, bool)
        or isinstance(minute, bool)
        or not isinstance(hour, int)
        or not isinstance(minute, int)
    ):
        return None
    return {"hour": hour, "minute": minute}


def _job(
    meta: tuple[str, str, str],
    label: str,
    answer: amt_answers.Answer,
    now: datetime | None,
    *,
    last_activity_at: str | None = None,
    schedule: dict[str, int] | None = None,
    log_path: str | None = None,
    details: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build one format-1 job dictionary from `(id, title, kind)` metadata.

    `now` is when a new answer was given, or None for a job that is not installed. An
    activity time the tray could not read is dropped: it comes from the job's own files.
    """
    job_id, title, kind = meta
    fresh_at = None if now is None else utc_iso(now)
    return {
        "id": job_id,
        "title": title,
        "label": label,
        "kind": kind,
        "installed": now is not None,
        "verdict": answer.verdict,
        "summary": answer.summary,
        "reasons": list(answer.reasons),
        "problems": [problem.entry() for problem in answer.problems],
        "unchecked": answer.unchecked,
        "unchecked_topics": list(answer.unchecked_topics),
        "slow": answer.slow,
        "answered_at": answer.answered_at if answer.slow else fresh_at,
        "last_activity_at": (
            last_activity_at if amt_answers.is_written_time(last_activity_at) else None
        ),
        "schedule": schedule,
        "log_path": log_path,
        "details": {} if details is None else details,
    }


def _str_tuple(raw: object) -> tuple[str, ...]:
    """Return string elements of `raw` when it is a list, else an empty tuple."""
    return tuple(x for x in raw if isinstance(x, str)) if isinstance(raw, list) else ()


def _held_runner(last: amt_answers.LastState, app_path: Path) -> dict[str, object]:
    """The slow runner's entry: its last answer, or waiting when there is none."""
    entry = last.runner()
    answered_at, summary = last.answered_at(entry), entry.get("summary")
    if answered_at is None or not isinstance(summary, str):
        return amt_runner_entry.runner_dict(
            True,
            False,
            amt_answers.WAITING_SUMMARY,
            app_path,
            answered_at=None,
            slow=True,
        )
    return amt_runner_entry.runner_dict(
        True,
        entry.get("healthy") is True,
        summary,
        app_path,
        answered_at=answered_at,
        slow=True,
        reasons=_str_tuple(entry.get("reasons")),
        problems=amt_problems.read(entry.get("problems")),
        unchecked=entry.get("unchecked") is True,
        unchecked_topics=_str_tuple(entry.get("unchecked_topics")),
    )


def _collect_runner(
    host: Host,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
    last: amt_answers.LastState,
) -> dict[str, object]:
    """Collect installed/signed status for `Apple Music Toolbox Runner.app`."""
    app_path = host.home.joinpath(*RUNNER_APP_REL)
    at = utc_iso(now)
    if not app_path.is_dir():
        return amt_runner_entry.runner_dict(
            False, False, "Runner not installed", app_path, answered_at=None
        )
    script = amt_layout.sibling_tool(toolbox_root, "runner", "runner.py")
    probe = amt_answers.run_probe(
        host,
        [python, str(script), "status", "--format", "json"],
        cwd=toolbox_root,
        name="Runner status",
    )
    if probe.failure is not None:
        return amt_runner_entry.runner_dict(
            True,
            False,
            probe.failure,
            app_path,
            answered_at=at,
            reasons=(probe.failure,),
            unchecked=True,
        )
    if probe.done is None:
        return _held_runner(last, app_path)
    return amt_runner_entry.parse_runner_done(probe.done, app_path, at=at)


def _not_installed(
    meta: tuple[str, str, str], label: str, log_path: str | None = None
) -> dict[str, object]:
    """Build a neutral `not_installed` job dictionary."""
    absent = amt_answers.Answer("not_installed", "Not installed")
    return _job(meta, label, absent, None, log_path=log_path)


def _collect_scrobbler(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
    last: amt_answers.LastState,
) -> dict[str, object]:
    """Collect Scrobbler job state via `scrobbler.py status --json` and `status.json`."""
    label = layout.extras[amt_layout.SCROBBLER_LABEL_KEY]
    log_path = str(host.home.joinpath(*SCROBBLER_LOG_REL))
    plist = layout.paths(host.home).launch_agents_dir / f"{label}.plist"
    if not plist.is_file():
        return _not_installed(_SCROB_META, label, log_path)
    script = amt_layout.sibling_tool(toolbox_root, "scrobbler", "scrobbler.py")
    argv = [python, str(script), "status", "--json"]
    probe = amt_answers.run_probe(host, argv, cwd=toolbox_root, name="Scrobbler status")
    answer, rows = scrobbler_answer(probe, last)
    if answer is None:
        return _not_installed(_SCROB_META, label, log_path)
    status_doc = _read_json_dict(host.home.joinpath(*SCROBBLER_STATUS_REL))
    details, last_activity = scrobbler_details(status_doc, rows)
    return _job(
        _SCROB_META,
        label,
        answer,
        now,
        last_activity_at=last_activity,
        log_path=log_path,
        details=details,
    )


def _probe_sibling(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    last: amt_answers.LastState,
    meta: tuple[str, str, str],
    label_key: str,
) -> tuple[str, amt_answers.Answer] | None:
    """Return `(label, answer)`, or None when the job's plist is absent.

    The job's id names its tool's folder and script.
    """
    label = layout.extras[label_key]
    if not (layout.paths(host.home).launch_agents_dir / f"{label}.plist").is_file():
        return None
    job_id, title, _ = meta
    script = amt_layout.sibling_tool(toolbox_root, job_id, f"{job_id}.py")
    argv = [python, str(script), "--mode", "status", "--format", "json"]
    probe = amt_answers.run_probe(host, argv, cwd=toolbox_root, name=f"{title} status")
    if probe.failure is not None:
        return label, amt_answers.failed(probe.failure)
    if probe.done is None:
        return label, last.held(job_id)
    parsed = amt_answers.status_object(probe.done)
    if parsed is None:
        return label, amt_answers.from_line(probe.done, title=title)
    return label, amt_answers.from_object(probe.done.returncode, parsed)


def _curation_details(
    home: Path, now: datetime
) -> tuple[dict[str, object], str | None, dict[str, int] | None]:
    """Read `curation_export/config.json` and scan dated snapshots."""
    config = _read_json_dict(home.joinpath(*CURATION_CONFIG_REL))
    details: dict[str, object] = {}
    last_activity: str | None = None
    if config is not None:
        keys = ("output_dir", "keep", "max_age_days")
        details.update({k: config[k] for k in keys if k in config})
        if isinstance(raw_dir := config.get("output_dir"), str) and raw_dir:
            snap_info, last_activity = _scan_curation_snapshots(Path(raw_dir), now)
            details.update(snap_info)
    return details, last_activity, _extract_schedule(config)


def _backup_details(
    home: Path, now: datetime
) -> tuple[dict[str, object], str | None, dict[str, int] | None]:
    """Read `backup_check/config.json` and `status.json`."""
    del now
    config = _read_json_dict(home.joinpath(*BACKUP_CONFIG_REL))
    details: dict[str, object] = {}
    if config is not None:
        keys = ("paths", "max_backup_age_days", "max_status_age_days")
        details.update({k: config[k] for k in keys if k in config})
    recorded = _read_json_dict(home.joinpath(*BACKUP_STATUS_REL))
    last_activity: str | None = None
    if recorded is not None:
        if isinstance(checked := recorded.get("checked_at"), str) and checked:
            last_activity = details["checked_at"] = checked
        if isinstance(rec_line := recorded.get("line"), str) and rec_line:
            details["recorded_line"] = rec_line
        code = recorded.get("exit_code")
        if isinstance(code, int) and not isinstance(code, bool):
            details["recorded_exit_code"] = code
    return details, last_activity, _extract_schedule(config)


def _baseline_details(
    home: Path, now: datetime
) -> tuple[dict[str, object], str | None, dict[str, int] | None]:
    """Read `play_count_baseline/config.json`, `state.json`, and `pending/`."""
    del now
    config = _read_json_dict(home.joinpath(*BASELINE_CONFIG_REL))
    details, last_activity = _scan_baseline_state(
        home.joinpath(*BASELINE_STATE_REL),
        home.joinpath(*BASELINE_PENDING_REL),
    )
    if config is not None and "max_age_days" in config:
        details["max_age_days"] = config["max_age_days"]
    return details, last_activity, _extract_schedule(config)


_DetailLoader = Callable[
    [Path, datetime],
    tuple[dict[str, object], str | None, dict[str, int] | None],
]
_SCHEDULED_SPECS: Final[tuple[tuple[tuple[str, str, str], str, _DetailLoader], ...]] = (
    (_CURATION_META, amt_layout.CURATION_LABEL_KEY, _curation_details),
    (_BACKUP_META, amt_layout.BACKUP_LABEL_KEY, _backup_details),
    (_BASELINE_META, amt_layout.BASELINE_LABEL_KEY, _baseline_details),
)


def _collect_scheduled(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
    last: amt_answers.LastState,
    meta: tuple[str, str, str],
    label_key: str,
    load_details: _DetailLoader,
) -> dict[str, object]:
    """Collect one scheduled job via `_probe_sibling` and `load_details`."""
    probed = _probe_sibling(
        host,
        layout,
        python=python,
        toolbox_root=toolbox_root,
        last=last,
        meta=meta,
        label_key=label_key,
    )
    if probed is None:
        return _not_installed(meta, layout.extras[label_key])
    label, answer = probed
    details, last_activity, schedule = load_details(host.home, now)
    return _job(
        meta,
        label,
        answer,
        now,
        last_activity_at=last_activity,
        schedule=schedule,
        details=details,
    )


def collect_state(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
    last: amt_answers.LastState | None = None,
) -> dict[str, object]:
    """Collect runner and all four job snapshots into a format-1 state dict.

    `last` is the state before this one, whose answers the slow probes keep.
    """
    before = amt_answers.LastState(None, STATE_FORMAT) if last is None else last
    with ThreadPoolExecutor(max_workers=PROBES_AT_ONCE) as pool:
        runner = pool.submit(
            _collect_runner,
            host,
            python=python,
            toolbox_root=toolbox_root,
            now=now,
            last=before,
        )
        jobs = [
            pool.submit(
                _collect_scrobbler,
                host,
                layout,
                python=python,
                toolbox_root=toolbox_root,
                now=now,
                last=before,
            ),
            *(
                pool.submit(
                    _collect_scheduled,
                    host,
                    layout,
                    python=python,
                    toolbox_root=toolbox_root,
                    now=now,
                    last=before,
                    meta=meta,
                    label_key=label_key,
                    load_details=loader,
                )
                for meta, label_key, loader in _SCHEDULED_SPECS
            ),
        ]
        return {
            "format": STATE_FORMAT,
            "generated_at": utc_iso(now),
            "runner": runner.result(),
            "jobs": [job.result() for job in jobs],
        }


def refresh(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    state_dir: Path | None = None,
    now: datetime | None = None,
) -> int:
    """Collect state and atomically write `state.json`, `status.html`, and build record.

    Returns 0, or 75 (try again) with nothing written while another refresh of the same
    folder runs.
    """
    target_dir = layout.paths(host.home).data_dir if state_dir is None else state_dir
    moment = (
        datetime.fromtimestamp(host.now(), tz=timezone.utc)
        if now is None
        else now.astimezone(timezone.utc)
    )
    with amt_lock.refresh_lock(target_dir) as held:
        if not held:
            print("another refresh is already running", file=host.err)
            return launchd_agent.EXIT_TIMED_OUT
        document = _read_json_dict(
            target_dir / STATE_FILE_NAME, max_bytes=STATE_MAX_BYTES
        )
        state = collect_state(
            host,
            layout,
            python=python,
            toolbox_root=toolbox_root,
            now=moment,
            last=amt_answers.LastState(document, STATE_FORMAT),
        )
        state_text = json.dumps(state, indent=2, sort_keys=True) + "\n"
        kit.replace_private(target_dir, STATE_FILE_NAME, state_text)
        kit.replace_private(
            target_dir, STATUS_HTML_NAME, amt_status_html.render_html(state)
        )
        kit.write_build_record(target_dir, moment, True, None)
    return 0
