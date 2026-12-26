"""Tests for the shipped sample fixtures under `samples/`."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_collect
import amt_install
import amt_status_html

_SAMPLES = Path(__file__).resolve().parents[1] / "samples"
_SETTINGS_KEYS = {
    "format",
    "python",
    "menubar_script",
    "state_file",
    "status_html",
    "scrobbler_log",
    "watch_paths",
}
_STATE_KEYS = {"format", "generated_at", "runner", "jobs"}


class SamplesTest(unittest.TestCase):
    """Verify `samples/` fixtures match the format-1 contracts and render cleanly."""

    def test_sample_settings_is_format_1(self) -> None:
        doc = json.loads((_SAMPLES / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(doc), _SETTINGS_KEYS)
        self.assertEqual(doc["format"], amt_install.SETTINGS_FORMAT)
        self.assertIsInstance(doc["watch_paths"], list)
        self.assertEqual(len(doc["watch_paths"]), 4)

    def test_sample_state_is_format_1_with_four_jobs(self) -> None:
        doc = json.loads((_SAMPLES / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(set(doc), _STATE_KEYS)
        self.assertEqual(doc["format"], amt_collect.STATE_FORMAT)
        self.assertEqual(
            [job["id"] for job in doc["jobs"]],
            ["scrobbler", "curation_export", "backup_check", "play_count_baseline"],
        )

    def test_sample_status_html_matches_rendered_sample_state(self) -> None:
        doc = json.loads((_SAMPLES / "state.json").read_text(encoding="utf-8"))
        rendered = amt_status_html.render_html(doc)
        shipped = (_SAMPLES / "status.html").read_text(encoding="utf-8")
        self.assertEqual(rendered, shipped)

    def test_sample_readme_documents_hand_verification(self) -> None:
        readme = (_SAMPLES / "README.md").read_text(encoding="utf-8")
        self.assertIn("--mode version", readme)
        self.assertIn("status.html", readme)


if __name__ == "__main__":
    unittest.main()
