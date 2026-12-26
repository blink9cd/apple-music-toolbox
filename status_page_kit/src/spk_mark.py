"""The warden family's heading marks as inline SVG on a 24-unit grid.

Why this exists
---------------
Every warden status page puts its tool's mark beside its ``<h1>`` title: the shared cracked
shield with that tool's sign cut out through a ``<mask>`` and rendered in ``currentColor``.
Keeping the canonical geometry here lets each status page producer render its real mark
without duplicating SVG path constants.

Entry point assumptions
-----------------------
Import-only and private to status_page_kit, which re-exports every public name here.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal, NamedTuple

#: The warden tools whose heading marks this module draws.
WardenTool = Literal["fuzzwarden", "markwarden", "proofwarden", "sourcewarden"]

#: The grid's side: the SVG's viewBox, matching the warden icon and menu-bar mark grid.
_GRID: Final = 24
#: The shared shield outline: flat top rising to a point, straight sides, curving to a point.
_SHIELD_PATH: Final = (
    "M12 1.5L20.5 4.6L20.5 11C20.5 16.2 17 20.1 12 22.5C7 20.1 3.5 16.2 3.5 11L3.5 4.6Z"
)
#: The shared crack and open-stroke style: round caps and joins, width 1.7 in grid units.
_STROKE_ATTRS: Final = (
    'fill="none" stroke="black" stroke-width="1.7" '
    'stroke-linecap="round" stroke-linejoin="round"'
)
#: The top and bottom cracks cut out of the shield.
_CRACKS: Final = (
    f'<path d="M13.2 0.5L10.8 4L12.2 5.9" {_STROKE_ATTRS}/>'
    f'<path d="M11.8 16.3L13.4 18.6L11.8 23.5" {_STROKE_ATTRS}/>'
)


class _Sign(NamedTuple):
    """One tool's sign: markup cut in the mask and optional markup filled back on top."""

    cut: str
    fill_back: str = ""


def _stroke(path_d: str) -> str:
    """One open mask-cut stroke using the family's crack style."""
    return f'<path d="{path_d}" {_STROKE_ATTRS}/>'


#: Each tool's canonical sign geometry.
_SIGNS: Final[Mapping[str, _Sign]] = MappingProxyType(
    {
        "fuzzwarden": _Sign(
            cut='<rect x="7.3" y="6.5" width="9.4" height="9.4" rx="2.2" fill="black"/>',
            fill_back=(
                '<circle cx="9.8" cy="9" r="1.35" fill="currentColor"/>'
                '<circle cx="14.2" cy="13.4" r="1.35" fill="currentColor"/>'
            ),
        ),
        "markwarden": _Sign(
            cut='<rect x="7.4" y="6.9" width="9.2" height="8.2" rx="0.8" fill="black"/>',
            fill_back=(
                '<rect x="12.0" y="7.6" width="3.9" height="3.4" fill="currentColor"/>'
                '<rect x="8.1" y="11.0" width="3.9" height="3.4" fill="currentColor"/>'
            ),
        ),
        "proofwarden": _Sign(
            cut=_stroke("M8.4 7L8.4 15") + _stroke("M8.4 11L16.4 11"),
        ),
        "sourcewarden": _Sign(
            cut=_stroke("M9.6 7.4L6.4 11L9.6 14.6")
            + _stroke("M14.4 7.4L17.6 11L14.4 14.6"),
        ),
    }
)


def warden_mark(tool: WardenTool) -> str:
    """Inline ``<svg class="mark">`` for *tool*'s cracked shield and sign in ``currentColor``.

    :raises ValueError: *tool* is not a supported ``WardenTool``.
    """
    sign = _SIGNS.get(tool) if isinstance(tool, str) else None
    if sign is None:
        raise ValueError(f"unknown warden tool: {tool!r}")
    mask_id = f"warden-mark-{tool}"
    mask = (
        f'<mask id="{mask_id}" maskUnits="userSpaceOnUse" x="0" y="0" '
        f'width="{_GRID}" height="{_GRID}">'
        f'<path d="{_SHIELD_PATH}" fill="white"/>'
        f"{_CRACKS}{sign.cut}</mask>"
    )
    return (
        f'<svg class="mark" viewBox="0 0 {_GRID} {_GRID}" '
        'aria-hidden="true" focusable="false">'
        f"<defs>{mask}</defs>"
        f'<rect width="{_GRID}" height="{_GRID}" fill="currentColor" '
        f'mask="url(#{mask_id})"/>'
        f"{sign.fill_back}</svg>"
    )
