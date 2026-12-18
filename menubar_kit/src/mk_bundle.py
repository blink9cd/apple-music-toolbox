"""`build`: compile an app's package, assemble the `.app` bundle, and sign and verify it.

`build_bundle` runs ``swift build -c release`` on the package folder the caller names,
into a private (0700) scratch folder inside the app's data folder (never into the
checkout, and never under a shared temporary folder where another user could swap the
product before it is signed), asks SwiftPM with ``--show-bin-path`` where the product
went, and assembles ``<out>/<app name>/Contents/{MacOS/<executable>, Info.plist}``, with
``Resources/`` when the app names resources. With an identity it then signs the bundle
and verifies the signature with ``codesign --verify --strict``.

The output folder is made absolute first, against this process's working folder, since
the tools run from the entry script's. Before making anything else a signed build makes
a missing output folder 0700 (chmodded through a descriptor that never follows a link)
and refuses one that is not a secure path (`app_bundle.require_signable_folder`): a link
is resolved once, and the folder and every folder above it must be the user's or root's
and closed to others' writes (a sticky folder above it excepted, as ``/tmp`` is). The
bundle is then assembled and signed in that resolved folder. An existing folder's mode
is never changed.

What differs between apps is a `BundleOptions`, `DEFAULT_OPTIONS` unless the app passes
its own: the hardened runtime on the signature (with it the loader ignores ``DYLD_``
variables and loads only Apple's or the app's own team's libraries), an Automation
prompt and further Info.plist keys (an app that sends Apple events or opens network
connections states its reasons there), and the resources to copy into the bundle, which
the app makes from the scratch folder after the compile (an icon, say). The defaults
build the bundle every tray built before options existed: the Info.plist marks a
menu-bar app (`LSUIElement`, which `app_bundle.info_plist` sets by default) and nothing more,
and the signature carries no hardened runtime.

The steps themselves are signed_app's (`app_bundle` builds, assembles and signs,
`app_install.make_private` makes each private folder); this module supplies the app's
values from its layout and its options.

The signing identity is a local setting, read by swift_gate's own reader from a file that
must live outside every checkout. It is never printed: it is shown only by
`render_identity`, and every codesign output passes through `redact` first.

A refusal is `Refused` (exit 2); a build, sign or verify that fails is `BuildFailed`
(exit 1). Both carry a message that is safe to print.

Entry point assumptions: imported by the kit's modules, with `src/`, signed_app's
``src/`` and the shared libraries on `sys.path`, as `menubar_kit.py` arranges.
"""

from __future__ import annotations

import errno
import hashlib
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Final

import app_bundle
import swgate_signing
from app_bundle import BuildFailed, Refused, bundle_executable, verify_argv
from app_host import Host
from app_install import make_private
from mk_layout import Layout

__all__ = [
    "DEFAULT_OPTIONS",
    "SCRATCH_DIRNAME",
    "BuildFailed",
    "BundleOptions",
    "Refused",
    "ResourcesFor",
    "build_bundle",
    "bundle_executable",
    "info_plist",
    "read_identity",
    "run_build",
    "scratch_path",
    "verify_argv",
]

#: The folder inside the data folder every build scratches into.
SCRATCH_DIRNAME: Final = ".scratch"
#: How many hex digits of the package path's digest name its scratch folder.
_SCRATCH_HASH_CHARS: Final = 16
#: The mode a missing output folder is made with: the user's alone.
_PRIVATE_MODE: Final = 0o700
#: No resources: read-only, so the shared default can never be changed.
_NO_RESOURCES: Final[Mapping[str, Path]] = MappingProxyType({})

#: What makes an app's bundle resources: called with the host and the build's scratch
#: folder after the compile, it returns each resource's file name in the bundle's
#: ``Contents/Resources/`` and the file to copy there.
ResourcesFor = Callable[[Host, Path], Mapping[str, Path]]


def _no_extra() -> Mapping[str, object]:
    """No extra Info.plist keys, read-only."""
    return MappingProxyType({})


@dataclass(frozen=True)
class BundleOptions:
    """How one app's bundle differs from the plain menu-bar bundle; every default is plain.

    `plist_extra` is merged last into the Info.plist, so a key it holds replaces the one
    built here. plistlib takes only plain values, so a nested dictionary is a `dict`.
    """

    #: Sign with the hardened runtime (``--options runtime``).
    hardened_runtime: bool = False
    #: The Automation prompt, ``NSAppleEventsUsageDescription``; None states none.
    automation_prompt: str | None = None
    #: Further Info.plist keys.
    plist_extra: Mapping[str, object] = field(default_factory=_no_extra)
    #: What makes the bundle's resources; None copies none.
    resources: ResourcesFor | None = None


#: The plain bundle: no hardened runtime, no extra key, no resource.
DEFAULT_OPTIONS: Final[BundleOptions] = BundleOptions()


def scratch_path(host: Host, layout: Layout, package: Path) -> Path:
    """The package's own scratch folder in the data folder, keyed on the package's path.

    Keyed so two checkouts never share one SwiftPM cache.
    """
    resolved = str(package.resolve()).encode("utf-8")
    digest = hashlib.sha256(resolved).hexdigest()[:_SCRATCH_HASH_CHARS]
    return layout.paths(host.home).data_dir / SCRATCH_DIRNAME / digest


