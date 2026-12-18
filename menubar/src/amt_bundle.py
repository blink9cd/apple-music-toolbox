"""`build`: menu-bar bundle options with `AppIcon.icns` handed to `menubar_kit`.

Calls `signed_app`'s `app_icon.build_icns` (which copies the pre-rendered sibling
`runner/icon/AppIcon.icns` by default, or renders from `app-icon.svg` and
`app-icon-small.svg` when absent), placing `AppIcon.icns` in `Contents/Resources/`
and `CFBundleIconFile = "AppIcon"` in `Info.plist`.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit`,
`signed_app`, and `inkscape_locate` on `sys.path`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import signed_app  # noqa: F401 - puts signed_app's src/ and its libraries on sys.path

import amt_layout
import app_icon
import mk_bundle
import mk_layout
from app_host import Host

#: The `apple-music-toolbox` project root holding `runner/icon/`.
_TOOLBOX_ROOT: Final = Path(__file__).resolve().parents[2]


def _build_icon(host: Host, scratch: Path) -> dict[str, Path]:
    """Copy the pre-rendered `AppIcon.icns` into `scratch`, or render from SVGs."""
    main_svg, small_svg = amt_layout.runner_icon_paths(_TOOLBOX_ROOT)
    icns = app_icon.build_icns(main_svg, scratch, run=host.run, small_svg=small_svg)
    return {app_icon.ICNS_NAME: icns}


#: The tray's bundle options: `CFBundleIconFile` and `AppIcon.icns` resource builder.
OPTIONS: Final[mk_bundle.BundleOptions] = mk_bundle.BundleOptions(
    plist_extra={"CFBundleIconFile": app_icon.ICON_FILE_KEY},
    resources=_build_icon,
)


def package_dir(host: Host) -> Path:
    """Return the Swift package folder: `app/` beside the entry script."""
    return host.script.parent / "app"


def run_build(
    host: Host,
    layout: mk_layout.Layout,
    out_dir: Path,
    *,
    sign: bool | None = None,
) -> int:  # pragma: only-on posix
    """Run `--mode build --out-dir DIR [--sign|--no-sign]` through `menubar_kit`."""
    return mk_bundle.run_build(
        host,
        layout,
        package_dir(host),
        out_dir,
        sign=bool(sign),
        options=OPTIONS,
    )
