"""The status page kit's style: the CSS fragments a page concatenates, and its policy.

Why this exists
---------------
A page that runs no script switches its tabs with CSS alone, and its content security
policy allows exactly one style block, pinned by hash. The shared rules are cut into named
fragments so a caller can interleave its own rules between them in order and take only the
fragments it needs. Each fragment
starts at its first rule and ends with a newline; the fragment table in status_page_kit.md
names each one's first and last rule. No fragment holds ``</style``, which would end the
element early; a test holds that.

Entry point assumptions
-----------------------
Import-only and private to status_page_kit, which re-exports every public name here.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Sequence
from typing import Final

#: A tab key: the suffix of its input's id (`t-<key>`) and its panel's (`p-<key>`). Letters,
#: digits, `_` and `-` only, so a key can never close the attribute or the selector it is in.
TAB_KEY: Final = re.compile(r"[A-Za-z0-9_-]+")

#: The color tokens, light and then the dark scheme's; every other fragment reads them. The
#: three `finding` blues draw something found, neither an error nor a warning (for example,
#: new findings or leads).
THEME: Final = """\
:root { --bg: #f6f8fa; --fg: #1f2328; --muted: #59636e; --card: #ffffff; --border: #d1d9e0;
  --accent: #008080; --on-accent: #ffffff; --accent-bg: #e0f4f4; --accent-fg: #007373;
  --pill-bg: #eaeef2; --code-bg: #f6f8fa; --ok-bg: #dafbe1; --ok-fg: #116329;
  --warn-bg: #fff8c5; --warn-fg: #7d4e00; --bad-bg: #ffebe9; --bad-fg: #a40e26;
  --dot-ok: #1a7f37; --dot-warn: #9a6700; --dot-bad: #cf222e; --track: #eaeef2;
  --finding-bg: #ddf4ff; --finding-fg: #0550ae; --dot-finding: #0969da;
  --shadow: 0 1px 2px rgba(31, 35, 40, 0.06); }
