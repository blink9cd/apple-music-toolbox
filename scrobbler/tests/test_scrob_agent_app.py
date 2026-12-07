"""scrob_agent's plist names the app it belongs to, so Login Items groups it there."""

from __future__ import annotations

import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _scrob_fixtures  # noqa: E402, F401 - the suite's bootstrap, before the imports below
from test_scrob_agent import AgentCase  # noqa: E402 - the suite's install helpers

if sys.platform == "win32":
    # POSIX only, as the scrobbler is; also lets the win32 type-check skip os.getuid.
    raise unittest.SkipTest("the scrobbler runs on macOS only")  # pragma: only-on win32


class AgentAppTest(AgentCase):
    """The installed plist carries the loaded layout's bundle id."""

    def test_the_agent_names_its_app(self) -> None:
        self.app_starts()
        self.install()
        plist = plistlib.loads(self.kit.paths.launch_agent_plist.read_bytes())
        self.assertEqual(
            plist["AssociatedBundleIdentifiers"], [self.kit.layout.bundle_id]
        )


if __name__ == "__main__":  # pragma: no cover - script entry
    unittest.main()
