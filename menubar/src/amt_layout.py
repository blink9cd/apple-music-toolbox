"""Load and expose `apple-music-toolbox/menubar`'s `layout.json` contract.

Reads the kit's base keys plus `app_dir` and the tray's four declared job-label extras:
`scrobbler_label`, `curation_label`, `backup_label`, and `baseline_label` (each validated
as a single path-part name). Also exposes sibling tool and runner icon path helpers.

Entry point assumptions: imported after `amt_libs.install` has placed `menubar_kit` on
`sys.path`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import mk_layout

#: The tray's folder, holding `layout.json`.
TRAY_DIR: Final = Path(__file__).resolve().parents[1]
#: The layout file every mode reads by default.
LAYOUT_FILE: Final = TRAY_DIR / "layout.json"
#: Declared extra holding the scrobbler LaunchAgent label.
SCROBBLER_LABEL_KEY: Final = "scrobbler_label"
#: Declared extra holding the daily curation export LaunchAgent label.
CURATION_LABEL_KEY: Final = "curation_label"
#: Declared extra holding the daily backup check LaunchAgent label.
BACKUP_LABEL_KEY: Final = "backup_label"
#: Declared extra holding the daily play count baseline LaunchAgent label.
BASELINE_LABEL_KEY: Final = "baseline_label"
#: Declared extras validated as single path-part names, in display order.
NAME_KEYS: Final = (
    SCROBBLER_LABEL_KEY,
    CURATION_LABEL_KEY,
    BACKUP_LABEL_KEY,
    BASELINE_LABEL_KEY,
)
#: Relative path parts to the runner's committed SVG icon drawings.
_RUNNER_ICON_DIR: Final = ("runner", "icon")
_MAIN_ICON_SVG: Final = "app-icon.svg"
_SMALL_ICON_SVG: Final = "app-icon-small.svg"


def load_layout(path: Path | None = None) -> mk_layout.Layout:
    """Read and validate the layout file at `path` (or `LAYOUT_FILE`) with job extras."""
    target = LAYOUT_FILE if path is None else path
    return mk_layout.load_layout(target, name_keys=frozenset(NAME_KEYS))


def job_labels(layout: mk_layout.Layout) -> tuple[str, str, str, str]:
    """Return `(scrobbler, curation, backup, baseline)` labels from `layout`."""
    return (
        layout.extras[SCROBBLER_LABEL_KEY],
        layout.extras[CURATION_LABEL_KEY],
        layout.extras[BACKUP_LABEL_KEY],
        layout.extras[BASELINE_LABEL_KEY],
    )


def sibling_tool(root: Path, tool: str, script: str) -> Path:
    """Return `<root>/<tool>/<script>` for a sibling tool in `apple-music-toolbox`."""
    return root / tool / script


def runner_icon_paths(root: Path) -> tuple[Path, Path]:
    """Return `(app-icon.svg, app-icon-small.svg)` under `<root>/runner/icon/`."""
    icon_dir = root.joinpath(*_RUNNER_ICON_DIR)
    return (icon_dir / _MAIN_ICON_SVG, icon_dir / _SMALL_ICON_SVG)
