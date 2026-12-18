"""Collect unified toolbox job and runner state and write `state.json` + `status.html`.

Invokes each installed job's public CLI (`scrobbler.py status --json`,
`curation_export.py --mode status`, `backup_check.py --mode status`, and
`runner.py status`) through `Host.run` with a 15 s per-command timeout, and reads each
job's documented JSON files for four-tab status window details. A timeout, OS error,
or malformed output for one job marks only that job `"error"` without aborting the rest.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit`,
`signed_app`, `atomic_write`, and `status_page_kit` on `sys.path`.
"""

from __future__ import annotations

import json
import math
import subprocess
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

import amt_layout
import amt_status_html
import mk_layout
import status_page_kit as kit
from amt_snapshots import (
    read_json_dict as _read_json_dict,
)
from amt_snapshots import (
    scan_curation_snapshots as _scan_curation_snapshots,
)
from app_host import Host

#: Format version of `state.json`.
STATE_FORMAT: Final = 1
#: Per-tool subprocess timeout in seconds.
COMMAND_TIMEOUT_S: Final = 15.0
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
_SCROB_META: Final = ("scrobbler", "Scrobbler", "daemon")
_CURATION_META: Final = ("curation_export", "Curation Export", "scheduled")
_BACKUP_META: Final = ("backup_check", "Backup Check", "scheduled")


def _utc_iso(moment: datetime) -> str:
    """Format `moment` as a UTC ISO-8601 string (`YYYY-MM-DDTHH:MM:SSZ`)."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _unix_to_iso(value: object) -> str | None:
    """Convert a numeric Unix timestamp to UTC ISO-8601, or None when absent/invalid."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
        if not math.isfinite(seconds):
            return None
        return _utc_iso(datetime.fromtimestamp(seconds, tz=timezone.utc))
    except (ValueError, OverflowError, OSError):
        return None


