"""Recoverable cut passages and visible unfinished-detail markers.

Darlings live beside the book in private JSON files, with Markdown content.
Write the recovery copy before cutting; keep it even after restoration. A
failed second write can leave a duplicate, but cannot lose the author's text.
"""
from __future__ import annotations

import os
import re
import time
import uuid
from typing import Any

from ..manifest import atomic_write_json, read_json
from .base import MAX_CHAPTER_BYTES, ManuscriptConflict, ManuscriptError, ManuscriptNotFound
from .storage import _book_dir, _inside, _version

DARLINGS_DIR = "_darlings"
MAX_DARLINGS = 200
MAX_DARLING_BYTES = 256 * 1024
PLACEHOLDER_RE = re.compile(r"\\?\[TODO:[ \t]*(?![ \t]*\\?\])([^\]\r\n]{1,240}?)(?:\\)?\]", re.IGNORECASE)
NOTE_RE = re.compile(r"<!-- atlas:note id=([A-Za-z0-9_-]{1,40}) -->")


def placeholders(text: str) -> list[dict[str, Any]]:
    # Examples in code and private comments are not unfinished prose. Keep
    # offsets stable for future consumers by blanking them rather than deleting.
    masked = re.sub(r"(?ms)^(`{3,}|~{3,})[^\n]*\n.*?^\1[^\n]*(?:\n|$)|<!--.*?-->|`[^`\n]*`",
                    lambda hit: " " * len(hit[0]), text)
    return [{"text": hit[1].strip(), "marker": hit[0], "offset": hit.start()}
            for hit in PLACEHOLDER_RE.finditer(masked) if hit[1].strip()]


def _path(book_dir: str, darling: Any) -> str:
    key = str(darling or "")
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ManuscriptError("Passage ID is not recognised")
    path = os.path.join(book_dir, DARLINGS_DIR, key + ".json")
    if not _inside(book_dir, path):
        raise ManuscriptError("Passage path is not allowed")
    return path


def read_darling(world_dir: str, book: Any, darling: Any) -> dict[str, Any]:
    row = read_json(_path(_book_dir(world_dir, book), darling), None)
    if not isinstance(row, dict):
        raise ManuscriptNotFound("Saved passage not found")
    return row


def list_darlings(book_dir: str) -> list[dict[str, Any]]:
    folder = os.path.join(book_dir, DARLINGS_DIR)
    if not _inside(book_dir, folder) or not os.path.isdir(folder):
        return []
    rows = []
    for name in os.listdir(folder):
        if not re.fullmatch(r"[0-9a-f]{32}\.json", name):
            continue
        path = _path(book_dir, name[:-5])
        row = read_json(path, None)
        if isinstance(row, dict) and not row.get("restored_at"):
            rows.append({key: row.get(key) for key in ("id", "chapter", "created_at", "preview")})
    return sorted(rows, key=lambda row: (row.get("created_at") or 0, row["id"]), reverse=True)


def _chapter(world_dir: str, book: Any, chapter: Any, version: Any) -> dict[str, Any]:
    from .books import read_chapter
    current = read_chapter(world_dir, book, chapter)
    if not version:
        raise ManuscriptError("A chapter version is required")
    if version != current["version"]:
        raise ManuscriptConflict("This chapter changed since you opened it", current)
    return current


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise ManuscriptError("Chapter text must be a string")
    if len(value.encode("utf-8")) > MAX_CHAPTER_BYTES:
        raise ManuscriptError("Chapter is larger than 4 MB")
    return value


def _delta(before: str, after: str) -> tuple[int, str, str]:
    start = 0
    while start < min(len(before), len(after)) and before[start] == after[start]:
        start += 1
    end = 0
    while end < min(len(before), len(after)) - start and before[-end-1] == after[-end-1]:
        end += 1
    return start, before[start:len(before)-end if end else len(before)], after[start:len(after)-end if end else len(after)]


def keep_darling(world_dir: str, book: Any, chapter: Any, markdown: Any,
                 excerpt: Any, base_version: Any) -> dict[str, Any]:
    from .books import save_chapter
    current = _chapter(world_dir, book, chapter, base_version)
    after = _text(markdown)
    excerpt = _text(excerpt)
    start, removed, replacement = _delta(current["markdown"], after)
    if not excerpt.strip() or not removed or len(after) >= len(current["markdown"]):
        raise ManuscriptError("Select a passage to keep")
    if max(len(excerpt.encode("utf-8")), len(removed.encode("utf-8"))) > MAX_DARLING_BYTES:
        raise ManuscriptError("Keep passages smaller than 256 KB")
    book_dir = _book_dir(world_dir, book)
    if len(list_darlings(book_dir)) >= MAX_DARLINGS:
        raise ManuscriptError("This book already has 200 saved passages. Restore some before keeping more.")
    row = {"id": uuid.uuid4().hex, "chapter": current["chapter"],
           "created_at": time.time_ns(), "preview": re.sub(r"\s+", " ", re.sub(r"<!--.*?-->", "", excerpt, flags=re.S)).strip()[:240],
           "markdown": excerpt, "removed": removed, "replacement": replacement,
           "prefix": after[max(0, start-100):start], "suffix": after[start+len(replacement):start+len(replacement)+100],
           "cut_version": _version(after), "offset": start, "restored_at": None}
    from .scenes import SCENE_MARKER_RE
    note_ids = set(NOTE_RE.findall(excerpt))
    scene_ids = set(SCENE_MARKER_RE.findall(excerpt))
    row["annotations"] = [item for item in current.get("annotations", []) if item["id"] in note_ids]
    row["scenes"] = [item for item in current.get("scenes", []) if item["id"] in scene_ids]
    atomic_write_json(_path(book_dir, row["id"]), row)
    # A whole chapter kept as a darling is emptied on purpose: its text is
    # the darling just written.
    saved = save_chapter(world_dir, book, chapter, after, base_version=base_version, clear=True)
    return {"darling": row, "saved": {**saved, "markdown": after}}


