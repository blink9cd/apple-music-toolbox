"""Find the Inkscape command, the one way every tool here that renders an SVG finds it.

Why this is a shared module
---------------------------
Every tool that renders an SVG starts the same Inkscape, so one override (``$INKSCAPE``)
steers every render. Keeping the lookup in a small standard-library-only module avoids
pulling in any rendering pipeline or third-party dependencies.

Entry point assumptions
-----------------------
Imported only, by plain name, with this folder on ``sys.path`` (each importer puts it
there from its own location). Standard library only. It has no command line.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Inkscape discovery (no literal drive path: the fallback derives from %ProgramFiles%).
_INKSCAPE_ENV = "INKSCAPE"
_INKSCAPE_BIN = "inkscape"
_INKSCAPE_EXE = "inkscape.exe"
_PROGRAM_FILES_ENV = "ProgramFiles"
_INKSCAPE_INSTALL_SUBDIR = ("Inkscape", "bin")
# macOS: the Homebrew cask and the official .dmg both install Inkscape as an .app bundle whose
# CLI binary is NOT on PATH, so shutil.which("inkscape") misses it. This is the standard macOS
# install location (a target-system path like /opt, not a machine path), probed with is_file()
# so it is simply absent, and skipped, on Windows and Linux.
_MACOS_INKSCAPE_APP = Path("/Applications/Inkscape.app/Contents/MacOS/inkscape")


def discover_inkscape(override: str | None) -> str:
    """Resolve the Inkscape command: override > $INKSCAPE > PATH > macOS .app > %ProgramFiles%.

    `override` is the caller's own setting, or None. Never raises: an unresolved lookup
    falls back to the bare name, so the caller's own probe stays the single place that
    decides Inkscape cannot run.
    The macOS fallback is the standard ``/Applications/Inkscape.app`` bundle (its CLI is not on
    PATH); the Windows one derives from ``%ProgramFiles%``; neither is a machine-specific path.
    """
    cleaned_override = override.strip() if override is not None else ""
    if cleaned_override:
        return cleaned_override
    env_value = os.environ.get(_INKSCAPE_ENV, "").strip()
    if env_value:
        return env_value
    on_path = shutil.which(_INKSCAPE_BIN)
    if on_path:
        return on_path
    if _MACOS_INKSCAPE_APP.is_file() and os.access(_MACOS_INKSCAPE_APP, os.X_OK):
        return str(_MACOS_INKSCAPE_APP)
    if sys.platform == "win32":
        program_files = os.environ.get(_PROGRAM_FILES_ENV, "").strip()
        if program_files:
            base = Path(program_files)
            if base.is_absolute():
                candidate = base.joinpath(*_INKSCAPE_INSTALL_SUBDIR, _INKSCAPE_EXE)
                if candidate.is_file():
                    return str(candidate)
    return _INKSCAPE_BIN
