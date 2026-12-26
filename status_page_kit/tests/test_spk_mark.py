"""Grouped suite: warden heading marks (`warden_mark` and `WardenTool`).

Entry point assumptions: loaded by the folder's aggregator, or run alone. The insert below
reaches the subject one folder up, never the working directory.
"""

from __future__ import annotations

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import status_page_kit as kit  # noqa: E402 - import follows the sys.path bootstrap above

#: Canonical shield and crack paths shared across every warden mark.
_SHIELD: Final = (
    "M12 1.5L20.5 4.6L20.5 11C20.5 16.2 17 20.1 12 22.5C7 20.1 3.5 16.2 3.5 11L3.5 4.6Z"
)
_TOP_CRACK: Final = "M13.2 0.5L10.8 4L12.2 5.9"
_BOTTOM_CRACK: Final = "M11.8 16.3L13.4 18.6L11.8 23.5"


class WardenMarkTest(unittest.TestCase):
    """Each warden tool renders its canonical shield, cracks, and sign as valid SVG."""

    def test_fuzzwarden_mark_has_shield_cracks_die_and_pips(self) -> None:
        svg = kit.warden_mark("fuzzwarden")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, "svg")
        self.assertEqual(root.attrib["class"], "mark")
        self.assertEqual(root.attrib["viewBox"], "0 0 24 24")
        self.assertEqual(root.attrib["aria-hidden"], "true")
        self.assertEqual(root.attrib["focusable"], "false")
        self.assertIn(_SHIELD, svg)
        self.assertIn(_TOP_CRACK, svg)
        self.assertIn(_BOTTOM_CRACK, svg)
        self.assertIn(
            '<rect x="7.3" y="6.5" width="9.4" height="9.4" rx="2.2" fill="black"/>',
            svg,
        )
        self.assertIn('<circle cx="9.8" cy="9" r="1.35" fill="currentColor"/>', svg)
        self.assertIn('<circle cx="14.2" cy="13.4" r="1.35" fill="currentColor"/>', svg)
        self.assertIn('mask="url(#warden-mark-fuzzwarden)"', svg)

    def test_markwarden_mark_has_shield_cracks_and_lima_flag(self) -> None:
        svg = kit.warden_mark("markwarden")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, "svg")
        self.assertIn(_SHIELD, svg)
        self.assertIn(_TOP_CRACK, svg)
        self.assertIn(_BOTTOM_CRACK, svg)
        self.assertIn(
            '<rect x="7.4" y="6.9" width="9.2" height="8.2" rx="0.8" fill="black"/>',
            svg,
        )
        self.assertIn(
            '<rect x="12.0" y="7.6" width="3.9" height="3.4" fill="currentColor"/>',
            svg,
        )
        self.assertIn(
            '<rect x="8.1" y="11.0" width="3.9" height="3.4" fill="currentColor"/>',
            svg,
        )
        self.assertIn('mask="url(#warden-mark-markwarden)"', svg)

    def test_sourcewarden_mark_has_shield_cracks_and_brackets(self) -> None:
        svg = kit.warden_mark("sourcewarden")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, "svg")
        self.assertIn(_SHIELD, svg)
        self.assertIn(_TOP_CRACK, svg)
        self.assertIn(_BOTTOM_CRACK, svg)
        self.assertIn('d="M9.6 7.4L6.4 11L9.6 14.6"', svg)
        self.assertIn('d="M14.4 7.4L17.6 11L14.4 14.6"', svg)
        self.assertNotIn("<circle", svg)
        self.assertIn('mask="url(#warden-mark-sourcewarden)"', svg)

    def test_proofwarden_mark_has_shield_cracks_and_turnstile(self) -> None:
        svg = kit.warden_mark("proofwarden")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, "svg")
        self.assertIn(_SHIELD, svg)
        self.assertIn(_TOP_CRACK, svg)
        self.assertIn(_BOTTOM_CRACK, svg)
        self.assertIn('d="M8.4 7L8.4 15"', svg)
        self.assertIn('d="M8.4 11L16.4 11"', svg)
        self.assertNotIn("<circle", svg)
        self.assertIn('mask="url(#warden-mark-proofwarden)"', svg)

    def test_unknown_tool_raises_value_error(self) -> None:
        bad_values: tuple[object, ...] = ("unknown", [], {})
        for bad in bad_values:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kit.warden_mark(bad)  # type: ignore[arg-type]


if __name__ == "__main__":  # pragma: no cover - direct execution entry point
    unittest.main()