def _first_line(text: str) -> str:
    """Return the first non-empty stripped line of `text`, or an empty string."""
    lines = [stripped for raw in text.splitlines() if (stripped := raw.strip())]
    return lines[0] if lines else ""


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
    verdict: str,
    summary: str,
    *,
    installed: bool = True,
    reasons: list[str] | None = None,
    last_activity_at: str | None = None,
    schedule: dict[str, int] | None = None,
    log_path: str | None = None,
    details: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build one format-1 job dictionary from `(id, title, kind)` metadata."""
    job_id, title, kind = meta
    return {
        "id": job_id,
        "title": title,
        "label": label,
        "kind": kind,
        "installed": installed,
        "verdict": verdict,
        "summary": summary,
        "reasons": [] if reasons is None else reasons,
        "last_activity_at": last_activity_at,
        "schedule": schedule,
        "log_path": log_path,
        "details": {} if details is None else details,
    }


def _run_tool(
    host: Host, argv: list[str], *, cwd: Path, name: str
) -> tuple[subprocess.CompletedProcess[str] | None, str | None]:
    """Run one sibling tool command under `COMMAND_TIMEOUT_S`, catching timeout/OSError."""
    try:
        return host.run(argv, cwd=cwd, timeout=COMMAND_TIMEOUT_S), None
    except subprocess.TimeoutExpired:
        return None, f"{name} timed out after {int(COMMAND_TIMEOUT_S)} s"
    except OSError as error:
        return None, f"{name} could not run: {error}"


def _runner_dict(
    installed: bool, healthy: bool, summary: str, app_path: Path
) -> dict[str, object]:
    """Build the format-1 runner status dictionary."""
    return {
        "installed": installed,
        "healthy": healthy,
        "summary": summary,
        "app_path": str(app_path),
    }


def _collect_runner(
    host: Host, *, python: str, toolbox_root: Path
) -> dict[str, object]:
    """Collect installed/signed status for `Apple Music Toolbox Runner.app`."""
    app_path = host.home.joinpath(*RUNNER_APP_REL)
    if not app_path.is_dir():
        return _runner_dict(False, False, "Runner not installed", app_path)
    script = amt_layout.sibling_tool(toolbox_root, "runner", "runner.py")
    done, err = _run_tool(
        host, [python, str(script), "status"], cwd=toolbox_root, name="Runner status"
    )
    if err is not None or done is None:
        return _runner_dict(True, False, err or "Runner status failed", app_path)
    line = _first_line(done.stdout or done.stderr)
    if done.returncode == 0:
        return _runner_dict(True, True, line or "Runner signed and ready", app_path)
    if done.returncode == 2:
        return _runner_dict(False, False, line or "Runner not installed", app_path)
    return _runner_dict(
        True, False, line or f"Runner status exited {done.returncode}", app_path
    )


def _extract_now_playing(raw: object) -> dict[str, str] | None:
    """Extract track/artist/release names from a scrobbler `now_playing` object."""
    if not isinstance(raw, dict):
        return None
    meta = raw.get("track_metadata")
    source = meta if isinstance(meta, dict) else raw
    result = {
        key: val
        for key in ("artist_name", "track_name", "release_name")
        if isinstance(val := source.get(key), str) and val
    }
    return result or None


def _scrobbler_details(
    status_doc: dict[str, object] | None, cli_rows: object
) -> tuple[dict[str, object], str | None]:
    """Build scrobbler `details` and `last_activity_at` from `status.json` and CLI rows."""
    details: dict[str, object] = (
        {"rows": cli_rows} if isinstance(cli_rows, list) else {}
    )
    if status_doc is None:
        return details, None
    heartbeat = _unix_to_iso(status_doc.get("heartbeat_at"))
    last_sent = _unix_to_iso(status_doc.get("last_sent_at"))
    for k in ("music_running", "playing", "queue_backlog", "refused_count"):
        details[k] = status_doc.get(k)
    for k in ("unrecordable_count", "last_send_error", "automation_denied"):
        details[k] = status_doc.get(k)
    for k in (
        "started_at",
        "oldest_queued_at",
        "last_queued_at",
        "automation_asked_at",
    ):
        details[k] = _unix_to_iso(status_doc.get(k))
    details["heartbeat_at"] = heartbeat
    details["last_sent_at"] = last_sent
    details["now_playing"] = _extract_now_playing(status_doc.get("now_playing"))
    return details, heartbeat or last_sent


def _not_installed(
    meta: tuple[str, str, str], label: str, log_path: str | None = None
) -> dict[str, object]:
    """Build a neutral `not_installed` job dictionary."""
    return _job(
        meta,
        label,
        "not_installed",
        "Not installed",
        installed=False,
        log_path=log_path,
    )


def _collect_scrobbler(
    host: Host, layout: mk_layout.Layout, *, python: str, toolbox_root: Path
) -> dict[str, object]:
    """Collect Scrobbler job state via `scrobbler.py status --json` and `status.json`."""
    label = layout.extras[amt_layout.SCROBBLER_LABEL_KEY]
    log_path = str(host.home.joinpath(*SCROBBLER_LOG_REL))
    plist = layout.paths(host.home).launch_agents_dir / f"{label}.plist"
    if not plist.is_file():
        return _not_installed(_SCROB_META, label, log_path)
    script = amt_layout.sibling_tool(toolbox_root, "scrobbler", "scrobbler.py")
    done, err = _run_tool(
        host,
        [python, str(script), "status", "--json"],
        cwd=toolbox_root,
        name="Scrobbler status",
    )
    if err is not None or done is None:
        msg = err or "Scrobbler status failed"
        return _job(_SCROB_META, label, "error", msg, reasons=[msg], log_path=log_path)
    try:
        parsed = json.loads(done.stdout)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        msg = "Scrobbler status returned malformed JSON"
        return _job(_SCROB_META, label, "error", msg, reasons=[msg], log_path=log_path)
    raw_reasons = parsed.get("reasons")
    reasons = [
        item["text"]
        for item in (raw_reasons if isinstance(raw_reasons, list) else [])
        if isinstance(item, dict) and isinstance(item.get("text"), str)
    ]
    raw_summary = parsed.get("summary")
    summary_text = raw_summary if isinstance(raw_summary, str) else ""
    if done.returncode == 2 and (
        "not installed" in summary_text.lower()
        or any("not installed" in reason.lower() for reason in reasons)
    ):
        return _not_installed(_SCROB_META, label, log_path)
    verdict = (
        "healthy"
        if done.returncode == 0
        else ("attention" if done.returncode == 1 else "error")
    )
    status_doc = _read_json_dict(host.home.joinpath(*SCROBBLER_STATUS_REL))
    details, last_activity = _scrobbler_details(status_doc, parsed.get("rows"))
    return _job(
        _SCROB_META,
        label,
        verdict,
        summary_text or verdict,
        reasons=reasons,
        last_activity_at=last_activity,
        log_path=log_path,
        details=details,
    )


def _verdict_from_cli(
    done: subprocess.CompletedProcess[str] | None, err: str | None, *, title: str
) -> tuple[str, str, list[str]]:
    """Map a single-line status CLI result to `(verdict, summary, reasons)`."""
    if err is not None or done is None:
        msg = err or f"{title} status failed"
        return "error", msg, [msg]
    line = _first_line(done.stdout or done.stderr)
    if done.returncode == 0:
        return "healthy", line or "Healthy", []
    if done.returncode == 1:
        msg = line or f"{title} needs attention"
        return "attention", msg, [msg]
    msg = line or f"{title} status exited {done.returncode}"
    return "error", msg, [msg]


def _probe_sibling(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    meta: tuple[str, str, str],
    label_key: str,
    tool: str,
) -> tuple[str, tuple[str, str, list[str]]] | None:
    """Return `(label, (verdict, summary, reasons))` or None if `label_key` is absent."""
    label = layout.extras[label_key]
    if not (layout.paths(host.home).launch_agents_dir / f"{label}.plist").is_file():
        return None
    script = amt_layout.sibling_tool(toolbox_root, tool, f"{tool}.py")
    argv = [python, str(script), "--mode", "status"]
    done, err = _run_tool(host, argv, cwd=toolbox_root, name=f"{meta[1]} status")
    return label, _verdict_from_cli(done, err, title=meta[1])


def _collect_curation(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
) -> dict[str, object]:
    """Collect Curation Export job state via CLI, `config.json`, and dated snapshots."""
    probed = _probe_sibling(
        host,
        layout,
        python=python,
        toolbox_root=toolbox_root,
        meta=_CURATION_META,
        label_key=amt_layout.CURATION_LABEL_KEY,
        tool="curation_export",
    )
    if probed is None:
        return _not_installed(
            _CURATION_META, layout.extras[amt_layout.CURATION_LABEL_KEY]
        )
    label, (verdict, summary, reasons) = probed
    config = _read_json_dict(host.home.joinpath(*CURATION_CONFIG_REL))
    details: dict[str, object] = {}
    last_activity: str | None = None
    if config is not None:
        details.update(
            {
                k: config[k]
                for k in ("output_dir", "keep", "max_age_days")
                if k in config
            }
        )
        if isinstance(raw_dir := config.get("output_dir"), str) and raw_dir:
            snap_info, last_activity = _scan_curation_snapshots(Path(raw_dir), now)
            details.update(snap_info)
    sched = _extract_schedule(config)
    return _job(
        _CURATION_META,
        label,
        verdict,
        summary,
        reasons=reasons,
        last_activity_at=last_activity,
        schedule=sched,
        details=details,
    )


def _collect_backup(
    host: Host, layout: mk_layout.Layout, *, python: str, toolbox_root: Path
) -> dict[str, object]:
    """Collect Backup Check job state via CLI, `config.json`, and `status.json`."""
    probed = _probe_sibling(
        host,
        layout,
        python=python,
        toolbox_root=toolbox_root,
        meta=_BACKUP_META,
        label_key=amt_layout.BACKUP_LABEL_KEY,
        tool="backup_check",
    )
    if probed is None:
        return _not_installed(_BACKUP_META, layout.extras[amt_layout.BACKUP_LABEL_KEY])
    label, (verdict, summary, reasons) = probed
    config = _read_json_dict(host.home.joinpath(*BACKUP_CONFIG_REL))
    details: dict[str, object] = {}
    if config is not None:
        keys = ("paths", "max_backup_age_days", "max_status_age_days")
        details.update({k: config[k] for k in keys if k in config})
    recorded = _read_json_dict(host.home.joinpath(*BACKUP_STATUS_REL))
    last_activity: str | None = None
    if recorded is not None:
        if isinstance(checked := recorded.get("checked_at"), str) and checked:
            last_activity = details["checked_at"] = checked
        if isinstance(rec_line := recorded.get("line"), str) and rec_line:
            details["recorded_line"] = rec_line
        code = recorded.get("exit_code")
        if isinstance(code, int) and not isinstance(code, bool):
            details["recorded_exit_code"] = code
    sched = _extract_schedule(config)
    return _job(
        _BACKUP_META,
        label,
        verdict,
        summary,
        reasons=reasons,
        last_activity_at=last_activity,
        schedule=sched,
        details=details,
    )


def collect_state(
    host: Host,
    layout: mk_layout.Layout,
    *,
    python: str,
    toolbox_root: Path,
    now: datetime,
) -> dict[str, object]:
    """Collect runner and all three job snapshots into a format-1 state dict."""
    return {
        "format": STATE_FORMAT,
        "generated_at": _utc_iso(now),
        "runner": _collect_runner(host, python=python, toolbox_root=toolbox_root),
        "jobs": [
            _collect_scrobbler(host, layout, python=python, toolbox_root=toolbox_root),
            _collect_curation(
                host, layout, python=python, toolbox_root=toolbox_root, now=now
            ),
            _collect_backup(host, layout, python=python, toolbox_root=toolbox_root),
        ],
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
    """Collect state and atomically write `state.json`, `status.html`, and build record."""
    target_dir = layout.paths(host.home).data_dir if state_dir is None else state_dir
    moment = (
        datetime.fromtimestamp(host.now(), tz=timezone.utc)
        if now is None
        else now.astimezone(timezone.utc)
    )
    state = collect_state(
        host, layout, python=python, toolbox_root=toolbox_root, now=moment
    )
    state_text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    kit.replace_private(target_dir, STATE_FILE_NAME, state_text)
    kit.replace_private(
        target_dir, STATUS_HTML_NAME, amt_status_html.render_html(state)
    )
    kit.write_build_record(target_dir, moment, True, None)
    return 0