def _insertion_metadata(book_dir: str, chapter: str, row: dict[str, Any],
                        before: str, after: str, anchor_map: Any = None) -> tuple[str, dict[str, Any] | None]:
    """Remap private anchors and scene IDs inside the inserted fragment.

    Keep existing chapter metadata untouched; a cut may leave part of an
    annotated range behind. Cross-chapter copies get their own identifiers.
    Publish metadata first so an interrupted text save leaves recoverable
    orphan metadata rather than prose with missing note bodies.
    """
    from .scenes import MAX_SCENES, SCENE_MARKER_RE, normalise_scenes
    from .storage import MAX_ANNOTATIONS, _find_chapter, _load_manifest, _normalise_annotations
    manifest = _load_manifest(book_dir)
    destination = _find_chapter(manifest, chapter)
    start, removed, inserted = _delta(before, after)
    # A shared prefix/suffix can cut through an anchor when the inserted
    # note sits beside another note. Expand the changed span to complete
    # comments before collecting or remapping IDs.
    suffix = len(before) - start - len(removed)
    for text in (before, after):
        for match in re.finditer(r'<!--.*?-->', text, re.S):
            if match.start() < start < match.end():
                start = match.start()
            end = len(text) - suffix
            if match.start() < end < match.end():
                suffix = len(text) - match.end()
    removed = before[start:len(before) - suffix if suffix else len(before)]
    inserted = after[start:len(after) - suffix if suffix else len(after)]
    changed = False
    if anchor_map is not None and not isinstance(anchor_map, dict):
        raise ManuscriptError("Passage anchor map must be an object")
    for field, pattern, normalise, limit, prefix in (
        ("annotations", NOTE_RE, _normalise_annotations, MAX_ANNOTATIONS, "n"),
        ("scenes", SCENE_MARKER_RE, normalise_scenes, MAX_SCENES, "s"),
    ):
        items = list(destination.get(field) or [])
        existing = {item["id"]: item for item in items}
        included = set(pattern.findall(inserted))
        planned = (anchor_map or {}).get(field) or {}
        if not isinstance(planned, dict):
            raise ManuscriptError("Passage anchor map must be an object")
        for source in row.get(field) or []:
            old = source["id"]
            if old in planned and planned[old] != old:
                new = str(planned[old])
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", new) or new in existing or new in pattern.findall(before):
                    raise ManuscriptError("The new passage anchor is already in use or invalid")
                if new not in pattern.findall(after):
                    raise ManuscriptError("The passage anchor was not inserted")
                if len(items) >= limit:
                    raise ManuscriptError(f"This chapter already has {limit} {field}. Restore into another chapter.")
                items.append({**source, "id": new})
                existing[new] = items[-1]
                changed = True
                continue
            if old not in included:
                continue
            # Returning to the same chapter keeps its existing card/note,
            # including edits the author made after cutting the passage.
            if chapter == row["chapter"] and old in existing:
                continue
            if len(items) >= limit:
                raise ManuscriptError(f"This chapter already has {limit} {field}. Restore into another chapter.")
            new = prefix + uuid.uuid4().hex[:16]
            inserted = pattern.sub(lambda hit: hit[0].replace(f"id={old}", f"id={new}") if hit[1] == old else hit[0], inserted)
            items.append({**source, "id": new})
            changed = True
        destination[field] = normalise(items)
    return before[:start] + inserted + before[start+len(removed):], manifest if changed else None


def restore_darling(world_dir: str, book: Any, darling: Any, chapter: Any,
                    base_version: Any, markdown: Any = None, anchor_map: Any = None) -> dict[str, Any]:
    from .books import save_chapter
    row = read_darling(world_dir, book, darling)
    if row.get("restored_at"):
        raise ManuscriptError("This passage has already been restored")
    current = _chapter(world_dir, book, chapter, base_version)
    before = current["markdown"]
    metadata = None
    if markdown is not None:
        # The browser prepares a rich-text insertion at the author's caret.
        after = _text(markdown)
        if after == before:
            raise ManuscriptError("The passage has not been inserted")
        after, metadata = _insertion_metadata(_book_dir(world_dir, book), current["chapter"], row, before, after, anchor_map)
    else:
        if current["chapter"] != row["chapter"]:
            raise ManuscriptError("Open the original chapter to restore this passage")
        needle = row["prefix"] + row["replacement"] + row["suffix"]
        if current["version"] == row["cut_version"]:
            start = row["offset"]
        elif needle and before.count(needle) == 1:
            start = before.index(needle) + len(row["prefix"])
        else:
            raise ManuscriptError("The original position changed. Use Insert at cursor to choose a new home.")
        after = before[:start] + row["removed"] + before[start+len(row["replacement"]):]
    if metadata:
        from .storage import _save_manifest
        _save_manifest(_book_dir(world_dir, book), metadata)
    saved = save_chapter(world_dir, book, chapter, after, base_version=base_version)
    row["restored_at"] = time.time_ns()
    atomic_write_json(_path(_book_dir(world_dir, book), darling), row)
    from .books import read_chapter
    restored = read_chapter(world_dir, book, chapter)
    return {"saved": {**saved, "markdown": after, "annotations": restored.get("annotations", []),
                      "scenes": restored.get("scenes", [])}, "darling": row}


def rename_darlings(book_dir: str, old: str, new: str) -> None:
    for item in list_darlings(book_dir):
        path = _path(book_dir, item["id"])
        row = read_json(path, {})
        if row.get("chapter") == old:
            row["chapter"] = new
            atomic_write_json(path, row)
