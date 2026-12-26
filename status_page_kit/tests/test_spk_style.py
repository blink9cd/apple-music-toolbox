"""Grouped suite: the CSS fragments, the tab rules, the style hash and the policy.

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

#: Every fragment, by name, in the order a page concatenates them.
FRAGMENTS = {
    "THEME": kit.THEME,
    "SHELL": kit.SHELL,
    "TABS": kit.TABS,
    "CARDS": kit.CARDS,
    "ITEMS": kit.ITEMS,
    "TABLES": kit.TABLES,
    "EXTRAS": kit.EXTRAS,
    "NARROW": kit.NARROW,
}
#: The SHA-256 of no bytes, base64: a published vector, not one computed here.
EMPTY_SHA256 = "47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU="


class FragmentTest(unittest.TestCase):
    """Each fragment is whole lines of rules, and none can end the style element."""

    def test_no_fragment_holds_a_style_end(self) -> None:
        for name, text in FRAGMENTS.items():
            with self.subTest(fragment=name):
                self.assertNotIn("</style", text.lower())

    def test_each_fragment_starts_at_a_rule_and_ends_a_line(self) -> None:
        for name, text in FRAGMENTS.items():
            with self.subTest(fragment=name):
                self.assertTrue(text.endswith("}\n"))
                self.assertFalse(text[0].isspace())

    def test_the_fragments_open_and_close_with_their_documented_rules(self) -> None:
        firsts = {
            name: text.splitlines()[0].split(" {")[0]
            for name, text in FRAGMENTS.items()
        }
        self.assertEqual(
            firsts,
            {
                "THEME": ":root",
                "SHELL": "*",
                "TABS": ".tab-input",
                "CARDS": ".card",
                "ITEMS": ".look",
                "TABLES": "table",
                "EXTRAS": ".st.off",
                "NARROW": "@media (max-width: 48rem)",
            },
        )
        lasts = {
            name: next(
                line.strip().split(" {")[0]
                for line in reversed(text.splitlines())
                if " {" in line
            )
            for name, text in FRAGMENTS.items()
        }
        self.assertEqual(
            lasts,
            {
                "THEME": ":root",
                "SHELL": ".shell",
                "TABS": ".panel > h3",
                "CARDS": ".card",
                "ITEMS": ".item .when",
                "TABLES": ".tablecard",
                "EXTRAS": ".capped",
                "NARROW": ".item",
            },
        )

    def test_the_theme_carries_both_schemes(self) -> None:
        self.assertIn("--accent: #008080;", kit.THEME)
        self.assertIn("@media (prefers-color-scheme: dark)", kit.THEME)


class FindingToneTest(unittest.TestCase):
    """A finding is drawn blue: its own tokens, light and dark, and a rule per element."""

    def test_the_theme_defines_the_finding_blues_in_both_schemes(self) -> None:
        light, dark = kit.THEME.split("@media (prefers-color-scheme: dark)")
        for scheme, values in (
            (light, ("#ddf4ff", "#0550ae", "#0969da")),
            (dark, ("#0c2d6b", "#79c0ff", "#4493f8")),
        ):
            for name, value in zip(
                ("--finding-bg", "--finding-fg", "--dot-finding"), values
            ):
                with self.subTest(name=name, value=value):
                    self.assertIn(f"{name}: {value};", scheme)

    def test_each_element_has_a_finding_rule_beside_its_warn_rule(self) -> None:
        rules = {
            "TABS": (
                ".finding .dot { background: var(--dot-finding); }",
                ".finding .state { background: var(--finding-bg); "
                "color: var(--finding-fg); }",
                ".count.finding { background: var(--finding-bg); "
                "color: var(--finding-fg); }",
            ),
            "ITEMS": (
                ".item.finding { border-left-color: var(--dot-finding); }",
                ".finding .kind { background: var(--finding-bg); "
                "color: var(--finding-fg); }",
            ),
            "TABLES": (
                ".st.finding { background: var(--finding-bg); "
                "color: var(--finding-fg); }",
            ),
        }
        for name, wanted in rules.items():
            for rule in wanted:
                with self.subTest(fragment=name, rule=rule):
                    self.assertIn(rule, FRAGMENTS[name])


class TabRulesTest(unittest.TestCase):
    """Each key gets its label's highlight and its panel's display, in key order."""

    def test_two_keys(self) -> None:
        self.assertEqual(
            kit.tab_rules(("overview", "t-2")),
            '#t-overview:checked ~ nav label[for="t-overview"] { background: '
            "var(--accent-bg); color: var(--accent-fg); font-weight: 600; }\n"
            "#t-overview:checked ~ main #p-overview { display: block; }\n"
            '#t-t-2:checked ~ nav label[for="t-t-2"] { background: '
            "var(--accent-bg); color: var(--accent-fg); font-weight: 600; }\n"
            "#t-t-2:checked ~ main #p-t-2 { display: block; }\n",
        )

    def test_no_keys_is_no_rules(self) -> None:
        self.assertEqual(kit.tab_rules(()), "")

    def test_a_key_that_could_leave_its_selector_is_refused(self) -> None:
        for key in ("", 'a"b', "a b", "a]", "a{", "é"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                kit.tab_rules((key,))

    def test_check_key_returns_a_good_key(self) -> None:
        self.assertEqual(kit.check_key("Leads_2-b"), "Leads_2-b")


class PolicyTest(unittest.TestCase):
    """The hash is the base64 SHA-256 of the style's UTF-8, and the policy allows only it."""

    def test_the_hash_of_no_style(self) -> None:
        self.assertEqual(kit.style_hash(""), "sha256-" + EMPTY_SHA256)

    def test_the_hash_changes_with_one_byte(self) -> None:
        self.assertNotEqual(kit.style_hash("p{}"), kit.style_hash("p{ }"))

    def test_the_policy_allows_only_the_hashed_style(self) -> None:
        self.assertEqual(
            kit.policy(""),
            f"default-src 'none'; style-src 'sha256-{EMPTY_SHA256}'; "
            "base-uri 'none'; form-action 'none'",
        )


if __name__ == "__main__":
    unittest.main()
