"""A book's research shelf: pictures, PDFs and text clippings kept beside it.

Scrivener's binder keeps a Research folder beside the Draft; this is that
folder. Each item is a file under ``codex/novels/<Book>/research/`` named
for its title -- a picture (PNG, JPEG, GIF, WebP), a PDF, or a clipping of
text kept as Markdown -- so the folder is the list: nothing else records
it, a backup carries it as the author's, and a ``[[Title]]`` link reaches
it as it reaches any vault page (world/manuscript/links.py). Files are
checked by their own signature, with the size caps lore attachments use
(world/lore_import.py). Nothing on the shelf is a chapter: the book's
listing adopts only Markdown at its top level, and an export reads a
picture only when a chapter opens under it (a heading or Part picture).
"""
from __future__ import annotations

import base64
import os
import time
from typing import Any

from ..lore_import import ATTACHMENT_SIGNATURES, MAX_ATTACHMENT_BYTES
from ..windows_safe import rename_path, replace_file, windows_safe_name
from .base import ManuscriptError, ManuscriptNotFound
from .storage import (_atomic_write_text, _book_dir, _inside, _load_manifest, _save_manifest, clean_title,
                      locked_write)

RESEARCH_DIR = "research"
#: The kinds a shelf holds, by extension.
PDF_SIGNATURE = b"%PDF-"
CLIPPING = ".md"
#: The most items, bytes per file and bytes in all a book's shelf keeps.
MAX_RESEARCH_ITEMS = 200
MAX_RESEARCH_BYTES = 256 * 1024 * 1024
MAX_CLIPPING_CHARS = 100_000


def _kind(extension: str) -> str:
    extension = extension.lower()
    if extension in ATTACHMENT_SIGNATURES:
        return "image"
    if extension == ".pdf":
        return "pdf"
    return "text" if extension == CLIPPING else ""


def _shelf(book_dir: str) -> str:
    return os.path.join(book_dir, RESEARCH_DIR)


def list_research(book_dir: str) -> list[dict[str, Any]]:
    """The shelf's items by title: kind, file, world-relative path, size."""
    folder = _shelf(book_dir)
    rows: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(folder), key=str.casefold)
    except OSError:
        return rows
    book = os.path.basename(book_dir)
    for name in names:
        stem, extension = os.path.splitext(name)
        kind = _kind(extension)
        path = os.path.join(folder, name)
        if not kind or name.startswith(".") or not os.path.isfile(path) or os.path.islink(path):
            continue
        info = os.stat(path)
        rows.append({"title": stem, "kind": kind, "file": name,
                     "path": f"codex/novels/{book}/{RESEARCH_DIR}/{name}",
                     "bytes": info.st_size, "updated_at": int(info.st_mtime)})
    rows.sort(key=lambda row: (row["title"].casefold(), row["file"]))
    return rows


def _item_path(book_dir: str, file: Any) -> str:
    name = os.path.basename(str(file or ""))
    path = os.path.join(_shelf(book_dir), name)
    if not name or not _kind(os.path.splitext(name)[1]) or not _inside(book_dir, path) or not os.path.isfile(path):
        raise ManuscriptNotFound("That research item is not on this book's shelf")
    return path


def _free_name(book_dir: str, title: str, extension: str, keep: str = "") -> str:
    """``title`` + ``extension``, or ``title 2`` …, no other item's name."""
    taken = {row["title"].casefold() for row in list_research(book_dir) if row["file"] != keep}
    title = windows_safe_name(title)
    name, number = title, 2
    while name.casefold() in taken:
        marker = f" {number}"
        name = title[:max(1, 120 - len(marker))].rstrip() + marker
        number += 1
    return name + extension


def _clipping(text: Any) -> str:
    body = str(text or "").replace("\r\n", "\n").strip()
    if not body:
        raise ManuscriptError("Write or paste the clipping first")
    if len(body) > MAX_CLIPPING_CHARS:
        raise ManuscriptError(f"A clipping is at most {MAX_CLIPPING_CHARS:,} characters")
    return body + "\n"


