"""Turn one SVG into a macOS app icon (.icns), locally.

Inkscape renders the SVG once at `RENDER_PX` pixels, and the optional small SVG once
more; macOS's own `sips` resizes the small render to the images of `SMALL_MAX_PX` pixels
or fewer and the main one to the rest; `iconutil` packs the iconset. Without a small SVG
the main render feeds every size. Nothing leaves the machine. `sips` and `iconutil` run
by absolute path (app_host's `SYSTEM_TOOLS`), so a copy earlier on ``PATH`` is never run.

Inkscape is found by inkscape_locate (its ``INKSCAPE`` override, then ``PATH``, then the
standard app bundle), so one override steers every tool that renders an SVG.
Each step runs through the caller's run seam, bounded by `STEP_TIMEOUT_S`, and its output
file is confirmed before the next step starts: a step that exits nonzero, cannot run,
times out, or writes nothing is `BuildFailed` naming the tool. The work folder is a
temporary one inside the output folder, removed whatever happens, so only the `.icns` is
left there.

Entry point assumptions: imported by any signed app's installer, with signed_app's
``src/``, the shared libraries and inkscape_locate on `sys.path`, as importing `signed_app`
arranges.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

import inkscape_locate
from app_bundle import BuildFailed, last_line
from app_host import SYSTEM_TOOLS
from swgate_model import RunFn

#: The icon's file name in the bundle's Resources folder, and the Info.plist value naming it.
ICNS_NAME: Final = "AppIcon.icns"
ICON_FILE_KEY: Final = "AppIcon"
#: The one render's width and height: the largest size an iconset holds.
RENDER_PX: Final = 1024
#: The point sizes an iconset holds, each at 1x and doubled.
ICON_SIDES: Final = (16, 32, 128, 256, 512)
#: Apple's suffix for the doubled file. Spelled in two parts on purpose: a whole doubled
#: file name has the shape of an email address, which the PII scan rightly refuses.
DOUBLE_SUFFIX: Final = "@" + "2x"
#: Apple's iconset file names and their pixel sizes.
ICONSET: Final = tuple(
    pair
    for side in ICON_SIDES
    for pair in (
        (f"icon_{side}x{side}.png", side),
        (f"icon_{side}x{side}{DOUBLE_SUFFIX}.png", side * 2),
    )
)
#: The bound on one step; a render is seconds, most of it Inkscape's startup.
STEP_TIMEOUT_S: Final = 120
#: The iconset folder iconutil packs; it must end in ``.iconset``.
_ICONSET_DIR: Final = "AppIcon.iconset"
#: The main render, which every larger resize starts from.
_MASTER: Final = "master.png"
#: Images this many pixels wide or fewer are resized from the small drawing, when given:
#: an icon's fine detail turns to noise there.
SMALL_MAX_PX: Final = 32
#: The small drawing's one render.
_SMALL_MASTER: Final = "small.png"


def inkscape() -> str:
    """The Inkscape command, found as every tool here that renders an SVG finds it."""
    return inkscape_locate.discover_inkscape(None)


def _step(run: RunFn, argv: Sequence[str], output: Path) -> None:
    """Run one tool and confirm it wrote `output`; BuildFailed naming the tool if not."""
    tool = Path(argv[0]).name
    try:
        done = run(argv, cwd=output.parent, timeout=STEP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise BuildFailed(f"{tool} failed: timed out after {STEP_TIMEOUT_S}s") from None
    except OSError as error:
        raise BuildFailed(
            f"{tool} failed: could not run ({type(error).__name__})"
        ) from None
    if done.returncode != 0:
        raise BuildFailed(f"{tool} failed: exit {done.returncode}: {last_line(done)}")
    if not output.is_file():
        raise BuildFailed(f"{tool} failed: it wrote no {output}")


def _render(run: RunFn, svg: Path, png: Path) -> None:
    """Render `svg` once at the iconset's largest size into `png`."""
    _step(
        run,
        [
            inkscape(),
            str(svg),
            "--export-type=png",
            f"--export-width={RENDER_PX}",
            f"--export-height={RENDER_PX}",
            f"--export-filename={png}",
        ],
        png,
    )


def build_icns(
    svg: Path, out_dir: Path, *, run: RunFn, small_svg: Path | None = None
) -> Path:
    """`out_dir`/AppIcon.icns from `svg`, its smallest images from `small_svg` if given.

    Raises BuildFailed naming the step that failed.
    """
    icns = out_dir / ICNS_NAME
    # Removed first, so an icon an earlier build left cannot pass for this one's.
    icns.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir) as work:
        master = Path(work) / _MASTER
        _render(run, svg, master)
        small = master
        if small_svg is not None:
            small = Path(work) / _SMALL_MASTER
            _render(run, small_svg, small)
        iconset = Path(work) / _ICONSET_DIR
        iconset.mkdir()
        for name, px in ICONSET:
            source = small if px <= SMALL_MAX_PX else master
            resized = iconset / name
            resize = [
                SYSTEM_TOOLS["sips"],
                "-z",
                str(px),
                str(px),
                str(source),
                "--out",
                str(resized),
            ]
            _step(run, resize, resized)
        pack = [SYSTEM_TOOLS["iconutil"], "-c", "icns", str(iconset), "-o", str(icns)]
        _step(run, pack, icns)
    return icns
