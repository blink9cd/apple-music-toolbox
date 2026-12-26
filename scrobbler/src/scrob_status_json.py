"""`status --json`: the scrobbler's report as the status JSON object listensmith shares.

The status JSON object carries `format`, `tool`, `exit_code`, `verdict`, `summary`,
`rows`, and `reasons`, matching the listensmith monitor schema. The scrobbler's report
has its own shape (`scrob_status.StatusReport`), so this module builds the same object
from it. The verdict is the one `scrob_status.format_lines` prints, in lower case, so
the text and JSON forms never disagree.

The object is the shared `status_report`'s, so its exit code and its summary (the first
reason that decided the code) follow the one rule; a late reason also carries
`"timed_out": true`, a key no other reason has. A reason the scrobbler can name better than
its text does carries `"cause"`: a topic, a colon, and what names the failure, the same
while it lasts. One that counts failures carries `"causes"` too, one for each of them, so one
that goes as another comes is still seen. `"unchecked"` lists the topics nothing was learned about, so a reason under
one of them that is missing has not recovered: it is not known yet. The Listensmith Monitor
reads `"partial": true` instead, on a reason that left checks out. A text that names a command
is told in plain words, since the apps that read this never send anyone to a terminal.

Entry point assumptions: imported by `scrobbler.py`, with `src/` on `sys.path`.
"""

from __future__ import annotations

import json
import sys
from typing import Final

import scrob_status
import status_report

if sys.platform == "win32":
    # scrob_status refuses win32 at import; this arm lets a win32 type-check treat the
    # module below as unreachable rather than reading a name it cannot type.
    raise ImportError("the scrobbler needs macOS")  # pragma: only-on win32

#: The scrobbler's name in that object.
JSON_TOOL: Final = "scrobbler"


def report_json(report: scrob_status.StatusReport) -> dict[str, object]:
    """`report` as the status JSON object, with causes, late marks, and what is unchecked."""
    text = status_report.report_json(report.framed(JSON_TOOL))
    made: dict[str, object] = json.loads(text)
    causes, each = report.causes, report.each
    plain = report.plain
    summary = str(made["summary"])
    made["summary"] = plain.get(summary, summary)
    made["reasons"] = [
        {"kind": reason.kind, "text": plain.get(reason.text, reason.text)}
        | ({"timed_out": True} if reason.timed_out else {})
        | ({"cause": causes[reason.text]} if reason.text in causes else {})
        | ({"causes": list(each[reason.text])} if reason.text in each else {})
        | ({"partial": True} if reason.text in report.partial else {})
        for reason in report.reasons
    ]
    made["unchecked"] = sorted(report.unchecked)
    return made
