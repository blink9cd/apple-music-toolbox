"""The status page kit's markup: escaping, elements, tables, items, the head and the tabs.

Why this exists
---------------
A status page is a pure function of a typed view, returning markup. `esc` is the one path
by which a value reaches it: every helper here escapes the text it is handed, and builds
attributes from constants, the caller's class names and checked tab keys only, so nothing
a state file holds can open an element or leave an attribute. The head pins the page's one
style block by hash and allows nothing else, so a page runs nothing a value could carry.

Entry point assumptions
-----------------------
Import-only and private to status_page_kit, which re-exports every public name here.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Final, Literal

from spk_style import check_key, policy

#: What ends a style element; a style block holding it is refused.
_STYLE_END: Final = "</style"

#: A tab badge's tone: plain, amber when something needs a look, or blue when what it
#: counts is only findings (something found, neither an error nor a warning).
BadgeTone = Literal["none", "attention", "finding"]
#: Each tone's class on the badge; `count.attn` and `count.finding` are `TABS` rules.
_BADGE_CLASS: Final[Mapping[str, str]] = MappingProxyType(
    {"none": "count", "attention": "count attn", "finding": "count finding"}
)
#: The item class a finding carries, the one class `count_tone` draws blue.
_FINDING: Final = "finding"


# fuzz-target: the one path a value takes into a page's markup
def esc(value: str) -> str:
    """*value* escaped for HTML text or a quoted attribute, both quote characters included."""
    return html.escape(value, quote=True)


def el(tag: str, body: str, cls: str | None = None) -> str:
    """Element *tag* around *body* (already markup), with an optional class."""
    attr = f' class="{esc(cls)}"' if cls else ""
    return f"<{tag}{attr}>{body}</{tag}>"


def table(heads: Sequence[str], rows: Iterable[str], numeric: frozenset[int]) -> str:
    """A table card: *heads* as escaped headings (those at *numeric* right-aligned), *rows*."""
    cells = "".join(
        el("th", esc(head), "num" if i in numeric else None)
        for i, head in enumerate(heads)
    )
    body = el("tbody", "".join(rows))
    return el("div", el("table", el("thead", el("tr", cells)) + body), "card tablecard")


def cell(value: str, cls: str | None = None) -> str:
    """A text cell holding *value*, escaped."""
    return el("td", esc(value), cls)


def num(value: str) -> str:
    """A right-aligned number cell; *value* is already text from a formatter."""
    return el("td", esc(value), "num")


def empty(words: str) -> str:
    """The card a section shows when it has nothing to list."""
    return el("div", el("p", esc(words), "empty"), "card")


def item(cls: str, label: str, target: str | None, text: str, when: str) -> str:
    """One list item: a kind pill, the bold target, the text and the time, all escaped."""
    who = el("b", esc(target)) + " " if target is not None else ""
    parts = (
        el("span", esc(label), "kind"),
        el("span", who + esc(text), "what"),
        el("span", esc(when), "when"),
    )
    return el("li", "".join(parts), "item " + cls)


def head(title: str, style: str) -> str:
    """The document head: charset, policy, referrer, viewport, *title* and the style block.

    :raises ValueError: *style* holds ``</style``, which would end the element early.
    """
    if _STYLE_END in style.lower():
        raise ValueError("a style block may not hold </style")
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{policy(style)}">\n'
        '<meta name="referrer" content="no-referrer">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n<style>{style}</style>\n</head>\n"
    )


def tab_input(key: str, *, checked: bool = False) -> str:
    """Tab *key*'s visually hidden radio input; a page checks the tab it opens on.

    :raises ValueError: *key* is not a valid tab key.
    """
    mark = " checked" if checked else ""
    return (
        f'<input type="radio" name="tab" id="t-{check_key(key)}" '
        f'class="tab-input"{mark}>\n'
    )


def count_tone(classes: Iterable[str]) -> BadgeTone:
    """The tone of a badge counting items of *classes*.

    No items is `none`; items that are all findings are `finding`; anything else is
    `attention`.
    """
    seen = set(classes)
    if not seen:
        return "none"
    return "finding" if seen == {_FINDING} else "attention"


def tab_label(key: str, words: str, counted: str, *, tone: BadgeTone) -> str:
    """Tab *key*'s label: its *words* and a *counted* badge in *tone*.

    :raises ValueError: *key* is not a valid tab key, or *tone* is not a `BadgeTone`.
    """
    if tone not in _BADGE_CLASS:
        raise ValueError(f"not a badge tone: {tone!r}")
    badge = el("span", esc(counted), _BADGE_CLASS[tone])
    words_span = el("span", esc(words))
    return f'<label class="tab" for="t-{check_key(key)}">{words_span}{badge}</label>'
