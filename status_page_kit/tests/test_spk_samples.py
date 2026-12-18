"""Grouped suite: the hand-verification sample, `samples/view.json` rendered to `page.html`.

`render_sample` builds a two-tab page from the sample view with the kit's public names
only, the way a status page producer does; the suite holds its output equal to the
committed `samples/page.html`. Setting `SPK_SAMPLE_REGENERATE=1` rewrites that file from
the render instead.

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
#: The environment variable that rewrites `page.html` from the render.
REGENERATE = "SPK_SAMPLE_REGENERATE"
#: The sample's two tabs, in order: the overview and the table.
KEYS = ("overview", "targets")


class SampleItem(TypedDict):
    """One needs-attention item of the sample view."""

    cls: str
    label: str
    target: str | None
    text: str
    when: str | None


class SampleRow(TypedDict):
    """One table row of the sample view."""

    name: str
    waiting: str
    last_run: str | None


class SampleView(TypedDict):
    """The sample view: the page's words, its items, and its table rows."""

    title: str
    heading: str
    built: str
    items: list[SampleItem]
    rows: list[SampleRow]


def _moment(text: str | None) -> datetime | None:
    """An ISO 8601 time from the view, or None."""
    return None if text is None else datetime.fromisoformat(text)


def _overview(view: SampleView, today: date) -> str:
    """The overview panel: the items, then an empty note."""
    items = "".join(
        kit.item(
            entry["cls"],
            entry["label"],
            entry["target"],
            entry["text"],
            kit.local_time(_moment(entry["when"]), UTC, today),
        )
        for entry in view["items"]
    )
    body = (
        kit.el("h2", kit.esc("Overview"))
        + kit.el("ul", items, "look")
        + kit.el("h3", kit.esc("Elsewhere"))
        + kit.empty("Nothing else needs a look.")
    )
    return f'<section class="panel" id="p-overview">{body}</section>'


def _targets(view: SampleView, today: date) -> str:
    """The targets panel: one table row per target."""
    rows = (
        kit.el(
            "tr",
            kit.cell(row["name"])
            + kit.num(row["waiting"])
            + kit.cell(kit.local_time(_moment(row["last_run"]), UTC, today), "mono"),
        )
        for row in view["rows"]
    )
    body = kit.el("h2", kit.esc("Targets")) + kit.table(
        ("Target", "Waiting", "Last run"), rows, frozenset({1})
    )
    return f'<section class="panel" id="p-targets">{body}</section>'


def render_sample(view: SampleView) -> str:
    """The sample's whole page, every time in UTC."""
    built = datetime.fromisoformat(view["built"])
    today = built.astimezone(UTC).date()
    style = (
        kit.THEME
        + kit.SHELL
        + kit.TABS
        + kit.CARDS
        + kit.ITEMS
        + kit.TABLES
        + kit.EXTRAS
        + kit.tab_rules(KEYS)
        + kit.NARROW
    )
    header = kit.el(
        "header",
        kit.el("h1", kit.esc(view["heading"]))
        + kit.el("p", kit.esc("Built " + kit.full_time(built, UTC)), "built"),
        "top",
    )
    inputs = kit.tab_input(KEYS[0], checked=True) + kit.tab_input(KEYS[1])
    labels = kit.tab_label(
        KEYS[0], "Overview", str(len(view["items"])), tone="attention"
    ) + kit.tab_label(KEYS[1], "Targets", str(len(view["rows"])), tone="none")
    nav = (
        f'<nav class="side" aria-label="Views">{kit.el("div", labels, "tabs")}</nav>\n'
    )
    main = (
        "<main>\n"
        + _overview(view, today)
        + "\n"
        + _targets(view, today)
        + "\n</main>\n"
    )
    shell = '<div class="shell">\n' + inputs + nav + main + "</div>\n"
    return (
        kit.head(view["title"], style)
        + "<body>\n"
        + header
        + "\n"
        + shell
        + "</body>\n</html>\n"
    )


def load_view() -> SampleView:
    """The committed sample view."""
    view: SampleView = json.loads((SAMPLES / "view.json").read_text("utf-8"))
    return view


class SampleTest(unittest.TestCase):
    """The sample view renders to the committed page, and nothing hostile reaches it raw."""

    def test_the_sample_is_golden(self) -> None:
        page = render_sample(load_view())
        if os.environ.get(REGENERATE) == "1":
            (SAMPLES / "page.html").write_text(page, encoding="utf-8", newline="\n")
        self.assertEqual((SAMPLES / "page.html").read_text("utf-8"), page)

    def test_the_hostile_text_reaches_the_page_escaped(self) -> None:
        page = render_sample(load_view())
        self.assertIn(
            "parse_header &lt;heap-overflow&gt; &amp; &quot;quoted&quot;", page
        )
        self.assertNotIn("<heap-overflow>", page)


if __name__ == "__main__":
    unittest.main()
