"""Parse `runner.py status --format json` (with plain-text fallback) for `amt_collect`.

Keeps every reason, stable problem entry, and unchecked topic from the runner's JSON
report so the tray menu and Overview window show full Runner diagnostics.

Entry point assumptions: imported after `amt_libs.install` has placed shared libraries
on `sys.path`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import amt_answers
import amt_problems


def runner_dict(
    installed: bool,
    healthy: bool,
    summary: str,
    app_path: Path,
    *,
    answered_at: str | None,
    slow: bool = False,
    reasons: tuple[str, ...] = (),
    problems: tuple[amt_problems.Problem, ...] = (),
    unchecked: bool = False,
    unchecked_topics: tuple[str, ...] = (),
) -> dict[str, object]:
    """Build the format-1 runner status dictionary."""
    return {
        "installed": installed,
        "healthy": healthy,
        "summary": summary,
        "app_path": str(app_path),
        "slow": slow,
        "answered_at": answered_at,
        "reasons": list(reasons),
        "problems": [problem.entry() for problem in problems],
        "unchecked": unchecked,
        "unchecked_topics": list(unchecked_topics),
    }


def parse_runner_done(
    done: subprocess.CompletedProcess[str], app_path: Path, *, at: str
) -> dict[str, object]:
    """Convert a completed `runner.py status` result into a runner status dict."""
    parsed = amt_answers.status_object(done)
    if parsed is not None:
        answer = amt_answers.from_object(done.returncode, parsed)
        installed = parsed.get("installed")
        is_installed = (
            installed if isinstance(installed, bool) else done.returncode != 2
        )
        return runner_dict(
            is_installed,
            done.returncode == 0,
            answer.summary,
            app_path,
            answered_at=at,
            reasons=answer.reasons,
            problems=answer.problems,
            unchecked=answer.unchecked,
            unchecked_topics=answer.unchecked_topics,
        )
    line = amt_answers.first_line(done.stdout or done.stderr)
    fallback = {0: "Runner signed and ready", 2: "Runner not installed"}.get(
        done.returncode, f"Runner status exited {done.returncode}"
    )
    summary = line or fallback
    reasons = () if done.returncode == 0 else (summary,)
    # The runner's exit 2 says it is not installed; nothing else exits 2 there.
    return runner_dict(
        done.returncode != 2,
        done.returncode == 0,
        summary,
        app_path,
        answered_at=at,
        reasons=reasons,
        unchecked=True,
    )
