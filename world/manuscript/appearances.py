"""Where a place or a person appears in the books: the scene index.

For one gazetteer entry: every chapter that names it (its name or, for a
character, an alias; whole words, as written), and every scene set there
(a scene's location given as the entry or its name) or told by that
character (the scene's point of view). Read from the books as they stand,
so it is always current and never stored.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

MAX_CHAPTERS = 200


def books_text(world_dir: str) -> List[Dict[str, Any]]:
    """Every book's chapters with their text and scenes, read once."""
    from .books import list_book_text, list_manuscript
    books = []
    for book in list_manuscript(world_dir).get("books") or []:
        # The book's manifest read once, not once a chapter.
        scenes = _scene_details(world_dir, book["id"])
        chapters = [{**chapter, "scene_details": scenes.get(chapter.get("file"), [])}
                    for chapter in list_book_text(world_dir, book["id"]).get("chapters") or []]
        books.append({"id": book["id"], "title": book.get("title") or book["id"], "chapters": chapters})
    return books


def appearances(world_dir: str, entry_id: str, name: str, aliases: Iterable[str] = (),
                books: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
    """``books`` is ``books_text`` read already (many dossiers from one reading)."""
    names = [text for text in dict.fromkeys([str(name or "").strip(), *(str(a).strip() for a in aliases)])
             if len(text) >= 2]
    if not names:
        return {"chapters": [], "mentions": 0, "scenes": 0}
    pattern = re.compile("|".join(rf"(?<!\w){re.escape(text)}(?!\w)" for text in names))
    folded = {text.casefold() for text in names}
    rows: List[Dict[str, Any]] = []
    for book in books if books is not None else books_text(world_dir):
        for chapter in book["chapters"]:
            mentions = len(pattern.findall(str(chapter.get("markdown") or "")))
            scenes = []
            for scene in chapter.get("scene_details") or []:
                where = str(scene.get("location_id") or "") == entry_id or str(scene.get("location") or "").casefold() in folded
                told = str(scene.get("pov") or "").casefold() in folded
                if where or told:
                    scenes.append({"id": scene.get("id"), "title": scene.get("title") or "", "role": "set here" if where else "point of view"})
            if mentions or scenes:
                rows.append({"book": book["id"], "book_title": book["title"],
                             "chapter": chapter.get("file"), "chapter_title": chapter.get("title") or "",
                             "mentions": mentions, "scenes": scenes})
    return {"chapters": rows[:MAX_CHAPTERS], "mentions": sum(row["mentions"] for row in rows),
            "scenes": sum(len(row["scenes"]) for row in rows)}


def _scene_details(world_dir: str, book: str) -> Dict[Any, List[Dict[str, Any]]]:
    """Each chapter's scenes with their details, by its file, from the
    book's manifest (the first row of a file, as a search for it finds)."""
    from .storage import _book_dir, _load_manifest
    try:
        manifest = _load_manifest(_book_dir(world_dir, book))
    except Exception:  # a book being written to is read again next time
        return {}
    out: Dict[Any, List[Dict[str, Any]]] = {}
    for row in manifest.get("chapters") or []:
        out.setdefault(row.get("file"), [scene for scene in row.get("scenes") or [] if isinstance(scene, dict)])
    return out
