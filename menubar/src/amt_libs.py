"""Put the shared libraries the Apple Music Toolbox tray imports on `sys.path`.

Importing this module does nothing; `install` does the work. Every shared library sits
directly under the project root, so this module locates the kit's `src/` at one fixed
place directly under the project root and hands the library list to `mk_libs`.

Entry point assumptions: imported by `menubar.py` and by the test suites' path bootstrap,
which call `install` once before importing any shared library. A missing kit or library
raises `ImportError` before `sys.path` is modified.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

#: Every shared library the tray's modules import, with the kit last.
LIBRARIES: Final = (
    "stdio_utf8",
    "help_formatter",
    "atomic_write",
    "launchd_agent",
    "signed_app",
    "inkscape_locate",
    "status_page_kit",
    "menubar_kit",
)
#: The kit's folder name directly under the project root.
_KIT: Final = "menubar_kit"


def _kit_src(start: Path) -> Path:
    """Return the kit's `src/` folder directly under the project root."""
    candidate = start.parents[2] / _KIT / "src"
    if (candidate / "mk_libs.py").is_file():
        return candidate
    raise ImportError(f"{start.name}: library {_KIT} not found")


def install(start: Path | None = None) -> None:
    """Put the kit's `src/` and every shared library in `LIBRARIES` on `sys.path`, once."""
    origin = Path(__file__).resolve() if start is None else start
    kit_src = _kit_src(origin)
    if str(kit_src) not in sys.path:
        sys.path.insert(0, str(kit_src))
    import mk_libs  # noqa: PLC0415 - importable only once the kit's src/ is on sys.path

    mk_libs.install(origin, LIBRARIES)
