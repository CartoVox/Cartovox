"""A folder on disk kept in two-way sync with the world's Compendium.

The Compendium is ``codex/``: the author's own pages anywhere in it, and the
pages CartoVox draws under ``codex/_generated`` on every build. A live vault
is a folder the author linked (their Obsidian vault, or any folder) holding a
copy of it, compared each time the app asks (it polls every few seconds while
the world is open):

* a page changed only in CartoVox is written to the folder;
* an author page changed only in the folder is written to the Compendium,
  byte for byte, and a new Markdown page or image there becomes theirs;
* a page changed on both sides since the last sync is a conflict: neither
  side is touched until the author chooses CartoVox's, the folder's, or both
  (the folder's then kept as a new page), and the text set aside is kept in
  the world's ``.live-vault/kept`` folder, so nothing is lost;
* a page deleted in the folder stays in the Compendium until the author
  confirms the delete in the app (it then goes to the Compendium's trash);
  a page CartoVox took away is moved into the folder's
  ``.cartovox/trash``, never deleted;
* CartoVox's own pages are read-only: in the folder they carry
  ``cartovox-readonly: true`` in their properties, and an edit to one is
  refused and listed, and the folder's copy left as the author wrote it until
  they put CartoVox's back. Imported lore and chapters have saves of their
  own (with their history) and are read-only here too.

What was in sync is a SHA-256 of each file as it last stood on both sides,
kept in ``live-vault.json`` in the world folder, never in the vault. Nothing
is written outside the linked folder: a path climbing out of it, or through a
symbolic link, is refused, and links in the folder are never followed. Files
the folder holds that are not pages or images (``.obsidian``, canvases) are
left alone. Unlinking forgets the link and leaves every file where it is.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from .manifest import atomic_write_json
from .windows_safe import atomic_write_bytes, windows_safe_name

STATE = "live-vault.json"
KEPT = ".live-vault"
VERSION = 1
#: The marker a CartoVox page carries in the folder.
READONLY = "cartovox-readonly"
#: The folder's own state: where pages CartoVox took away are moved.
VAULT_STATE = ".cartovox"
GENERATED = "_generated"
#: CartoVox's folders: pages there are its own, kept by their own saves.
OWN_FOLDERS = (GENERATED, "Imported lore", "novels")
PAGE = ".md"
IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
MAX_FILES = 5000
MAX_PAGE_BYTES = 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
#: A file the folder's editor wrote this recently may be half written; it is
#: read on the next poll.
SETTLE_SECONDS = 1.5
#: Conflicts, refusals and pending deletes kept in the state at most.
MAX_LISTED = 500


class Unsafe(ValueError):
    """A path or folder the live vault will not touch."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _codex(world_dir: str) -> str:
    return os.path.join(world_dir, "codex")


def clean_relative(relative: str) -> str:
    """A vault path as ``a/b.md``, or ``Unsafe`` for one that could leave its folder."""
    if not isinstance(relative, str) or not relative or "\x00" in relative or "\\" in relative:
        raise Unsafe("Not a page path")
    if relative.startswith("/") or (len(relative) > 1 and relative[1] == ":"):
        raise Unsafe("A page path cannot be absolute")
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise Unsafe("A page path cannot climb out of its folder")
    return _nfc(relative)


def inside(root: str, relative: str) -> str:
    """The file ``relative`` names under ``root``, refused if any part of the
    way is a symbolic link or it would land outside ``root``."""
    relative = clean_relative(relative)
    base = os.path.realpath(root)
    current = base
    for part in relative.split("/"):
        current = os.path.join(current, part)
        try:
            mode = os.lstat(current).st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise Unsafe(f"{relative}: goes through a symbolic link")
    target = os.path.normpath(current)
    if os.path.commonpath([base, target]) != base:
        raise Unsafe(f"{relative}: outside the folder")
    return target


def _kind(relative: str) -> Optional[str]:
    """``page``, ``image``, or None for a file the live vault leaves alone."""
    parts = relative.split("/")
    if any(part.startswith(".") for part in parts):
        return None
    extension = os.path.splitext(parts[-1])[1].lower()
    if extension == PAGE:
        return "page"
    if extension in IMAGES:
        return "image"
    return None


