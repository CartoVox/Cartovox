"""Renamed places, changed across every book at once.

The Compendium's "Old names in your books" (``impact.py``) and the Checks'
Old name findings say where a chapter still uses a name the world has
changed, and changed them one name and one book at a time. This lists every
occurrence of every changed name in every chapter of every book, each with
the words around it and what it would become, for the author to tick or
untick, and then writes the ticked ones in one step:

* the match is whole words, any capitals (a multi-word name across a line
  break too), and the replacement follows how the book wrote it --
  ``WESTHAVEN`` becomes ``SALTMERE``, ``the Grey Hills`` keeps its small
  ``the``; a possessive keeps its ``'s`` because the apostrophe is not part
  of the name;
* some occurrences start unticked, with the reason: a scene set in a past
  year (the Checks leave those alone too, as the place may still have had
  its old name then), a chapter where the author accepted the old name in
  Checks, a name another place still has, and a name written all in small
  letters, which is more often an ordinary word;
* dialogue is marked, not unticked: a character may say the old name on
  purpose, and only the author knows;
* a figure's file name and the editor's own marks are never touched.

Applying checks every chapter's version from the review first and refuses
(409) when any changed in between, so nothing is half written; each
rewritten chapter keeps its previous text in history like any save, and the
whole batch is remembered so one Undo puts every chapter of every book back.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Mapping

from ..manifest import atomic_write_json, read_json
from .base import ManuscriptConflict, ManuscriptError
from .metrics import count_words
from .scenes import split_scenes
from .storage import (
    _atomic_write_text, _book_dir, _load_manifest, _novels_root, _read_text,
    _record_history, _save_manifest, _version, locked_write,
)

UNDO_NAME = ".rename-batch-undo.json"
MAX_LISTED = 3_000
CONTEXT = 60

#: What the editor keeps in a chapter that is not prose: a figure's file
#: name (``![[renders/…/westhaven-400km.png|…]]`` -- the caption after the
#: bar is prose) and its own marks (``<!-- atlas:… -->``).
_PROTECTED = re.compile(r"!\[\[[^\]|\n]*|<!--.*?-->", re.S)


def _undo_path(world_dir: str) -> str:
    return os.path.join(_novels_root(world_dir), UNDO_NAME)


def _pattern(old: str) -> re.Pattern[str]:
    words = [re.escape(word) for word in old.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.I)


def _cased(found: str, old: str, new: str) -> tuple[str, str]:
    """What ``found`` (one way of writing ``old``) becomes, and how it was
    written: ``exact``, ``upper``, ``initial`` (only the first letter
    differs), ``lower`` or ``other``."""
    flat = " ".join(found.split())
    if flat == old:
        return new, "exact"
    if len(flat) > 1 and flat.isupper():
        return new.upper(), "upper"
    if flat.islower() and not old.islower():
        return new.lower(), "lower"
    if flat[1:] == old[1:] and new:
        first = new[0].lower() if flat[0].islower() else new[0].upper()
        return first + new[1:], "initial"
    return new, "other"


def _in_dialogue(text: str, start: int) -> bool:
    """Whether ``start`` sits inside a quotation in its paragraph."""
    opening = text.rfind("\n\n", 0, start)
    paragraph = text[opening + 1 if opening >= 0 else 0:start]
    curly = paragraph.count("“") - paragraph.count("”")
    return curly > 0 or paragraph.count('"') % 2 == 1


def chapter_hits(text: str, pairs: list[Mapping[str, str]]) -> list[dict[str, Any]]:
    """Every occurrence of a changed name in one chapter's text, in order.

    Longer names are taken first, so a renamed "Grey Hills" is not also
    read as a renamed "Grey"; no two occurrences overlap. Applying reads the
    chapter again with this same function, so offsets always agree.
    """
    blocked = [(match.start(), match.end()) for match in _PROTECTED.finditer(text)]
    taken: list[tuple[int, int]] = []
    hits: list[dict[str, Any]] = []
    for pair in sorted(pairs, key=lambda row: (-len(row["old"]), row["old"])):
        for match in _pattern(pair["old"]).finditer(text):
            start, end = match.span()
            if any(a < end and start < b for a, b in blocked) or any(a < end and start < b for a, b in taken):
                continue
            taken.append((start, end))
            replacement, written = _cased(match.group(0), pair["old"], pair["new"])
            hits.append({"start": start, "end": end, "text": match.group(0), "replacement": replacement,
                         "written": written, "old": pair["old"], "new": pair["new"]})
    hits.sort(key=lambda row: row["start"])
    return hits


def _pairs(world_dir: str) -> list[dict[str, str]]:
    from .impact import renamed
    return [pair for pair in renamed(world_dir) if pair["old"].strip() and pair["new"].strip()]


def _current_names(world_dir: str) -> set[str]:
    from .. import gazetteer as gz
    try:
        entries = gz.build_gazetteer_index(world_dir)["entries"]
    except (OSError, ValueError, KeyError):
        return set()
    return {str(entry.get("name") or "").casefold() for entry in entries}


def _books(world_dir: str) -> list[dict[str, Any]]:
    from .books import list_manuscript
    return list_manuscript(world_dir).get("books") or []


def _kept_names(world_dir: str, book: str) -> set[tuple[str, str]]:
    """(chapter, old name) pairs whose Old name finding the author accepted."""
    from .canon import load_accepted
    kept = set()
    try:
        rows = load_accepted(world_dir, book).values()
    except (OSError, ValueError, ManuscriptError):
        return kept
    for row in rows:
        message = str(row.get("message") or "")
        found = re.match(r"still says (.+?)(?: \(\d+ times in this chapter\))?; this world renamed", message)
        if row.get("kind") == "renamed" and found:
            kept.add((str(row.get("chapter") or ""), found.group(1)))
    return kept


def _scene_years(text: str, scenes: Any) -> list[tuple[int, int, Any]]:
    """Each scene's span of the text and the year it is set in, if any."""
    years = {str(row.get("id")): row.get("year") for row in scenes or [] if isinstance(row, Mapping)}
    return [(segment["start"], segment["end"], years.get(segment["id"])) for segment in split_scenes(text)]


