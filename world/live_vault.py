"""A folder on disk kept in two-way sync with the world's Compendium.

The Compendium is ``codex/``: the author's own pages anywhere in it, the
pages CartoVox draws under ``codex/_generated`` on every build, imported lore
and the Manuscript's chapters. A live vault is a folder the author linked
(their Obsidian vault, or any folder) holding a copy of it, compared each time
the app asks (it polls every few seconds while the world is open).

Out, CartoVox's copy is written as it is, byte for byte. In, the folder is
read as an edited vault and brought back by the same engine as a vault zip
(world/vault_sync.py), so every page lands where its owner keeps it: the
author's own pages, characters, imported pages and chapters are replaced
through their own saves (their undo holds it); an edit to a generated page
becomes lore edits (a motto, a history, a rename) and the rest is kept as
line changes laid back on each redraw; ``Author_Notes.md`` goes to the notes;
a page moved in the folder is moved here. What a zip round trip compares with
the vault CartoVox exported, a live vault compares with what it last synced:
a SHA-256 of each file and the text of each page as it last stood on both
sides, kept in the world folder (``live-vault.json`` and ``.live-vault/``),
never in the vault. Each sync that changes the world is one step of the
Compendium's "Undo the last vault sync".

Three things wait for the author instead of happening on their own:

* a page changed on both sides since the last sync is a conflict: neither
  side is touched until the author chooses CartoVox's, the folder's, or both
  (the folder's then kept as a new page); the text set aside is kept in the
  world's ``.live-vault/kept``, so nothing is lost;
* a page deleted in the folder stays until the author confirms the delete
  (their page goes to the Compendium's trash; a generated one is left out of
  the vault, as the zip review does), or asks for it back;
* a file the engine cannot read (too large, not UTF-8, an image CartoVox
  draws) is listed, the folder's copy left as it is until the author puts
  CartoVox's back.

Nothing is written outside the linked folder: a path climbing out of it, or
through a symbolic link, is refused, and links in the folder are never
followed. A file CartoVox no longer has is moved into the folder's
``.cartovox/trash``, never deleted. Files that are not pages or images
(``.obsidian``, canvases) are left alone. Unlinking forgets the link and
leaves every file where it is.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import stat
import time
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import vault_sync
from .manifest import atomic_write_json
from .windows_safe import atomic_write_bytes, replace_file

STATE = "live-vault.json"
KEPT = ".live-vault"
#: The page texts as last synced: the base a generated page's edit is laid on.
BASE_TEXTS = f"{KEPT}/base-texts.json.gz"
VERSION = 2
#: The folder's own state: where files CartoVox no longer has are moved.
VAULT_STATE = ".cartovox"
GENERATED = vault_sync.GENERATED
PAGE = ".md"
IMAGES = tuple(vault_sync.IMAGE_SIGNATURES)
MAX_FILES = vault_sync.MAX_FILES
MAX_PAGE_BYTES = vault_sync.MAX_PAGE_BYTES
MAX_IMAGE_BYTES = vault_sync.MAX_IMAGE_BYTES
#: A file the folder's editor wrote this recently may be half written; the
#: sync waits for the next poll.
SETTLE_SECONDS = 1.5
#: Conflicts, deletes and unread files kept in the state at most.
MAX_LISTED = 500
#: The author's choice on a conflict, as the zip review's options.
CHOICES = {"compendium": "keep", "vault": "mine", "both": "copy"}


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
            if info.st_size > (MAX_PAGE_BYTES if kind == "page" else MAX_IMAGE_BYTES):
                skipped.append(relative)
                continue
            found[relative] = full
            if len(found) > MAX_FILES:
                raise Unsafe(f"More than {MAX_FILES} pages and images in {root}")
    return found, skipped


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _state_path(world_dir: str) -> str:
    return os.path.join(world_dir, STATE)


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
    if state.get("world") not in vault_sync._own_ids(world_dir):
        return None
    for key in ("conflicts", "unread", "deletes"):
        if not isinstance(state.get(key), dict):
            state[key] = {}
    return state


def _save(world_dir: str, state: dict) -> None:
    for key in ("conflicts", "unread", "deletes"):
        listed = state[key]
        while len(listed) > MAX_LISTED:
            listed.pop(next(iter(listed)))
    atomic_write_json(_state_path(world_dir), state)


def _base_texts(world_dir: str) -> Dict[str, str]:
    try:
        with open(os.path.join(world_dir, BASE_TEXTS), "rb") as handle:
            texts = json.loads(gzip.decompress(handle.read()).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        return {}
    return texts if isinstance(texts, dict) else {}


def _save_base_texts(world_dir: str, texts: Dict[str, str]) -> None:
    payload = gzip.compress(json.dumps(texts, sort_keys=True).encode("utf-8"), mtime=0)
    path = os.path.join(world_dir, BASE_TEXTS)
    if _read(path) == payload:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_bytes(path, payload)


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
    Compendium; pages already there are compared, and a page that differs on
    both sides is a conflict, never an overwrite."""
    real = check_folder(world_dir, folder)
    state = {"version": VERSION, "world": os.path.basename(os.path.realpath(world_dir)),
             "folder": real, "linked_at": _now(), "last_sync": None, "files": {},
             "conflicts": {}, "unread": {}, "deletes": {}}
    _save(world_dir, state)
    _save_base_texts(world_dir, {})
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
            "pages": len(state["files"]), "waiting": bool(state.get("waiting")),
            "conflicts": [{"page": page, **row} for page, row in sorted(state["conflicts"].items())],
            "unread": [{"page": page, **row} for page, row in sorted(state["unread"].items())],
            "deletes": [{"page": page, **row} for page, row in sorted(state["deletes"].items())],
            "skipped": state.get("skipped") or [], "last": state.get("last") or {}}