def owner(relative: str) -> str:
    """``author`` for a page or image the author may change from the folder;
    otherwise the CartoVox folder that keeps it."""
    top = relative.split("/", 1)[0]
    if "/" in relative and top in OWN_FOLDERS:
        return {"_generated": "generated", "Imported lore": "imported"}.get(top, "chapter")
    return "author"


def _limit(kind: str) -> int:
    return MAX_PAGE_BYTES if kind == "page" else MAX_IMAGE_BYTES


def _walk(root: str) -> Tuple[Dict[str, str], List[str]]:
    """Every page and image under ``root``: vault path -> file. Links and dot
    folders are skipped, as are files past the size limits (listed)."""
    found, skipped = {}, []
    base = os.path.realpath(root)
    for folder, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".")
                         and not os.path.islink(os.path.join(folder, name)))
        for name in sorted(files):
            full = os.path.join(folder, name)
            relative = _nfc(os.path.relpath(full, base).replace(os.sep, "/"))
            kind = _kind(relative)
            if kind is None:
                continue
            try:
                info = os.lstat(full)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            if info.st_size > _limit(kind):
                skipped.append(relative)
                continue
            found[relative] = full
            if len(found) > MAX_FILES:
                raise Unsafe(f"More than {MAX_FILES} pages and images in {root}")
    return found, skipped


# ---------------------------------------------------------------------------
# The folder copy of a CartoVox page
# ---------------------------------------------------------------------------

def outward(relative: str, data: bytes) -> bytes:
    """A Compendium file as the folder holds it: a CartoVox page carries its
    read-only mark in its properties; everything else is the same bytes."""
    if owner(relative) == "author" or _kind(relative) != "page":
        return data
    text = data.decode("utf-8", errors="surrogateescape")
    newline = "\r\n" if "\r\n" in text.split("\n", 1)[0] + "\n" else "\n"
    first = text.split("\n", 1)[0].lstrip("﻿").rstrip("\r")
    if first == "---" and "\n" in text:
        head, rest = text.split("\n", 1)
        if not rest.startswith(f"{READONLY}:"):
            text = f"{head}\n{READONLY}: true{newline}{rest}"
    else:
        text = f"---{newline}{READONLY}: true{newline}---{newline}{text}"
    return text.encode("utf-8", errors="surrogateescape")


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _state_path(world_dir: str) -> str:
    return os.path.join(world_dir, STATE)


def _own_ids(world_dir: str) -> set:
    from .vault_sync import _own_ids as ids
    return ids(world_dir)


