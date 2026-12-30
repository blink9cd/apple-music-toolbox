"""Tests and Hypothesis property tests for `amt_status_html`."""

from __future__ import annotations

import unittest

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import _amt_fixtures as fx  # noqa: F401 - puts src/ and shared libraries on sys.path
import amt_status_html

settings.register_profile(
    "amt_status_html_ci",
    derandomize=True,
    deadline=None,
    max_examples=50,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("amt_status_html_ci")


def _sample_state() -> dict[str, object]:
    """Return a rich representative state dict with all three jobs installed."""
    return {
        "format": 1,
        "generated_at": "2026-12-13T16:00:00Z",
        "runner": {
            "installed": True,
            "healthy": True,
            "summary": "Runner signed and ready",
            "app_path": "~/Applications/Apple Music Toolbox Runner.app",
        },
        "jobs": [
            {
                "id": "curation_export",
                "title": "Curation Export",
                "label": "local.music-curation-export.daily",
                "kind": "scheduled",
                "installed": True,
                "verdict": "healthy",
                "summary": "ok: latest snapshot 2026-12-13 (0d old, max 7d)",
                "reasons": [],
                "last_activity_at": "2026-12-13T07:00:12Z",
                "schedule": {"hour": 7, "minute": 0},
                "log_path": None,
                "details": {
                    "output_dir": "~/Backups/music-curation",
                    "keep": 30,
                    "max_age_days": 7,
                    "latest_date": "2026-12-13",
                    "latest_age_days": 0,
                    "summary": {
                        "library_tracks_scanned": 500,
                        "tracks_exported": 120,
                        "playlists_exported": 8,
                    },
                    "recent_snapshots": [
                        {
                            "date": "2026-12-13",
                            "filename": "music-curation-2026-12-13.json",
                            "size_bytes": 4096,
                        }
                    ],
                },
            },
            {
                "id": "backup_check",
                "title": "Backup Check",
                "label": "local.music-backup-check.daily",
                "kind": "scheduled",
                "installed": True,
                "verdict": "attention",
                "summary": "1 offloaded file detected",
                "reasons": ["1 offloaded file detected"],
                "last_activity_at": "2026-12-13T07:30:10Z",
                "schedule": {"hour": 7, "minute": 30},
                "log_path": None,
                "details": {
                    "paths": ["~/Music/Library"],
                    "max_backup_age_days": 7,
                    "max_status_age_days": 2,
                    "checked_at": "2026-12-13T07:30:10Z",
                    "recorded_line": "1 offloaded file detected",
                },
            },
            {
                "id": "play_count_baseline",
                "title": "Play Count Baseline",
                "label": "local.music-play-count-baseline.daily",
                "kind": "scheduled",
                "installed": True,
                "verdict": "healthy",
                "summary": "ok: last baseline submission 2026-12-13 (0d old, max 7d)",
                "reasons": [],
                "last_activity_at": "2026-12-13T07:15:10Z",
                "schedule": {"hour": 7, "minute": 15},
                "log_path": None,
                "details": {
                    "max_age_days": 7,
                    "last_success_at": "2026-12-13T07:15:10Z",
                    "pending_count": 0,
                },
            },
        ],
    }


class StatusHtmlTest(unittest.TestCase):
    """Verify `render_html` structure, CSP, tabs, badges, and empty states."""

    def test_renders_csp_four_tabs_svg_mark_and_badges(self) -> None:
        html = amt_status_html.render_html(_sample_state())
        self.assertIn("default-src 'none'", html)
        self.assertIn("style-src 'sha256-", html)
        self.assertIn('<svg class="mark"', html)
        for key in ("overview", "curation", "backup", "baseline"):
            self.assertIn(f'id="t-{key}"', html)
            self.assertIn(f'id="p-{key}"', html)
        self.assertNotIn('id="t-scrobbler"', html)
        self.assertIn("music-curation-2026-12-13.json", html)
        self.assertIn("1 offloaded file detected", html)
        self.assertIn("Play Count Baseline", html)
        self.assertIn("count attn", html)

    def test_renders_not_installed_and_empty_states_neutrally(self) -> None:
        state: dict[str, object] = {
            "format": 1,
            "generated_at": "2026-12-13T16:00:00Z",
            "runner": {
                "installed": False,
                "healthy": False,
                "summary": "Runner not installed",
                "app_path": "~/Applications/Apple Music Toolbox Runner.app",
            },
            "jobs": [
                {
                    "id": "curation_export",
                    "title": "Curation Export",
                    "label": "local.music-curation-export.daily",
                    "kind": "scheduled",
                    "installed": False,
                    "verdict": "not_installed",
                    "summary": "Not installed",
                    "reasons": [],
                    "last_activity_at": None,
                    "schedule": None,
                    "log_path": None,
                    "details": {},
                },
                {
                    "id": "backup_check",
                    "title": "Backup Check",
                    "label": "local.music-backup-check.daily",
                    "kind": "scheduled",
                    "installed": False,
                    "verdict": "not_installed",
                    "summary": "Not installed",
                    "reasons": [],
                    "last_activity_at": None,
                    "schedule": None,
                    "log_path": None,
                    "details": {},
                },
                {
                    "id": "play_count_baseline",
                    "title": "Play Count Baseline",
                    "label": "local.music-play-count-baseline.daily",
                    "kind": "scheduled",
                    "installed": False,
                    "verdict": "not_installed",
                    "summary": "Not installed",
                    "reasons": [],
                    "last_activity_at": None,
                    "schedule": None,
                    "log_path": None,
                    "details": {},
                },
            ],
        }
        html = amt_status_html.render_html(state)
        self.assertIn("Not Installed", html)
        self.assertIn("Curation Export is not installed.", html)
        self.assertIn("Backup Check is not installed.", html)
        self.assertIn("Play Count Baseline is not installed.", html)

    def test_renders_error_verdict_and_unhealthy_runner(self) -> None:
        state = _sample_state()
        state["runner"] = {
            "installed": True,
            "healthy": False,
            "summary": "Signature invalid",
            "app_path": "~/Applications/Apple Music Toolbox Runner.app",
        }
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        jobs[0]["verdict"] = "error"
        jobs[0]["reasons"] = ["Output folder missing"]
        html = amt_status_html.render_html(state)
        self.assertIn("Error", html)
        self.assertIn("Output folder missing", html)

    def test_renders_all_healthy(self) -> None:
        state = _sample_state()
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        jobs[0]["details"]["recent_snapshots"] = []
        jobs[1]["verdict"] = "healthy"
        jobs[1]["reasons"] = []
        html = amt_status_html.render_html(state)
        self.assertIn("All Healthy", html)

    def _with_backup(self, **fields: object) -> str:
        """The page when Backup Check, the one job with a problem, has `fields`."""
        state = _sample_state()
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        jobs[1].update(fields)
        return amt_status_html.render_html(state)

    def test_a_slow_job_shows_its_last_answer_and_when_it_came(self) -> None:
        html = self._with_backup(slow=True, answered_at="2026-12-13T15:00:00Z")
        self.assertIn(
            "1 offloaded file detected (slow to answer; last answer 2026-12-13T15:00:00Z)",
            html,
        )
        self.assertIn("Needs Attention", html)

    def test_a_job_that_never_answered_is_waiting_and_not_counted(self) -> None:
        html = self._with_backup(
            slow=True, answered_at=None, verdict="not_installed", reasons=[]
        )
        self.assertIn(">Waiting<", html)
        self.assertNotIn("count attn", html)
        self.assertNotIn("Not Installed", html)
        self.assertNotIn("All Healthy", html)

    def test_a_slow_runner_is_waiting_or_held(self) -> None:
        for answered_at, words in (
            (None, ">Waiting<"),
            ("2026-12-13T15:00:00Z", "ready (slow to answer; last answer 2026-"),
        ):
            state = _sample_state()
            state["runner"] = {
                "installed": True,
                "healthy": answered_at is not None,
                "summary": "ready",
                "slow": True,
                "answered_at": answered_at,
            }
            self.assertIn(words, amt_status_html.render_html(state))

    def test_handles_empty_or_malformed_state_mapping(self) -> None:
        html = amt_status_html.render_html({})
        self.assertIn("<!doctype html>", html)
        self.assertIn("Apple Music Toolbox", html)

    @given(
        summary=st.text(max_size=80),
        reason=st.text(max_size=80),
        path=st.text(max_size=80),
    )
    def test_fuzz_render_html(self, summary: str, reason: str, path: str) -> None:
        """Arbitrary strings never inject unescaped tags or break the style block."""
        state = _sample_state()
        state["runner"] = {
            "installed": True,
            "healthy": True,
            "summary": summary,
            "app_path": path,
        }
        jobs = state["jobs"]
        assert isinstance(jobs, list)
        jobs[0]["details"]["output_dir"] = path
        jobs[1]["details"]["paths"] = [path]
        jobs[2]["summary"] = summary
        jobs[2]["reasons"] = [reason] if reason else []
        html = amt_status_html.render_html(state)
        self.assertEqual(html.count("<style>"), 1)
        self.assertEqual(html.count("</style>"), 1)
        self.assertNotIn("<script", html.lower())


if __name__ == "__main__":
    unittest.main()
