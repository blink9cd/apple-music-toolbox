"""Export pipeline helpers for `play_count_baseline`: Music.app read, write, and submit.

Separated from the CLI entry point so `play_count_baseline.py` stays concise while
preserving every validation, read-back, privacy, and interrupt guarantee.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Final, TextIO

import atomic_write
import baseline_calls
import baseline_map
import baseline_rows
import baseline_schema
import baseline_submit
import music_calls
import report_file
import stdio_utf8

#: How many schema findings a refusal prints; the rest are counted.
_FINDINGS_SHOWN: Final = 10


class CannotStart(Exception):
    """The run cannot start or cannot write (exit 2): its one-line reason."""


class MusicNotRunning(Exception):
    """Music.app is not running under ``--if-running`` (exit 0)."""


class InterruptedUnconfirmed(Exception):
    """Ctrl-C after the file was written, before its read-back confirmed it (exit 130)."""


class Refused(Exception):
    """The library's answer cannot be written as a baseline (exit 1).

    Its message is the one-line reason; ``details`` are further lines printed under it.
    """

    def __init__(self, reason: str, details: Sequence[str] = ()) -> None:
        """Hold the reason and its detail lines."""
        super().__init__(reason)
        self.details = tuple(details)


def notice(stream: TextIO, text: str) -> None:
    """One line of progress, a refusal, or the summary, escaped, on *stream*."""
    stdio_utf8.print_escaped(stdio_utf8.spell_unsafe(text), stream)


def _exists_already(output: Path) -> CannotStart:
    """The refusal of a target that exists: a snapshot is never replaced."""
    return CannotStart(
        f"--output {output} exists already; a snapshot is never replaced"
    )


def _check_output(output: Path) -> None:
    """Refuse a target that exists (a dangling link too), or that `report_file` refuses."""
    if os.path.lexists(output):
        raise _exists_already(output)
    reason = report_file.refusal(output)
    if reason is not None:
        raise CannotStart(f"--output: {reason}")


def _failed_call(stage: str, error: music_calls.MusicCallError) -> CannotStart:
    """The refusal for a failed call at *stage*: its class and error number, no text."""
    kind = "timed out" if isinstance(error, music_calls.CallTimedOut) else "failed"
    number = music_calls.error_number(error.reason)
    told = "no error number" if number is None else f"error {number}"
    return CannotStart(f"Music.app {kind} at {stage} ({told})")


@contextlib.contextmanager
def _asking(stage: str) -> Iterator[None]:
    """Turn a failed Music.app call inside the block into `_failed_call`'s refusal."""
    try:
        yield
    except music_calls.MusicCallError as error:
        raise _failed_call(stage, error) from None


def _require_music(run: music_calls.Runner, *, if_running: bool = False) -> None:
    """Ask Music.app whether it is running, without launching it; else refuse or skip."""
    with _asking("the probe"):
        running = music_calls.is_running(run=run)
    if not running:
        if if_running:
            raise MusicNotRunning("Music.app is not running; skipping")
        raise CannotStart("start Music.app first; this tool never launches it")


def _list_batch(
    first: int, last: int, run: music_calls.Runner
) -> baseline_rows.ParsedRows:
    """Tracks *first* to *last*, refused unless one row answers for each index asked."""
    with _asking(f"the list of tracks {first}-{last}"):
        reply = baseline_calls.list_play_counts(first, last, run=run)
    parsed = baseline_rows.parse_play_rows(reply)
    answered, asked = len(parsed.rows) + parsed.unparsed, last - first + 1
    if answered != asked:
        raise Refused(
            f"tracks {first}-{last} answered {answered} row(s) for {asked} tracks"
        )
    return parsed


def _read_library(
    run: music_calls.Runner, stderr: TextIO, *, batch_tracks: int
) -> tuple[baseline_rows.RawTrack, ...]:
    """Every track: counted, listed a batch at a time, then counted again."""
    with _asking("the count"):
        total = music_calls.count_tracks(run=run)
    rows: list[baseline_rows.RawTrack] = []
    unparsed = 0
    for first in range(1, total + 1, batch_tracks):
        last = min(first + batch_tracks - 1, total)
        notice(stderr, f"tracks {first}-{last} of {total}")
        parsed = _list_batch(first, last, run)
        rows += parsed.rows
        unparsed += parsed.unparsed
    with _asking("the recount"):
        recount = music_calls.count_tracks(run=run)
    if recount != total:
        raise Refused(
            f"Music.app's library changed during the read ({total} track(s), then "
            f"{recount}); run it again once nothing is importing"
        )
    if unparsed:
        raise Refused(f"{unparsed} row(s) could not be read; no partial baseline")
    return tuple(rows)