def _file_bytes(name: Any, data: Any) -> tuple[bytes, str]:
    """A picture's or a PDF's bytes, checked against what its name says."""
    extension = os.path.splitext(str(name or ""))[1].lower()
    kind = _kind(extension)
    if kind not in ("image", "pdf"):
        raise ManuscriptError("Add a picture (PNG, JPEG, GIF, WebP), a PDF or a text clipping")
    if not isinstance(data, str) or len(data) > 4 * ((MAX_ATTACHMENT_BYTES + 2) // 3) + 4:
        raise ManuscriptError("A research file is at most 8 MiB")
    try:
        raw = base64.b64decode(data.split(",", 1)[-1], validate=True)
    except ValueError as error:
        raise ManuscriptError("The file could not be read") from error
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise ManuscriptError("A research file is at most 8 MiB")
    signatures = ATTACHMENT_SIGNATURES[extension] if kind == "image" else (PDF_SIGNATURE,)
    if not raw.startswith(signatures):
        raise ManuscriptError("The file is not the picture or PDF its name says")
    return raw, ".jpg" if extension == ".jpeg" else extension


@locked_write
def add_research(world_dir: str, book: Any, title: Any = None, *, name: Any = None,
                 data: Any = None, text: Any = None) -> dict[str, Any]:
    """Put a picture or PDF (``name`` and base64 ``data``) or a clipping of
    ``text`` on the book's shelf, under ``title`` (the file's own name
    without its extension when none is given)."""
    book_dir = _book_dir(world_dir, book)
    shelf = list_research(book_dir)
    if len(shelf) >= MAX_RESEARCH_ITEMS:
        raise ManuscriptError(f"A book's research shelf holds at most {MAX_RESEARCH_ITEMS} items")
    if text is not None and data is None:
        body = _clipping(text).encode("utf-8")
        extension = CLIPPING
    else:
        body, extension = _file_bytes(name, data)
    if sum(row["bytes"] for row in shelf) + len(body) > MAX_RESEARCH_BYTES:
        raise ManuscriptError("A book's research shelf holds at most 256 MiB")
    fallback = os.path.splitext(os.path.basename(str(name or "")))[0] or "Clipping"
    stem = clean_title(title or fallback, what="Research title")
    os.makedirs(_shelf(book_dir), exist_ok=True)
    target = os.path.join(_shelf(book_dir), _free_name(book_dir, stem, extension))
    if not _inside(book_dir, target):
        raise ManuscriptError("Research path is outside the book")
    if extension == CLIPPING:
        _atomic_write_text(target, body.decode("utf-8"))
    else:
        partial = target + ".part"
        with open(partial, "wb") as handle:
            handle.write(body)
        replace_file(partial, target)
    return next(row for row in list_research(book_dir) if row["file"] == os.path.basename(target))


@locked_write
def rename_research(world_dir: str, book: Any, file: Any, title: Any) -> dict[str, Any]:
    """The item under a new title; its kind and contents stay."""
    book_dir = _book_dir(world_dir, book)
    path = _item_path(book_dir, file)
    extension = os.path.splitext(path)[1]
    stem = clean_title(title, what="Research title")
    target = os.path.join(_shelf(book_dir), _free_name(book_dir, stem, extension, keep=os.path.basename(path)))
    if target != path:
        rename_path(path, target)
        # A heading picture names its shelf file, so it follows the rename.
        _repoint_pictures(book_dir, os.path.basename(path), os.path.basename(target))
    return next(row for row in list_research(book_dir) if row["file"] == os.path.basename(target))


def _repoint_pictures(book_dir: str, old: str, new: str) -> list[dict[str, str]]:
    """Every chapter heading picture and Part picture that was shelf file
    ``old``, now ``new`` ("" takes it off): the chapters it touched, each
    with ``which`` picture ("heading" or "part")."""
    before, after = f"{RESEARCH_DIR}/{old}", f"{RESEARCH_DIR}/{new}" if new else ""
    manifest = _load_manifest(book_dir, include_missing=True)
    touched: list[dict[str, str]] = []
    for row in manifest["chapters"]:
        for key, which in (("heading_image", "heading"), ("part_image", "part")):
            if row.get(key) == before:
                row[key] = after
                touched.append({"chapter": row["file"], "title": row["title"], "which": which})
    if touched:
        _save_manifest(book_dir, manifest)
    return touched


@locked_write
def set_clipping(world_dir: str, book: Any, file: Any, text: Any) -> dict[str, Any]:
    """A clipping's text, written again."""
    book_dir = _book_dir(world_dir, book)
    path = _item_path(book_dir, file)
    if _kind(os.path.splitext(path)[1]) != "text":
        raise ManuscriptError("Only a text clipping can be edited")
    _atomic_write_text(path, _clipping(text))
    return next(row for row in list_research(book_dir) if row["file"] == os.path.basename(path))


@locked_write
def delete_research(world_dir: str, book: Any, file: Any) -> dict[str, Any]:
    """The item taken off the shelf and its file removed. A chapter that
    opened under it as a heading or Part picture loses that picture; the
    reply lists those chapters (``lost_pictures``) so the author is told."""
    book_dir = _book_dir(world_dir, book)
    path = _item_path(book_dir, file)
    os.remove(path)
    lost = _repoint_pictures(book_dir, os.path.basename(path), "")
    return {"file": os.path.basename(path), "removed_at": int(time.time()), "lost_pictures": lost}


def shelve_research(world_dir: str, book: Any, items: list[dict[str, Any]]) -> dict[str, int]:
    """Imported research (a Scrivener project's Research folder) put on the
    shelf one item at a time; one that cannot be kept is counted, not fatal."""
    added = skipped = 0
    for item in items:
        try:
            add_research(world_dir, book, item.get("title"), name=item.get("name"),
                         data=item.get("data"), text=item.get("text"))
            added += 1
        except (ManuscriptError, OSError):
            skipped += 1
    return {"added": added, "skipped": skipped}
