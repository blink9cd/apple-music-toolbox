"""Read-only, script-free four-tab HTML status window for Apple Music Toolbox.

Built exclusively on `status_page_kit`: strict `default-src 'none'` CSP with a SHA-256
style hash, CSS-only radio tabs (`overview`, `scrobbler`, `curation`, `backup`), light
and dark theme tokens, and `esc` on every untrusted state value.

Entry point assumptions: imported after `amt_libs.install` has placed `status_page_kit`
on `sys.path`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

import status_page_kit as kit

_PAGE_TITLE: Final = "Apple Music Toolbox"
_TAB_KEYS: Final = ("overview", "scrobbler", "curation", "backup")

#: Solid toolbox + arched handle + cut-out beamed eighth note in `currentColor`.
_TOOLBOX_MARK: Final = (
    '<svg class="mark" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
    '<defs><mask id="amt-cutout">'
    '<rect x="0" y="0" width="24" height="24" fill="#fff"/>'
    '<path d="M10.4 16.6 V11.0 L15.4 9.8 V15.4" stroke="#000" '
    'stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>'
    '<ellipse cx="9.2" cy="16.8" rx="1.6" ry="1.2" fill="#000"/>'
    '<ellipse cx="14.2" cy="15.6" rx="1.6" ry="1.2" fill="#000"/>'
    "</mask></defs>"
    '<path d="M8.5 7.2 V5.2 Q8.5 3.6 10.1 3.6 H13.9 Q15.5 3.6 15.5 5.2 V7.2" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    '<rect x="2.5" y="7.0" width="19.0" height="13.4" rx="2.6" '
    'fill="currentColor" mask="url(#amt-cutout)"/>'
    "</svg>"
)

_EXTRA_CSS: Final = """\
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem;
  margin-bottom: 1.25rem; }
.card-head { display: flex; align-items: center; justify-content: space-between;
  gap: 0.5rem; margin-bottom: 0.5rem; }
.card-title { margin: 0; font-size: 1rem; font-weight: 650; }
.summary-line { margin: 0 0 0.6rem; font-size: 0.9rem; overflow-wrap: anywhere; }
.kv { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 0.3rem 1rem;
  margin: 0; font-size: 0.85rem; }
.kv dt { color: var(--muted); }
.kv dd { margin: 0; text-align: right; overflow-wrap: anywhere; }
.banner { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 1.25rem; }
.banner-text { display: flex; flex-direction: column; gap: 0.2rem; }
"""

_STYLE: Final = (
    kit.THEME
    + kit.SHELL
    + kit.TABS
    + kit.CARDS
    + _EXTRA_CSS
    + kit.TABLES
    + kit.EXTRAS
    + kit.tab_rules(_TAB_KEYS)
    + kit.NARROW
)


def _as_dict(value: object) -> dict[str, object]:
    """Return `value` when it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def _as_str(value: object, default: str = "") -> str:
    """Return `value` when it is a non-empty string, otherwise `default`."""
    return value if isinstance(value, str) and value else default


def _as_str_list(value: object) -> list[str]:
    """Return string items from `value` when it is a list, else an empty list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _verdict_meta(verdict: str) -> tuple[str, str, str]:
    """Map a job verdict to `(label, pill_class, health_class)`."""
    if verdict == "healthy":
        return "Healthy", "st", "h ok"
    if verdict == "attention":
        return "Attention", "st warn", "h warn"
    if verdict == "error":
        return "Error", "st bad", "h bad"
    return "Not Installed", "st off", "h"


def _schedule_text(job: Mapping[str, object]) -> str:
    """Format a job's schedule as `Daily at HH:MM`, `Keep-alive daemon`, or dash."""
    if job.get("kind") == "daemon":
        return "Keep-alive daemon"
    sched = _as_dict(job.get("schedule"))
    hour = sched.get("hour")
    minute = sched.get("minute")
    if (
        isinstance(hour, int)
        and not isinstance(hour, bool)
        and isinstance(minute, int)
        and not isinstance(minute, bool)
    ):
        return f"Daily at {hour:02d}:{minute:02d}"
    return kit.DASH


def _kv_block(pairs: list[tuple[str, str]]) -> str:
    """Render a definition list of escaped key/value rows."""
    body = "".join(
        kit.el("dt", kit.esc(key)) + kit.el("dd", kit.esc(val), "mono")
        for key, val in pairs
    )
    return kit.el("dl", body, "kv")


def _kv_table(pairs: list[tuple[str, str]]) -> str:
    """Render a two-column key/value table card."""
    rows = [kit.el("tr", kit.cell(key) + kit.cell(val, "mono")) for key, val in pairs]
    return kit.table(("Field", "Value"), rows, frozenset())