def _build_and_check(
    rows: Sequence[baseline_rows.RawTrack], captured_at: int, *, version: str
) -> tuple[dict[str, object], baseline_map.Summary]:
    """The baseline document and its summary, refused when empty or invalid."""
    document, summary = baseline_map.build_document(
        rows, captured_at=captured_at, version=version
    )
    if not summary.written:
        raise Refused(
            f"no track to write ({summary.read} read); the contract needs at least one"
        )
    found = baseline_schema.located_findings(document)
    if found:
        raise Refused(
            f"{len(found)} schema finding(s); nothing written", found[:_FINDINGS_SHOWN]
        )
    return document, summary


#: Maximum bytes read back when confirming a written baseline snapshot (64 MiB).
_MAX_READBACK_BYTES: Final = 64 * 1024 * 1024


def _reads_back_valid(output: Path) -> bool:
    """Whether *output* can be read without following links, parses as JSON, and passes the schema."""
    try:
        raw = atomic_write.read_bytes_nofollow(
            output, max_bytes=_MAX_READBACK_BYTES
        ).data
        return not baseline_schema.located_findings(json.loads(raw.decode("utf-8")))
    except (OSError, ValueError, RecursionError):
        return False


def _write_and_confirm(
    output: Path, document: dict[str, object], stream: TextIO, prog: str
) -> None:
    """Write *document* atomically as a new file, then read it back and check it again."""
    _check_output(output)
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        leftover = report_file.write_new(output, text.encode("utf-8"))
    except report_file.InterruptedAfterPublish:
        raise InterruptedUnconfirmed from None
    except FileExistsError:
        raise _exists_already(output) from None
    except OSError as error:
        raise CannotStart(
            f"cannot write --output {output}: {error.strerror or error}"
        ) from None
    if leftover is not None:
        notice(
            stream, f"{prog}: --output was written; remove its staging file {leftover}"
        )
    try:
        confirmed = _reads_back_valid(output)
    except KeyboardInterrupt:
        raise InterruptedUnconfirmed from None
    if not confirmed:
        raise Refused(
            f"--output {output} was written but is unconfirmed: it does not read back valid"
        )


def report_summary(stream: TextIO, summary: baseline_map.Summary) -> None:
    """The summary, aggregates only: never a name, a title, or a path."""
    notice(stream, f"tracks read: {summary.read}")
    notice(stream, f"tracks written: {summary.written}")
    for reason, count in summary.excluded.items():
        notice(stream, f"excluded, {reason.value}: {count}")
    for key, count in summary.missing.items():
        notice(stream, f"missing {key}: {count}")


def report_submit(stream: TextIO, result: baseline_submit.SubmitResult) -> None:
    """Report the submission outcome without leaking track text or tokens."""
    if result.drained:
        notice(stream, f"pending drained: {result.drained}")
    if result.unchanged:
        notice(stream, "submit: unchanged; skipped")
    elif result.queued:
        notice(stream, "submit: store unreachable; queued offline")
    elif result.submitted:
        notice(stream, "submit: accepted")


def run_export(
    output: Path | None,
    *,
    submit: bool,
    if_running: bool,
    run: music_calls.Runner,
    now: Callable[[], float],
    stderr: TextIO,
    post: baseline_submit.PostFn,
    home: Path,
    prog: str,
    version: str,
    batch_tracks: int,
) -> tuple[baseline_map.Summary, baseline_submit.SubmitResult | None]:
    """Validate, read, build, and either write+confirm or submit; return summary."""
    if (output is None) == (not submit):
        raise CannotStart("export mode requires exactly one of --output or --submit")
    if output is not None:
        _check_output(output)
    baseline_schema.require_contract()
    _require_music(run, if_running=if_running)
    captured_at = int(now())
    rows = _read_library(run, stderr, batch_tracks=batch_tracks)
    document, summary = _build_and_check(rows, captured_at, version=version)
    if submit:
        result = baseline_submit.submit_baseline(
            document,
            state_dir=baseline_submit.default_state_dir(home),
            token_path=baseline_submit.default_token_path(home),
            port=baseline_submit.resolve_store_port(home),
            post=post,
            now=now,
        )
        if result.error is not None:
            if result.rejected:
                raise Refused(result.error)
            raise CannotStart(result.error)
        return summary, result
    assert output is not None
    _write_and_confirm(output, document, stderr, prog)
    return summary, None
