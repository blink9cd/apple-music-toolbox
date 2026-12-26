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
import sa_notarize
from app_host import Host

#: The `apple-music-toolbox` project root holding `runner/icon/`.
_TOOLBOX_ROOT: Final = Path(__file__).resolve().parents[2]
#: Homebrew prefix-relative Python interpreter path for portable Cask builds.
PORTABLE_PYTHON_REL: Final = "libexec/venv/bin/python"
#: Homebrew prefix-relative menubar entry script path for portable Cask builds.
PORTABLE_SCRIPT_REL: Final = "libexec/menubar/menubar.py"


def _build_icon(host: Host, scratch: Path) -> dict[str, Path]:
    """Copy the pre-rendered `AppIcon.icns` into `scratch`, or render from SVGs."""
    main_svg, small_svg = amt_layout.runner_icon_paths(_TOOLBOX_ROOT)
    icns = app_icon.build_icns(main_svg, scratch, run=host.run, small_svg=small_svg)
    return {app_icon.ICNS_NAME: icns}


#: The tray's bundle options: hardened runtime, `CFBundleIconFile`, and `AppIcon.icns`.
OPTIONS: Final[mk_bundle.BundleOptions] = mk_bundle.BundleOptions(
    hardened_runtime=True,
    plist_extra={"CFBundleIconFile": app_icon.ICON_FILE_KEY},
    resources=_build_icon,
)


def bundle_options(
    *,
    portable_formula: str | None = None,
    secure_timestamp: bool = False,
) -> mk_bundle.BundleOptions:
    """Return `BundleOptions` for local or portable notarizable builds."""
    if portable_formula is None and not secure_timestamp:
        return OPTIONS
    runtime = (
        None
        if portable_formula is None
        else {
            "formula": portable_formula,
            "python_rel": PORTABLE_PYTHON_REL,
            "script_rel": PORTABLE_SCRIPT_REL,
        }
    )
    return mk_bundle.BundleOptions(
        hardened_runtime=True,
        plist_extra=OPTIONS.plist_extra,
        resources=_build_icon,
        secure_timestamp=secure_timestamp,
        homebrew_runtime=runtime,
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
    portable_formula: str | None = None,
    secure_timestamp: bool = False,
    notarize_profile: str | None = None,
    signing_config: str | None = None,
) -> int:  # pragma: only-on posix
    """Run `--mode build --out-dir DIR [--sign|--no-sign]` through `menubar_kit`."""
    do_sign = bool(sign)
    if notarize_profile is not None:
        if not do_sign or not secure_timestamp:
            raise mk_bundle.Refused(
                "--notarize-profile requires signing and --secure-timestamp"
            )
        mk_bundle.validate_notarize_profile(notarize_profile)
    options = bundle_options(
        portable_formula=portable_formula, secure_timestamp=secure_timestamp
    )
    code = mk_bundle.run_build(
        host,
        layout,
        package_dir(host),
        out_dir,
        sign=do_sign,
        options=options,
        signing_config=signing_config,
    )
    if notarize_profile is not None:
        bundle = out_dir / layout.app_name
        result = sa_notarize.notarize_bundle(
            host,
            bundle,
            keychain_profile=notarize_profile,
            out_zip=out_dir / f"{layout.app_name}.zip",
        )
        print(
            f"notarized {result.zip_path} (sha256 {result.sha256})",
            file=host.out,
        )
    return code
