"""What the scrobbler's status can be about, and which of it an answer did not check.

A problem that is missing from an answer has recovered only when the answer looked at it.
The app forgets a refused token and a denied permission when it restarts, and a network drop
replaces the one with "store unreachable", so for a while its status file says nothing of
either. Those topics are then unchecked, which `status --json` says, and a tray keeps what
the user acknowledged until a send succeeds or Music answers.

Entry point assumptions: imported by `scrob_status`, with `src/` on `sys.path`.
"""

from __future__ import annotations

from typing import Final

from scrob_status_file import AppStatus

#: The topics, each the first word of its causes.
AGENT: Final = "agent"
APP: Final = "app"
AUTOMATION: Final = "automation"
HEARTBEAT: Final = "heartbeat"
MUSIC: Final = "music"
QUEUE: Final = "queue"
REFUSED: Final = "refused"
SEND: Final = "send"
#: The topics the app's status file is the only word on.
STATUS_FILE_TOPICS: Final = frozenset(
    {AUTOMATION, HEARTBEAT, MUSIC, QUEUE, REFUSED, SEND}
)


def cause(topic: str, what: str) -> str:
    """What names a failure `what` of `topic`."""
    return f"{topic}: {what}"


def unchecked(status: AppStatus, *, stopped: bool) -> frozenset[str]:
    """The topics `status` says nothing sure about; `stopped` is whether its app has died.

    Sending is checked by a send the store accepted since the app started, with no error
    after it. Automation is checked by a grant alone: while Music plays the app reads its
    position every second, and is refused or asks again when it may not, so playing with
    neither is a grant. A stopped app's open request is stale, so Music is unchecked then.
    """
    found: set[str] = set()
    if status.last_sent_at is None or status.last_send_error is not None:
        found.add(SEND)
    asking = status.automation_asked_at is not None
    if status.automation_denied or asking or not status.playing:
        found.add(AUTOMATION)
    if stopped and asking:
        found.add(MUSIC)
    return frozenset(found)