@media (prefers-color-scheme: dark) {
  :root { color-scheme: dark; --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1; --card: #151b23;
    --border: #3d444d; --accent: #2bb5b5; --on-accent: #0d1117; --accent-bg: #132b2b;
    --accent-fg: #2bb5b5; --pill-bg: #262c36; --code-bg: #0d1117; --ok-bg: #12261e;
    --ok-fg: #56d364; --warn-bg: #2e2208; --warn-fg: #e3b341; --bad-bg: #3c1618;
    --bad-fg: #ff7b72; --dot-ok: #3fb950; --dot-warn: #d29922; --dot-bad: #f85149;
    --track: #262c36; --finding-bg: #0c2d6b; --finding-fg: #79c0ff;
    --dot-finding: #4493f8; --shadow: 0 1px 2px rgba(0, 0, 0, 0.3); }
}
"""

#: The page frame: the box model, the body, the monospace and numeric faces, the header
#: (`.top`, its `h1`, `.mark`, `.built`, `.age`) and the two-column `.shell`.
SHELL: Final = """\
* { box-sizing: border-box; }
body { --frame: 80rem; --gutter: 1.5rem; margin: 0; background: var(--bg); color: var(--fg);
  font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; }
.mono, td.num, .stat b { font-variant-numeric: tabular-nums; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.8125rem; }
.top { padding: 1.25rem max(var(--gutter), calc((100% - var(--frame)) / 2 + var(--gutter))) 1rem;
  background: var(--card); border-bottom: 1px solid var(--border); }
.top h1 { display: flex; align-items: center; gap: 0.45rem; margin: 0; font-size: 1.6rem;
  font-weight: 650; letter-spacing: -0.01em; }
.mark { width: 1.2em; height: 1.2em; color: var(--accent); }
.built { margin: 0.35rem 0 0; font-size: 1.05rem; font-weight: 600; }
.age { margin: 0.15rem 0 0; color: var(--muted); }
.shell { display: grid; grid-template-columns: 16rem minmax(0, 1fr); gap: 2rem;
  max-width: var(--frame); margin: 0 auto; padding: var(--gutter); }
"""

#: The sidebar and the tab switch: the hidden radio inputs, the captions, the health list
#: (`.health`, `.h`, `.dot`, `.state`), the tab labels with their count badges, and the
#: panels, each hidden until its input is checked (`tab_rules`).
TABS: Final = """\
.tab-input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.side h2, .caption { margin: 0 0 0.5rem; color: var(--muted); font-size: 0.75rem;
  font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; }
.health { list-style: none; margin: 0 0 1.75rem; padding: 0; }
.h { padding: 0.5rem 0; border-bottom: 1px solid var(--border); }
.h:last-child { border-bottom: 0; }
.hhead { display: flex; align-items: center; gap: 0.5rem; }
.dot { flex: none; width: 0.5rem; height: 0.5rem; border-radius: 50%; background: var(--muted); }
.ok .dot { background: var(--dot-ok); } .warn .dot { background: var(--dot-warn); }
.bad .dot { background: var(--dot-bad); }
.finding .dot { background: var(--dot-finding); }
.hname { font-weight: 600; }
.state { margin-left: auto; border-radius: 999px; font-size: 0.75rem; font-weight: 600;
  padding: 0.05rem 0.5rem; background: var(--pill-bg); color: var(--muted); }
.ok .state { background: var(--ok-bg); color: var(--ok-fg); }
.warn .state { background: var(--warn-bg); color: var(--warn-fg); }
.bad .state { background: var(--bad-bg); color: var(--bad-fg); }
.finding .state { background: var(--finding-bg); color: var(--finding-fg); }
.hline { display: block; margin: 0.2rem 0 0 1rem; color: var(--muted); font-size: 0.8125rem; }
.tabs { display: flex; flex-direction: column; gap: 0.125rem; }
.tab { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem;
  padding: 0.45rem 0.75rem; border-radius: 8px; cursor: pointer; }
.tab:hover { background: var(--pill-bg); }
.count { min-width: 1.6rem; text-align: center; border-radius: 999px; background: var(--pill-bg);
  font-size: 0.75rem; font-weight: 600; padding: 0.05rem 0.5rem; }
.count.attn { background: var(--warn-bg); color: var(--warn-fg); }
.count.finding { background: var(--finding-bg); color: var(--finding-fg); }
main { min-width: 0; }
.panel { display: none; }
.panel > h2 { margin: 0 0 1rem; font-size: 1.25rem; font-weight: 650; }
.panel > h3 { margin: 1.75rem 0 0.75rem; font-size: 1rem; font-weight: 650; }
"""

#: The card every section sits in.
CARDS: Final = """\
.card { background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  box-shadow: var(--shadow); padding: 1rem 1.25rem; }
"""

#: A list of items (`.look`), each a kind pill, its text and a time (`item`'s markup),
#: its left border and pill colored by its class.
ITEMS: Final = """\
.look { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.5rem; }
.item { display: flex; align-items: baseline; gap: 0.75rem; padding: 0.7rem 1rem;
  background: var(--card); border: 1px solid var(--border); border-left-width: 4px;
  border-radius: 8px; box-shadow: var(--shadow); }
.item.bad { border-left-color: var(--dot-bad); } .item.warn { border-left-color: var(--dot-warn); }
.item.info { border-left-color: var(--muted); }
.item.finding { border-left-color: var(--dot-finding); }
.kind { flex: none; min-width: 6.5rem; border-radius: 6px; font-size: 0.75rem; font-weight: 600;
  padding: 0.05rem 0.5rem; text-align: center; }
.bad .kind { background: var(--bad-bg); color: var(--bad-fg); }
.warn .kind { background: var(--warn-bg); color: var(--warn-fg); }
.info .kind { background: var(--pill-bg); color: var(--muted); }
.finding .kind { background: var(--finding-bg); color: var(--finding-fg); }
.item .what { min-width: 0; } .item .what b { font-weight: 600; }
.item .when { margin-left: auto; flex: none; color: var(--muted); font-size: 0.8125rem; }
"""

#: The table card (`table`'s markup) and its status pill `.st`.
TABLES: Final = """\
table { width: 100%; border-collapse: collapse; font-size: 0.875rem; }
th { text-align: left; color: var(--muted); font-size: 0.75rem; font-weight: 600;
  letter-spacing: 0.04em; text-transform: uppercase; padding: 0.5rem 0.75rem;
  border-bottom: 1px solid var(--border); }
td { padding: 0.5rem 0.75rem; border-bottom: 1px solid var(--border); }
tr:last-child td { border-bottom: 0; }
td.num, th.num { text-align: right; }
td.num, td.mono, .st { white-space: nowrap; }
.st { border-radius: 999px; font-size: 0.75rem; font-weight: 600; padding: 0.05rem 0.5rem;
  background: var(--ok-bg); color: var(--ok-fg); }
.st.warn { background: var(--warn-bg); color: var(--warn-fg); }
.st.bad { background: var(--bad-bg); color: var(--bad-fg); }
.st.finding { background: var(--finding-bg); color: var(--finding-fg); }
.tablecard { padding: 0; overflow-x: auto; }
"""

#: The pieces a page adds: the muted pill, the ok item, an SVG bar (`.bar`, whose `rect`
#: width is the fill), and the empty and capped notes (`empty`'s markup).
EXTRAS: Final = """\
.st.off { background: var(--pill-bg); color: var(--muted); }
.item.ok { border-left-color: var(--dot-ok); }
.ok .kind { background: var(--ok-bg); color: var(--ok-fg); }
.bar { display: block; width: 100%; height: 0.4rem; border-radius: 999px;
  background: var(--track); margin-top: 0.25rem; }
.bar rect { fill: var(--accent); }
.bar.warn rect { fill: var(--dot-warn); }
.empty, .capped { margin: 0; color: var(--muted); }
.capped { margin-top: 0.5rem; font-size: 0.8125rem; }
"""

#: The narrow-screen layout; a page puts it last, so it overrides the wide rules. Its
#: `.hero` selector applies only to pages that define a `.hero` grid container; on other
#: pages it matches nothing.
NARROW: Final = """\
@media (max-width: 48rem) {
  body { --gutter: 1rem; }
  .shell, .hero { grid-template-columns: minmax(0, 1fr); gap: 1.25rem; }
  .tabs { flex-direction: row; flex-wrap: wrap; gap: 0.375rem; }
  .tab { border: 1px solid var(--border); border-radius: 999px; padding: 0.3rem 0.75rem; }
  .item { flex-wrap: wrap; } .item .when { margin-left: 0; }
}
"""


def check_key(key: str) -> str:
    """*key* itself, once it is a valid tab key.

    :raises ValueError: *key* is empty or holds anything but letters, digits, `_` or `-`.
    """
    if TAB_KEY.fullmatch(key) is None:
        raise ValueError(f"not a tab key: {key!r}")
    return key


def tab_rules(keys: Sequence[str]) -> str:
    """Each tab's two rules, in *keys* order: its label highlighted and its panel shown.

    :raises ValueError: a key is not a valid tab key (`check_key`).
    """
    return "".join(
        f'#t-{check_key(key)}:checked ~ nav label[for="t-{key}"] '
        "{ background: var(--accent-bg); color: var(--accent-fg); font-weight: 600; }\n"
        f"#t-{key}:checked ~ main #p-{key} {{ display: block; }}\n"
        for key in keys
    )


def style_hash(style: str) -> str:
    """The CSP source for *style*: ``sha256-`` and the base64 SHA-256 of its UTF-8 bytes."""
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "sha256-" + base64.b64encode(digest).decode("ascii")


def policy(style: str) -> str:
    """The whole content security policy of a page whose one style block is *style*."""
    return (
        f"default-src 'none'; style-src '{style_hash(style)}'; "
        "base-uri 'none'; form-action 'none'"
    )
