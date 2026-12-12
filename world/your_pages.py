"""The author's own Compendium pages that no other part of CartoVox shows.

``codex/`` holds pages the app reads elsewhere: CartoVox's drawn pages
(``_generated``, the dossiers, and ``Author_Notes.md``, the notes), characters
(``characters/``, the character dossiers), the Manuscript's books (``novels/``)
and imported lore (``Imported lore/``). Everything else an author keeps there --
a page written in Obsidian or a live vault, a capture from the notes inbox,
a writing import kept as a page, the pages a vault sync moved out of the drawn
folder, the Continuity Log -- is listed and read here, for the Compendium's
"Your pages" reader. Reading only: the page is edited where it lives.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .live_vault import _codex, _walk, clean_relative, inside

#: Top folders whose pages another part of the app shows.
SHOWN_ELSEWHERE = ("_generated", "characters", "novels", "Imported lore")
MAX_LISTED = 2000
MAX_PAGE_BYTES = 1024 * 1024


def _ours(relative: str) -> bool:
    if not relative.lower().endswith(".md"):
        return False
    parts = relative.split("/")
    return not (len(parts) > 1 and parts[0] in SHOWN_ELSEWHERE)


def list_pages(world_dir: str) -> Dict[str, Any]:
    """Each page: its path in the Compendium, title (the file's stem, as
    Obsidian names it), folder and when it last changed."""
    codex = _codex(world_dir)
    if not os.path.isdir(codex):
        return {"pages": [], "truncated": False}
    found, _ = _walk(codex)
    rows: List[Dict[str, Any]] = []
    for relative in sorted(found, key=str.casefold):
        if not _ours(relative):
            continue
        try:
            modified = os.lstat(found[relative]).st_mtime
        except OSError:
            continue
        folder, _, name = relative.rpartition("/")
        rows.append({"path": relative, "title": os.path.splitext(name)[0], "folder": folder,
                     "modified": modified})
    return {"pages": rows[:MAX_LISTED], "truncated": len(rows) > MAX_LISTED}


def read_page(world_dir: str, page: Any) -> Dict[str, Any]:
    """One listed page's Markdown, as written."""
    relative = clean_relative(page)
    if not _ours(relative):
        raise ValueError("That page is shown elsewhere in CartoVox")
    path = inside(_codex(world_dir), relative)
    if not os.path.isfile(path) or os.path.islink(path):
        raise ValueError("That page is not in the Compendium")
    if os.path.getsize(path) > MAX_PAGE_BYTES:
        raise ValueError("That page is too large to show here")
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8-sig", errors="replace")
    folder, _, name = relative.rpartition("/")
    return {"path": relative, "title": os.path.splitext(name)[0], "folder": folder, "markdown": text}
