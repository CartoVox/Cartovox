"""Pictures and files attached to a page of lore written in CartoVox.

An imported page keeps the files it came with and those attached to it
since (world/lore_import.py). A page written in the app had none: no map of
the old campaign, no portrait, no PDF of the house rules. Its files now live
in the vault itself, ``codex/Lore attachments/<page>/``, so they travel with
the Obsidian vault and the world's backup; the folder is the record, and its
revision (every file's name, size and stamp) makes a stale attach or take-off a
Conflict, as every lore save is.

The checks are the import's: an image must be the image its name says, any
other file one of the kinds it accepts, each at most 8 MiB.
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List

from .lore_import import (ATTACHMENT_SIGNATURES, MAX_ATTACHMENT_BYTES, Conflict, _attachment_name_error,
                          attachment_kind, safe_folder)
from .windows_safe import atomic_write_bytes
from .map_documents import synchronized

FOLDER = "codex/Lore attachments"
#: What one page may keep in all.
MAX_PAGE_BYTES = 32 * 1024 * 1024
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,119}")


def _folder(world_dir: str, slug: Any) -> Path:
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or ".." in slug:
        raise ValueError("Choose a page of your lore to attach files to")
    return safe_folder(world_dir, f"{FOLDER}/{slug}")


def listing(world_dir: str, slug: str) -> Dict[str, Any]:
    """The page's files, A to Z, and the revision a change must name."""
    folder = _folder(world_dir, slug)
    rows: List[Dict[str, Any]] = []
    marks = []
    if folder.is_dir():
        for path in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
            if not path.is_file() or path.is_symlink() or path.name.startswith("."):
                continue
            # Read on every catalog: the files' stat, never their bytes.
            stat = path.stat()
            rows.append({"name": path.name, "bytes": stat.st_size, "path": f"{FOLDER}/{slug}/{path.name}",
                         "kind": "image" if path.suffix.lower() in ATTACHMENT_SIGNATURES else "file"})
            marks.append((path.name, stat.st_size, stat.st_mtime_ns, stat.st_ino))
    revision = hashlib.sha256(repr(marks).encode("utf-8")).hexdigest()[:16]
    return {"files": rows, "revision": revision}


def _written(world_dir: str, slug: str) -> None:
    from .lore_override import get_lore_overrides
    if not str((get_lore_overrides(world_dir).get("notes") or {}).get(slug) or "").strip():
        raise ValueError("That page of your lore is no longer written")


@synchronized
def change(world_dir: str, slug: Any, revision: Any, *, operation: str = "attach",
           name: Any = None, data: Any = None) -> Dict[str, Any]:
    """Attach a file to a written page, or take one off it."""
    folder = _folder(world_dir, slug)
    if listing(world_dir, slug)["revision"] != revision:
        raise Conflict("This page's files changed elsewhere; reopen Your lore before changing them")
    problem = _attachment_name_error(name)
    if problem:
        raise ValueError(problem)
    if operation == "detach":
        path = folder / name
        if not path.is_file():
            raise ValueError(f"{name} is not attached to this page")
        path.unlink()
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        return listing(world_dir, slug)
    if operation != "attach":
        raise ValueError("Unknown attachment operation")
    _written(world_dir, slug)
    if not isinstance(data, str) or len(data) > 4 * ((MAX_ATTACHMENT_BYTES + 2) // 3) + 64:
        raise ValueError(f"{name}: an attachment is at most 8 MiB")
    try:
        raw = base64.b64decode(data.split(",", 1)[-1] if data.startswith("data:") else data, validate=True)
    except ValueError as error:
        raise ValueError(f"{name}: not valid file data") from error
    if not raw:
        raise ValueError(f"{name}: the file is empty")
    attachment_kind(name, raw)
    if len(raw) > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"{name}: an attachment is at most 8 MiB")
    # The same file again is the same attachment; another of the same name
    # is kept beside it under a numbered name.
    stem, extension = Path(name).stem, Path(name).suffix
    candidate, number = name, 2
    while (folder / candidate).exists() and (folder / candidate).read_bytes() != raw:
        candidate, number = f"{stem} ({number}){extension}", number + 1
    if not (folder / candidate).exists():
        held = sum(path.stat().st_size for path in folder.iterdir()) if folder.is_dir() else 0
        if held + len(raw) > MAX_PAGE_BYTES:
            raise ValueError("A page keeps at most 32 MiB of attachments")
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(folder / candidate, raw)
    return dict(listing(world_dir, slug), attached=candidate)
