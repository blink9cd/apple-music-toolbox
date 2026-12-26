"""The generic shell of a read-only, script-free HTML status page.

Why this exists
---------------
Provides the reusable shell for read-only status pages: a stylesheet cut into fragments,
markup helpers that escape everything they are handed, tabs that switch with CSS alone,
time and age words, and an atomic private writer with a build record. Each caller keeps
only its own model, extra CSS rules, and wording.

Entry point assumptions
-----------------------
Import-only: no CLI and no output. Every public name is re-exported here from the private
modules in ``src/``; callers import this module, never those. The one shared library it
imports, ``atomic_write``, is found by a bounded upward search from this file, which reads
its own folder and its parent only, so in an export the search never reads above the
export root. Standard library otherwise; it holds to Python 3.12+.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

#: The shared libraries this module reaches: the atomic file replacement.
_LIBRARIES: Final = ("atomic_write",)
#: How many of the starting file's ancestors the search reads: its own folder and its
#: parent. Each library is a sibling of this module's folder, in the source tree
#: (``<repo>/utilities/<name>``) and in a flattened export (``<root>/<name>``) alike.
_ANCESTORS_SEARCHED: Final = 2


def _nearest_library(name: str, start: Path) -> Path | None:
    """The nearest folder above *start* holding ``<name>.py``, if any.

    Each ancestor is tried as ``<ancestor>/<name>``, and only the first
    ``_ANCESTORS_SEARCHED`` ancestors are read: its own folder and its parent.
    """
    for ancestor in list(start.parents)[:_ANCESTORS_SEARCHED]:
        folder = ancestor / name
        if (folder / f"{name}.py").is_file():
            return folder
    return None


def _prepend_path(folder: Path, search_path: list[str] | None = None) -> None:
    """Insert *folder* at index 0 of *search_path* (default ``sys.path``) when absent."""
    target = sys.path if search_path is None else search_path
    entry = str(folder)
    if entry not in target:
        target.insert(0, entry)


for _name in _LIBRARIES:
    _folder = _nearest_library(_name, Path(__file__).resolve())
    if _folder is not None:  # pragma: no branch - atomic_write always exists beside kit
        _prepend_path(_folder)
# The private modules live in src/, re-exported below.
_prepend_path(Path(__file__).resolve().parent / "src")

# Re-exported: callers import these from this module, never from its private src/.
from spk_mark import WardenTool as WardenTool  # noqa: E402 - import follows the sys.path bootstrap above
from spk_mark import warden_mark as warden_mark  # noqa: E402 - same bootstrap
from spk_markup import BadgeTone as BadgeTone  # noqa: E402 - same bootstrap
from spk_markup import count_tone as count_tone  # noqa: E402 - same bootstrap
from spk_markup import el as el  # noqa: E402 - same bootstrap
from spk_markup import empty as empty  # noqa: E402 - same bootstrap
from spk_markup import esc as esc  # noqa: E402 - same bootstrap
from spk_markup import cell as cell  # noqa: E402 - same bootstrap
from spk_markup import head as head  # noqa: E402 - same bootstrap
from spk_markup import item as item  # noqa: E402 - same bootstrap
from spk_markup import num as num  # noqa: E402 - same bootstrap
from spk_markup import tab_input as tab_input  # noqa: E402 - same bootstrap
from spk_markup import tab_label as tab_label  # noqa: E402 - same bootstrap
from spk_markup import table as table  # noqa: E402 - same bootstrap
from spk_record import BUILD_NAME as BUILD_NAME  # noqa: E402 - same bootstrap
from spk_record import FILE_MODE as FILE_MODE  # noqa: E402 - same bootstrap
from spk_record import MAX_RECORD_BYTES as MAX_RECORD_BYTES  # noqa: E402 - same bootstrap
from spk_record import BuildRecord as BuildRecord  # noqa: E402 - same bootstrap
from spk_record import read_build_record as read_build_record  # noqa: E402 - same bootstrap
from spk_record import replace_private as replace_private  # noqa: E402 - same bootstrap
from spk_record import write_build_record as write_build_record  # noqa: E402 - same bootstrap
from spk_style import CARDS as CARDS  # noqa: E402 - same bootstrap
from spk_style import EXTRAS as EXTRAS  # noqa: E402 - same bootstrap
from spk_style import ITEMS as ITEMS  # noqa: E402 - same bootstrap
from spk_style import NARROW as NARROW  # noqa: E402 - same bootstrap
from spk_style import SHELL as SHELL  # noqa: E402 - same bootstrap
from spk_style import TABLES as TABLES  # noqa: E402 - same bootstrap
from spk_style import TABS as TABS  # noqa: E402 - same bootstrap
from spk_style import THEME as THEME  # noqa: E402 - same bootstrap
from spk_style import check_key as check_key  # noqa: E402 - same bootstrap
from spk_style import policy as policy  # noqa: E402 - same bootstrap
from spk_style import style_hash as style_hash  # noqa: E402 - same bootstrap
from spk_style import tab_rules as tab_rules  # noqa: E402 - same bootstrap
from spk_words import AGE_UNKNOWN as AGE_UNKNOWN  # noqa: E402 - same bootstrap
from spk_words import DASH as DASH  # noqa: E402 - same bootstrap
from spk_words import TIME_UNKNOWN as TIME_UNKNOWN  # noqa: E402 - same bootstrap
from spk_words import age as age  # noqa: E402 - same bootstrap
from spk_words import ago as ago  # noqa: E402 - same bootstrap
from spk_words import full_time as full_time  # noqa: E402 - same bootstrap
from spk_words import local_time as local_time  # noqa: E402 - same bootstrap
from spk_words import or_dash as or_dash  # noqa: E402 - same bootstrap
from spk_words import utc_text as utc_text  # noqa: E402 - same bootstrap
