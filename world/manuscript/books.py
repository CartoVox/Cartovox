"""Books and chapters: reads, mutations and the action dispatcher."""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from typing import Any, Iterable, Mapping
from ..manifest import atomic_write_json, read_json
from ..ui_text import Text
from .base import (
    HISTORY_DIR,
    HISTORY_KEEP,
    MANIFEST_NAME,
    MAX_CHAPTER_BATCH,
    MAX_CHAPTER_BYTES,
    MAX_DETAIL_CHARS,
    MAX_NOTES_CHARS,
    MAX_SYNOPSIS_CHARS,
    MAX_TARGET_WORDS,
    MAX_TITLE_CHARS,
    ManuscriptConflict,
    ManuscriptError,
    ManuscriptNotFound,
    SCHEMA_VERSION,
    STATUSES,
    STYLE_CHOICES,
    STYLE_DEFAULTS,
    TRASH_DIR,
    TRASH_META,
)
from .metrics import count_words
from .scenes import world_calendar
from .storage import (
    locked_write,
    display_title,
    _atomic_write_text,
    _book_dir,
    _book_summary,
    _chapter_path,
    _chapter_summary,
    _clean_detail,
    _find_chapter,
    _history_key,
    _inside,
    _load_manifest,
    _move_to_trash,
    _normalise_chapter,
    _normalise_labels,
    _novels_root,
    _read_text,
    _record_history,
    _save_manifest,
    _stamp,
    _trash_folder,
    _version,
    _write_trash_meta,
    clean_title,
    list_manuscript_trash,
    new_chapter_uid,
    normalise_style,
    scene_rows,
)
from ..windows_safe import (atomic_write_bytes, move_path, remove_tree, rename_path,
                            too_long_for_windows, windows_refuses_name)


def list_manuscript(world_dir: str) -> dict[str, Any]:
    """Every book in the world, newest edit first, with chapter summaries."""
    from ..campaign import campaign_names
    root = _novels_root(world_dir)
    books = []
    unavailable_books = []
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name)
            if name.startswith((".", "_")) or not os.path.isdir(folder):
                continue
            if not os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
                continue
            try:
                books.append(_book_summary(folder))
            except (ManuscriptNotFound, ManuscriptError, OSError):
                unavailable_books.append({"id": name, "reason": "Book metadata could not be read."})
                continue
    books.sort(key=lambda row: (-row["updated_at"], row["title"].casefold()))
    return {
        "schema_version": SCHEMA_VERSION, "showcase": book_showcase(world_dir),
        "books": books, "unavailable_books": unavailable_books,
        "trash": list_manuscript_trash(world_dir),
        "statuses": list(STATUSES),
        # The world's own year and day, for the scene Day and Hour fields.
        "calendar": world_calendar(world_dir),
        # The campaigns a book's scenes may follow the weather of (Style).
        "campaigns": campaign_names(world_dir),
        "limits": {
            "max_title_chars": MAX_TITLE_CHARS,
            "max_chapter_bytes": MAX_CHAPTER_BYTES,
            "history_keep": HISTORY_KEEP,
        },
    }


