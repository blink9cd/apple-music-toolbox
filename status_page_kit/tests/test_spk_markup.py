"""Grouped suite: `esc` and its property, the elements, the table, the items, head and tabs.

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

# Keep the default profile deterministic so normal test and coverage runs stay
# reproducible; an exploratory fuzz run can override this with randomization and a time budget.
# deadline=None: a per-example wall-clock deadline measures machine load, not
# correctness. too_slow is suppressed because a cold cache's first text draw pays
# Hypothesis's one-time setup, which under load outlasts even no deadline's limit.
settings.register_profile(
    "deterministic",
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("deterministic")

#: An ampersand that does not begin one of the entities `esc` writes.
_BARE_AMP = re.compile(r"&(?!(?:amp|lt|gt|quot|#x27);)")


@given(st.text())
def test_fuzz_esc(value: str) -> None:
    """`esc` leaves no raw markup character, and unescaping gives the value back."""
    out = kit.esc(value)
    for raw in ("<", ">", '"', "'"):
        assert raw not in out, (raw, value)
    assert _BARE_AMP.search(out) is None, value
    unescaped = (
        out.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#x27;", "'")
        .replace("&amp;", "&")
    )
    assert unescaped == value, value


class EscPropertyTest(unittest.TestCase):
    """Runs the module-level property under unittest, which would otherwise skip it.

    The property stays a module-level function so an external fuzz runner can look it up
    with `getattr` on the imported module; unittest collects only TestCase methods, so
    this one line is what makes it run under unittest.
    """

    def test_the_esc_property_holds(self) -> None:
        test_fuzz_esc()


class EscTest(unittest.TestCase):
    """Both quote characters and the three markup characters become entities."""

    def test_every_markup_character(self) -> None:
        self.assertEqual(
            kit.esc('<a href="x">&\''), "&lt;a href=&quot;x&quot;&gt;&amp;&#x27;"
        )

    def test_plain_text_is_unchanged(self) -> None:
        self.assertEqual(kit.esc("lab_bench 12:00"), "lab_bench 12:00")


class ElementTest(unittest.TestCase):
    """Elements, cells and the empty card, each escaping what it is handed."""

    def test_an_element_without_a_class(self) -> None:
        self.assertEqual(kit.el("p", "<b>x</b>"), "<p><b>x</b></p>")

    def test_an_empty_class_writes_no_attribute(self) -> None:
        self.assertEqual(kit.el("p", "x", ""), "<p>x</p>")

    def test_the_class_is_escaped(self) -> None:
        self.assertEqual(kit.el("p", "x", 'a"b'), '<p class="a&quot;b">x</p>')

    def test_cells(self) -> None:
        self.assertEqual(kit.cell("<x>"), "<td>&lt;x&gt;</td>")
        self.assertEqual(kit.cell("x", "mono"), '<td class="mono">x</td>')
        self.assertEqual(kit.num("1,140"), '<td class="num">1,140</td>')

    def test_the_empty_card(self) -> None:
        self.assertEqual(
            kit.empty("None <yet>."),
            '<div class="card"><p class="empty">None &lt;yet&gt;.</p></div>',
        )

    def test_invalid_tag_is_refused(self) -> None:
        for bad in ("", "DIV", "script>x", "p class=x", "1p", "-p"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kit.el(bad, "x")
        self.assertEqual(kit.el("x-card", "ok"), "<x-card>ok</x-card>")


class TableTest(unittest.TestCase):
    """A table card: escaped headings, the numeric ones right-aligned, then the rows."""

    def test_a_table(self) -> None:
        self.assertEqual(
            kit.table(("Name", "N<"), ["<tr><td>a</td></tr>"], frozenset({1})),
            '<div class="card tablecard"><table><thead><tr><th>Name</th>'
            '<th class="num">N&lt;</th></tr></thead><tbody><tr><td>a</td></tr>'
            "</tbody></table></div>",
        )


class ItemTest(unittest.TestCase):
    """An item: its kind pill, the bold target when there is one, the text, the time."""

    def test_an_item_with_a_target(self) -> None:
        self.assertEqual(
            kit.item("warn", "Believed", "lab<1>", "a & b", "11:00"),
            '<li class="item warn"><span class="kind">Believed</span>'
            '<span class="what"><b>lab&lt;1&gt;</b> a &amp; b</span>'
            '<span class="when">11:00</span></li>',
        )

    def test_an_item_without_a_target(self) -> None:
        self.assertEqual(
            kit.item("info", "Note", None, "text", "time unknown"),
            '<li class="item info"><span class="kind">Note</span>'
            '<span class="what">text</span><span class="when">time unknown</span></li>',
        )

    def test_item_class_must_be_allowlisted(self) -> None:
        for allowed in ("ok", "warn", "bad", "info", "finding", "unknown"):
            with self.subTest(allowed=allowed):
                self.assertIn(
                    f'class="item {allowed}"',
                    kit.item(allowed, "L", None, "t", "w"),
                )
        for bad in ("", "evil", "warn extra", "OK"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kit.item(bad, "L", None, "t", "w")


class HeadTest(unittest.TestCase):
    """The head pins the one style block by hash and escapes the title."""

    def test_the_head(self) -> None:
        style = "p { color: red; }\n"
        self.assertEqual(
            kit.head("a <b> page", style),
            "<!doctype html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<meta http-equiv="Content-Security-Policy" content="{kit.policy(style)}">\n'
            '<meta name="referrer" content="no-referrer">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            "<title>a &lt;b&gt; page</title>\n<style>p { color: red; }\n</style>\n"
            "</head>\n",
        )

    def test_a_style_ending_its_element_is_refused(self) -> None:
        for style in ("p{}</style><script>", "</STYLE"):
            with self.subTest(style=style), self.assertRaises(ValueError):
                kit.head("t", style)

    def test_crlf_and_cr_in_style_are_normalized_before_hashing(self) -> None:
        lf_head = kit.head("t", "p { color: red; }\n")
        self.assertEqual(kit.head("t", "p { color: red; }\r\n"), lf_head)
        self.assertEqual(kit.head("t", "p { color: red; }\r"), lf_head)


class TabTest(unittest.TestCase):
    """The radio inputs and labels, keyed by a checked tab key."""

    def test_inputs(self) -> None:
        self.assertEqual(
            kit.tab_input("leads"),
            '<input type="radio" name="tab" id="t-leads" class="tab-input">\n',
        )
        self.assertEqual(
            kit.tab_input("0", checked=True),
            '<input type="radio" name="tab" id="t-0" class="tab-input" checked>\n',
        )

    def test_labels(self) -> None:
        self.assertEqual(
            kit.tab_label("leads", "Leads <new>", "3", tone="attention"),
            '<label class="tab" for="t-leads"><span>Leads &lt;new&gt;</span>'
            '<span class="count attn">3</span></label>',
        )
        self.assertEqual(
            kit.tab_label("0", "Overview", "0", tone="none"),
            '<label class="tab" for="t-0"><span>Overview</span>'
            '<span class="count">0</span></label>',
        )

    def test_a_finding_badge_is_the_finding_tone(self) -> None:
        self.assertEqual(
            kit.tab_label("leads", "Leads", "2", tone="finding"),
            '<label class="tab" for="t-leads"><span>Leads</span>'
            '<span class="count finding">2</span></label>',
        )

    def test_an_unknown_tone_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            kit.tab_label("leads", "Leads", "2", tone="loud")  # type: ignore[arg-type]

    def test_a_bad_key_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            kit.tab_input('x" onclick="y')
        with self.assertRaises(ValueError):
            kit.tab_label("x y", "w", "1", tone="none")


class CountToneTest(unittest.TestCase):
    """A badge over counted items: none for none, blue for findings only, else amber."""

    def test_nothing_counted_is_no_tone(self) -> None:
        self.assertEqual(kit.count_tone(()), "none")

    def test_findings_alone_are_the_finding_tone(self) -> None:
        self.assertEqual(kit.count_tone(("finding", "finding")), "finding")

    def test_any_other_class_beside_a_finding_is_attention(self) -> None:
        for classes in (("finding", "warn"), ("bad",), ("info", "finding")):
            with self.subTest(classes=classes):
                self.assertEqual(kit.count_tone(classes), "attention")


if __name__ == "__main__":
    unittest.main()