def _snippet(text: str, start: int, end: int) -> tuple[str, str]:
    before = re.sub(r"\s+", " ", text[max(0, start - CONTEXT):start])
    after = re.sub(r"\s+", " ", text[end:end + CONTEXT])
    return (("…" if start > CONTEXT else "") + before,
            after + ("…" if end + CONTEXT < len(text) else ""))


def review(world_dir: str) -> dict[str, Any]:
    """Every occurrence of every changed name in every book, for the review.

    Each occurrence says whether it starts ticked (``checked``) and, when
    not, why (``hold``); the answer carries each chapter's version, which
    :func:`apply` needs back."""
    pairs = _pairs(world_dir)
    current = _current_names(world_dir) if pairs else set()
    occurrences: list[dict[str, Any]] = []
    versions: dict[str, dict[str, str]] = {}
    total = 0
    for book in _books(world_dir) if pairs else []:
        book_dir = _book_dir(world_dir, book["id"])
        manifest = _load_manifest(book_dir)
        kept = _kept_names(world_dir, book["id"])
        for row in manifest["chapters"]:
            try:
                text = _read_text(os.path.join(book_dir, row["file"] + ".md"))
            except OSError:
                continue
            hits = chapter_hits(text, pairs)
            if not hits:
                continue
            versions.setdefault(book["id"], {})[row["file"]] = _version(text)
            spans = _scene_years(text, row.get("scenes"))
            for hit in hits:
                total += 1
                if len(occurrences) >= MAX_LISTED:
                    continue
                year = next((year for a, b, year in spans if a <= hit["start"] < b), None)
                hold = ("year" if year is not None
                        else "accepted" if (row["file"], hit["old"]) in kept
                        else "shared" if hit["old"].casefold() in current
                        else "lower" if hit["written"] in ("lower", "other") else "")
                before, after = _snippet(text, hit["start"], hit["end"])
                occurrences.append({
                    "book": book["id"], "book_title": book.get("title") or book["id"],
                    "chapter": row["file"], "chapter_title": row["title"],
                    "start": hit["start"], "text": hit["text"], "replacement": hit["replacement"],
                    "old": hit["old"], "new": hit["new"], "before": before, "after": after,
                    "possessive": bool(re.match(r"['’]s?(?!\w)", text[hit["end"]:hit["end"] + 2])),
                    "dialogue": _in_dialogue(text, hit["start"]), "year": year,
                    "hold": hold, "checked": not hold,
                })
    return {"pairs": pairs, "occurrences": occurrences, "total": total,
            "truncated": total > len(occurrences), "versions": versions,
            "chapters": sum(len(rows) for rows in versions.values()),
            "undo": os.path.isfile(_undo_path(world_dir))}


def _starts(accept: Any) -> dict[str, dict[str, set[int]]]:
    if not isinstance(accept, Mapping):
        raise ManuscriptError("Choose the occurrences to change")
    chosen: dict[str, dict[str, set[int]]] = {}
    for book, chapters in accept.items():
        if not isinstance(chapters, Mapping):
            raise ManuscriptError("Choose the occurrences to change")
        for chapter, starts in chapters.items():
            if not isinstance(starts, (list, tuple)):
                raise ManuscriptError("Choose the occurrences to change")
            picked = {item for item in starts if isinstance(item, int) and not isinstance(item, bool)}
            if picked:
                chosen.setdefault(str(book), {})[str(chapter)] = picked
    if not chosen:
        raise ManuscriptError("Every occurrence is unticked")
    return chosen


