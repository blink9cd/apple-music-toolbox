"""`status --json`: the scrobbler's report as the status JSON object listensmith shares.

The status JSON object carries `format`, `tool`, `exit_code`, `verdict`, `summary`,
`rows`, and `reasons`, matching the listensmith monitor schema. The scrobbler's report
has its own shape (`scrob_status.StatusReport`), so this module builds the same object
from it. The verdict is the one `scrob_status.format_lines` prints, in lower case, so
the text and JSON forms never disagree.

Entry point assumptions: imported by `scrobbler.py`, with `src/` on `sys.path`.
"""

from __future__ import annotations

import sys
from typing import Final

import scrob_status

if sys.platform == "win32":
    # scrob_status refuses win32 at import; this arm lets a win32 type-check treat the
    # module below as unreachable rather than reading a name it cannot type.
    raise ImportError("the scrobbler needs macOS")  # pragma: only-on win32

#: The version of the status JSON object, the one every listensmith role prints.
JSON_FORMAT: Final = 1
#: The scrobbler's name in that object.
JSON_TOOL: Final = "scrobbler"


def report_json(report: scrob_status.StatusReport) -> dict[str, object]:
    """`report` as the status JSON object; the summary is the first reason's text."""
    code = report.exit_code
    verdict = scrob_status.VERDICTS[code].lower()
    return {
        "format": JSON_FORMAT,
        "tool": JSON_TOOL,
        "exit_code": code,
        "verdict": verdict,
        "summary": report.reasons[0].text if report.reasons else verdict,
        "rows": [[label, value] for label, value in report.rows],
        "reasons": [{"kind": r.kind, "text": r.text} for r in report.reasons],
    }