def _reasons_section(verdict: str, reasons: list[str]) -> str:
    """Render an attention/error reasons table when `reasons` is non-empty."""
    if not reasons:
        return ""
    pill_cls = "st bad" if verdict == "error" else "st warn"
    pill_label = "Error" if verdict == "error" else "Attention"
    rows = [
        kit.el(
            "tr",
            kit.el("td", kit.el("span", pill_label, pill_cls)) + kit.cell(reason),
        )
        for reason in reasons
    ]
    return kit.el("h3", "Attention &amp; Diagnostics") + kit.table(
        ("Severity", "Reason"), rows, frozenset()
    )


def _aggregate_status(jobs: list[dict[str, object]]) -> tuple[str, str]:
    """Return `(badge_label, pill_class)` summarizing all installed jobs."""
    installed = [job for job in jobs if job.get("installed") is True]
    if not installed:
        return "Not Installed", "st off"
    verdicts = {str(job.get("verdict", "")) for job in installed}
    if "error" in verdicts:
        return "Error", "st bad"
    if "attention" in verdicts:
        return "Needs Attention", "st warn"
    return "All Healthy", "st"


def _overview_panel(
    jobs: list[dict[str, object]],
    runner: dict[str, object],
    generated_at: str,
) -> str:
    """Render the Overview tab panel with aggregate badge, 3 job cards, and Runner card."""
    agg_label, agg_cls = _aggregate_status(jobs)
    banner = kit.el(
        "div",
        _TOOLBOX_MARK
        + kit.el(
            "div",
            kit.el(
                "div",
                kit.el("span", kit.esc(_PAGE_TITLE), "card-title")
                + " "
                + kit.el("span", kit.esc(agg_label), agg_cls),
            )
            + kit.el("span", f"Updated {kit.esc(generated_at)}", "age"),
            "banner-text",
        ),
        "card banner",
    )
    cards: list[str] = []
    for job in jobs:
        verdict = _as_str(job.get("verdict"), "not_installed")
        v_label, v_cls, _ = _verdict_meta(verdict)
        head = kit.el(
            "div",
            kit.el("p", kit.esc(_as_str(job.get("title"), "Job")), "card-title")
            + kit.el("span", kit.esc(v_label), v_cls),
            "card-head",
        )
        summary = kit.el(
            "p", kit.esc(_as_str(job.get("summary"), kit.DASH)), "summary-line"
        )
        kv = _kv_block(
            [
                ("Last activity", _as_str(job.get("last_activity_at"), kit.DASH)),
                ("Schedule", _schedule_text(job)),
            ]
        )
        cards.append(kit.el("div", head + summary + kv, "card"))

    r_installed = runner.get("installed") is True
    r_healthy = runner.get("healthy") is True
    if not r_installed:
        r_label, r_cls = "Not Installed", "st off"
    elif r_healthy:
        r_label, r_cls = "Healthy", "st"
    else:
        r_label, r_cls = "Attention", "st warn"
    runner_head = kit.el(
        "div",
        kit.el("p", "Signed Runner", "card-title")
        + kit.el("span", kit.esc(r_label), r_cls),
        "card-head",
    )
    runner_summary = kit.el(
        "p", kit.esc(_as_str(runner.get("summary"), kit.DASH)), "summary-line"
    )
    runner_kv = _kv_block([("Bundle path", _as_str(runner.get("app_path"), kit.DASH))])
    cards.append(kit.el("div", runner_head + runner_summary + runner_kv, "card"))

    grid = kit.el("div", "".join(cards), "grid")
    return f'<section class="panel" id="p-overview">{kit.el("h2", "Overview")}{banner}{grid}</section>'


def _format_now_playing(raw: object) -> str:
    """Format scrobbler `now_playing` dict into a readable string or dash."""
    np = _as_dict(raw)
    artist = _as_str(np.get("artist_name"))
    track = _as_str(np.get("track_name"))
    album = _as_str(np.get("release_name"))
    parts = [p for p in (artist, track) if p]
    if not parts:
        return kit.DASH
    text = " - ".join(parts)
    return f"{text} ({album})" if album else text


def _format_bool(value: object) -> str:
    """Format a boolean as `Yes`/`No` or dash when absent."""
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return kit.DASH


