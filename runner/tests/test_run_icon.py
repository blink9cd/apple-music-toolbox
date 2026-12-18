"""run_install's app icon: rendered from the committed drawings and bundled into Resources.

The icon tools are `_app_fixtures.IconTools`, which writes invented bytes or fails the
one named; nothing real runs.
"""

from __future__ import annotations

import plistlib
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _run_fixtures as fx  # noqa: E402 - import follows the sys.path bootstrap above
import app_bundle  # noqa: E402 - on sys.path once _run_fixtures is imported
import app_icon  # noqa: E402 - on sys.path once _run_fixtures is imported
import run_install  # noqa: E402 - on sys.path once _run_fixtures is imported
from test_run_install import InstallCase  # noqa: E402 - the suite's build/install helpers

if sys.platform == "win32":
    # POSIX only, as the runner is; also lets a win32 type-check skip POSIX-only checks.
    raise unittest.SkipTest("the runner runs on macOS only")  # pragma: only-on win32

#: The bundle folder's name.
_APP = "Apple Music Toolbox Runner.app"
#: The bytes an earlier install left as the app's executable.
_OLD_BYTES = b"the earlier install\n"


class BuildIconTest(InstallCase):
    """`build` renders the committed icon drawings into scratch and bundles AppIcon.icns."""

    def setUp(self) -> None:
        super().setUp()
        # Exercise the SVG-render path even though a pre-rendered AppIcon.icns is committed.
        patcher = mock.patch.object(
            app_icon, "build_icns", partial(app_icon.build_icns, use_prebuilt=False)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_bundle_carries_the_app_icon(self) -> None:
        self.build()
        bundle = self.out_dir / _APP
        plist = plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(app_icon.ICON_FILE_KEY, plist["CFBundleIconFile"])
        icns = bundle / "Contents" / "Resources" / app_icon.ICNS_NAME
        self.assertTrue(icns.is_file())

    def test_the_icon_is_built_from_the_committed_drawings(self) -> None:
        self.build()
        renders = [
            argv
            for argv in self.kit.icon_tools.calls
            if Path(argv[0]).name == "inkscape"
        ]
        self.assertEqual(
            ["app-icon.svg", "app-icon-small.svg"],
            [Path(argv[1]).name for argv in renders],
        )
        self.assertEqual(fx.TOOL_ROOT / "icon", run_install.ICON_DIR)
        for argv in renders:
            self.assertEqual(run_install.ICON_DIR, Path(argv[1]).parent)

    def test_the_icon_is_built_in_the_private_scratch_folder_not_the_output(
        self,
    ) -> None:
        self.build()
        scratch = run_install.scratch_path(self.kit.host, self.kit.layout)
        (pack,) = [
            argv
            for argv in self.kit.icon_tools.calls
            if Path(argv[0]).name == "iconutil"
        ]
        self.assertEqual(str(scratch / app_icon.ICNS_NAME), pack[-1])
        self.assertEqual([_APP], [p.name for p in self.out_dir.iterdir()])

    def test_a_failed_icon_tool_fails_the_build_naming_it_and_leaves_no_app(
        self,
    ) -> None:
        for tool in ("inkscape", "sips", "iconutil"):
            with self.subTest(tool=tool):
                self.kit.icon_tools.fail(tool)
                with self.assertRaises(app_bundle.BuildFailed) as caught:
                    self.build()
                self.assertIn(tool, str(caught.exception))
                self.assertEqual([], list(self.out_dir.iterdir()))


class InstallIconFailureTest(InstallCase):
    """A failed icon build during `install` is one build failure, before anything swaps."""

    def setUp(self) -> None:
        super().setUp()
        self.kit.write_identity()
        patcher = mock.patch.object(
            app_icon, "build_icns", partial(app_icon.build_icns, use_prebuilt=False)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_failed_icon_build_keeps_the_old_app_and_names_the_tool(self) -> None:
        self.kit.install_app()
        self.kit.executable.write_bytes(_OLD_BYTES)
        self.kit.icon_tools.fail("inkscape")
        with self.assertRaises(app_bundle.BuildFailed) as caught:
            self.install()
        self.assertIn("inkscape", str(caught.exception))
        self.assertEqual(self.kit.executable.read_bytes(), _OLD_BYTES)
        self.assertEqual(self.staging_folders(), [])
        self.assertNotIn("bootstrap", self.kit.log)

    def test_a_failed_icon_build_leaves_no_app_on_a_first_install(self) -> None:
        self.kit.icon_tools.fail("iconutil")
        with self.assertRaises(app_bundle.BuildFailed):
            self.install()
        self.assertFalse(self.kit.paths.app_bundle.exists())


if __name__ == "__main__":  # pragma: no cover - direct entry
    unittest.main()