# ---------------------------------------------------------------------------
# Reading both sides
# ---------------------------------------------------------------------------

def _read(path: Optional[str]) -> Optional[bytes]:
    if path is None:
        return None
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


#: Digests of files read before: path -> ((size, mtime_ns, inode), digest).
_DIGESTS: Dict[str, Tuple[tuple, str]] = {}


def _digest(path: Optional[str]) -> Optional[str]:
    """A file's SHA-256, read again only when its size, time or inode moved."""
    if path is None:
        return None
    try:
        info = os.lstat(path)
    except OSError:
        return None
    stamp = (info.st_size, info.st_mtime_ns, info.st_ino)
    held = _DIGESTS.get(path)
    if held is not None and held[0] == stamp:
        return held[1]
    data = _read(path)
    if data is None:
        return None
    digest = _sha(data)
    _DIGESTS[path] = (stamp, digest)
    while len(_DIGESTS) > 4 * MAX_FILES:
        _DIGESTS.pop(next(iter(_DIGESTS)))
    return digest


def _held(state: dict, relative: str, here: Optional[str], there: Optional[str]) -> bool:
    """Whether a path waits for the author, both sides as they were when it
    was listed (a further edit on either side has it read again)."""
    for key in ("conflicts", "deletes", "unread"):
        row = state[key].get(relative)
        if row is not None and row.get("compendium") == here and row.get("vault") == there:
            return True
    return False


def _differs(state: dict, world: Dict[str, str], vault: Dict[str, str], drawn: bool) -> Dict[str, Tuple]:
    """Paths whose copy on either side moved since the last sync and that do
    not wait for the author: path -> (codex digest, folder digest, base)."""
    moved = {}
    for relative in set(world) | set(vault) | set(state["files"]):
        if vault_sync.owner_of(relative) == "generated" and not drawn and relative not in world:
            continue  # the cleaner took CartoVox's drawn pages; not a delete
        base = (state["files"].get(relative) or {}).get("base")
        here, there = _digest(world.get(relative)), _digest(vault.get(relative))
        if here == base and there == base:
            continue
        if _held(state, relative, here, there):
            continue
        moved[relative] = (here, there, base)
    return moved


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
    return {"linked": True, "reachable": True, "changes": len(_differs(state, world, vault, drawn))}


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _keep(world_dir: str, relative: str, data: bytes, why: str) -> str:
    """Set aside text a sync replaced, under the world's ``.live-vault/kept``."""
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
    replace_file(source, target)