def _format_int(value: object) -> str:
    """Format an integer as a decimal string or dash when absent."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return kit.DASH


def _automation_text(details: Mapping[str, object]) -> str:
    """Summarize scrobbler Automation permission state."""
    denied = details.get("automation_denied")
    if denied is True:
        return "Denied"
    asked = _as_str(details.get("automation_asked_at"))
    if asked:
        return f"Waiting since {asked}"
    if denied is False:
        return "Granted"
    return kit.DASH


def _scrobbler_panel(job: Mapping[str, object]) -> str:
    """Render the Scrobbler tab panel."""
    heading = kit.el("h2", "Scrobbler")
    if job.get("installed") is not True:
        return f'<section class="panel" id="p-scrobbler">{heading}{kit.empty("Scrobbler is not installed.")}</section>'
    details = _as_dict(job.get("details"))
    pairs = [
        ("Summary", _as_str(job.get("summary"), kit.DASH)),
        ("Now playing", _format_now_playing(details.get("now_playing"))),
        ("Music running", _format_bool(details.get("music_running"))),
        ("Playing", _format_bool(details.get("playing"))),
        ("Heartbeat at", _as_str(details.get("heartbeat_at"), kit.DASH)),
        ("Started at", _as_str(details.get("started_at"), kit.DASH)),
        ("Queue backlog", _format_int(details.get("queue_backlog"))),
        ("Oldest queued", _as_str(details.get("oldest_queued_at"), kit.DASH)),
        ("Refused count", _format_int(details.get("refused_count"))),
        ("Last queued", _as_str(details.get("last_queued_at"), kit.DASH)),
        ("Last sent", _as_str(details.get("last_sent_at"), kit.DASH)),
        ("Last send error", _as_str(details.get("last_send_error"), "None")),
        ("Automation", _automation_text(details)),
        ("Log path", _as_str(job.get("log_path"), kit.DASH)),
    ]
    body = _kv_table(pairs)
    raw_rows = details.get("rows")
    cli_rows = (
        [
            kit.el("tr", kit.cell(str(item[0])) + kit.cell(str(item[1]), "mono"))
            for item in raw_rows
            if isinstance(item, list) and len(item) >= 2
        ]
        if isinstance(raw_rows, list)
        else []
    )
    if cli_rows:
        body += kit.el("h3", "CLI Status Rows") + kit.table(
            ("Item", "State"), cli_rows, frozenset()
        )
    body += _reasons_section(
        _as_str(job.get("verdict")), _as_str_list(job.get("reasons"))
    )
    return f'<section class="panel" id="p-scrobbler">{heading}{body}</section>'


def _curation_panel(job: Mapping[str, object]) -> str:
    """Render the Curation Export tab panel."""
    heading = kit.el("h2", "Curation Export")
    if job.get("installed") is not True:
        return f'<section class="panel" id="p-curation">{heading}{kit.empty("Curation Export is not installed.")}</section>'
    details = _as_dict(job.get("details"))
    snap_summary = _as_dict(details.get("summary"))
    pairs = [
        ("Summary", _as_str(job.get("summary"), kit.DASH)),
        ("Schedule", _schedule_text(job)),
        ("Output directory", _as_str(details.get("output_dir"), kit.DASH)),
        ("Keep snapshots", _format_int(details.get("keep"))),
        ("Max age (days)", _format_int(details.get("max_age_days"))),
        ("Latest snapshot", _as_str(details.get("latest_date"), kit.DASH)),
        ("Latest age (days)", _format_int(details.get("latest_age_days"))),
        ("Tracks exported", _format_int(snap_summary.get("tracks_exported"))),
        ("Playlists exported", _format_int(snap_summary.get("playlists_exported"))),
        ("Library scanned", _format_int(snap_summary.get("library_tracks_scanned"))),
    ]
    body = _kv_table(pairs)
    recent = details.get("recent_snapshots")
    snap_rows = (
        [
            kit.el(
                "tr",
                kit.cell(_as_str(item.get("date"), kit.DASH), "mono")
                + kit.cell(_as_str(item.get("filename"), kit.DASH), "mono")
                + kit.num(_format_int(item.get("size_bytes"))),
            )
            for item in recent
            if isinstance(item, dict)
        ]
        if isinstance(recent, list)
        else []
    )
    if snap_rows:
        body += kit.el("h3", "Recent Snapshots") + kit.table(
            ("Date", "Filename", "Bytes"), snap_rows, frozenset({2})
        )
    body += _reasons_section(
        _as_str(job.get("verdict")), _as_str_list(job.get("reasons"))
    )
    return f'<section class="panel" id="p-curation">{heading}{body}</section>'


def _backup_panel(job: Mapping[str, object]) -> str:
    """Render the Backup Check tab panel."""
    heading = kit.el("h2", "Backup Check")
    if job.get("installed") is not True:
        return f'<section class="panel" id="p-backup">{heading}{kit.empty("Backup Check is not installed.")}</section>'
    details = _as_dict(job.get("details"))
    watched = _as_str_list(details.get("paths"))
    pairs = [
        ("Summary", _as_str(job.get("summary"), kit.DASH)),
        ("Schedule", _schedule_text(job)),
        ("Watched paths", ", ".join(watched) if watched else kit.DASH),
        ("Max backup age (days)", _format_int(details.get("max_backup_age_days"))),
        ("Max status age (days)", _format_int(details.get("max_status_age_days"))),
        ("Last checked", _as_str(details.get("checked_at"), kit.DASH)),
        ("Recorded verdict", _as_str(details.get("recorded_line"), kit.DASH)),
    ]
    body = _kv_table(pairs) + _reasons_section(
        _as_str(job.get("verdict")), _as_str_list(job.get("reasons"))
    )
    return f'<section class="panel" id="p-backup">{heading}{body}</section>'


def _tab_badge(job: Mapping[str, object]) -> tuple[str, kit.BadgeTone]:
    """Return `(count_text, badge_tone)` for a job's sidebar tab."""
    reasons = _as_str_list(job.get("reasons"))
    verdict = _as_str(job.get("verdict"))
    cls = "bad" if verdict == "error" else "warn"
    tone = kit.count_tone([cls for _ in reasons])
    return str(len(reasons)), tone


