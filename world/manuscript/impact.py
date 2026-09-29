"""Narrative impact: where the books still use a name the world has changed.

A renamed river is renamed in the Compendium, the gazetteer and the map at once,
but a chapter written before the rename still says the old name, and only
the author may decide whether it should. This reads every book for the
names the world was generated with and no longer uses (the name registry's
``generated`` beside its ``canonical``), whole words and case as written,
and says where each still appears. Changing one is the book's own Replace
(``replace_book``), so every rewritten chapter keeps its previous text in
history like any save.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List

MAX_PAIRS = 400
MAX_SNIPPETS = 3


def renamed(world_dir: str) -> List[Dict[str, str]]:
    """Every name the world was generated with and has since changed."""
    from ..manifest import read_json
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    pairs, seen = [], set()
    for row in registry.get("records") or []:
        if not isinstance(row, dict):
            continue
        old, new = str(row.get("generated") or "").strip(), str(row.get("canonical") or "").strip()
        if len(old) < 3 or not new or old == new or old in seen:
            continue
        seen.add(old)
        pairs.append({"id": str(row.get("id") or ""), "type": str(row.get("type") or ""), "old": old, "new": new})
    return pairs[:MAX_PAIRS]


def review(world_dir: str) -> Dict[str, Any]:
    """For each changed name still in a book: where, how often, and a line of it."""
    from .books import list_book_text, list_manuscript
    pairs = renamed(world_dir)
    found: List[Dict[str, Any]] = []
    if pairs:
        patterns = [(pair, re.compile(rf"(?<!\w){re.escape(pair['old'])}(?!\w)")) for pair in pairs]
        for book in list_manuscript(world_dir).get("books") or []:
            text = list_book_text(world_dir, book["id"])
            for chapter in text.get("chapters") or []:
                body = str(chapter.get("markdown") or "")
                for pair, pattern in patterns:
                    hits = list(pattern.finditer(body))
                    if not hits:
                        continue
                    snippets = []
                    for hit in hits[:MAX_SNIPPETS]:
                        start, end = max(0, hit.start() - 60), min(len(body), hit.end() + 60)
                        snippets.append(("…" if start else "") + " ".join(body[start:end].split())
                                        + ("…" if end < len(body) else ""))
                    found.append({**pair, "book": book["id"], "book_title": book.get("title") or book["id"],
                                  "chapter": chapter.get("file"), "chapter_title": chapter.get("title") or "",
                                  "count": len(hits), "snippets": snippets})
    return {"renamed": len(pairs), "found": found,
            "chapters": len({(row["book"], row["chapter"]) for row in found})}