def _changed(world_dir: str) -> None:
    try:
        from .manager import invalidate_search_index
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    except Exception:  # noqa: BLE001 - the search index is rebuilt on demand anyway
        pass


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def _record(world_dir: str, state: dict) -> dict:
    """The live stand-in for vault_sync's export record: the last synced state."""
    pages = {relative: row["base"] for relative, row in state["files"].items() if row.get("base")}
    return {"manifest": {"format": vault_sync.FORMAT, "version": vault_sync.VERSION,
                         "id": "live-" + _sha(json.dumps(pages, sort_keys=True).encode())[:18],
                         "world_id": state["world"], "pages": pages},
            "texts": _base_texts(world_dir)}


def _inbound(world_dir: str, state: dict, vault: Dict[str, str], moved: set,
             choices: Mapping[str, str]) -> Tuple[set, Dict[str, str], bool]:
    """Bring the folder back through vault_sync. Returns the folder paths it
    consumed (the folder takes CartoVox's copy of them afterwards), why each
    consumed path's folder text is kept, and whether the world changed."""
    raw, ignored = {}, []
    for relative, path in vault.items():
        reason = vault_sync._wanted(relative)
        if reason:
            ignored.append({"path": relative, "reason": reason})
            continue
        data = _read(path)
        if data is not None:
            raw[relative] = data
    upload = vault_sync.upload_from(raw, ignored)
    planned = vault_sync._plan(world_dir, upload, _record(world_dir, state))
    world_now, _ = _walk(_codex(world_dir))
    decisions: Dict[str, str] = {}
    consumed: set = set()
    keep_why: Dict[str, str] = {}
    conflicts, deletes = {}, {}
    for item_id, item in planned["items"].items():
        path = item["path"]
        vault_path = item.get("vault_path") or path
        here, there = _digest(world_now.get(path)), _digest(vault.get(vault_path))
        choice = choices.get(path)
        if item["status"] == "missing":
            if choice is None:
                deletes[path] = {"owner": item["owner"], "options": item["options"],
                                 "compendium": here, "vault": None, "at": _now()}
                continue
        elif item["status"] == "conflict" or item["default"] == "keep":
            if choice is None:
                conflicts[path] = {"owner": item["owner"], "options": item["options"],
                                   "compendium": here, "vault": there, "at": _now()}
                continue
        else:
            choice = item["default"]
        if choice not in item["options"]:
            raise ValueError(f"{path}: choose one of its offered actions")
        decisions[item_id] = choice
        consumed.update({path, vault_path, item.get("destination") or path})
        if choice == "keep" and there is not None:
            keep_why[vault_path] = "vault"
        elif item["owner"] == "generated" and choice in ("apply", "mine"):
            # The folder's page becomes lore edits and kept lines; the redraw
            # replaces it, so the page as the author wrote it is kept too.
            keep_why[vault_path] = "edited"
    state["conflicts"], state["deletes"] = conflicts, deletes
    state["unread"] = {row["path"]: {"reason": row["reason"], "compendium": _digest(world_now.get(row["path"])),
                                     "vault": _digest(vault.get(row["path"])), "at": _now()}
                       for row in upload.get("ignored") or [] if row["path"] in moved}
    acted = {key: value for key, value in decisions.items() if value not in ("keep", "skip")}
    changed = False
    if acted:
        result = vault_sync.apply_planned(world_dir, planned, decisions)
        changed = bool(result.get("applied"))
    return consumed, keep_why, changed