# fuzz-target
def render_html(state: Mapping[str, object]) -> str:
    """Render the complete read-only four-tab `status.html` page from `state`."""
    generated_at = _as_str(state.get("generated_at"), kit.TIME_UNKNOWN)
    runner = _as_dict(state.get("runner"))
    raw_jobs = state.get("jobs")
    jobs = (
        [item for item in raw_jobs if isinstance(item, dict)]
        if isinstance(raw_jobs, list)
        else []
    )
    by_id = {_as_str(job.get("id")): job for job in jobs}
    scrobbler = by_id.get("scrobbler", {})
    curation = by_id.get("curation_export", {})
    backup = by_id.get("backup_check", {})

    agg_label, _ = _aggregate_status(jobs)
    top = kit.el(
        "header",
        kit.el("h1", _TOOLBOX_MARK + kit.esc(_PAGE_TITLE))
        + kit.el("p", kit.esc(agg_label), "built")
        + kit.el("p", f"Updated {kit.esc(generated_at)}", "age"),
        "top",
    )

    health_rows = "".join(
        kit.el(
            "li",
            kit.el(
                "div",
                kit.el("span", "", "dot")
                + kit.el("span", kit.esc(_as_str(job.get("title"), "Job")), "hname")
                + kit.el(
                    "span",
                    kit.esc(_verdict_meta(_as_str(job.get("verdict")))[0]),
                    "state",
                ),
                "hhead",
            )
            + kit.el("span", kit.esc(_as_str(job.get("summary"), kit.DASH)), "hline"),
            _verdict_meta(_as_str(job.get("verdict")))[2],
        )
        for job in jobs
    )

    all_problem_classes = [
        "bad" if job.get("verdict") == "error" else "warn"
        for job in jobs
        if job.get("installed") is True and job.get("verdict") in ("attention", "error")
    ]
    overview_tone = kit.count_tone(all_problem_classes)
    s_cnt, s_tone = _tab_badge(scrobbler)
    c_cnt, c_tone = _tab_badge(curation)
    b_cnt, b_tone = _tab_badge(backup)
    tabs = kit.el(
        "div",
        kit.tab_label(
            "overview", "Overview", str(len(all_problem_classes)), tone=overview_tone
        )
        + kit.tab_label("scrobbler", "Scrobbler", s_cnt, tone=s_tone)
        + kit.tab_label("curation", "Curation Export", c_cnt, tone=c_tone)
        + kit.tab_label("backup", "Backup Check", b_cnt, tone=b_tone),
        "tabs",
    )
    sidebar = (
        '<nav class="side" aria-label="Status sections">'
        + kit.el("h2", "Jobs")
        + kit.el("ul", health_rows, "health")
        + kit.el("h2", "Sections")
        + tabs
        + "</nav>"
    )
    panels = (
        _overview_panel(jobs, runner, generated_at)
        + _scrobbler_panel(scrobbler)
        + _curation_panel(curation)
        + _backup_panel(backup)
    )
    shell = kit.el(
        "div",
        kit.tab_input("overview", checked=True)
        + kit.tab_input("scrobbler")
        + kit.tab_input("curation")
        + kit.tab_input("backup")
        + sidebar
        + kit.el("main", panels),
        "shell",
    )
    return kit.head(_PAGE_TITLE, _STYLE) + kit.el("body", top + shell) + "\n</html>\n"
