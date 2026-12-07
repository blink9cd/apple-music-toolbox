"""Property tests for `_rank_albums`, the parse of Music.app's per-track reply.

The reply is built from the library's own tags, which arrive from whatever files were added,
so its text is generated freely here: rows with the wrong number of tabs, dates in every shape
`fromisoformat` reads and Music.app never writes, escapes that begin nothing, NULs, line
separators other than the linefeed, and arbitrary text. Every case drives `_rank_albums`
directly with an injected `today`; nothing spawns `osascript` or reads a library.

The contract is the one its docstring states: it never raises, and what it returns is ranked
albums album_scan can record: each named, each once, none dated past the slack, newest first,
at most `count`.
"""

from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

_TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_TOOL))
sys.path.insert(0, str(_TOOL / "tests"))

import _recently_added_fuzz_profile  # noqa: E402, F401 - loads the deterministic profile before any @given
import recently_added  # noqa: E402 - import follows the sys.path bootstrap above

#: How far past `today` a kept row may be dated: `_FUTURE_SLACK`, restated rather than read,
#: so a widened slack fails here instead of passing with it.
_SLACK = dt.timedelta(days=1)

#: Dates near the reference day, so a fair share of generated rows are recent enough to keep.
_DATES = st.dates(min_value=dt.date(1999, 1, 1), max_value=dt.date(2001, 12, 31))

_TODAY = st.dates(min_value=dt.date(2000, 1, 1), max_value=dt.date(2000, 12, 31))

#: Date fields: Music.app's own shape, the other ISO shapes `fromisoformat` reads, impossible
#: numbers in the right shape, and free text.
_DATE_FIELDS = st.one_of(
    st.datetimes(
        min_value=dt.datetime(1999, 1, 1), max_value=dt.datetime(2001, 12, 31)
    ).map(lambda moment: moment.replace(microsecond=0).isoformat()),
    _DATES.map(lambda day: day.strftime("%Y%m%dT000000")),
    _DATES.map(lambda day: day.strftime("%G-W%V-%uT00:00:00")),
    st.sampled_from(["2000-13-45T99:99:99", "2000-06-15", "2000-06-15 00:00:00", ""]),
    st.text(max_size=20),
)

#: Name fields: escapes, the characters the escape exists for, separators that are not the
#: row terminator, a NUL, and any character at all.
_NAMES = st.lists(
    st.sampled_from(["%", "%25", "%09", "%0A", "%1F", "%G", "\x00", " ", " "])
    | st.characters(codec="utf-8"),
    max_size=12,
).map("".join)


#: Music.app's own stamp shape, dated near the reference day.
_STAMPS = st.datetimes(
    min_value=dt.datetime(1999, 6, 1), max_value=dt.datetime(2001, 1, 31)
).map(lambda moment: moment.replace(microsecond=0).isoformat())

#: A few short names, so well-formed rows collide on (artist, album) and exercise grouping.
_FEW_NAMES = st.sampled_from(["A", "B", "C", "A%09B", " D "])


def _well_formed_row(draw: st.DrawFn) -> str:
    """A row in Music.app's shape, so the ranking has albums to rank."""
    return "\t".join([draw(_STAMPS), draw(_FEW_NAMES), draw(_FEW_NAMES)])


def _chaotic_row(draw: st.DrawFn) -> str:
    """A row with any date field, any names, and one field too few or too many at times."""
    fields = [draw(_DATE_FIELDS), draw(_NAMES), draw(_NAMES)]
    extra = draw(st.integers(-1, 1))
    if extra < 0:
        fields.pop()
    elif extra > 0:
        fields.append(draw(_NAMES))
    return "\t".join(fields)


@st.composite
def _replies(draw: st.DrawFn) -> str:
    """A reply of rows, most shaped like Music.app's and some not shaped at all."""
    rows: list[str] = []
    for _ in range(draw(st.integers(0, 12))):
        if draw(st.integers(0, 2)):
            rows.append(_well_formed_row(draw))
        else:
            rows.append(_chaotic_row(draw))
    # Repeat one row now and then: the grouping is the function's whole point.
    repeat: bool = draw(st.booleans())
    if rows and repeat:
        rows.append(rows[0])
    return "\n".join(rows)


class TestRankAlbumsProperties(unittest.TestCase):
    """`_rank_albums` never raises, and returns only albums album_scan can record."""

    def assert_recordable(
        self, refs: list[recently_added.AlbumRef], count: int, today: dt.date
    ) -> None:
        """Every invariant the docstring promises of a returned ranking."""
        self.assertLessEqual(len(refs), count)
        keys = [(ref.artist, ref.album) for ref in refs]
        self.assertEqual(len(keys), len(set(keys)))
        added = [ref.added for ref in refs]
        self.assertEqual(added, sorted(added, reverse=True))
        for ref in refs:
            self.assertTrue(ref.artist.strip() and ref.album.strip())
            self.assertNotIn("\x00", ref.artist + ref.album)
            self.assertLessEqual(ref.added, today + _SLACK)

    @given(text=_replies(), count=st.integers(1, 15), today=_TODAY)
    def test_fuzz__rank_albums(self, text: str, count: int, today: dt.date) -> None:
        refs = recently_added._rank_albums(text, count, today=today)
        self.assert_recordable(refs, count, today)

    @given(text=st.text(), count=st.integers(1, 15), today=_TODAY)
    def test_any_text_ranks_without_raising(
        self, text: str, count: int, today: dt.date
    ) -> None:
        refs = recently_added._rank_albums(text, count, today=today)
        self.assert_recordable(refs, count, today)


if __name__ == "__main__":  # pragma: no cover - bare-run entry point only
    unittest.main()