@vault_sync.synchronized
def sync(world_dir: str, choices: Optional[Mapping[str, str]] = None) -> dict:
    """Bring the folder back through the vault engine, then write CartoVox's
    copy of everything else out. ``choices`` are the author's answers for
    pages waiting on them, by Compendium path, as vault_sync options."""
    state = load_state(world_dir)
    if state is None:
        return {"linked": False}
    folder = state["folder"]
    if not os.path.isdir(folder):
        return status(world_dir)
    codex = _codex(world_dir)
    os.makedirs(codex, exist_ok=True)
    if not os.path.isdir(os.path.join(codex, GENERATED)):
        try:
            from .codex import _rebuild_generated_pages
            _rebuild_generated_pages(world_dir)
        except (OSError, ValueError):
            pass
    drawn = os.path.isdir(os.path.join(codex, GENERATED))
    world, _ = _walk(codex)
    vault, vault_skipped = _walk(folder)
    moved = _differs(state, world, vault, drawn)
    now = time.time()
    for relative, (_, there, base) in moved.items():
        try:
            fresh = there != base and now - os.lstat(vault[relative]).st_mtime < SETTLE_SECONDS
        except (KeyError, OSError):
            fresh = False
        if fresh:
            state["waiting"] = True
            _save(world_dir, state)
            return status(world_dir)
    state["waiting"] = False
    choices = dict(choices or {})
    consumed: set = set()
    keep_why: Dict[str, str] = {}
    changed = False
    # A file the engine does not delete (an image) deleted in the folder.
    for relative, option in list(choices.items()):
        row = state["deletes"].get(relative)
        if row is None or row.get("owner") in vault_sync.PAGE_OWNERS:
            continue
        choices.pop(relative)
        state["deletes"].pop(relative)
        consumed.add(relative)
        if option == "trash" and relative in world:
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            target = inside(codex, f"{vault_sync.TRASH}/{stamp}/{relative}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            replace_file(inside(codex, relative), target)
            changed = True
    folder_moved = {relative for relative, (_, there, base) in moved.items() if there != base}
    waited = {relative for relative in moved
              if relative in state["conflicts"] or relative in state["deletes"] or relative in state["unread"]}
    if folder_moved or waited or choices:
        found, keep_why, changed_in = _inbound(world_dir, state, vault, folder_moved, choices)
        consumed |= found
        changed = changed or changed_in
        world, _ = _walk(codex)
        vault, vault_skipped = _walk(folder)
        drawn = os.path.isdir(os.path.join(codex, GENERATED))

    # Out: CartoVox's copy, where the folder did not move or was consumed.
    done = {"to_vault": 0, "moved_aside": 0, "brought_back": len(consumed) if changed else 0}
    texts = _base_texts(world_dir)
    files = state["files"]
    for relative in sorted(set(world) | set(vault) | set(files)):
        if relative in state["conflicts"] or relative in state["deletes"] or relative in state["unread"]:
            continue
        if vault_sync.owner_of(relative) == "generated" and not drawn and relative not in world:
            continue
        base = (files.get(relative) or {}).get("base")
        here_bytes, there_bytes = _read(world.get(relative)), _read(vault.get(relative))
        here = None if here_bytes is None else _sha(here_bytes)
        there = None if there_bytes is None else _sha(there_bytes)
        if here != there and relative in consumed and here_bytes is not None and there_bytes is not None \
                and vault_sync._owner(world_dir, relative) == "author" \
                and vault_sync._text(here_bytes) == vault_sync._text(there_bytes):
            # Brought back as text: the author's own bytes (a byte-order mark) stand.
            _write(codex, relative, there_bytes)
            here = there
        if here != there and (relative in consumed or there == base or there is None and base is None):
            if there_bytes is not None and relative in keep_why:
                _keep(world_dir, relative, there_bytes, keep_why[relative])
            if here_bytes is None:
                _move_aside(folder, relative)
                done["moved_aside"] += 1
            else:
                _write(folder, relative, here_bytes)
                done["to_vault"] += 1
            there = here
        elif here != there and there is None:
            # Deleted in the folder and not a page the engine asks about (an
            # image): it waits for the author all the same.
            who = vault_sync.owner_of(relative)
            state["deletes"][relative] = {"owner": who, "options": ["keep", "trash"] if who == "author-file"
                                          else ["keep"], "compendium": here, "vault": None, "at": _now()}
            continue
        elif here != there and vault_sync._owner(world_dir, relative) == "author":
            # The engine found nothing to bring back (the same text but for
            # line endings or a byte-order mark): the author's bytes stand.
            _write(codex, relative, there_bytes)
            here, changed = there, True
        elif here != there and here_bytes is not None:
            # The same, on a page CartoVox keeps: its copy stands.
            _keep(world_dir, relative, there_bytes, "normalised")
            _write(folder, relative, here_bytes)
            there = here
        if here == there and here is not None:
            files[relative] = {"base": here}
            if relative.endswith(PAGE):
                text = vault_sync._text(_read(world.get(relative)) or here_bytes or b"")
                if text is not None:
                    texts[relative] = text
        elif here is None and there is None:
            files.pop(relative, None)
            texts.pop(relative, None)
    for relative in list(texts):
        if relative not in files:
            texts.pop(relative)
    _save_base_texts(world_dir, texts)
    state["last_sync"] = _now()
    state["skipped"] = sorted(vault_skipped)[:MAX_LISTED]
    state["last"] = done
    _save(world_dir, state)
    if changed:
        _changed(world_dir)
    return {**status(world_dir), "changed": changed, "done": done}


# ---------------------------------------------------------------------------
# The author's choices
# ---------------------------------------------------------------------------

def _require(state: Optional[dict]) -> dict:
    if state is None:
        raise ValueError("This world has no live vault")
    if not os.path.isdir(state["folder"]):
        raise ValueError("The linked folder cannot be reached")
    return state


def _comparison_side(path: str) -> Tuple[str, dict]:
    """Read the time from the same open file. Never infer authorship from its OS owner."""
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8", errors="replace")
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.fstat(handle.fileno()).st_mtime))
    except FileNotFoundError:
        return "", {}
    # Only display a simple attribution in the page's own Markdown front matter.
    lines = text[:4096].splitlines()
    author = ""
    if lines and lines[0] == "---" and "---" in lines[1:]:
        for line in lines[1:lines.index("---", 1)]:
            if line.startswith("author:"):
                author = line[7:].strip().strip("\"'")[:128]
                break
    return text, {"author": author, "modified": stamp}