def load_state(world_dir: str) -> Optional[dict]:
    """The link, or None. A copied world does not inherit its original's link:
    two worlds writing one folder would overwrite each other."""
    try:
        with open(_state_path(world_dir), encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("version") != VERSION \
            or not isinstance(state.get("folder"), str) or not isinstance(state.get("files"), dict):
        return None
    if state.get("world") not in _own_ids(world_dir):
        return None
    for key in ("conflicts", "refused", "deletes"):
        if not isinstance(state.get(key), dict):
            state[key] = {}
    return state


def _save(world_dir: str, state: dict) -> None:
    for key in ("conflicts", "refused", "deletes"):
        listed = state[key]
        while len(listed) > MAX_LISTED:
            listed.pop(next(iter(listed)))
    atomic_write_json(_state_path(world_dir), state)


def check_folder(world_dir: str, folder: Any) -> str:
    """``folder`` as an absolute real path the live vault may write, or ``Unsafe``."""
    if not isinstance(folder, str) or not folder.strip() or "\x00" in folder:
        raise Unsafe("Choose a folder")
    folder = os.path.expanduser(folder.strip())
    if not os.path.isabs(folder):
        raise Unsafe("Give the folder's full path")
    if os.path.islink(folder):
        raise Unsafe("Choose the folder itself, not a link to it")
    if not os.path.isdir(folder):
        raise Unsafe("That folder does not exist")
    real = os.path.realpath(folder)
    home = os.path.realpath(os.path.expanduser("~"))
    if real in (os.path.realpath(os.sep), home) or os.path.dirname(real) == real:
        raise Unsafe("Choose a folder of its own, not a whole drive or your home folder")
    from .paths import data_root
    guarded = [os.path.realpath(world_dir), os.path.realpath(str(data_root()))]
    for other in guarded:
        if os.path.commonpath([real, other]) in (real, other):
            raise Unsafe("Choose a folder outside CartoVox's own data")
    return real


# ---------------------------------------------------------------------------
# Link, unlink, status
# ---------------------------------------------------------------------------

def link(world_dir: str, folder: Any) -> dict:
    """Link ``folder`` and sync it once. An empty folder receives the
    Compendium; pages already there are compared, and a differing author
    page on both sides is a conflict, never an overwrite."""
    real = check_folder(world_dir, folder)
    state = {"version": VERSION, "world": os.path.basename(os.path.realpath(world_dir)),
             "folder": real, "linked_at": _now(), "last_sync": None, "files": {},
             "conflicts": {}, "refused": {}, "deletes": {}}
    _save(world_dir, state)
    return sync(world_dir)


def unlink(world_dir: str) -> dict:
    """Forget the link; every file in the folder stays."""
    try:
        os.remove(_state_path(world_dir))
    except FileNotFoundError:
        pass
    return status(world_dir)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def status(world_dir: str) -> dict:
    state = load_state(world_dir)
    if state is None:
        return {"linked": False}
    return {"linked": True, "folder": state["folder"], "linked_at": state.get("linked_at"),
            "last_sync": state.get("last_sync"), "reachable": os.path.isdir(state["folder"]),
            "pages": len(state["files"]),
            "conflicts": [{"page": page, **row} for page, row in sorted(state["conflicts"].items())],
            "refused": [{"page": page, **row} for page, row in sorted(state["refused"].items())],
            "deletes": [{"page": page, **row} for page, row in sorted(state["deletes"].items())],
            "skipped": state.get("skipped") or [], "last": state.get("last") or {}}


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def _read(path: Optional[str]) -> Optional[bytes]:
    if path is None:
        return None
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


#: Digests of files read before: path -> ((size, mtime_ns, inode), outward digest).
_DIGESTS: Dict[Tuple[str, str], Tuple[tuple, str]] = {}


def _digest(path: Optional[str], relative: str, compendium: bool) -> Optional[str]:
    """The SHA-256 of a file as the folder holds it: a Compendium file
    through ``outward``, a folder file as it is. Read again only when its
    size, time or inode moved."""
    if path is None:
        return None
    try:
        info = os.lstat(path)
    except OSError:
        return None
    stamp = (info.st_size, info.st_mtime_ns, info.st_ino)
    key = (path, relative if compendium else "")
    held = _DIGESTS.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    data = _read(path)
    if data is None:
        return None
    digest = _sha(outward(relative, data) if compendium else data)
    _DIGESTS[key] = (stamp, digest)
    while len(_DIGESTS) > 4 * MAX_FILES:
        _DIGESTS.pop(next(iter(_DIGESTS)))
    return digest


def _settled(path: str, now: float) -> bool:
    try:
        return now - os.lstat(path).st_mtime >= SETTLE_SECONDS
    except OSError:
        return True


def _keep(world_dir: str, relative: str, data: bytes, why: str) -> str:
    """Set aside text a choice replaced, under the world's ``.live-vault/kept``."""
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    target = inside(os.path.join(world_dir, KEPT, "kept", f"{stamp}-{why}"), relative)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    atomic_write_bytes(target, data)
    return os.path.relpath(target, world_dir).replace(os.sep, "/")


def _write(root: str, relative: str, data: bytes) -> None:
    target = inside(root, relative)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    # The folders made on the way are checked again: a link put there between
    # the check and the write must not carry the file elsewhere.
    inside(root, relative)
    atomic_write_bytes(target, data)


def _move_aside(folder: str, relative: str) -> None:
    """A folder copy CartoVox no longer has, moved into its ``.cartovox/trash``."""
    source = inside(folder, relative)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    target = inside(folder, f"{VAULT_STATE}/trash/{stamp}/{relative}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.replace(source, target)


def _writable_name(relative: str) -> bool:
    return all(windows_safe_name(part) == part for part in relative.split("/"))


def pending(world_dir: str) -> dict:
    """How many files differ from the last sync on either side, without
    writing anything (the app's poll; ``sync`` when it is not 0)."""
    state = load_state(world_dir)
    if state is None:
        return {"linked": False, "changes": 0}
    if not os.path.isdir(state["folder"]):
        return {"linked": True, "reachable": False, "changes": 0}
    world, _ = _walk(_codex(world_dir))
    vault, _ = _walk(state["folder"])
    drawn = os.path.isdir(os.path.join(_codex(world_dir), GENERATED))
    changes = 0
    for relative in set(world) | set(vault) | set(state["files"]):
        if relative in state["conflicts"] or relative in state["deletes"] or relative in state["refused"]:
            continue
        if owner(relative) == "generated" and not drawn and relative not in world:
            continue  # as sync: cache the cleaner took is not a change
        base = (state["files"].get(relative) or {}).get("base")
        if _digest(world.get(relative), relative, True) != base or \
                _digest(vault.get(relative), relative, False) != base:
            changes += 1
    return {"linked": True, "reachable": True, "changes": changes}


def sync(world_dir: str) -> dict:
    """Bring both sides level where only one changed; list the rest."""
    state = load_state(world_dir)
    if state is None:
        return {"linked": False}
    folder = state["folder"]
    if not os.path.isdir(folder):
        return status(world_dir)
    codex = _codex(world_dir)
    os.makedirs(codex, exist_ok=True)
    world, world_skipped = _walk(codex)
    vault, vault_skipped = _walk(folder)
    # The generated pages are display cache the storage cleaner may take
    # away; their absence is not CartoVox deleting them.
    drawn = os.path.isdir(os.path.join(codex, GENERATED))
    now = time.time()
    files, conflicts, refused, deletes = (state["files"], state["conflicts"],
                                          state["refused"], state["deletes"])
    done = {"to_vault": 0, "to_compendium": 0, "new_pages": 0, "moved_aside": 0}
    changed_world = False
    for relative in sorted(set(world) | set(vault) | set(files)):
        if relative in conflicts or relative in deletes:
            continue
        who = owner(relative)
        if who == "generated" and not drawn and relative not in world:
            continue
        if relative in vault and not _settled(vault[relative], now):
            continue
        base = (files.get(relative) or {}).get("base")
        here_bytes = _read(world.get(relative))
        out = None if here_bytes is None else outward(relative, here_bytes)
        there_bytes = _read(vault.get(relative))
        here = None if out is None else _sha(out)
        there = None if there_bytes is None else _sha(there_bytes)
        if here == there:
            refused.pop(relative, None)
            if here is None:
                files.pop(relative, None)
            else:
                files[relative] = {"base": here}
            continue
        vault_moved = there != base
        world_moved = here != base
        if who != "author":
            if not vault_moved or (base is None and there is None):
                # CartoVox's page, untouched in the folder: CartoVox's copy wins.
                if out is None:
                    _move_aside(folder, relative)
                    files.pop(relative, None)
                    done["moved_aside"] += 1
                else:
                    _write(folder, relative, out)
                    files[relative] = {"base": here}
                    done["to_vault"] += 1
                refused.pop(relative, None)
            else:
                refused[relative] = {"owner": who, "at": _now()}
            continue
        if not vault_moved:
            # Only CartoVox changed it.
            if out is None:
                if there is not None:
                    _move_aside(folder, relative)
                    done["moved_aside"] += 1
                files.pop(relative, None)
            else:
                _write(folder, relative, out)
                files[relative] = {"base": here}
                done["to_vault"] += 1
            continue
        if not world_moved:
            # Only the folder changed it.
            if there is None:
                deletes[relative] = {"at": _now()}
                continue
            if not _writable_name(relative):
                refused[relative] = {"owner": "name", "at": _now()}
                continue
            _write(codex, relative, there_bytes)
            files[relative] = {"base": there}
            done["new_pages" if base is None else "to_compendium"] += 1
            changed_world = True
            continue
        if base is None and here is None:
            # New in the folder alone.
            if not _writable_name(relative):
                refused[relative] = {"owner": "name", "at": _now()}
                continue
            _write(codex, relative, there_bytes)
            files[relative] = {"base": there}
            done["new_pages"] += 1
            changed_world = True
            continue
        if base is None and there is None:
            _write(folder, relative, out)
            files[relative] = {"base": here}
            done["to_vault"] += 1
            continue
        conflicts[relative] = {"compendium": here, "vault": there, "at": _now()}
    state["last_sync"] = _now()
    state["skipped"] = sorted(set(world_skipped) | set(vault_skipped))[:MAX_LISTED]
    state["last"] = done
    _save(world_dir, state)
    if changed_world:
        _changed(world_dir)
    return {**status(world_dir), "changed": changed_world, "done": done}


def _changed(world_dir: str) -> None:
    try:
        from .manager import invalidate_search_index
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    except Exception:  # noqa: BLE001 - the search index is rebuilt on demand anyway
        pass


# ---------------------------------------------------------------------------
# The author's choices
# ---------------------------------------------------------------------------

def _require(state: Optional[dict]) -> dict:
    if state is None:
        raise ValueError("This world has no live vault")
    if not os.path.isdir(state["folder"]):
        raise ValueError("The linked folder cannot be reached")
    return state


def compare(world_dir: str, page: Any) -> dict:
    """Both sides of a conflict, for the side-by-side choice."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    if relative not in state["conflicts"]:
        raise ValueError("That page has no conflict")
    here = _read(inside(_codex(world_dir), relative)) or b""
    there = _read(inside(state["folder"], relative)) or b""
    return {"page": relative, "compendium": here.decode("utf-8", errors="replace"),
            "vault": there.decode("utf-8", errors="replace")}


def resolve(world_dir: str, page: Any, choice: Any) -> dict:
    """Settle a conflict: ``compendium``, ``vault``, or ``both`` (the folder's
    version kept as a new page beside it). What a side loses is kept."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    if relative not in state["conflicts"]:
        raise ValueError("That page has no conflict")
    if choice not in ("compendium", "vault", "both"):
        raise ValueError("Choose CartoVox's page, the folder's, or both")
    codex, folder = _codex(world_dir), state["folder"]
    here = _read(inside(codex, relative))
    there = _read(inside(folder, relative))
    if choice == "compendium":
        if there is not None:
            _keep(world_dir, relative, there, "vault")
        if here is not None:
            out = outward(relative, here)
            _write(folder, relative, out)
            state["files"][relative] = {"base": _sha(out)}
    elif choice == "vault":
        if there is None:
            raise ValueError("The folder no longer has that page")
        if here is not None:
            _keep(world_dir, relative, here, "compendium")
        _write(codex, relative, there)
        state["files"][relative] = {"base": _sha(there)}
        _changed(world_dir)
    else:
        if there is None or here is None:
            raise ValueError("Both sides must still have the page to keep both")
        stem, extension = os.path.splitext(relative)
        for number in range(1, 100):
            label = " (from vault)" if number == 1 else f" (from vault {number})"
            copy = f"{stem}{label}{extension}"
            if not os.path.exists(inside(codex, copy)) and not os.path.exists(inside(folder, copy)):
                break
        else:
            raise ValueError("Too many copies of that page already")
        _write(codex, copy, there)
        _write(folder, copy, there)
        out = outward(relative, here)
        _write(folder, relative, out)
        state["files"][copy] = {"base": _sha(there)}
        state["files"][relative] = {"base": _sha(out)}
        _changed(world_dir)
    state["conflicts"].pop(relative)
    _save(world_dir, state)
    return status(world_dir)


def confirm_delete(world_dir: str, page: Any, delete: Any) -> dict:
    """A page deleted in the folder: ``delete`` it from the Compendium (to its
    trash), or put the folder's copy back."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    if relative not in state["deletes"]:
        raise ValueError("That page is not waiting for a delete")
    if type(delete) is not bool:
        raise ValueError("Say whether to delete the page")
    codex, folder = _codex(world_dir), state["folder"]
    source = inside(codex, relative)
    data = _read(source)
    if delete:
        if data is not None:
            from .vault_sync import TRASH
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            target = inside(codex, f"{TRASH}/{stamp}/{relative}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(source, target)
            _changed(world_dir)
        state["files"].pop(relative, None)
    elif data is not None:
        out = outward(relative, data)
        _write(folder, relative, out)
        state["files"][relative] = {"base": _sha(out)}
    state["deletes"].pop(relative)
    _save(world_dir, state)
    return status(world_dir)


def restore_page(world_dir: str, page: Any) -> dict:
    """A refused edit to a CartoVox page: put CartoVox's page back in the
    folder, the edited copy kept in the world's ``.live-vault/kept``."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    if relative not in state["refused"]:
        raise ValueError("That page has no refused edit")
    codex, folder = _codex(world_dir), state["folder"]
    there = _read(inside(folder, relative))
    if there is not None:
        _keep(world_dir, relative, there, "refused")
    here = _read(inside(codex, relative))
    if here is not None:
        out = outward(relative, here)
        _write(folder, relative, out)
        state["files"][relative] = {"base": _sha(out)}
    state["refused"].pop(relative)
    _save(world_dir, state)
    return status(world_dir)
