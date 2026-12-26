"""Tests for `amt_layout`: `layout.json` contract, job labels, and path helpers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_layout
import mk_layout


class LayoutTest(unittest.TestCase):
    """Verify `amt_layout` loads the committed layout and rejects invalid extras."""

    def test_loads_committed_layout_with_expected_identity_and_labels(self) -> None:
        layout = amt_layout.load_layout()
        self.assertEqual(layout.version, "0.1.0")
        self.assertEqual(layout.bundle_id, "local.apple-music-toolbox.menubar")
        self.assertEqual(layout.launchd_label, "local.apple-music-toolbox.menubar")
        self.assertEqual(layout.display_name, "Apple Music Toolbox")
        self.assertEqual(layout.app_name, "Apple Music Toolbox.app")
        self.assertEqual(layout.executable, "apple-music-toolbox-menubar")
        self.assertEqual(layout.app_dir, "Applications")
        self.assertEqual(
            layout.data_dir, "Library/Application Support/apple_music_toolbox/menubar"
        )
        self.assertEqual(
            layout.settings_file,
            "Library/Application Support/apple_music_toolbox/menubar/settings.json",
        )
        self.assertEqual(
            amt_layout.job_labels(layout),
            (
                "local.listensmith.scrobbler",
                "local.music-curation-export.daily",
                "local.music-backup-check.daily",
                "local.music-play-count-baseline.daily",
            ),
        )

    def test_missing_extra_label_raises_layout_error(self) -> None:
        raw = json.loads(amt_layout.LAYOUT_FILE.read_text(encoding="utf-8"))
        del raw["backup_label"]
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "layout.json"
            bad.write_text(json.dumps(raw), encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(mk_layout.LayoutError, "backup_label"):
                amt_layout.load_layout(bad)

    def test_invalid_extra_label_with_slash_raises_layout_error(self) -> None:
        raw = json.loads(amt_layout.LAYOUT_FILE.read_text(encoding="utf-8"))
        raw["scrobbler_label"] = "bad/label"
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "layout.json"
            bad.write_text(json.dumps(raw), encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(mk_layout.LayoutError, "scrobbler_label"):
                amt_layout.load_layout(bad)

    def test_sibling_tool_resolves_script_under_project_root(self) -> None:
        root = Path("/example/apple_music_toolbox")
        self.assertEqual(
            amt_layout.sibling_tool(root, "scrobbler", "scrobbler.py"),
            root / "scrobbler" / "scrobbler.py",
        )

    def test_runner_icon_paths_resolve_both_svgs(self) -> None:
        root = Path("/example/apple_music_toolbox")
        main_svg, small_svg = amt_layout.runner_icon_paths(root)
        self.assertEqual(main_svg, root / "runner" / "icon" / "app-icon.svg")
        self.assertEqual(small_svg, root / "runner" / "icon" / "app-icon-small.svg")


if __name__ == "__main__":
    unittest.main()
