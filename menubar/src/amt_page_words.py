"""How the status page words one state entry: its verdict, its summary, and its reasons.

The page is drawn once per refresh and never counts time, so it states when a slow job
last answered and leaves "overdue" to the tray, which does.

Entry point assumptions: imported after `amt_libs.install` has placed `status_page_kit`
on `sys.path`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

import status_page_kit as kit

#: The pill of an entry whose probe is slow and has never answered.
WAITING_LABEL: Final = "Waiting"


def as_dict(value: object) -> dict[str, object]:
    """Return `value` when it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def as_str(value: object, default: str = "") -> str:
    """Return `value` when it is a non-empty string, otherwise `default`."""
    return value if isinstance(value, str) and value else default


def as_str_list(value: object) -> list[str]:
    """Return string items from `value` when it is a list, else an empty list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def is_waiting(entry: Mapping[str, object]) -> bool:
    """Whether `entry`'s probe is slow and has never answered."""
    return entry.get("slow") is True and not as_str(entry.get("answered_at"))


def is_problem(job: Mapping[str, object]) -> bool:
    """Whether an installed `job`'s answer asks for a look."""
    return job.get("installed") is True and job.get("verdict") in ("attention", "error")


def summary_text(entry: Mapping[str, object]) -> str:
    """`entry`'s summary, with the time of its last answer when that is a held one."""
    summary = as_str(entry.get("summary"), kit.DASH)
    answered_at = as_str(entry.get("answered_at"))
    if entry.get("slow") is True and answered_at:
        return f"{summary} (slow to answer; last answer {answered_at})"
    return summary


def verdict_meta(job: Mapping[str, object]) -> tuple[str, str, str]:
    """Map a job to `(label, pill_class, health_class)`."""
    verdict = job.get("verdict")
    if is_waiting(job):
        return WAITING_LABEL, "st off", "h"
    if verdict == "healthy":
        return "Healthy", "st", "h ok"
    if verdict == "attention":
        return "Attention", "st warn", "h warn"
    if verdict == "error":
        return "Error", "st bad", "h bad"
    return "Not Installed", "st off", "h"


def reasons_section(job: Mapping[str, object]) -> str:
    """Render a table of `job`'s reasons, or nothing when it has none."""
    label, pill, _ = verdict_meta(job)
    rows = [
        kit.el("tr", kit.el("td", kit.el("span", label, pill)) + kit.cell(reason))
        for reason in as_str_list(job.get("reasons"))
    ]
    if not rows:
        return ""
    return kit.el("h3", "Attention &amp; Diagnostics") + kit.table(
        ("Severity", "Reason"), rows, frozenset()
    )


def aggregate_status(jobs: list[dict[str, object]]) -> tuple[str, str]:
    """Return `(badge_label, pill_class)` for the worst of all installed jobs."""
    labels = {verdict_meta(job)[0] for job in jobs if job.get("installed") is True}
    if not labels:
        return "Not Installed", "st off"
    for label, shown, pill in (
        ("Error", "Error", "st bad"),
        ("Attention", "Needs Attention", "st warn"),
        (WAITING_LABEL, WAITING_LABEL, "st off"),
    ):
        if label in labels:
            return shown, pill
    return "All Healthy", "st"