def _prepare_scratch(
    host: Host, layout: Layout, package: Path
) -> Path:  # pragma: only-on posix
    """The scratch folder, made private along with the two folders that hold it."""
    scratch = scratch_path(host, layout, package)
    for folder in (scratch.parent.parent, scratch.parent, scratch):
        make_private(folder)
    return scratch


def info_plist(layout: Layout, options: BundleOptions = DEFAULT_OPTIONS) -> bytes:
    """The bundle's Info.plist: names, version, the menu-bar mark, and the options' keys."""
    return app_bundle.info_plist(
        layout, automation_prompt=options.automation_prompt, extra=options.plist_extra
    )


def read_identity(host: Host, layout: Layout) -> str:
    """The configured signing identity; Refused when absent, inside a checkout or malformed."""
    return app_bundle.read_identity(host, layout.paths(host.home).signing_config)


def _make_missing_out_dir(out_dir: Path) -> None:
    """Make `out_dir` mode 0700 when it is missing; an existing one is left as it is.

    Missing parents are made as `assemble` makes them. Only a folder this call made is
    chmodded (the umask may have narrowed it), and through a descriptor opened without
    following a link, so a link swapped in after the mkdir fails the open rather than
    having its target chmodded. A folder the caller chose keeps its mode.
    """
    if sys.platform == "win32":  # pragma: only-on win32
        raise OSError(errno.ENOSYS, "a menu-bar tray needs macOS", str(out_dir))
    _make_missing_out_dir_posix(out_dir)  # pragma: only-on posix


def _make_missing_out_dir_posix(out_dir: Path) -> None:  # pragma: only-on posix
    """POSIX implementation of `_make_missing_out_dir`."""
    if sys.platform == "win32":  # pragma: only-on win32
        raise OSError(errno.ENOSYS, "a menu-bar tray needs macOS", str(out_dir))
    try:
        out_dir.mkdir(mode=_PRIVATE_MODE, parents=True)
    except FileExistsError:
        return
    except OSError as error:
        raise _not_made(out_dir, error) from None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    try:
        descriptor = os.open(out_dir, flags)
    except OSError as error:
        raise _not_made(out_dir, error) from None
    try:
        os.fchmod(descriptor, _PRIVATE_MODE)
    finally:
        os.close(descriptor)


def _not_made(out_dir: Path, error: OSError) -> BuildFailed:  # pragma: only-on posix
    """The failure naming the output folder that could not be made, and the error's kind."""
    return BuildFailed(
        f"could not make the output folder {out_dir} ({type(error).__name__})"
    )


def _output_folder(
    host: Host, out_dir: Path, identity: str | None
) -> Path:  # pragma: only-on posix
    """`out_dir` made absolute; for a signed build, made private if missing and judged.

    With an `identity`, a folder that another user, or anything above it, could change
    is refused here, before the scratch folder is made or anything compiles, and the
    resolved folder the check returns is where the bundle is assembled and signed.
    """
    absolute = Path(os.path.abspath(out_dir))
    if identity is None:
        return absolute
    _make_missing_out_dir(absolute)
    return app_bundle.require_signable_folder(absolute, host.home)


def _resources(
    host: Host, scratch: Path, options: BundleOptions
) -> Mapping[str, Path]:  # pragma: only-on posix
    """The resources `options` makes from the scratch folder, or none."""
    if options.resources is None:
        return _NO_RESOURCES
    return options.resources(host, scratch)


def build_bundle(
    host: Host,
    layout: Layout,
    package: Path,
    out_dir: Path,
    identity: str | None,
    *,
    options: BundleOptions = DEFAULT_OPTIONS,
) -> Path:  # pragma: only-on posix
    """Build `package`, assemble and, with an `identity`, sign and verify; return the bundle."""
    folder = _output_folder(host, out_dir, identity)
    scratch = _prepare_scratch(host, layout, package)
    built = app_bundle.swift_build(host, package, scratch, layout.executable)
    plist = info_plist(layout, options)
    resources = _resources(host, scratch, options)
    bundle = app_bundle.assemble(layout, folder, built, plist, resources=resources)
    if identity is not None:
        app_bundle.sign_bundle(
            host, bundle, identity, hardened_runtime=options.hardened_runtime
        )
    return bundle


def run_build(
    host: Host,
    layout: Layout,
    package: Path,
    out_dir: Path,
    *,
    sign: bool,
    options: BundleOptions = DEFAULT_OPTIONS,
    identity: str | None = None,
) -> int:  # pragma: only-on posix
    """`--mode build --out DIR [--sign]`: 0 built, and with --sign signed and verified."""
    chosen = (
        identity
        if identity is not None
        else (read_identity(host, layout) if sign else None)
    )
    bundle = build_bundle(host, layout, package, out_dir, chosen, options=options)
    note = ""
    if chosen is not None:
        note = f", signed and verified with {swgate_signing.render_identity(chosen)}"
    print(f"built {bundle}{note}", file=host.out)
    return 0