@locked_write
def apply(world_dir: str, accept: Any, versions: Any) -> dict[str, Any]:
    """Write the ticked occurrences (``{book: {chapter: [start, …]}}``) into
    every chapter they are in, as one step that one Undo takes back.

    ``versions`` (from the review) must name every chapter written; one
    that changed since refuses the whole batch with a conflict before any
    chapter is written."""
    chosen = _starts(accept)
    seen = versions if isinstance(versions, Mapping) else {}
    pairs = _pairs(world_dir)
    plans = []
    # Every chapter is read and checked before any is written.
    for book, chapters in chosen.items():
        book_dir = _book_dir(world_dir, book)
        manifest = _load_manifest(book_dir)
        by_file = {row["file"]: row for row in manifest["chapters"]}
        known = seen.get(book) if isinstance(seen.get(book), Mapping) else {}
        edits = []
        for chapter, starts in chapters.items():
            row = by_file.get(chapter)
            if row is None:
                raise ManuscriptConflict("A chapter in the review is gone; review the names again",
                                         {"book": book, "chapter": chapter})
            text = _read_text(os.path.join(book_dir, row["file"] + ".md"))
            if str(known.get(chapter) or "") != _version(text):
                raise ManuscriptConflict(f"“{row['title']}” changed since the names were reviewed",
                                         {"book": book, "chapter": chapter, "version": _version(text)})
            hits = [hit for hit in chapter_hits(text, pairs) if hit["start"] in starts]
            if hits:
                edits.append((row, text, hits))
        if edits:
            plans.append((book, book_dir, manifest, edits))
    changed, undo, total = [], [], 0
    from .books import _history_rows
    for book, book_dir, manifest, edits in plans:
        for row, previous, hits in edits:
            text = previous
            for hit in reversed(hits):
                text = text[:hit["start"]] + hit["replacement"] + text[hit["end"]:]
            if text == previous:
                continue
            _record_history(book_dir, row["file"], previous)
            _atomic_write_text(os.path.join(book_dir, row["file"] + ".md"), text)
            row["updated_at"] = int(time.time())
            total += len(hits)
            undo.append({"book": book, "file": row["file"], "previous": previous, "version": _version(text)})
            changed.append({"book": book, "file": row["file"], "title": row["title"], "count": len(hits),
                            "version": _version(text), "markdown": text, "words": count_words(text),
                            "history": _history_rows(book_dir, row)})
        _save_manifest(book_dir, manifest)
    if changed:
        atomic_write_json(_undo_path(world_dir), {"schema_version": 1, "at": int(time.time()),
                                                  "count": total, "chapters": undo})
    return {"replaced": total, "chapters": changed, "books": len({row["book"] for row in changed}),
            "undo": bool(changed)}


@locked_write
def undo(world_dir: str) -> dict[str, Any]:
    """Put back every chapter of every book the last batch changed, as one
    step. A chapter written since refuses it (409) rather than losing the
    newer words; its history still holds both."""
    path = _undo_path(world_dir)
    record = read_json(path, None) if os.path.isfile(path) else None
    rows = record.get("chapters") if isinstance(record, Mapping) else None
    if not isinstance(rows, list) or not rows:
        raise ManuscriptError("There is no change of names to undo")
    books: dict[str, tuple[str, dict[str, Any]]] = {}
    for item in rows:
        book = str(item.get("book") or "")
        if book not in books:
            book_dir = _book_dir(world_dir, book)
            books[book] = (book_dir, _load_manifest(book_dir))
        book_dir, manifest = books[book]
        row = next((row for row in manifest["chapters"] if row["file"] == item.get("file")), None)
        if row is None:
            raise ManuscriptError("A chapter the change of names wrote is gone; undo it from Versions")
        current = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        if _version(current) != item.get("version"):
            raise ManuscriptConflict(f"“{row['title']}” changed after the names were changed; undo it from Versions",
                                     {"book": book, "chapter": row["file"], "version": _version(current)})
    from .books import _history_rows
    restored = []
    for item in rows:
        book_dir, manifest = books[str(item["book"])]
        row = next(row for row in manifest["chapters"] if row["file"] == item["file"])
        target = os.path.join(book_dir, row["file"] + ".md")
        _record_history(book_dir, row["file"], _read_text(target))
        text = str(item.get("previous") or "")
        _atomic_write_text(target, text)
        row["updated_at"] = int(time.time())
        restored.append({"book": item["book"], "file": row["file"], "title": row["title"],
                         "version": _version(text), "markdown": text, "words": count_words(text),
                         "history": _history_rows(book_dir, row)})
    for book_dir, manifest in books.values():
        _save_manifest(book_dir, manifest)
    os.unlink(path)
    return {"restored": int(record.get("count") or 0), "chapters": restored}