def _history_rows(book_dir: str, row: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every kept copy of a chapter, newest first, with any name given to it."""
    history_dir = os.path.join(book_dir, HISTORY_DIR, row["file"])
    rows: list[dict[str, Any]] = []
    if not os.path.isdir(history_dir):
        return rows
    names = [name for name in os.listdir(history_dir) if name.endswith(".md")]
    for name in sorted(names, key=_history_key, reverse=True):
        full = os.path.join(history_dir, name)
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        rows.append({"stamp": name[:-3], "bytes": size, "name": (row.get("snapshots") or {}).get(name[:-3], "")})
    return rows


def read_chapter(world_dir: str, book: Any, chapter: Any) -> dict[str, Any]:
    """One chapter's text, version and history listing."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    path = os.path.join(book_dir, row["file"] + ".md")
    text = _read_text(path)
    history_dir = os.path.join(book_dir, HISTORY_DIR, row["file"])
    history = []
    if os.path.isdir(history_dir):
        names = [name for name in os.listdir(history_dir) if name.endswith(".md")]
        for name in sorted(names, key=_history_key, reverse=True):
            full = os.path.join(history_dir, name)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            history.append({"stamp": name[:-3], "bytes": size,
                            "name": (row.get("snapshots") or {}).get(name[:-3], "")})
    return {
        "book": os.path.basename(book_dir),
        "book_title": manifest["title"],
        "chapter": row["file"],
        "title": row["title"],
        "status": row["status"],
        "target_words": row["target_words"],
        "synopsis": row["synopsis"],
        "pov": row["pov"],
        "setting": row["setting"],
        "notes": row["notes"],
        "labels": row["labels"],
        # The Plan tab shows and saves these with the rest of the card, so the
        # chapter must say them: a card sent without its Part would clear it.
        "part": row.get("part") or "",
        "colour": row.get("colour") or "",
        "heading_image": row.get("heading_image") or "",
        "part_image": row.get("part_image") or "",
        "scenes": scene_rows(text, row.get("scenes")),
        "annotations": row.get("annotations") or [],
        "updated_at": row["updated_at"],
        "markdown": text,
        "words": count_words(text),
        "version": _version(text),
        "history": history,
    }


def read_history(world_dir: str, book: Any, chapter: Any, stamp: Any) -> dict[str, Any]:
    """One earlier copy of a chapter, read-only."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    name = str(stamp or "").strip()
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}\.[0-9]{3}(?:-[0-9]+)?", name):
        raise ManuscriptError("History copy is not recognised")
    path = os.path.join(book_dir, HISTORY_DIR, row["file"], name + ".md")
    if not os.path.isfile(path):
        raise ManuscriptNotFound("History copy not found")
    text = _read_text(path)
    return {"book": os.path.basename(book_dir), "chapter": row["file"],
            "stamp": name, "markdown": text, "words": count_words(text),
            "version": _version(text)}
def _portable(stem: str, what: str, deepest: str = "") -> str:
    """A new book or chapter name every system can hold: a book made on a
    Mac is backed up and opened on Windows, which keeps CON, NUL, COM1 and
    the like for devices. ``deepest`` is the longest path the name makes,
    which Windows cannot open past 260 characters."""
    if windows_refuses_name(stem):
        raise ManuscriptError(f"{what} cannot be called {stem}: Windows keeps that name for a device")
    if deepest and too_long_for_windows(deepest):
        raise ManuscriptError(f"{what} title is too long for this world's folder on Windows; choose a shorter one")
    return stem


def _deepest_history(book_dir: str, stem: str) -> str:
    """The longest path a chapter called ``stem`` makes: a kept version."""
    return os.path.join(book_dir, HISTORY_DIR, stem, _stamp() + "-99.md")


def _book_name_taken(target: str, current: str | None = None) -> bool:
    """Keep books distinct even after copying a world to a case-insensitive disk."""
    root, stem = os.path.split(target)
    key = unicodedata.normalize("NFC", stem).casefold()
    try:
        entries = os.scandir(root)
    except FileNotFoundError:
        return False
    with entries:
        for entry in entries:
            if unicodedata.normalize("NFC", entry.name).casefold() == key:
                if current is None or entry.is_symlink() or not os.path.samefile(entry.path, current):
                    return True
    return False


@locked_write
def create_book(world_dir: str, title: Any, page_size: Any = None, *,
                display: Any = None) -> dict[str, Any]:
    stem = _portable(clean_title(title, what="Book"), "Book")
    book_dir = _book_dir(world_dir, stem, must_exist=False)
    if _book_name_taken(book_dir):
        raise ManuscriptError("A book with that name already exists")
    os.makedirs(book_dir)
    now = int(time.time())
    style = dict(STYLE_DEFAULTS)
    # The page the reader's region prints on (Letter in the US), as the
    # atlas's paper follows it; anything else keeps the default.
    if page_size in STYLE_CHOICES["page_size"]:
        style["page_size"] = page_size
    _save_manifest(book_dir, {"title": display_title(display or title, stem), "created_at": now,
                              "style": style, "chapters": []})
    return _book_summary(book_dir)


@locked_write
def rename_book(world_dir: str, book: Any, title: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    stem = _portable(clean_title(title, what="Book"), "Book")
    target = _book_dir(world_dir, stem, must_exist=False)
    manifest = _load_manifest(book_dir)
    old_id = os.path.basename(book_dir)
    if os.path.realpath(target) != os.path.realpath(book_dir):
        # On a disk that ignores case (Windows, macOS) the new name of a
        # change of case only already "exists": it is this book.
        if _book_name_taken(target, current=book_dir):
            raise ManuscriptError("A book with that name already exists")
        rename_path(book_dir, target)
        book_dir = target
        # A later book of the series follows the book by its new name.
        root = os.path.dirname(book_dir)
        for name in sorted(os.listdir(root)):
            if name == os.path.basename(book_dir) or not os.path.isfile(os.path.join(root, name, MANIFEST_NAME)):
                continue
            try:
                other = _load_manifest(os.path.join(root, name))
            except (ManuscriptNotFound, ManuscriptError, OSError):
                continue
            if other.get("series_follows") == old_id:
                other["series_follows"] = os.path.basename(book_dir)
                _save_manifest(os.path.join(root, name), other)
    manifest["title"] = display_title(title, stem)
    _save_manifest(book_dir, manifest)
    showcase_path = os.path.join(_novels_root(world_dir), SHOWCASE_FILE)
    showcase = read_json(showcase_path, {}) or {}
    if showcase.get("book") == str(book):
        showcase["book"] = os.path.basename(target)
        atomic_write_json(showcase_path, showcase)
    return _book_summary(book_dir)


@locked_write
def delete_book(world_dir: str, book: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    moved = _move_to_trash(world_dir, book_dir, os.path.basename(book_dir))
    _write_trash_meta(moved, {
        "kind": "book", "book": os.path.basename(book_dir),
        "title": manifest["title"],
    })
    return {"deleted": os.path.basename(book_dir),
            "trash": os.path.relpath(moved, world_dir).replace(os.sep, "/")}


@locked_write
def create_chapters(world_dir: str, book: Any,
                    chapters: Iterable[Mapping[str, Any]], *,
                    after: Any = None) -> dict[str, Any]:
    """Create an ordered batch and publish it with one manifest replace."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    incoming = list(chapters)
    if not incoming:
        raise ManuscriptError("Add at least one chapter")
    if len(incoming) > MAX_CHAPTER_BATCH:
        raise ManuscriptError(f"Cannot add more than {MAX_CHAPTER_BATCH} chapters at once")
    used = {row["file"].casefold() for row in manifest["chapters"]}
    prepared: list[tuple[str, str, str, dict[str, Any]]] = []
    updated_at = int(time.time())
    for chapter in incoming:
        if not isinstance(chapter, Mapping):
            raise ManuscriptError("Each chapter needs a title and text")
        stem = clean_title(chapter.get("file") or chapter.get("title"), what="Chapter")
        _portable(stem, "Chapter", _deepest_history(book_dir, stem))
        path = _chapter_path(book_dir, stem)
        if stem.casefold() in used or os.path.exists(path):
            raise ManuscriptError("A chapter with that name already exists")
        text = str(chapter.get("markdown") or "")
        if len(text.encode("utf-8")) > MAX_CHAPTER_BYTES:
            raise ManuscriptError(f"{stem} is larger than 4 MB")
        used.add(stem.casefold())
        # An import may bring the chapter's card with it (a Scrivener
        # synopsis, notes, scene titles and the Part it opens); normalising
        # bounds every field.
        row = _normalise_chapter({
            "file": stem, "title": display_title(chapter.get("title"), stem),
            "uid": new_chapter_uid(), "updated_at": updated_at,
            **{key: chapter[key] for key in ("synopsis", "notes", "scenes", "status", "part")
               if chapter.get(key)},
        })
        prepared.append((stem, path, text, row))

    position = len(manifest["chapters"])
    if after:
        anchor = clean_title(after, what="Chapter")
        for index, existing in enumerate(manifest["chapters"]):
            if existing["file"].casefold() == anchor.casefold():
                position = index + 1
                break
    written: list[str] = []
    try:
        for _stem, path, text, _row in prepared:
            _atomic_write_text(path, text)
            written.append(path)
        manifest["chapters"][position:position] = [row for _, _, _, row in prepared]
        _save_manifest(book_dir, manifest)
    except Exception:
        for path in written:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise
    return _book_summary(book_dir)


@locked_write
def create_chapter(world_dir: str, book: Any, title: Any, *,
                   after: Any = None, markdown: str = "") -> dict[str, Any]:
    return create_chapters(
        world_dir, book, [{"title": title, "markdown": markdown}], after=after)


@locked_write
def rename_chapter(world_dir: str, book: Any, chapter: Any, title: Any) -> dict[str, Any]:
    from .drafting import rename_darlings
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    stem = clean_title(title, what="Chapter")
    _portable(stem, "Chapter", _deepest_history(book_dir, stem))
    source = os.path.join(book_dir, row["file"] + ".md")
    target = _chapter_path(book_dir, stem)
    if stem.casefold() != row["file"].casefold():
        if os.path.exists(target) or any(
                other["file"].casefold() == stem.casefold()
                for other in manifest["chapters"] if other is not row):
            raise ManuscriptError("A chapter with that name already exists")
    if os.path.realpath(source) != os.path.realpath(target):
        rename_path(source, target)
        history_source = os.path.join(book_dir, HISTORY_DIR, row["file"])
        if os.path.isdir(history_source):
            history_target = os.path.join(book_dir, HISTORY_DIR, stem)
            if not os.path.exists(history_target):
                rename_path(history_source, history_target)
    rename_darlings(book_dir, row["file"], stem)
    # A character fact that starts at this chapter follows its new name.
    for fact in manifest.get("character_facts") or []:
        if fact["from"] == row["file"]:
            fact["from"] = stem
    # So does an arc beat in it.
    for beat in manifest.get("character_arcs") or []:
        if beat["chapter"] == row["file"]:
            beat["chapter"] = stem
    row["file"] = stem
    row["title"] = display_title(title, stem)
    row["updated_at"] = int(time.time())
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def set_chapter_status(world_dir: str, book: Any, chapter: Any, status: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    value = str(status or "").strip().lower()
    if value not in STATUSES:
        raise ManuscriptError("Status must be one of " + ", ".join(STATUSES))
    row["status"] = value
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def set_chapter_target(world_dir: str, book: Any, chapter: Any, target: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    try:
        value = int(target or 0)
    except (TypeError, ValueError) as exc:
        raise ManuscriptError("Target must be a whole number of words") from exc
    if value < 0 or value > MAX_TARGET_WORDS:
        raise ManuscriptError("Target must be between 0 and 10,000,000 words")
    row["target_words"] = value
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def set_chapter_details(world_dir: str, book: Any, chapter: Any,
                        details: Any) -> dict[str, Any]:
    """Save the chapter card: story intent beside prose, not inside it."""
    if not isinstance(details, Mapping):
        raise ManuscriptError("Chapter details must be an object")
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    if "synopsis" in details:
        row["synopsis"] = _clean_detail(
            details.get("synopsis"), limit=MAX_SYNOPSIS_CHARS, multiline=True)
    if "pov" in details:
        row["pov"] = _clean_detail(details.get("pov"), limit=MAX_DETAIL_CHARS)
    if "setting" in details:
        row["setting"] = _clean_detail(details.get("setting"), limit=MAX_DETAIL_CHARS)
    if "notes" in details:
        row["notes"] = _clean_detail(
            details.get("notes"), limit=MAX_NOTES_CHARS, multiline=True)
    if "labels" in details:
        row["labels"] = _normalise_labels(details.get("labels"))
    if "part" in details:
        # The chapter opens a Part of the book: a divider in the chapter
        # list and the Outline, and a Part title page in Read and exports.
        from .storage import clean_part
        row["part"] = clean_part(details.get("part"))
    if "colour" in details:
        from .planning import clean_colour
        row["colour"] = clean_colour(details.get("colour"))
    for key in ("heading_image", "part_image"):
        if key in details:
            from .storage import clean_heading_image
            row[key] = clean_heading_image(details.get(key), strict=True)
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def duplicate_chapter(world_dir: str, book: Any, chapter: Any,
                      title: Any) -> dict[str, Any]:
    """Copy prose and planning metadata into a new chapter after the source."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    source_row = _find_chapter(manifest, chapter)
    source_text = _read_text(os.path.join(book_dir, source_row["file"] + ".md"))
    create_chapter(world_dir, book, title, after=source_row["file"], markdown=source_text)
    # create_chapter has persisted the new row; reload and copy the card fields.
    manifest = _load_manifest(book_dir)
    new_row = _find_chapter(manifest, clean_title(title, what="Chapter"))
    for key in ("status", "target_words", "synopsis", "pov", "setting", "notes", "labels", "colour"):
        new_row[key] = source_row[key] if key != "labels" else list(source_row[key])
    new_row["status"] = "draft" if source_row["status"] == "done" else source_row["status"]
    new_row["updated_at"] = int(time.time())
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


SHOWCASE_FILE = "showcase.json"


def book_showcase(world_dir: str) -> dict[str, Any] | None:
    """A small, read-only card description; missing or trashed books fall back."""
    saved = read_json(os.path.join(_novels_root(world_dir), SHOWCASE_FILE), {}) or {}
    if not isinstance(saved, dict) or saved.get("kind") not in {"book", "map"}:
        return None
    try:
        folder = _book_dir(world_dir, saved.get("book"))
        manifest = _load_manifest(folder)
    except (ManuscriptError, ManuscriptNotFound, OSError, ValueError):
        return None
    style = manifest["style"]
    if saved["kind"] == "map" and not style.get("cover_image"):
        return None
    return {"book": os.path.basename(folder), "kind": saved["kind"],
            "title": manifest["title"], "style": style}


@locked_write
def set_book_showcase(world_dir: str, book: Any, kind: Any) -> None:
    if kind not in {"none", "map", "book"}:
        raise ManuscriptError("World card must use the default map, cover map, or book")
    if kind != "none":
        folder = _book_dir(world_dir, book)
        if kind == "map" and not _load_manifest(folder)["style"].get("cover_image"):
            raise ManuscriptError("Choose a cover map first")
    atomic_write_json(os.path.join(_novels_root(world_dir), SHOWCASE_FILE),
                      {"book": str(book), "kind": kind})


@locked_write
def set_book_style(world_dir: str, book: Any, updates: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    manifest["style"] = normalise_style(updates, base=manifest["style"])
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def reorder_chapters(world_dir: str, book: Any, order: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    if not isinstance(order, (list, tuple)):
        raise ManuscriptError("Order must be a list of chapter names")
    keys = [clean_title(name, what="Chapter").casefold() for name in order]
    by_key = {row["file"].casefold(): row for row in manifest["chapters"]}
    if len(set(keys)) != len(keys) or any(key not in by_key for key in keys):
        raise ManuscriptError("Order names a chapter that is missing or repeated")
    # Chapters the client did not mention keep their relative order after.
    ordered = [by_key[key] for key in keys]
    mentioned = set(keys)
    ordered.extend(row for row in manifest["chapters"]
                   if row["file"].casefold() not in mentioned)
    manifest["chapters"] = ordered
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def delete_chapter(world_dir: str, book: Any, chapter: Any) -> dict[str, Any]:
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    source = os.path.join(book_dir, row["file"] + ".md")
    label = f"{os.path.basename(book_dir)}--{row['file']}"
    trash = os.path.join(_novels_root(world_dir), TRASH_DIR, f"{label}-{_stamp()}")
    os.makedirs(trash, exist_ok=True)
    move_path(source, os.path.join(trash, row["file"] + ".md"))
    history = os.path.join(book_dir, HISTORY_DIR, row["file"])
    if os.path.isdir(history):
        move_path(history, os.path.join(trash, HISTORY_DIR))
    _write_trash_meta(trash, {
        "kind": "chapter", "book": os.path.basename(book_dir),
        "book_title": manifest["title"], "chapter": row,
        "position": manifest["chapters"].index(row),
    })
    manifest["chapters"] = [other for other in manifest["chapters"] if other is not row]
    _save_manifest(book_dir, manifest)
    summary = _book_summary(book_dir)
    summary["trash"] = os.path.relpath(trash, world_dir).replace(os.sep, "/")
    return summary


@locked_write
def restore_trash(world_dir: str, item: Any) -> dict[str, Any]:
    """Restore one trashed book or chapter without overwriting live writing."""
    folder = _trash_folder(world_dir, item)
    meta = read_json(os.path.join(folder, TRASH_META), {})
    if not isinstance(meta, Mapping):
        meta = {}
    kind = str(meta.get("kind") or "")
    if kind == "book" or os.path.isfile(os.path.join(folder, MANIFEST_NAME)):
        book = clean_title(meta.get("book") or _load_manifest(folder)["title"], what="Book")
        target = _book_dir(world_dir, book, must_exist=False)
        if _book_name_taken(target):
            raise ManuscriptError(f'Cannot restore “{book}” because a book with that name exists')
        move_path(folder, target)
        meta_path = os.path.join(target, TRASH_META)
        if os.path.isfile(meta_path):
            os.unlink(meta_path)
        return {"restored": {"kind": "book", "book": book}}

    chapter_meta = meta.get("chapter")
    if not isinstance(chapter_meta, Mapping) or not meta.get("book"):
        raise ManuscriptError("This older trash item has no safe restore destination")
    book_dir = _book_dir(world_dir, meta.get("book"))
    manifest = _load_manifest(book_dir)
    row = _normalise_chapter(chapter_meta)
    source = os.path.join(folder, row["file"] + ".md")
    target = _chapter_path(book_dir, row["file"])
    if not os.path.isfile(source):
        raise ManuscriptNotFound("Trashed chapter file not found")
    if os.path.exists(target) or any(
            other["file"].casefold() == row["file"].casefold()
            for other in manifest["chapters"]):
        raise ManuscriptError(
            f'Cannot restore “{row["title"]}” because that chapter name is in use')
    history_source = os.path.join(folder, HISTORY_DIR)
    history_root = os.path.join(book_dir, HISTORY_DIR)
    history_target = os.path.join(history_root, row["file"])
    if os.path.isdir(history_source) and os.path.exists(history_target):
        raise ManuscriptError("Cannot restore chapter history because that history name is in use")
    move_path(source, target)
    if os.path.isdir(history_source):
        os.makedirs(history_root, exist_ok=True)
        move_path(history_source, history_target)
    try:
        position = int(meta.get("position") or 0)
    except (TypeError, ValueError):
        position = len(manifest["chapters"])
    manifest["chapters"].insert(max(0, min(position, len(manifest["chapters"]))), row)
    _save_manifest(book_dir, manifest)
    meta_path = os.path.join(folder, TRASH_META)
    if os.path.isfile(meta_path):
        os.unlink(meta_path)
    try:
        os.rmdir(folder)
    except OSError:
        pass
    return {"restored": {"kind": "chapter", "book": os.path.basename(book_dir),
                           "chapter": row["file"]}}


@locked_write
def purge_trash(world_dir: str, item: Any = None) -> dict[str, Any]:
    """Delete trashed writing for good: one item, or everything in the bin.

    Every other way of removing writing here is reversible, and the trash is
    what makes it so — which is also why the bin is the one thing nothing
    empties on its own. An author who wants the space back has to ask, and is
    told how many books and chapters go with the asking.
    """
    root = os.path.join(_novels_root(world_dir), TRASH_DIR)
    # Only the absent argument means "all of it". A blank one is a caller
    # that meant to name something, and emptying the bin on its behalf is
    # not a mistake this can afford to make.
    if item is not None:
        folders = [_trash_folder(world_dir, item)]
    elif os.path.isdir(root):
        folders = [os.path.join(root, entry) for entry in sorted(os.listdir(root))
                   if os.path.isdir(os.path.join(root, entry))]
    else:
        folders = []
    emptied = 0
    for folder in folders:
        if not _inside(root, folder):
            continue
        remove_tree(folder)
        emptied += 1
    return {"emptied": emptied}


@locked_write
def save_chapter(world_dir: str, book: Any, chapter: Any, markdown: Any, *,
                 base_version: Any = None, clear: Any = False) -> dict[str, Any]:
    """Replace a chapter's text, refusing to overwrite an unseen change.

    ``base_version`` is the version the client last loaded. When it is given
    and no longer matches the file, the save is refused and the current text
    travels back with the error so the author can choose.

    Empty text never replaces a written chapter unless ``clear`` says the
    author emptied it themselves. An editor that lost its text, or a save
    sent for the wrong chapter, is refused the same way as a stale one, and
    the author chooses; a chapter emptied on purpose keeps its last text in
    Versions like any other save.
    """
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    if not isinstance(markdown, str):
        raise ManuscriptError("Chapter text must be a string")
    if len(markdown.encode("utf-8")) > MAX_CHAPTER_BYTES:
        raise ManuscriptError("Chapter is larger than 4 MB")
    path = os.path.join(book_dir, row["file"] + ".md")
    previous = _read_text(path)
    current_version = _version(previous)
    if base_version and str(base_version) != current_version:
        raise ManuscriptConflict(
            "This chapter changed since you opened it",
            {"markdown": previous, "version": current_version,
             "words": count_words(previous), "updated_at": row["updated_at"]})
    if not markdown.strip() and previous.strip() and clear is not True:
        raise ManuscriptConflict(
            Text("Saving would empty this chapter. Choose which text to keep."),
            {"markdown": previous, "version": current_version,
             "words": count_words(previous), "updated_at": row["updated_at"]})
    if markdown != previous:
        _record_history(book_dir, row["file"], previous)
        _atomic_write_text(path, markdown)
        row["updated_at"] = int(time.time())
        _save_manifest(book_dir, manifest)
    return {
        "book": os.path.basename(book_dir),
        "chapter": row["file"],
        "version": _version(markdown),
        "words": count_words(markdown),
        "updated_at": row["updated_at"],
        "changed": markdown != previous,
        "history": _history_rows(book_dir, row),
    }


def search_pattern(query: Any, *, case: Any = False, whole: Any = False, regex: Any = False) -> re.Pattern[str]:
    """The pattern behind Find: literal by default, whole words or a regular expression."""
    needle = str(query or "")
    needle = needle if regex else re.sub(r"\s+", " ", needle).strip()
    if not needle:
        raise ManuscriptError("Enter text to find")
    if len(needle) > 200:
        raise ManuscriptError("Search is longer than 200 characters")
    body = needle if regex else re.escape(needle)
    if whole:
        body = rf"(?<![\w'’]){body}(?![\w'’])"
    flags = 0 if case else re.IGNORECASE
    try:
        return re.compile(body, flags)
    except re.error as exc:
        raise ManuscriptError(f"That is not a valid regular expression: {exc}") from exc


def search_book(world_dir: str, book: Any, query: Any, *,
                limit: int = 100, case: Any = False, whole: Any = False, regex: Any = False) -> dict[str, Any]:
    """Search prose and chapter cards with one result per matching chapter."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    needle = str(query or "") if regex else re.sub(r"\s+", " ", str(query or "")).strip()
    if not needle:
        return {"book": os.path.basename(book_dir), "query": "", "matches": 0,
                "chapters": [], "truncated": False}
    pattern = search_pattern(needle, case=case, whole=whole, regex=regex)
    results = []
    total = 0
    matched_chapters = 0
    for row in manifest["chapters"]:
        markdown = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        fields = [row["title"], row["synopsis"], row["pov"], row["setting"],
                  row["notes"], " ".join(row["labels"]), markdown]
        counts = [len(pattern.findall(value)) for value in fields]
        matches = sum(counts)
        if not matches:
            continue
        matched_chapters += 1
        total += matches
        first = pattern.search(markdown)
        source = markdown if first else next(
            value for value, count in zip(fields[:-1], counts[:-1]) if count)
        hit = pattern.search(source)
        start = max(0, (hit.start() if hit else 0) - 90)
        end = min(len(source), (hit.end() if hit else 0) + 130)
        excerpt = re.sub(r"\s+", " ", source[start:end]).strip()
        if len(results) < max(1, min(int(limit or 100), 100)):
            results.append({
                "file": row["file"], "title": row["title"], "matches": matches,
                "excerpt": ("…" if start else "") + excerpt + ("…" if end < len(source) else ""),
                "in_prose": counts[-1] > 0,
            })
    return {
        "book": os.path.basename(book_dir), "query": needle, "matches": total,
        "chapters": results, "truncated": len(results) < matched_chapters,
        "options": {"case": bool(case), "whole": bool(whole), "regex": bool(regex)},
    }


REPLACE_PREVIEW_LIMIT = 2_000
REPLACE_UNDO_NAME = ".replace-undo.json"


def _replace_undo_path(book_dir: str) -> str:
    return os.path.join(book_dir, HISTORY_DIR, REPLACE_UNDO_NAME)


def _substitution(match: re.Match[str], replacement: str, regex: Any) -> str:
    """What one match becomes: literal text, or with ``regex`` its groups
    expanded (``\\1`` or ``$1``, as Find in the chapter accepts)."""
    if not regex:
        return replacement
    try:
        return match.expand(re.sub(r"\$(\d)", r"\\\1", replacement))
    except (re.error, IndexError) as exc:
        raise ManuscriptError(f"That replacement is not valid: {exc}") from exc


def preview_replace_in_book(world_dir: str, book: Any, find: Any, replacement: Any, *,
                            case: Any = False, whole: Any = False, regex: Any = False,
                            chapters: Any = None) -> dict[str, Any]:
    """Every match a whole-book replace would change, with its context and
    what it would become, and the version of each chapter read. Sending
    those versions back with the accepted matches makes the replace refuse
    (409) a chapter that changed in between."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    pattern = search_pattern(find, case=case, whole=whole, regex=regex)
    replacement = str(replacement or "")
    if len(replacement) > 2_000:
        raise ManuscriptError("The replacement is longer than 2,000 characters")
    wanted = {str(item) for item in chapters} if isinstance(chapters, (list, tuple)) else None
    matches: list[dict[str, Any]] = []
    versions: dict[str, str] = {}
    total = 0
    for row in manifest["chapters"]:
        if wanted is not None and row["file"] not in wanted:
            continue
        text = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        found = False
        for hit in pattern.finditer(text):
            if hit.end() == hit.start():
                continue
            found = True
            total += 1
            if len(matches) >= REPLACE_PREVIEW_LIMIT:
                continue
            before = text[max(0, hit.start() - 60):hit.start()]
            after = text[hit.end():hit.end() + 60]
            matches.append({
                "file": row["file"], "title": row["title"], "start": hit.start(), "end": hit.end(),
                "text": hit.group(0), "replacement": _substitution(hit, replacement, regex),
                "before": re.sub(r"\s+", " ", before), "after": re.sub(r"\s+", " ", after),
            })
        if found:
            versions[row["file"]] = _version(text)
    return {"book": os.path.basename(book_dir), "total": total, "matches": matches,
            "truncated": total > len(matches), "versions": versions}


@locked_write
def replace_in_book(world_dir: str, book: Any, find: Any, replacement: Any, *,
                    case: Any = False, whole: Any = False, regex: Any = False,
                    chapters: Any = None, accept: Any = None, versions: Any = None) -> dict[str, Any]:
    """Replace across every chapter (or the chapters named), keeping history.

    The replacement is literal unless ``regex`` is set, in which case it may
    use groups. Each rewritten chapter keeps its previous text in history
    like any save, and the answer carries the new version of each so an
    open chapter can be adopted by the editor.

    ``accept`` maps a chapter to the start offsets of the matches to change
    (from the preview); the others are skipped, and a chapter it leaves out
    is not touched. ``versions`` (also from the preview) refuses the whole
    replace with a conflict when any of those chapters changed since. The
    chapters changed are remembered together so one Undo puts them all back.
    """
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    pattern = search_pattern(find, case=case, whole=whole, regex=regex)
    replacement = str(replacement or "")
    if len(replacement) > 2_000:
        raise ManuscriptError("The replacement is longer than 2,000 characters")
    wanted = None
    if isinstance(chapters, (list, tuple)):
        wanted = {str(item) for item in chapters}
    chosen = None
    if isinstance(accept, Mapping):
        chosen = {}
        for key, starts in accept.items():
            if isinstance(starts, (list, tuple)):
                chosen[str(key)] = {int(item) for item in starts if isinstance(item, int) and not isinstance(item, bool)}
        wanted = set(chosen) if wanted is None else wanted & set(chosen)
    seen = {str(key): str(value) for key, value in versions.items()} if isinstance(versions, Mapping) else {}
    # Every chapter is checked before any is written, so a refused replace
    # leaves the whole book as it was.
    texts = {}
    for row in manifest["chapters"]:
        if wanted is not None and row["file"] not in wanted:
            continue
        texts[row["file"]] = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        if row["file"] in seen and seen[row["file"]] != _version(texts[row["file"]]):
            raise ManuscriptConflict(
                f"“{row['title']}” changed since the matches were found",
                {"chapter": row["file"], "version": _version(texts[row["file"]])})
    changed = []
    undo = []
    total = 0
    for row in manifest["chapters"]:
        if row["file"] not in texts:
            continue
        path = os.path.join(book_dir, row["file"] + ".md")
        previous = texts[row["file"]]
        keep = chosen.get(row["file"]) if chosen is not None else None
        count = 0

        def swap(match: re.Match[str]) -> str:
            nonlocal count
            if match.end() == match.start() or (keep is not None and match.start() not in keep):
                return match.group(0)
            count += 1
            return _substitution(match, replacement, regex)

        try:
            text = pattern.sub(swap, previous)
        except re.error as exc:
            raise ManuscriptError(f"That replacement is not valid: {exc}") from exc
        if not count or text == previous:
            continue
        _record_history(book_dir, row["file"], previous)
        _atomic_write_text(path, text)
        row["updated_at"] = int(time.time())
        total += count
        undo.append({"file": row["file"], "previous": previous, "version": _version(text)})
        changed.append({"file": row["file"], "title": row["title"], "count": count,
                        "version": _version(text), "markdown": text, "words": count_words(text),
                        "history": _history_rows(book_dir, row)})
    if changed:
        _save_manifest(book_dir, manifest)
        os.makedirs(os.path.join(book_dir, HISTORY_DIR), exist_ok=True)
        atomic_write_json(_replace_undo_path(book_dir), {
            "find": str(find or ""), "replace": replacement, "count": total,
            "at": int(time.time()), "chapters": undo})
    return {"book": os.path.basename(book_dir), "replaced": total, "chapters": changed,
            "undo": bool(changed)}


@locked_write
def undo_replace_in_book(world_dir: str, book: Any) -> dict[str, Any]:
    """Put back every chapter the last whole-book replace changed, as one
    step. A chapter written since that replace refuses the undo (409)
    rather than losing the newer words; its history still holds both."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    path = _replace_undo_path(book_dir)
    record = read_json(path, None) if os.path.isfile(path) else None
    rows = record.get("chapters") if isinstance(record, Mapping) else None
    if not isinstance(rows, list) or not rows:
        raise ManuscriptError("There is no replace to undo")
    by_file = {row["file"]: row for row in manifest["chapters"]}
    for item in rows:
        row = by_file.get(str(item.get("file") or ""))
        if row is None:
            raise ManuscriptError("A chapter the replace changed is gone; undo it from Versions")
        current = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        if _version(current) != item.get("version"):
            raise ManuscriptConflict(
                f"“{row['title']}” changed after the replace; undo it from Versions",
                {"chapter": row["file"], "version": _version(current)})
    restored = []
    for item in rows:
        row = by_file[item["file"]]
        target = os.path.join(book_dir, row["file"] + ".md")
        _record_history(book_dir, row["file"], _read_text(target))
        text = str(item.get("previous") or "")
        _atomic_write_text(target, text)
        row["updated_at"] = int(time.time())
        restored.append({"file": row["file"], "title": row["title"], "version": _version(text),
                         "markdown": text, "words": count_words(text),
                         "history": _history_rows(book_dir, row)})
    _save_manifest(book_dir, manifest)
    os.unlink(path)
    return {"book": os.path.basename(book_dir), "restored": int(record.get("count") or 0),
            "chapters": restored}


@locked_write
def name_snapshot(world_dir: str, book: Any, chapter: Any, stamp: Any, name: Any) -> dict[str, Any]:
    """Name a history copy so it can be found again; an empty name forgets it."""
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    stamp = str(stamp or "").strip()
    if not os.path.isfile(os.path.join(book_dir, HISTORY_DIR, row["file"], stamp + ".md")):
        raise ManuscriptNotFound("History copy not found")
    snapshots = dict(row.get("snapshots") or {})
    clean = _clean_detail(name, limit=MAX_DETAIL_CHARS)
    if clean:
        snapshots[stamp] = clean
    else:
        snapshots.pop(stamp, None)
    from .storage import _normalise_snapshots
    row["snapshots"] = _normalise_snapshots(snapshots)
    _save_manifest(book_dir, manifest)
    return {"chapter": row["file"], "stamp": stamp, "name": snapshots.get(stamp, ""), "snapshots": row["snapshots"]}


@locked_write
def set_annotation(world_dir: str, book: Any, chapter: Any, note_id: Any, text: Any, *,
                   by: Any = None, resolved: Any = None, thread: Any = None,
                   role: Any = None) -> dict[str, Any]:
    """The body of one comment; an empty body removes it, replies and all,
    unless it marks a thread. `by` names who wrote it the first time it is
    saved; `resolved` (True or False) resolves or reopens the thread,
    leaving the words as they are. `thread` and `role` ("setup" or
    "payoff") mark the words as one end of a named thread
    (world/manuscript/threads.py); an empty `thread` unmarks them."""
    from .storage import THREAD_ROLES, _normalise_annotations
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    note_id = str(note_id or "").strip()
    rows = [dict(item) for item in (row.get("annotations") or []) if item["id"] != note_id]
    current = next((item for item in (row.get("annotations") or []) if item["id"] == note_id), None)
    body = str(text or "")
    kept = {**(current or {}), "id": note_id, "text": body,
            "created_at": (current or {}).get("created_at") or int(time.time())}
    if thread is not None:
        kept["thread"], kept["role"] = str(thread or "").strip(), str(role or "")
    marked = bool(str(kept.get("thread") or "").strip()) and kept.get("role") in THREAD_ROLES
    if body.strip() or marked:
        if not kept.get("by") and by:
            kept["by"] = by
        if isinstance(resolved, bool):
            kept["resolved"] = resolved
            kept["resolved_at"] = int(time.time()) if resolved else 0
        rows.append(kept)
    normalised = _normalise_annotations(rows)
    if (body.strip() or marked) and not any(item["id"] == note_id for item in normalised):
        raise ManuscriptError("Note id must be letters, digits, - or _")
    row["annotations"] = normalised
    _save_manifest(book_dir, manifest)
    return {"chapter": row["file"], "annotations": row["annotations"]}


@locked_write
def reply_to_annotation(world_dir: str, book: Any, chapter: Any, note_id: Any, text: Any = None, *,
                        by: Any = None, remove: Any = None) -> dict[str, Any]:
    """A reply added to a comment's thread, or (`remove`, its index) taken
    out of it. Replying to a resolved comment reopens it."""
    from .storage import MAX_REPLIES, _normalise_annotations
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    note_id = str(note_id or "").strip()
    rows = [dict(item) for item in (row.get("annotations") or [])]
    current = next((item for item in rows if item["id"] == note_id), None)
    if current is None:
        raise ManuscriptError("That comment is not in this chapter")
    replies = list(current.get("replies") or [])
    if remove is not None:
        try:
            del replies[int(remove)]
        except (TypeError, ValueError, IndexError) as error:
            raise ManuscriptError("That reply is not in this comment") from error
    else:
        body = str(text or "")
        if not body.strip():
            raise ManuscriptError("Write the reply first")
        if len(replies) >= MAX_REPLIES:
            raise ManuscriptError(f"A comment holds at most {MAX_REPLIES} replies")
        replies.append({"text": body, "by": by or "", "at": int(time.time())})
        current["resolved"] = False
    current["replies"] = replies
    row["annotations"] = _normalise_annotations(rows)
    _save_manifest(book_dir, manifest)
    return {"chapter": row["file"], "annotations": row["annotations"]}


@locked_write
def set_goal(world_dir: str, book: Any, daily_words: Any = None, *,
             book_words: Any = None, deadline: Any = None,
             writing_days: Any = None) -> dict[str, Any]:
    """The book's daily word target, whole-book target, finish date and
    the weekdays the author writes on.

    Only the values given change, so the Plan tab can save one field at a
    time. An empty deadline clears it.
    """
    from .storage import _DATE_RE, clean_writing_days, normalise_goals
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    goals = dict(manifest.get("goals") or {})
    for key, value in (("daily_words", daily_words), ("book_words", book_words)):
        if value is None:
            continue
        try:
            goals[key] = int(value or 0)
        except (TypeError, ValueError) as exc:
            raise ManuscriptError("A word goal must be a whole number of words") from exc
    if deadline is not None:
        if deadline and not _DATE_RE.match(str(deadline)):
            raise ManuscriptError("The finish date must be YYYY-MM-DD")
        goals["deadline"] = str(deadline or "")
    if writing_days is not None:
        days = clean_writing_days(writing_days)
        if days is None:
            raise ManuscriptError("Choose at least one day of the week to write on")
        goals["writing_days"] = days
    manifest["goals"] = normalise_goals(goals)
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def change_idea(world_dir: str, book: Any, action: str, idea: Any = None,
                text: Any = None) -> dict[str, Any]:
    """Add, rewrite or remove one of the book's loose ideas.

    Ideas are the Draft tab's inbox: a line of dialogue, a scene to write
    one day, a name to use. They live in the manifest, never in a chapter,
    so no export prints them.
    """
    from .storage import MAX_IDEA_CHARS, MAX_IDEAS, normalise_ideas
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    ideas = list(manifest.get("ideas") or [])
    words = str(text or "").strip()
    if len(words) > MAX_IDEA_CHARS:
        raise ManuscriptError(f"An idea holds at most {MAX_IDEA_CHARS:,} characters")
    if action == "add_idea":
        if not words:
            raise ManuscriptError("Write the idea first")
        if len(ideas) >= MAX_IDEAS:
            raise ManuscriptError(f"A book keeps at most {MAX_IDEAS} ideas; remove one first")
        number = max([int(row["id"][1:]) for row in ideas] + [0]) + 1
        ideas.insert(0, {"id": f"i{number}", "text": words, "created_at": int(time.time())})
    else:
        row = next((row for row in ideas if row["id"] == str(idea or "")), None)
        if row is None:
            raise ManuscriptNotFound("That idea is no longer in the book")
        if action == "delete_idea":
            ideas.remove(row)
        else:
            row["text"] = words
    manifest["ideas"] = normalise_ideas(ideas)
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def log_words(world_dir: str, book: Any, date: Any, words: Any, hours: Any = None) -> dict[str, Any]:
    """Record the words written on one calendar day (the client's local date),
    and add ``hours`` -- words written since the last record, by the hour of
    the day they were written in ({"21": 340}) -- to the book's clock."""
    from .storage import normalise_goals
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    goals = dict(manifest.get("goals") or {})
    log = dict(goals.get("log") or {})
    log[str(date or "")] = words
    goals["log"] = log
    if isinstance(hours, Mapping):
        clock = list(normalise_goals(goals)["hours"])
        for hour, added in hours.items():
            try:
                at, count = int(hour), int(added)
            except (TypeError, ValueError) as exc:
                raise ManuscriptError("Hours are 0 to 23 with a whole number of words") from exc
            if not 0 <= at <= 23 or count < 0:
                raise ManuscriptError("Hours are 0 to 23 with a whole number of words")
            clock[at] += count
        goals["hours"] = clock
    normalised = normalise_goals(goals)
    if str(date or "") not in normalised["log"]:
        raise ManuscriptError("The date must be YYYY-MM-DD and the words a whole number")
    manifest["goals"] = normalised
    _save_manifest(book_dir, manifest)
    return {"goals": normalised}


def list_book_text(world_dir: str, book: Any) -> dict[str, Any]:
    """Every chapter of a book with its text and version, in reading order.

    The Insights panel measures a whole book (or every book in the world)
    from this one answer instead of a request per chapter; the version lets
    the client keep a per-chapter cache and re-measure only what changed.
    """
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir, include_missing=True)
    chapters, skipped = [], []
    for row in manifest["chapters"]:
        path = os.path.join(book_dir, row["file"] + ".md")
        try:
            text = _read_text(path)
        except OSError:
            # A chapter whose file is missing or unreadable is left out of
            # the measure and named, so Insights can say what it skipped.
            skipped.append({"file": row["file"], "title": row["title"]})
            continue
        # Only a scene's id and point of view: enough for Insights to measure
        # the book per viewpoint, without sending every scene's notes along.
        scenes = [{"id": scene["id"], "pov": scene["pov"]} for scene in (row.get("scenes") or [])
                  if isinstance(scene, dict) and scene.get("id") and str(scene.get("pov") or "").strip()]
        chapters.append({"file": row["file"], "title": row["title"], "status": row["status"],
                         "version": _version(text), "markdown": text, "scenes": scenes})
    metadata = {"title": manifest["title"], "dialogue_quotes": manifest["style"].get("dialogue_quotes", "auto"),
                "chapters": [{key: chapter[key] for key in ("file", "title", "status", "scenes")}
                             for chapter in chapters]}
    return {"schema_version": SCHEMA_VERSION, "book": os.path.basename(book_dir),
            "title": manifest["title"], "chapters": chapters, "skipped": skipped,
            "metadata_version": _version(json.dumps(metadata, ensure_ascii=False, sort_keys=True))}


REPORT_DIR = os.path.join("renders", "manuscript")
MAX_REPORT_BYTES = 8 * 1024 * 1024
_REPORT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,60}$")


@locked_write
def save_report(world_dir: str, book: Any, report: Any) -> dict[str, Any]:
    """Write an Insights report bundle under renders/manuscript/<book>/.

    The client sends the tables it computed (JSON, one CSV per table and a
    Markdown rendering); the server only checks bounds and names and writes
    them beside the book's other exports. Nothing in the world folder or
    the manuscript itself changes.
    """
    book_dir = _book_dir(world_dir, book)
    if not isinstance(report, Mapping):
        raise ManuscriptError("The report must be an object")
    scope = str(report.get("scope") or "book").strip().lower()
    if scope not in ("chapter", "book", "series"):
        raise ManuscriptError("Report scope must be chapter, book or series")
    files = report.get("files")
    if not isinstance(files, Mapping) or not files:
        raise ManuscriptError("The report has no files")
    payload = json.dumps(report.get("data", {}), ensure_ascii=False, indent=1, sort_keys=True)
    total = len(payload.encode("utf-8"))
    cleaned: dict[str, str] = {}
    for name, text in files.items():
        name = str(name)
        if not _REPORT_NAME_RE.match(name) or not name.lower().endswith((".csv", ".md", ".txt")):
            raise ManuscriptError(f"Report file name not allowed: {name}")
        if not isinstance(text, str):
            raise ManuscriptError(f"Report file {name} must be text")
        total += len(text.encode("utf-8"))
        cleaned[name] = text
    if total > MAX_REPORT_BYTES:
        raise ManuscriptError("The report is too large to save")
    report_data = report.get("data")
    xlsx = None
    if isinstance(report_data, Mapping) and "context" in report_data:
        from .insights_xlsx import validate_sources, report_workbook
        if report_data.get("scope") != scope:
            raise ManuscriptError("The Insights report scope does not match")
        validate_sources(world_dir, book, report_data)
        xlsx = report_workbook(report_data)
    stamp = _stamp().split(".")[0]
    folder = os.path.join(world_dir, REPORT_DIR, os.path.basename(book_dir), f"insights-{scope}-{stamp}")
    # Reports saved in the same second are separate snapshots.
    suffix = 2
    while os.path.exists(folder):
        folder = os.path.join(world_dir, REPORT_DIR, os.path.basename(book_dir), f"insights-{scope}-{stamp}-{suffix}")
        suffix += 1
    root = os.path.realpath(os.path.join(world_dir, REPORT_DIR))
    if not _inside(root, os.path.realpath(folder)):
        raise ManuscriptError("Report folder is outside the world")
    os.makedirs(folder, exist_ok=True)
    _atomic_write_text(os.path.join(folder, "report.json"), payload + "\n")
    for name, text in cleaned.items():
        _atomic_write_text(os.path.join(folder, name), text)
    written = ["report.json", *sorted(cleaned)]
    # The same tables as one workbook, a sheet each, for a spreadsheet.
    tables = (report.get("data") or {}).get("tables") if isinstance(report.get("data"), Mapping) else None
    if isinstance(tables, Mapping) and tables:
        from .report_files import workbook
        data = xlsx if xlsx is not None else workbook((str(name), [list(row) for row in rows if isinstance(row, (list, tuple))])
                        for name, rows in tables.items() if isinstance(rows, (list, tuple)))
        target = os.path.join(folder, "report.xlsx")
        atomic_write_bytes(target, data, fsync=True)
        written.append("report.xlsx")
    return {"path": os.path.relpath(folder, world_dir).replace(os.sep, "/"), "files": written,
            "scope": scope, "stamp": stamp}


@locked_write
def set_scene_details(world_dir: str, book: Any, chapter: Any, scene: Any,
                      details: Mapping[str, Any]) -> dict[str, Any]:
    """Title, point of view, place, time and summary for one scene."""
    from .scenes import check_scene_time, with_scene_details, world_calendar
    if isinstance(details, Mapping) and any(details.get(key) not in (None, "") for key in ("day", "hour")):
        check_scene_time(details, world_calendar(world_dir))
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    row["scenes"] = with_scene_details(row.get("scenes"), scene, details)
    _save_manifest(book_dir, manifest)
    return _book_summary(book_dir)


@locked_write
def add_travel_days(world_dir: str, book: Any, chapter: Any, scene: Any, days: Any) -> dict[str, Any]:
    """Move one scene later by ``days`` so the journey into it fits.

    The scene must already carry a day. A day past the end of the year
    turns the year over when the scene states one. Returns the day and year
    before and after, so the panel can put them back (``set_scene``)."""
    from .. import gazetteer as gz
    from .scenes import clean_scene_id, with_scene_details
    try:
        days = int(days)
    except (TypeError, ValueError) as exc:
        raise ManuscriptError("Days must be a whole number") from exc
    if not 1 <= days <= 3650:
        raise ManuscriptError("Days must be between 1 and 3650")
    scene_id = clean_scene_id(scene)
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    current = next((item for item in row.get("scenes") or [] if item["id"] == scene_id), None)
    if current is None or current.get("day") is None:
        raise ManuscriptError("That scene has no day to move")
    world = gz._World(world_dir)
    year_days = (gz._num(((world.calendar or {}).get("year") or {}).get("days"))
                 or gz._num(world.config.get("year_length_days")) or 365.0)
    day, year = float(current["day"]) + days, current.get("year")
    if year is not None:
        while day > year_days:
            day -= year_days
            year += 1
    day = int(day) if day == int(day) else round(day, 2)
    row["scenes"] = with_scene_details(row.get("scenes"), scene_id, {"day": day, "year": year})
    _save_manifest(book_dir, manifest)
    return {"chapter": row["file"], "scene": scene_id, "days": days,
            "before": {"day": current["day"], "year": current.get("year")},
            "after": {"day": day, "year": year}}


@locked_write
def move_scene(world_dir: str, book: Any, chapter: Any, scene: Any, direction: Any, *,
               base_version: Any = None) -> dict[str, Any]:
    """Swap a scene with its neighbour by rewriting the chapter text.

    The previous text goes into history like any save, and the answer
    carries the new text and version so the editor can replace what it
    holds; a stale ``base_version`` is refused with the current text.
    """
    from .scenes import moved_scene_text
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    row = _find_chapter(manifest, chapter)
    path = os.path.join(book_dir, row["file"] + ".md")
    previous = _read_text(path)
    current_version = _version(previous)
    if base_version and str(base_version) != current_version:
        raise ManuscriptConflict(
            "This chapter changed since you opened it",
            {"markdown": previous, "version": current_version,
             "words": count_words(previous), "updated_at": row["updated_at"]})
    markdown, metadata = moved_scene_text(previous, row.get("scenes"), scene, direction)
    row["scenes"] = metadata
    if markdown != previous:
        _record_history(book_dir, row["file"], previous)
        _atomic_write_text(path, markdown)
        row["updated_at"] = int(time.time())
    _save_manifest(book_dir, manifest)
    return {
        "book": os.path.basename(book_dir), "chapter": row["file"],
        "markdown": markdown, "version": _version(markdown), "words": count_words(markdown),
        "updated_at": row["updated_at"], "scenes": _chapter_summary(book_dir, row)["scenes"],
        "history": _history_rows(book_dir, row),
    }


def place_scene(world_dir: str, book: Any, chapter: Any, scene: Any, *, to_chapter: Any = None,
                before: Any = "", versions: Any = None) -> dict[str, Any]:
    """Move a scene to stand before another scene (or at the end), in its
    own chapter or another one: the Outline's drag and drop.

    Both chapters' previous texts go into history like any save. ``versions``
    maps a chapter file to the version the client holds; a chapter that has
    changed since is refused with its current text, as a save would be.
    """
    from .scenes import placed_scene_texts
    book_dir = _book_dir(world_dir, book)
    manifest = _load_manifest(book_dir)
    source = _find_chapter(manifest, chapter)
    target = _find_chapter(manifest, to_chapter) if to_chapter not in (None, "") else source
    held = versions if isinstance(versions, Mapping) else {}
    texts = {}
    for row in (source, target):
        previous = _read_text(os.path.join(book_dir, row["file"] + ".md"))
        current_version = _version(previous)
        expected = held.get(row["file"])
        if expected and str(expected) != current_version:
            raise ManuscriptConflict(
                "This chapter changed since you opened it",
                {"markdown": previous, "version": current_version, "chapter": row["file"],
                 "words": count_words(previous), "updated_at": row["updated_at"]})
        texts[row["file"]] = previous
    if target is source:
        placed = placed_scene_texts(texts[source["file"]], source.get("scenes"), scene, before=before)
        changed = {source["file"]: (placed["source"], placed["source_meta"])}
    else:
        placed = placed_scene_texts(texts[source["file"]], source.get("scenes"), scene,
                                    texts[target["file"]], target.get("scenes"), before)
        changed = {source["file"]: (placed["source"], placed["source_meta"]),
                   target["file"]: (placed["target"], placed["target_meta"])}
    now = int(time.time())
    for row in (source, target):
        markdown, metadata = changed[row["file"]]
        row["scenes"] = metadata
        if markdown != texts[row["file"]]:
            _record_history(book_dir, row["file"], texts[row["file"]])
            _atomic_write_text(os.path.join(book_dir, row["file"] + ".md"), markdown)
            row["updated_at"] = now
    _save_manifest(book_dir, manifest)
    chapters = []
    for row in ([source] if target is source else [source, target]):
        markdown = changed[row["file"]][0]
        chapters.append({
            "chapter": row["file"], "markdown": markdown, "version": _version(markdown),
            "words": count_words(markdown), "updated_at": row["updated_at"],
            "scenes": _chapter_summary(book_dir, row)["scenes"], "history": _history_rows(book_dir, row)})
    return {"book": os.path.basename(book_dir), "scene": placed["scene"], "to_chapter": target["file"],
            "chapters": chapters}


def _check_follows(book_dir: str, follows: str) -> None:
    """A book may follow another book of the world, never itself or a book
    that already comes after it in the series."""
    from .planning import MAX_SERIES_BOOKS
    from .storage import sibling_manifest
    own = os.path.basename(book_dir)
    if follows == own:
        raise ManuscriptError("A book cannot follow itself in a series")
    current, seen = follows, set()
    while current and current not in seen and len(seen) < MAX_SERIES_BOOKS:
        seen.add(current)
        earlier = sibling_manifest(book_dir, current)
        if earlier is None:
            if current == follows:
                raise ManuscriptError("Choose one of this world's books for the series")
            return
        current = str(earlier.get("series_follows") or "")
        if current == own:
            raise ManuscriptError("That book already follows this one in the series")


@locked_write
def update_manuscript(world_dir: str, command: Mapping[str, Any]) -> dict[str, Any]:
    """Apply one authored command and return the whole manuscript listing."""
    action = str(command.get("action") or "").strip()
    book = command.get("book")
    chapter = command.get("chapter")
    result: dict[str, Any] = {}
    expected_checks = command.get("checks_fingerprint")
    checks_inputs = None
    if action in ("accept_finding", "restore_finding", "add_travel_days") and expected_checks:
        from .check_coverage import input_fingerprint
        if input_fingerprint(world_dir, book) != expected_checks:
            raise ManuscriptConflict("Checks are out of date. Run checks again before changing a finding.", {})
        checks_inputs = input_fingerprint(world_dir, book, ignore_accepted=True)
    if action == 'start_scene':
        from .handoff import start_scene
        result = {'handoff': start_scene(world_dir, command)}
    elif action == "create_book":
        result = {"book": create_book(world_dir, command.get("title"), command.get("page_size"))}
    elif action == "rename_book":
        result = {"book": rename_book(world_dir, book, command.get("title"))}
    elif action == "delete_book":
        result = delete_book(world_dir, book)
    elif action == "create_chapter":
        result = {"book": create_chapter(
            world_dir, book, command.get("title"), after=command.get("after"),
            markdown=str(command.get("markdown") or ""))}
    elif action == "add_structure":
        from .structures import structure_chapters
        taken = {row["file"].casefold() for row in _load_manifest(_book_dir(world_dir, book))["chapters"]}
        result = {"book": create_chapters(
            world_dir, book, structure_chapters(command.get("structure"), taken))}
    elif action == "rename_chapter":
        result = {"book": rename_chapter(world_dir, book, chapter, command.get("title"))}
    elif action == "set_status":
        result = {"book": set_chapter_status(world_dir, book, chapter, command.get("status"))}
    elif action == "set_target":
        result = {"book": set_chapter_target(
            world_dir, book, chapter, command.get("target_words"))}
    elif action == "set_details":
        result = {"book": set_chapter_details(
            world_dir, book, chapter, command.get("details") or {})}
    elif action == "duplicate_chapter":
        result = {"book": duplicate_chapter(
            world_dir, book, chapter, command.get("title"))}
    elif action == "reorder":
        result = {"book": reorder_chapters(world_dir, book, command.get("order"))}
    elif action == "set_showcase":
        set_book_showcase(world_dir, book, command.get("kind"))
    elif action == "set_style":
        result = {"book": set_book_style(world_dir, book, command.get("style") or {})}
    elif action == "delete_chapter":
        result = {"book": delete_chapter(world_dir, book, chapter)}
    elif action == "restore_trash":
        result = restore_trash(world_dir, command.get("item"))
    elif action == "purge_trash":
        result = purge_trash(world_dir, command.get("item"))
    elif action == "set_scene":
        result = {"book": set_scene_details(
            world_dir, book, chapter, command.get("scene"), command.get("details") or {})}
    elif action == "move_scene":
        result = {"moved": move_scene(
            world_dir, book, chapter, command.get("scene"), command.get("direction"),
            base_version=command.get("base_version"))}
    elif action in ("save_export_preset", "delete_export_preset"):
        from .presets import delete_preset, save_preset
        book_dir = _book_dir(world_dir, book)
        manifest = _load_manifest(book_dir)
        if action == "save_export_preset":
            result = {"preset": save_preset(manifest, command.get("name"), command.get("format"))}
        else:
            delete_preset(manifest, command.get("preset"))
        _save_manifest(book_dir, manifest)
        result["book"] = _book_summary(book_dir)
    elif action == "set_planning":
        from .planning import set_planning
        book_dir = _book_dir(world_dir, book)
        manifest = _load_manifest(book_dir)
        planning = command.get("planning")
        if isinstance(planning, Mapping) and planning.get("series_follows"):
            _check_follows(book_dir, str(planning["series_follows"]))
        set_planning(manifest, planning)
        _save_manifest(book_dir, manifest)
        result = {"book": _book_summary(book_dir)}
    elif action == "place_scene":
        result = {"placed": place_scene(
            world_dir, book, chapter, command.get("scene"), to_chapter=command.get("to_chapter"),
            before=command.get("before"), versions=command.get("versions"))}
    elif action == "replace_book":
        result = {"replaced": replace_in_book(
            world_dir, book, command.get("find"), command.get("replace"),
            case=command.get("case"), whole=command.get("whole"), regex=command.get("regex"),
            chapters=command.get("chapters"), accept=command.get("accept"),
            versions=command.get("versions"))}
    elif action == "preview_replace_book":
        result = {"preview": preview_replace_in_book(
            world_dir, book, command.get("find"), command.get("replace"),
            case=command.get("case"), whole=command.get("whole"), regex=command.get("regex"),
            chapters=command.get("chapters"))}
    elif action == "undo_replace_book":
        result = {"undone": undo_replace_in_book(world_dir, book)}
    elif action == "name_snapshot":
        result = {"snapshot": name_snapshot(world_dir, book, chapter, command.get("stamp"), command.get("name"))}
    elif action == "set_note":
        result = {"notes": set_annotation(world_dir, book, chapter, command.get("note"), command.get("text"),
                                          by=command.get("by"), resolved=command.get("resolved"),
                                          thread=command.get("thread"), role=command.get("role"))}
    elif action == "reply_note":
        result = {"notes": reply_to_annotation(world_dir, book, chapter, command.get("note"), command.get("text"),
                                               by=command.get("by"), remove=command.get("remove"))}
    elif action in ("add_research", "rename_research", "set_clipping", "delete_research"):
        from . import research
        if action == "add_research":
            result = {"research": research.add_research(
                world_dir, book, command.get("title"), name=command.get("name"),
                data=command.get("data"), text=command.get("text"))}
        elif action == "rename_research":
            result = {"research": research.rename_research(world_dir, book, command.get("file"), command.get("title"))}
        elif action == "set_clipping":
            result = {"research": research.set_clipping(world_dir, book, command.get("file"), command.get("text"))}
        else:
            result = {"research": research.delete_research(world_dir, book, command.get("file"))}
    elif action == "set_goal":
        result = {"book": set_goal(
            world_dir, book, command.get("daily_words"),
            book_words=command.get("book_words"), deadline=command.get("deadline"),
            writing_days=command.get("writing_days"))}
    elif action in ("add_idea", "set_idea", "delete_idea"):
        result = {"book": change_idea(world_dir, book, action, command.get("idea"), command.get("text"))}
    elif action == "log_words":
        result = log_words(world_dir, book, command.get("date"), command.get("words"), command.get("hours"))
    elif action == "create_character":
        from .characters import create_character
        result = {"character": create_character(
            world_dir, command.get("name"), command.get("fields") or {}, command.get("summary") or "")}
    elif action == "save_report":
        result["report"] = save_report(world_dir, command.get("book"), command.get("report"))
    elif action == "keep_darling":
        from .drafting import keep_darling
        result = keep_darling(world_dir, book, chapter, command.get("markdown"),
                              command.get("excerpt"), command.get("base_version"))
    elif action == "read_darling":
        from .drafting import read_darling
        result = {"darling": read_darling(world_dir, book, command.get("darling"))}
    elif action == "restore_darling":
        from .drafting import restore_darling
        result = restore_darling(world_dir, book, command.get("darling"), chapter,
                                 command.get("base_version"), command.get("markdown"), command.get("anchor_map"))
    elif action == "save_chapter":
        result = {"saved": save_chapter(
            world_dir, book, chapter, command.get("markdown"),
            base_version=command.get("base_version"), clear=command.get("clear") is True)}
    elif action == "add_travel_days":
        result = {"travel_days": add_travel_days(
            world_dir, book, chapter, command.get("scene"), command.get("days"))}
    elif action == "accept_finding":
        # A finding the author has decided stays out of Checks (canon.py).
        from .canon import accept_finding
        result = {"accepted": accept_finding(world_dir, book, command.get("finding") or {})}
    elif action == "restore_finding":
        from .canon import restore_finding
        result = {"restored": restore_finding(world_dir, book, command.get("id"))}
    elif action == "impact_review":
        # Where the books still use a name the world has changed (impact.py).
        from .impact import review
        result = {"impact": review(world_dir)}
    elif action == "rename_review":
        # Every occurrence of every changed name, in every book (rename_batch.py).
        from . import rename_batch
        result = {"review": rename_batch.review(world_dir)}
    elif action == "rename_apply":
        from . import rename_batch
        result = {"renamed": rename_batch.apply(world_dir, command.get("accept"), command.get("versions"))}
    elif action == "rename_undo":
        from . import rename_batch
        result = {"undone": rename_batch.undo(world_dir)}
    elif action == "figures_review":
        # Embedded maps older than the world, drawn again from their recipes (figure_refresh.py).
        from . import figure_refresh
        result = {"figures": figure_refresh.review(world_dir)}
    elif action == "figures_refresh":
        from . import figure_refresh
        result = {"refreshed": figure_refresh.refresh(world_dir, command.get("paths"))}
    elif action == "figures_undo":
        from . import figure_refresh
        result = {"undone": figure_refresh.undo_refresh(world_dir)}
    else:
        raise ManuscriptError("Unknown manuscript action")
    if checks_inputs is not None and action in ('accept_finding', 'restore_finding'):
        from .check_coverage import input_fingerprint
        result["checks_fresh"] = checks_inputs == input_fingerprint(world_dir, book, ignore_accepted=True)
        result["checks_fingerprint"] = input_fingerprint(world_dir, book)
    return {**result, "manuscript": list_manuscript(world_dir)}