def compare(world_dir: str, page: Any) -> dict:
    """Both sides of a conflict, for the side-by-side choice, and the choices
    the page's owner allows."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    row = state["conflicts"].get(relative)
    if row is None:
        raise ValueError("That page has no conflict")
    here, local = _comparison_side(inside(_codex(world_dir), relative))
    there, folder = _comparison_side(inside(state["folder"], relative))
    return {"page": relative, "owner": row.get("owner"),
            "versions": {"compendium": local, "vault": folder},
            "choices": [name for name, option in CHOICES.items() if option in row.get("options", [])],
            "compendium": here, "vault": there}


def resolve(world_dir: str, page: Any, choice: Any) -> dict:
    """Settle a conflict: ``compendium``, ``vault`` (brought back as the zip
    review's "use mine" would: a generated page's edit becomes lore edits),
    or ``both`` (the folder's kept as a page of its own). What a side loses is
    kept."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    row = state["conflicts"].get(relative)
    if row is None:
        raise ValueError("That page has no conflict")
    option = CHOICES.get(choice) if isinstance(choice, str) else None
    if option is None or option not in row.get("options", []):
        raise ValueError("That choice is not offered for this page")
    if option == "mine":
        here = _read(inside(_codex(world_dir), relative))
        if here is not None:
            _keep(world_dir, relative, here, "compendium")
    return sync(world_dir, {relative: option})


def confirm_delete(world_dir: str, page: Any, delete: Any) -> dict:
    """A page deleted in the folder: delete it here too (the author's page to
    the Compendium's trash, a generated one left out of the vault), or put
    CartoVox's copy back in the folder."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    row = state["deletes"].get(relative)
    if row is None:
        raise ValueError("That page is not waiting for a delete")
    if type(delete) is not bool:
        raise ValueError("Say whether to delete the page")
    options = row.get("options", [])
    option = "keep" if not delete else next((name for name in ("trash", "hide") if name in options), None)
    if option is None:
        raise ValueError("Delete this page in CartoVox itself (a chapter in the Manuscript, "
                         "imported lore in its batch)")
    return sync(world_dir, {relative: option})


@vault_sync.synchronized
def restore_page(world_dir: str, page: Any) -> dict:
    """A folder file the sync could not read: put CartoVox's copy back in the
    folder, the folder's kept in the world's ``.live-vault/kept``."""
    state = _require(load_state(world_dir))
    relative = clean_relative(page)
    if relative not in state["unread"]:
        raise ValueError("That file is not waiting")
    codex, folder = _codex(world_dir), state["folder"]
    there = _read(inside(folder, relative))
    if there is not None:
        _keep(world_dir, relative, there, "unread")
    here = _read(inside(codex, relative))
    if here is not None:
        _write(folder, relative, here)
        state["files"][relative] = {"base": _sha(here)}
    elif there is not None:
        _move_aside(folder, relative)
        state["files"].pop(relative, None)
    state["unread"].pop(relative)
    _save(world_dir, state)
    return status(world_dir)
