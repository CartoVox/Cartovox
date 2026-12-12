"""Bring an edited Obsidian vault back into the world it was exported from.

The Compendium exports ``codex/`` as an Obsidian vault. An author opens it in
Obsidian, writes, and brings the folder (or a zip of it) back. What they
changed is told apart from what CartoVox changed by the export record: every
exported vault carries ``.cartovox/vault-export.json`` (Obsidian hides dot
folders), a digest of each file as it left, and the world keeps its own copy
of each record with the pages' text under ``codex/.cartovox/exports``.

A page the author changed and CartoVox did not is an edit; a page both sides
changed since the export is a conflict, listed and never overwritten; a page
that was not exported is new, unless it is one of the author's pages moved to
another folder, which is known by its text being the page that left. A page
deleted in Obsidian stays in the world unless the author says otherwise in the
review: their own page goes to the Compendium's trash, a generated one is left out
of the vault from then on. Where an edit lands depends on who owns the page:

* the author's own pages, characters and chapters are replaced (chapters and
  imported pages through their own saves, so their undo history holds it);
* a generated page is redrawn on every rebuild, so an edit to one becomes
  lore edits where it can -- a changed motto is the realm's motto, a history
  written on a town's page is that town's history, a new name in a page's
  heading is a rename -- and the rest is kept as line changes in
  ``codex/.cartovox/page-edits.json``, laid back on the page each time it is
  drawn (:func:`apply_page_edits`), or kept at its foot when the page moved on;
  ``Author_Notes.md`` is drawn from the author's notes, so its sections are
  written back to those notes; a property the author added to, changed in or
  took from a page's properties block is kept by its key and set again on
  the redrawn page's block, wherever CartoVox's own properties moved;
* a page written in the generated folder is the author's own, so it moves out
  of it, to ``From your vault/``.

Nothing is written until the author has read the review; the review is bound
to a token over everything it read, and one sync can be undone.
"""
from __future__ import annotations

import base64
import binascii
import difflib
import gzip
import hashlib
import io
import json
import os
import re
import time
import unicodedata
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .manifest import atomic_write_json, read_json
from .map_documents import synchronized
from .windows_safe import atomic_write_bytes, atomic_write_text, windows_safe_name

FORMAT = "cartovox-vault-export"
VERSION = 1
#: The sync's own folder inside ``codex/``. Obsidian does not show dot
#: folders, and every walker of the Compendium skips them.
STATE_DIR = ".cartovox"
MANIFEST_NAME = "vault-export.json"
#: The folder a downloaded vault unzips to, and so the vault's name in
#: Obsidian. The world keeps it in ``codex/``; a vault comes back by its
#: export record, whatever its folder is called (``_vault_root``).
VAULT_FOLDER = "Compendium"
MANIFEST_IN_ZIP = f"{VAULT_FOLDER}/{STATE_DIR}/{MANIFEST_NAME}"
EXPORTS = f"{STATE_DIR}/exports"
PAGE_EDITS = f"{STATE_DIR}/page-edits.json"
HISTORY = f"{STATE_DIR}/sync-history.json"
#: Generated pages the author deleted in Obsidian and asked CartoVox to stop
#: drawing into the vault; and where their own deleted pages go.
HIDDEN = f"{STATE_DIR}/hidden-pages.json"
TRASH = f"{STATE_DIR}/trash"
AUTHOR_NOTES = "_generated/Author_Notes.md"
UNANSWERED = "*Unanswered — this decision is yours.*"
GENERATED = "_generated"
IMPORTED = "Imported lore"
FROM_VAULT = "From your vault"
KEEP_EXPORTS = 8
KEEP_SYNCS = 5

MAX_FILES = 5000
MAX_PAGE_BYTES = 1024 * 1024
MAX_PAGES_BYTES = 48 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_BYTES = 32 * 1024 * 1024
MAX_HISTORY_BYTES = 24 * 1024 * 1024
DIFF_LINES = 60
CONTEXT = 3

IMAGE_SIGNATURES = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
                    ".jpeg": (b"\xff\xd8\xff",), ".gif": (b"GIF87a", b"GIF89a"),
                    ".webp": (b"RIFF",)}

#: The prose an author owns on each kind of generated page, as the Describe
#: everything sheet offers it (web/codex-bulk-describe.js ``FIELDS``; a parity
#: test holds the two together). Names travel as renames, never as fields.
PROSE_FIELDS: Dict[str, Tuple[str, ...]] = {
    "realms": ("history", "government_desc", "motto", "strategic_strength", "strategic_vulnerability",
               "ruler.name", "ruler.title", "ruler.personality", "ruler.secret_motive"),
    "cultures": ("demonym", "archetype", "philosophy", "history", "architecture", "attire", "diet",
                 "military", "burial", "taboos"),
    "religions": ("primary_doctrine", "commandment", "domain", "clergy_title", "holy_symbol",
                  "sacred_site", "history"),
    "places_of_power": ("origin_legend", "supernatural_phenomenon", "rumored_relic"),
    "settlements": ("summary", "known_for", "who_runs_it", "faith", "history", "trouble", "sights", "notes"),
}
#: A page folder, the lore list its pages are drawn from, and the renames
#: bucket its names are kept in.
ENTITY_FOLDERS = {"realms": ("realms", "realms"), "cultures": ("cultures", "cultures"),
                  "places_of_power": ("places_of_power", "powers"),
                  "cities": ("settlements", "cities")}
#: The questions a generated page asks where a field is blank, and the field
#: an answer written in its place fills.
PROMPTS = {
    "What do these people believe, and what do they fear?": ("cultures", "philosophy"),
    "What story do people tell about this place?": ("places_of_power", "origin_legend"),
    "What happens here that happens nowhere else?": ("places_of_power", "supernatural_phenomenon"),
    "What, if anything, can be recovered from this place?": ("places_of_power", "rumored_relic"),
    "What medium of exchange fits these measured routes and resources?": ("trade", "currency_system"),
}
#: A town page's own sections, and the settlement field each one is.
SETTLEMENT_SECTIONS = {"in a phrase": "summary", "known for": "known_for",
                       "who runs it": "who_runs_it", "faith": "faith", "history": "history", "trouble": "trouble",
                       "worth seeing": "sights", "notes": "notes", "geography": "notes"}
PLACEHOLDERS = ("> *Unwritten — this page is yours.*",)
KEPT_HEADING = "## From your vault"
KEPT_NOTE = ("> CartoVox redrew this page and could not find where these lines went, "
             "so they are kept here.")


class Conflict(ValueError):
    """The world or the vault changed between the review and the apply."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _encoded(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _normal(text: str) -> str:
    """Text as compared: line endings and trailing spaces are not edits."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def _lines(text: str) -> List[str]:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _nfc(name: str) -> str:
    """A vault path as compared: macOS writes names decomposed (NFD), most
    other systems composed, and the two are one page."""
    return unicodedata.normalize("NFC", name)


def _open_zip(data: bytes) -> zipfile.ZipFile:
    """A zip whose names are read as UTF-8 even without the UTF-8 flag.

    Finder and ``zip`` store UTF-8 names without setting the flag, which
    Python would read as cp437 (``Élan.md`` as ``├ëlan.md``). A zip whose
    unflagged names are not UTF-8 at all is read as the format says.
    """
    try:
        return zipfile.ZipFile(io.BytesIO(data), metadata_encoding="utf-8")
    except UnicodeDecodeError:
        return zipfile.ZipFile(io.BytesIO(data))


def _codex(world_dir: str) -> str:
    return os.path.join(world_dir, "codex")


def _state(world_dir: str, relative: str) -> str:
    return os.path.join(_codex(world_dir), *relative.split("/"))


def _safe_target(world_dir: str, relative: str) -> str:
    """A path inside ``codex/`` for a vault-relative name, or ValueError."""
    parts = relative.split("/")
    if (not relative or relative.startswith("/") or any(part in ("", ".", "..") for part in parts)
            or any(part.startswith(".") for part in parts)
            or re.search(r'[\x00-\x1f\x7f<>:"\\|?*]', relative)):
        raise ValueError(f"{relative}: not a page name CartoVox can keep")
    root = os.path.realpath(_codex(world_dir))
    current = root
    for part in parts:
        current = os.path.join(current, _spelling(current, part))
        if os.path.islink(current):
            raise ValueError(f"{relative}: a symbolic link in the vault")
    if not os.path.realpath(current).startswith(root + os.sep):
        raise ValueError(f"{relative}: outside the Compendium")
    return current


def _spelling(folder: str, name: str) -> str:
    """``name`` as it is spelled in ``folder`` on disk.

    Vault paths are compared composed (``_nfc``), but a page written on a Mac
    and copied to Linux or Windows keeps its decomposed name, and there the
    two spellings are two files: writing the composed one would leave the
    page as it was beside a second copy. A name already on disk in either
    spelling is written under that spelling; a new one as it was given.
    """
    try:
        names = os.listdir(folder)
    except OSError:
        return name
    if name in names:
        return name
    wanted = _nfc(name)
    return next((entry for entry in sorted(names) if _nfc(entry) == wanted), name)


def _write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_text(path, text, newline="")


def _write_bytes(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_bytes(path, data)


def _read_bytes(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def _text(data: Optional[bytes]) -> Optional[str]:
    if data is None:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def owner_of(relative: str) -> str:
    """Who a vault path belongs to: the kind that decides where an edit lands."""
    parts = relative.split("/")
    extension = os.path.splitext(parts[-1])[1].lower()
    if any(part.startswith(".") for part in parts):
        return "hidden"
    if parts[0] == GENERATED:
        return "generated" if extension == ".md" else "generated-file"
    if parts[0] == IMPORTED:
        if len(parts) == 3 and re.fullmatch(r"lore-[a-f0-9]{32}", parts[1]) and extension == ".md":
            return "imported"
        return "imported-file"
    if extension == ".md":
        if parts[0] == "novels" and len(parts) == 3:
            return "chapter"
        return "author"
    if extension in IMAGE_SIGNATURES:
        return "author-file"
    return "other"


PAGE_OWNERS = ("generated", "imported", "chapter", "author")


# ---------------------------------------------------------------------------
# The export record
# ---------------------------------------------------------------------------

def _own_ids(world_dir):
    """This world's id and every id it had before its folder followed its
    name (world/world_move.py), so an older vault is still recognised."""
    from .manifest import load_manifest
    former = (load_manifest(world_dir) or {}).get("former_ids") or []
    return {os.path.basename(os.path.realpath(world_dir)),
            *(item for item in former if isinstance(item, str))}


def vault_files(world_dir: str) -> List[Tuple[str, str]]:
    """``(vault path, file)`` for every file the vault zip carries, sorted as packed."""
    codex = _codex(world_dir)
    rows = []
    for root, dirs, files in os.walk(codex):
        dirs[:] = sorted(name for name in dirs if not (root == codex and name == STATE_DIR))
        for name in sorted(files):
            full = os.path.join(root, name)
            if os.path.islink(full):
                continue
            rows.append((_nfc(os.path.relpath(full, codex).replace(os.sep, "/")), full))
    return rows


def record_export(world_dir: str) -> bytes:
    """The manifest for a vault packed from ``codex/`` now, kept by the world too.

    The id is a digest of the pages, so two exports of the same Compendium are one
    record. The world's copy carries the Markdown pages' text: when a page
    changed on both sides, the text as it left is what tells the author's
    lines from the world's.
    """
    pages, texts = {}, {}
    for relative, path in vault_files(world_dir):
        data = _read_bytes(path)
        if data is None:
            continue
        pages[relative] = _sha(data)
        if relative.endswith(".md") and owner_of(relative) in PAGE_OWNERS:
            text = _text(data)
            if text is not None:
                texts[relative] = text
    identifier = _sha(_encoded(pages))[:24]
    manifest = {"format": FORMAT, "version": VERSION, "id": identifier,
                "world_id": os.path.basename(os.path.realpath(world_dir)), "pages": pages}
    folder = _state(world_dir, EXPORTS)
    target = os.path.join(folder, f"{identifier}.json.gz")
    try:
        os.makedirs(folder, exist_ok=True)
        if not os.path.isfile(target):
            payload = gzip.compress(_encoded({"manifest": manifest, "texts": texts}), mtime=0)
            _write_bytes(target, payload)
        else:
            os.utime(target)
        records = sorted((entry for entry in os.scandir(folder) if entry.name.endswith(".json.gz")),
                         key=lambda entry: entry.stat().st_mtime, reverse=True)
        for stale in records[KEEP_EXPORTS:]:
            os.remove(stale.path)
    except OSError:
        # The zip's own manifest is enough to tell the author's edits apart;
        # the world's copy only helps with pages changed on both sides.
        pass
    return json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")


def _export_record(world_dir: str, identifier: Optional[str] = None) -> Optional[dict]:
    folder = _state(world_dir, EXPORTS)
    if not os.path.isdir(folder):
        return None
    if identifier:
        if not re.fullmatch(r"[a-f0-9]{24}", str(identifier)):
            return None
        path = os.path.join(folder, f"{identifier}.json.gz")
    else:
        records = sorted((entry for entry in os.scandir(folder) if entry.name.endswith(".json.gz")),
                         key=lambda entry: entry.stat().st_mtime, reverse=True)
        if not records:
            return None
        path = records[0].path
    try:
        with open(path, "rb") as handle:
            record = json.loads(gzip.decompress(handle.read()).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("manifest"), dict):
        return None
    pages = record["manifest"].get("pages")
    if isinstance(pages, dict):
        record["manifest"]["pages"] = {_nfc(str(key)): digest for key, digest in pages.items()}
    if isinstance(record.get("texts"), dict):
        record["texts"] = {_nfc(str(key)): text for key, text in record["texts"].items()}
    record["modified"] = os.path.getmtime(path)
    return record


def _clean_manifest(value: Any) -> Optional[dict]:
    if not isinstance(value, dict) or value.get("format") != FORMAT or value.get("version") != VERSION:
        return None
    pages = value.get("pages")
    if not isinstance(pages, dict) or not all(
            isinstance(key, str) and isinstance(digest, str) for key, digest in pages.items()):
        return None
    return dict(value, pages={_nfc(key): digest for key, digest in pages.items()})


# ---------------------------------------------------------------------------
# Reading what the author brought back
# ---------------------------------------------------------------------------

def _vault_root(names: List[str]) -> str:
    """The prefix before the vault's own paths: the folder that was exported."""
    marker = f"{STATE_DIR}/{MANIFEST_NAME}"
    for name in names:
        if name == marker or name.endswith("/" + marker):
            return name[: -len(marker)]
    roots = [name[: name.index(GENERATED + "/")] for name in names
             if name.startswith(GENERATED + "/") or f"/{GENERATED}/" in name]
    if roots:
        return min(roots, key=len)
    firsts = {name.split("/", 1)[0] for name in names if "/" in name}
    if len(firsts) == 1 and all("/" in name for name in names):
        return firsts.pop() + "/"
    return ""


def _wanted(relative: str) -> Optional[str]:
    """Why a vault file is left out, or None when the sync reads it."""
    owner = owner_of(relative)
    if relative == f"{STATE_DIR}/{MANIFEST_NAME}":
        return None
    if owner == "hidden":
        return "hidden"
    if owner in ("generated-file", "imported-file"):
        return "drawn by CartoVox"
    if owner == "other":
        return "not a page or an image"
    return None


def read_upload(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The vault's pages and images, by vault path, from a zip or a picked folder."""
    archive, files = body.get("archive"), body.get("files")
    raw: Dict[str, bytes] = {}
    ignored: List[Dict[str, str]] = []
    names: List[str] = []
    if archive is not None:
        if not isinstance(archive, str):
            raise ValueError("Choose the vault as a .zip file or a folder")
        try:
            data = base64.b64decode(archive.split(",", 1)[-1] if archive.startswith("data:") else archive,
                                    validate=True)
            bundle = _open_zip(data)
        except (ValueError, binascii.Error, zipfile.BadZipFile) as error:
            raise ValueError("That file is not a zip of a vault") from error
        entries = [info for info in bundle.infolist() if not info.is_dir()]
        if len(entries) > MAX_FILES:
            raise ValueError(f"The vault holds {len(entries):,} files; CartoVox reads at most {MAX_FILES:,}")
        names = [_nfc(info.filename.replace("\\", "/")) for info in entries]
        root = _vault_root(names)
        for info, name in zip(entries, names):
            if not name.startswith(root):
                continue
            relative = name[len(root):]
            if not relative or ".." in relative.split("/") or relative.startswith("/"):
                continue
            reason = _wanted(relative)
            if reason:
                # CartoVox's own drawings and hidden folders are expected to
                # be there; only what the author may miss is listed.
                if reason not in ("hidden", "drawn by CartoVox"):
                    ignored.append({"path": relative, "reason": reason})
                continue
            limit = MAX_PAGE_BYTES if relative.endswith((".md", ".json")) else MAX_IMAGE_BYTES
            if info.file_size > limit:
                ignored.append({"path": relative, "reason": "too large"})
                continue
            raw[relative] = bundle.read(info)
    elif files is not None:
        if not isinstance(files, list) or not files:
            raise ValueError("Choose the vault as a .zip file or a folder")
        if len(files) > MAX_FILES:
            raise ValueError(f"The folder holds {len(files):,} files; CartoVox reads at most {MAX_FILES:,}")
        rows = []
        for item in files:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str) \
                    or not isinstance(item.get("data"), str):
                raise ValueError("Each vault file needs its path and data")
            rows.append((_nfc(item["path"].replace("\\", "/").lstrip("/")), item["data"]))
        names = [path for path, _ in rows]
        root = _vault_root(names)
        for path, encoded in rows:
            if not path.startswith(root):
                continue
            relative = path[len(root):]
            if not relative or ".." in relative.split("/"):
                continue
            reason = _wanted(relative)
            if reason:
                # CartoVox's own drawings and hidden folders are expected to
                # be there; only what the author may miss is listed.
                if reason not in ("hidden", "drawn by CartoVox"):
                    ignored.append({"path": relative, "reason": reason})
                continue
            try:
                raw[relative] = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
            except (ValueError, binascii.Error) as error:
                raise ValueError(f"{relative}: not valid file data") from error
    else:
        raise ValueError("Choose the vault as a .zip file or a folder")

    upload = upload_from(raw, ignored)
    if not upload["pages"] and not upload["images"]:
        raise ValueError("No Markdown pages were found in that vault")
    return upload


def upload_from(raw: Dict[str, bytes], ignored: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Pages and images by vault path, checked as an upload is: the shape
    :func:`_plan` reads, from a zip, a picked folder or a live vault
    (world/live_vault.py). ``raw`` holds only the paths :func:`_wanted` keeps."""
    ignored = list(ignored or [])
    raw = dict(raw)
    manifest = None
    marker = raw.pop(f"{STATE_DIR}/{MANIFEST_NAME}", None)
    if marker is not None:
        try:
            manifest = _clean_manifest(json.loads(marker.decode("utf-8")))
        except (UnicodeDecodeError, ValueError):
            manifest = None
    pages: Dict[str, str] = {}
    images: Dict[str, bytes] = {}
    page_bytes = image_bytes = 0
    for relative, data in sorted(raw.items()):
        extension = os.path.splitext(relative)[1].lower()
        if extension == ".md":
            text = _text(data)
            page_bytes += len(data)
            if text is None or len(data) > MAX_PAGE_BYTES:
                ignored.append({"path": relative, "reason": "not UTF-8 text" if text is None else "too large"})
                continue
            if any(ord(ch) < 32 and ch not in "\n\r\t" for ch in text):
                ignored.append({"path": relative, "reason": "holds control characters"})
                continue
            pages[relative] = text
        elif extension in IMAGE_SIGNATURES:
            image_bytes += len(data)
            if len(data) > MAX_IMAGE_BYTES or not data.startswith(IMAGE_SIGNATURES[extension]):
                ignored.append({"path": relative, "reason": "too large" if len(data) > MAX_IMAGE_BYTES
                                else "not the image its name says"})
                continue
            images[relative] = data
    if page_bytes > MAX_PAGES_BYTES or image_bytes > MAX_IMAGES_BYTES:
        raise ValueError("The vault's pages are limited to 48 MiB and its images to 32 MiB")
    return {"pages": pages, "images": images, "manifest": manifest, "ignored": ignored[:200]}


# ---------------------------------------------------------------------------
# Line changes laid back on a redrawn page
# ---------------------------------------------------------------------------

def _properties(lines: List[str]) -> Tuple[int, Dict[str, Tuple[int, int]]]:
    """The end of a page's properties block and where each property's lines
    are in it: a key's own line and the indented ones (list items, folded
    text) under it. ``(0, {})`` for a page with none."""
    from .codex import properties_end
    end = properties_end(lines)
    spans: Dict[str, Tuple[int, int]] = {}
    key, start = None, 0
    for index in range(1, max(end - 1, 1)):
        line = lines[index]
        match = re.match(r"^([^\s#:-][^:]*?)\s*:(?:\s|$)", line)
        if match:
            if key is not None:
                spans[key] = (start, index)
            key, start = match.group(1), index
    if key is not None:
        spans[key] = (start, end - 1)
    return end, spans


def property_changes(base: List[str], text: List[str]) -> List[Dict[str, Any]]:
    """The properties the author added, changed or removed, by key, each as
    its lines on the written page (none for a removed one)."""
    _, before = _properties(base)
    _, after = _properties(text)
    out = []
    for key, (start, end) in after.items():
        lines = text[start:end]
        if key not in before or base[before[key][0]:before[key][1]] != lines:
            out.append({"property": key, "lines": lines})
    out.extend({"property": key, "lines": []} for key in before if key not in after)
    return out


def _page_anchor(lines: List[str]) -> Optional[str]:
    """The line naming the place a generated page is about
    (``cartovox-id: "realm_0"``), which a rename does not change."""
    from .codex import PAGE_ID
    _, spans = _properties(lines)
    return lines[spans[PAGE_ID][0]] if PAGE_ID in spans else None


def set_property(lines: List[str], key: str, value: List[str]) -> List[str]:
    """``lines`` with one property set to ``value`` (removed when empty),
    starting a properties block on a page that has none."""
    lines = list(lines)
    end, spans = _properties(lines)
    if key in spans:
        start, stop = spans[key]
        lines[start:stop] = value
        if _properties(lines)[0] == 2:
            del lines[0:2]      # the last property went: no empty block
    elif value:
        if end:
            lines[end - 1:end - 1] = value
        else:
            lines[0:0] = ["---", *value, "---"]
    return lines


def hunks(base: List[str], text: List[str], keep=None) -> List[Dict[str, List[str]]]:
    """The author's changes to ``base`` as context-anchored line changes.

    ``keep(tag, i1, i2, j1, j2)`` can drop a change the caller has already
    turned into lore.
    """
    out = []
    matcher = difflib.SequenceMatcher(None, base, text, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (keep is not None and not keep(tag, i1, i2, j1, j2)):
            continue
        out.append({"before": base[max(0, i1 - CONTEXT):i1], "old": base[i1:i2],
                    "new": text[j1:j2], "after": base[i2:i2 + CONTEXT]})
    return out


def _meaningful(lines: List[str]) -> bool:
    return any(line.strip() for line in lines)


def _find(lines: List[str], needle: List[str], start: int) -> Optional[int]:
    size = len(needle)
    last = len(lines) - size
    if not size or last < 0:
        return None
    for index in (*range(min(start, last + 1), last + 1), *range(0, min(start, last + 1))):
        if lines[index:index + size] == needle:
            return index
    return None


def patch(lines: List[str], changes: List[Dict[str, List[str]]],
          fit: Optional[List[int]] = None) -> Tuple[List[str], List[List[str]], int]:
    """Lay each change where its context still is; return the page, the lines
    that found no place, and how many changes were placed. ``fit`` collects
    how many lines of context each placed change still had."""
    lines = list(lines)
    cursor, placed, unplaced = 0, 0, []
    for change in changes:
        if "property" in change:
            # Set by its key, so it holds whatever CartoVox's own
            # properties around it did; it is no evidence of which page
            # the other changes belong on.
            lines = set_property(lines, str(change["property"]), list(change.get("lines") or []))
            placed += 1
            continue
        done = False
        for context in (CONTEXT, 2, 1, 0):
            before = change["before"][len(change["before"]) - context:] if context else []
            after = change["after"][:context]
            needle = before + change["old"] + after
            if _meaningful(needle):
                at = _find(lines, needle, cursor)
                if at is not None:
                    start = at + len(before)
                    lines[start:start + len(change["old"])] = change["new"]
                    cursor = start + len(change["new"])
                    done = True
                    if fit is not None:
                        fit.append(context)
                    break
            present = before + change["new"] + after
            if change["new"] and _meaningful(present) and _find(lines, present, cursor) is not None:
                done = True     # the page already says it (a lore edit drew it)
                if fit is not None:
                    fit.append(context)
                break
        if done:
            placed += 1
        elif _meaningful(change["new"]):
            unplaced.append(change["new"])
    return lines, unplaced, placed


def _with_kept(lines: List[str], unplaced: List[List[str]]) -> str:
    text = "\n".join(lines)
    if not unplaced:
        return text
    blocks = "\n\n".join("\n".join(block).strip("\n") for block in unplaced)
    return f"{text.rstrip()}\n\n{KEPT_HEADING}\n\n{KEPT_NOTE}\n\n{blocks}\n"


def _page_edits(world_dir: str) -> dict:
    data = read_json(_state(world_dir, PAGE_EDITS), None)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("pages"), dict):
        return {"version": 1, "pages": {}}
    return data


def apply_page_edits(world_dir: str) -> Dict[str, Any]:
    """Lay the author's vault edits back on the freshly drawn generated pages.

    Called at the end of every Compendium build. A page whose name changed (a
    renamed realm is drawn under its new name) is found again in the same
    folder by where its changes fit. Pages the author left out of the vault
    are taken away again after. Returns what happened, per page.
    """
    try:
        return _apply_page_edits(world_dir)
    finally:
        hide_pages(world_dir)


def _apply_page_edits(world_dir: str) -> Dict[str, Any]:
    path = _state(world_dir, PAGE_EDITS)
    if not os.path.isfile(path):
        return {}
    data = _page_edits(world_dir)
    generated = os.path.join(_codex(world_dir), GENERATED)
    results, rekeyed = {}, {}
    claimed = set(data["pages"])
    for key in sorted(data["pages"]):
        entry = data["pages"][key]
        changes = entry.get("hunks") if isinstance(entry, dict) else None
        if not isinstance(changes, list) or owner_of(f"{GENERATED}/{key}") != "generated":
            continue
        target = os.path.join(generated, *key.split("/"))
        if not os.path.isfile(target):
            folder = os.path.dirname(target)
            best, best_score = None, 0
            anchors = {change.get("anchor") for change in changes if change.get("anchor")}
            lines_only = [change for change in changes if "property" not in change]
            if os.path.isdir(folder):
                for name in sorted(os.listdir(folder)):
                    relative = "/".join([*key.split("/")[:-1], name])
                    if not name.endswith(".md") or relative in claimed:
                        continue
                    fit: List[int] = []
                    with open(os.path.join(folder, name), encoding="utf-8") as handle:
                        page = _lines(handle.read())
                    # The page that says it is the same place is that page.
                    if anchors and _page_anchor(page) in anchors:
                        best = relative
                        break
                    _, unplaced, placed = patch(page, lines_only, fit)
                    # The page the lines were written on is the one where they
                    # still sit among the same neighbours, not merely one that
                    # has the same heading somewhere.
                    score = sum(fit)
                    if (lines_only and placed * 2 >= len(lines_only) and score >= 2 * placed
                            and score > best_score):
                        best, best_score = relative, score
            if best is None:
                results[key] = {"waiting": True, "placed": 0, "kept": 0}
                continue
            rekeyed[key] = best
            claimed.add(best)
            target = os.path.join(generated, *best.split("/"))
            key = best
        with open(target, encoding="utf-8") as handle:
            drawn = handle.read()
        lines, unplaced, placed = patch(_lines(drawn), changes)
        text = _with_kept(lines, unplaced)
        if text != drawn:
            _write_text(target, text)
        results[key] = {"waiting": False, "placed": placed, "kept": len(unplaced)}
    changed = False
    for old, new in rekeyed.items():
        data["pages"][new] = data["pages"].pop(old)
        changed = True
    for key, result in results.items():
        if key in data["pages"] and data["pages"][key].get("result") != result:
            data["pages"][key]["result"] = result
            changed = True
    if changed:
        atomic_write_json(path, data)
    return results


# ---------------------------------------------------------------------------
# Generated pages left out of the vault
# ---------------------------------------------------------------------------

def _hidden(world_dir: str) -> dict:
    data = read_json(_state(world_dir, HIDDEN), None)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("pages"), dict):
        return {"version": 1, "pages": {}}
    return data


def _save_hidden(world_dir: str, data: dict) -> None:
    path = _state(world_dir, HIDDEN)
    if not data["pages"]:
        if os.path.isfile(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, data)


def _first_heading(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8") as handle:
            heading = _heading(_lines(handle.read(4096)))
    except (OSError, UnicodeDecodeError):
        return None
    return heading[1] if heading else None


def _hidden_page(world_dir: str, record: Mapping[str, Any], lore: dict, summary: dict) -> Optional[str]:
    """Where a left-out page is drawn now: an entity's page follows its
    renames, found by the name its heading gives; any other page keeps its path."""
    if not record.get("folder"):
        path = str(record.get("path") or "")
        return path if owner_of(path) == "generated" else None
    bucket, key = record.get("bucket"), str(record.get("key") or "")
    if bucket == "settlements":
        name = ((summary.get("names") or {}).get("cities") or {}).get(key)
    else:
        name = next((row.get("name") for row in lore.get(bucket) or []
                     if isinstance(row, dict) and str(row.get("id") or row.get("name")) == key), None)
    folder = os.path.join(_codex(world_dir), GENERATED, str(record["folder"]))
    if not name or not os.path.isdir(folder):
        return None
    for entry in sorted(os.listdir(folder)):
        if entry.endswith(".md") and _first_heading(os.path.join(folder, entry)) == str(name):
            return f"{GENERATED}/{record['folder']}/{entry}"
    return None


def hide_pages(world_dir: str) -> List[str]:
    """Take the pages the author left out of the vault away from the pages
    just drawn; returns the pages removed."""
    hidden = _hidden(world_dir)["pages"]
    if not hidden:
        return []
    lore, summary = _load_world(world_dir)
    removed = []
    for record in hidden.values():
        relative = _hidden_page(world_dir, record, lore, summary)
        target = _located(world_dir, relative) if relative else None
        if target and os.path.isfile(target):
            os.remove(target)
            removed.append(relative)
    return removed


# ---------------------------------------------------------------------------
# Turning a generated page's edits into lore
# ---------------------------------------------------------------------------

def _load_world(world_dir: str) -> Tuple[dict, dict]:
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    return (lore if isinstance(lore, dict) else {}), (summary if isinstance(summary, dict) else {})


def _value(entry: Any, dotted: str) -> Any:
    for step in dotted.split("."):
        if not isinstance(entry, dict):
            return None
        entry = entry.get(step)
    return entry


def _entity_for(relative: str, heading: Optional[str], lore: dict, summary: dict) -> Optional[dict]:
    """The lore entry a generated page is drawn from, by folder and heading."""
    parts = relative.split("/")
    if len(parts) != 3 or parts[1] not in ENTITY_FOLDERS or not heading:
        return None
    bucket, rename_bucket = ENTITY_FOLDERS[parts[1]]
    if bucket == "settlements":
        cities = (summary.get("names") or {}).get("cities") or {}
        matches = [fid for fid, name in cities.items() if str(name) == heading]
        if len(matches) != 1:
            return None
        return {"bucket": bucket, "rename": rename_bucket, "key": matches[0], "name": heading,
                "entry": next((row for row in lore.get("settlements") or []
                               if isinstance(row, dict) and row.get("id") == matches[0]), {})}
    rows = [row for row in lore.get(bucket) or [] if isinstance(row, dict) and row.get("name") == heading]
    if len(rows) != 1:
        return None
    row = rows[0]
    return {"bucket": bucket, "rename": rename_bucket, "key": str(row.get("id") or row.get("name")),
            "name": heading, "entry": row}


def _name_of_stem(stem: str, folder: str) -> str:
    """The name a generated page's file stem gives: ``Con (realm)`` is the
    realm Con, filed so because Windows keeps the name for a device."""
    from .codex import KIND_WORDS, page_stem
    suffix = f" ({KIND_WORDS.get(folder)})"
    name = stem[: -len(suffix)]
    return name if stem.endswith(suffix) and name and page_stem(name, folder) == stem else stem


def _candidates(relative: str, entity: Optional[dict], lore: dict) -> List[dict]:
    """Every prose value the page may print, with the override it would be."""
    out = []

    def add(bucket, key, name, entry, fields):
        for field in fields:
            value = _value(entry, field)
            if isinstance(value, str) and len(value.strip()) >= 3:
                out.append({"bucket": bucket, "key": key, "name": name, "field": field, "value": value})

    if entity:
        add(entity["bucket"], entity["key"], entity["name"], entity["entry"],
            PROSE_FIELDS.get(entity["bucket"], ()))
    name = relative.rsplit("/", 1)[-1]
    if name == "Religions.md":
        for row in lore.get("religions") or []:
            if isinstance(row, dict):
                add("religions", str(row.get("id") or row.get("name")), str(row.get("name") or ""),
                    row, PROSE_FIELDS["religions"])
    if name == "Timeline.md":
        for era in lore.get("timeline") or []:
            if isinstance(era, dict) and era.get("era"):
                add("timeline", str(era["era"]), str(era["era"]), era, ("summary",))
    if name == "Trade_and_Economy.md":
        add("trade", "", "Trade", lore.get("trade") or {}, ("currency_system",))
    return out


def _substitution(old: str, new: str, candidates: List[dict]) -> Optional[dict]:
    """The one prose value an edit rewrote in place, or None."""
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < min(len(old), len(new)) - prefix and old[-1 - suffix] == new[-1 - suffix]:
        suffix += 1
    found = {}
    for candidate in candidates:
        value = candidate["value"]
        start = old.find(value)
        while start >= 0:
            end = start + len(value)
            if start <= prefix and end >= len(old) - suffix:
                tail = len(old) - end
                replacement = new[start:len(new) - tail] if tail else new[start:]
                if replacement.strip() and replacement != value:
                    identity = (candidate["bucket"], candidate["key"], candidate["field"])
                    found.setdefault(identity, dict(candidate, new=replacement.strip()))
            start = old.find(value, start + 1)
    if len(found) != 1:
        return None
    return next(iter(found.values()))


def _heading(lines: List[str]) -> Optional[Tuple[int, str]]:
    """``(line, name)`` of a page's first heading, after its properties."""
    from .codex import properties_end
    for index in range(properties_end(lines), len(lines)):
        line = lines[index]
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            return index, match.group(1)
        if line.strip():
            return None
    return None


def _sections(lines: List[str]) -> List[Tuple[str, int, int]]:
    """``(heading, heading line, end)`` for each ``## `` section of a page."""
    rows, current = [], None
    for index, line in enumerate(lines):
        if re.match(r"^#{1,2}\s", line) or line.strip() == "---":
            if current:
                rows.append((current[0], current[1], index))
            current = (line.lstrip("#").strip(), index) if line.startswith("## ") else None
    if current:
        rows.append((current[0], current[1], len(lines)))
    return rows


def _section_text(lines: List[str], start: int, end: int) -> str:
    body = [line for line in lines[start + 1:end] if line.strip() not in PLACEHOLDERS]
    return "\n".join(body).strip("\n").strip()


def _field_label(change: dict) -> str:
    field = change["field"].replace("ruler.", "ruler's ").replace("_", " ")
    who = change.get("name") or change.get("key") or ""
    return f"{who}: {field}" if who else field.capitalize()


def _note_sections(lines: List[str]) -> List[Tuple[str, int, int]]:
    """``(title, heading line, end)`` for each note on ``Author_Notes.md``;
    a heading inside a fenced example is the note's text, not a note."""
    rows, current, fence = [], None, None
    for index, line in enumerate(lines):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None and line.startswith("## "):
            if current:
                rows.append((current[0], current[1], index))
            current = (line[3:].strip(), index)
    if current:
        rows.append((current[0], current[1], len(lines)))
    return [row for row in rows if row[0] != KEPT_HEADING[3:]]


#: The line of inline tags under a note's heading (world/codex.py
#: ``note_tags_line``).
_NOTE_TAGS = re.compile(r"^Tags:((?:[ \t]+#[^\s#]+)*)[ \t]*$")


def _note_tags(text: str) -> Tuple[Optional[List[str]], str]:
    """A note section's tags line, read off its text: ``(tags, the rest)``;
    ``(None, text)`` when the section opens with no tags line."""
    head, _, rest = text.partition("\n")
    match = _NOTE_TAGS.match(head.strip())
    if not match:
        return None, text
    from .lore_scope import clean_tags
    tags: List[str] = []
    for word in match.group(1).split():
        try:
            tags += [tag for tag in clean_tags([word]) if tag.casefold() not in {kept.casefold() for kept in tags}]
        except ValueError:
            continue  # a tag Obsidian would not read (#1999) is no tag here either
    return tags, rest.strip("\n").strip()


def _note_order(lore: dict) -> List[Tuple[str, str, bool]]:
    """``(slug, title, is a question)`` for each note as ``Author_Notes.md``
    draws them (world/codex.py ``_write_author_notes``)."""
    from .codex import _question_note_title
    notes = lore.get("author_notes") or {}
    titles = {(q.get("override_target") or {}).get("note_slug"): _question_note_title(q)
              for q in lore.get("author_questions") or []
              if isinstance(q, dict) and (q.get("override_target") or {}).get("note_slug")}
    rows = []
    for slug in dict.fromkeys([*notes, *titles]):
        first = re.match(r"^\s*#{1,6}\s+([^\n]+)\n?", str(notes.get(slug) or ""))
        title = titles.get(slug) or (first[1] if first else
                                     str(slug).replace("_", " ").replace("-", " ").capitalize())
        rows.append((str(slug), title.strip(), slug in titles))
    return rows


def _note_slug(title: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:60] or "note"
    slug, number = base, 2
    while slug in taken:
        slug, number = f"{base}-{number}", number + 1
    return slug


def plan_notes(a: List[str], b: List[str], lore: dict) -> Tuple[List[dict], set, set]:
    """The author's notes an edited ``Author_Notes.md`` writes: each section
    changed, added or deleted is that note set, added or removed. Returns the
    changes and the lines, in the page as exported and as written, they cover."""
    notes = lore.get("author_notes") or {}
    order = _note_order(lore)
    base = [(title, _section_text(a, start, end)) for title, start, end in _note_sections(a)]
    written = [(title, _section_text(b, start, end)) for title, start, end in _note_sections(b)]
    mapped_a = {line for _, start, end in _note_sections(a) for line in range(start, end)}
    mapped_b = {line for _, start, end in _note_sections(b) for line in range(start, end)}

    # Each exported section is the note of that title, in the order drawn.
    used: set = set()
    slugs = []
    for title, _ in base:
        slug = next((row for row in order if row[1] == title and row[0] not in used), None)
        if slug:
            used.add(slug[0])
        slugs.append(slug)
    # Sections still titled as they left pair with themselves; a retitled one
    # pairs with the section that is gone from the same place.
    pairs, left_b = {}, list(range(len(written)))
    for i, (title, _) in enumerate(base):
        j = next((j for j in left_b if written[j][0] == title), None)
        if j is not None:
            pairs[i] = j
            left_b.remove(j)
    left_a = [i for i in range(len(base)) if i not in pairs]
    for i, j in zip(list(left_a), list(left_b)):
        pairs[i] = j
        left_a.remove(i)
        left_b.remove(j)

    def body(text: str) -> str:
        text = _note_tags(text)[1]
        return "" if text.strip() == UNANSWERED else text

    meta = lore.get("author_note_meta") or {}
    changes = []
    taken = set(notes) | {row[0] for row in order}
    for i, j in sorted(pairs.items()):
        slug = slugs[i]
        (was_title, was), (title, now) = base[i], written[j]
        # A tags line edited in the vault is the note's tags; one the page
        # left as it was, or took away, leaves them as they are.
        tags = _note_tags(now)[0]
        retagged = (slug is not None and tags is not None and body(now).strip()
                    and tags != list((meta.get(slug[0]) or {}).get("tags") or []))
        if slug is None or (_normal(body(was)) == _normal(body(now)) and title == was_title and not retagged):
            continue
        key, _, question = slug
        if not body(now).strip():
            if key in notes:
                changes.append({"kind": "note", "bucket": "notes", "key": key, "new": None,
                                "label": f"Remove the author's note {was_title}"})
            continue
        original = str(notes.get(key) or "")
        derived = key.replace("_", " ").replace("-", " ").capitalize()
        heading = not question and (re.match(r"^\s*#{1,6}\s", original) or title != derived)
        changes.append({"kind": "note", "bucket": "notes", "key": key,
                        "new": f"# {title}\n\n{body(now)}" if heading else body(now),
                        "label": f"Author's note: {title if not question else was_title}",
                        **({"tags": tags} if retagged else {})})
    for j in left_b:
        title, now = written[j]
        if body(now).strip():
            key = _note_slug(title, taken)
            taken.add(key)
            tags = _note_tags(now)[0]
            changes.append({"kind": "note", "bucket": "notes", "key": key,
                            "new": f"# {title}\n\n{body(now)}",
                            "label": f"New author's note: {title}", **({"tags": tags} if tags else {})})
    for i in left_a:
        if slugs[i] and slugs[i][0] in notes:
            changes.append({"kind": "note", "bucket": "notes", "key": slugs[i][0], "new": None,
                            "label": f"Remove the author's note {base[i][0]}"})
    return changes, mapped_a, mapped_b


def plan_generated(relative: str, base: str, text: str, lore: dict, summary: dict,
                   subs: Optional[Dict[str, str]] = None,
                   rename_to: Optional[str] = None) -> Dict[str, Any]:
    """What an edit to a generated page becomes: lore edits and kept lines.

    ``base`` is the page as it was exported; ``subs`` the renames the same
    sync makes, whose link updates (Obsidian rewrites every link when a note
    is renamed) are not the author's own lines. ``rename_to`` is the page's
    new name when the author renamed its file.
    """
    from .lore_override import _replace_text
    heading = _heading(_lines(base))
    entity = _entity_for(relative, heading[1] if heading else None, lore, summary)
    # Names follow a rename on the redrawn page, the author's lines included.
    a = _lines(_replace_text(base, subs) if subs else base)
    b = _lines(_replace_text(text, subs) if subs else text)
    candidates = _candidates(relative, entity, lore)
    changes: List[dict] = []
    # Line indexes, in the page as exported (a) and as written (b), whose
    # edits became lore; a change wholly inside both is not kept as lines.
    mapped_a: set = set()
    mapped_b: set = set()

    # The author's notes are drawn from the notes themselves, section by
    # section, so a section written in Obsidian is that note.
    if relative == AUTHOR_NOTES:
        notes, mapped_a, mapped_b = plan_notes(a, b, lore)
        changes.extend(notes)

    # The properties block: what the author set there is kept by key, so it
    # outlives CartoVox redrawing its own properties (a moved pin, a new tag).
    properties = property_changes(a, b)
    anchor = _page_anchor(a)
    if anchor:
        for change in properties:
            change["anchor"] = anchor
    mapped_a.update(range(_properties(a)[0]))
    mapped_b.update(range(_properties(b)[0]))

    # A new name in the page's heading, or a renamed file, is a rename everywhere.
    new_heading = _heading(b)
    new_name = rename_to or (new_heading[1] if new_heading else None)
    if rename_to and new_heading and heading and new_heading[1] != heading[1]:
        new_name = new_heading[1]
    if entity and heading and new_name and new_name != heading[1]:
        changes.append({"kind": "rename", "bucket": entity["rename"], "key": entity["key"],
                        "old": heading[1], "new": new_name,
                        "label": f"Rename {heading[1]} to {new_name} everywhere"})
        mapped_a.add(heading[0])
        if new_heading:
            mapped_b.add(new_heading[0])

    # A town's page: whatever is written under its sections is the town's own
    # prose, which the dossier and every export read. The page draws those
    # sections again from the prose, so none of their lines are kept as lines.
    if entity and entity["bucket"] == "settlements":
        before = {name.casefold(): (start, end) for name, start, end in _sections(a)}
        for name, start, end in _sections(a):
            if name.casefold() in SETTLEMENT_SECTIONS:
                mapped_a.update(range(start, end))
        for name, start, end in _sections(b):
            field = SETTLEMENT_SECTIONS.get(name.casefold())
            if not field:
                continue
            mapped_b.update(range(start, end))
            written = _section_text(b, start, end)
            was = _section_text(a, *before[name.casefold()]) if name.casefold() in before else ""
            if written == was:
                continue
            existing = next((row for row in changes if row.get("field") == field), None)
            if existing:
                existing["new"] = f"{existing['new']}\n\n{written}".strip()
            else:
                changes.append({"kind": "field", "bucket": "settlements", "key": entity["key"],
                                "name": entity["name"], "field": field, "new": written,
                                "old": (entity["entry"] or {}).get(field) or ""})

    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace" or (set(range(i1, i2)) <= mapped_a and set(range(j1, j2)) <= mapped_b):
            continue
        old_block, new_block = "\n".join(a[i1:i2]), "\n".join(b[j1:j2])
        # An answer written where the page asked a question.
        prompt = re.match(r"^>\s*\*\*Author prompt:\*\*\s*(.+?)\s*$", old_block)
        if prompt and prompt.group(1) in PROMPTS:
            bucket, field = PROMPTS[prompt.group(1)]
            answer = "\n".join(re.sub(r"^>\s?", "", line) for line in b[j1:j2]).strip()
            if bucket == "trade":
                answer = re.sub(r"^\*\*Currency\*\*:\s*", "", answer)
            owner = entity if entity and entity["bucket"] == bucket else None
            if answer and (owner or bucket == "trade"):
                changes.append({"kind": "field", "bucket": bucket,
                                "key": owner["key"] if owner else "",
                                "name": owner["name"] if owner else "Trade", "field": field,
                                "new": answer, "old": ""})
                mapped_a.update(range(i1, i2))
                mapped_b.update(range(j1, j2))
                continue
        found = _substitution(old_block, new_block, candidates)
        if found:
            changes.append({"kind": "field", "bucket": found["bucket"], "key": found["key"],
                            "name": found["name"], "field": found["field"],
                            "new": found["new"], "old": found["value"]})
            mapped_a.update(range(i1, i2))
            mapped_b.update(range(j1, j2))

    for change in changes:
        if change["kind"] == "field":
            change["label"] = _field_label(change)

    def keep(tag, i1, i2, j1, j2):
        return not (set(range(i1, i2)) <= mapped_a and set(range(j1, j2)) <= mapped_b)

    return {"entity": entity, "changes": changes, "hunks": properties + hunks(a, b, keep)}


# ---------------------------------------------------------------------------
# The review
# ---------------------------------------------------------------------------

def _diff(base: Optional[str], text: Optional[str]) -> List[str]:
    rows = list(difflib.unified_diff(_lines(base or ""), _lines(text or ""), lineterm="", n=1))[2:]
    if len(rows) > DIFF_LINES:
        rows = rows[:DIFF_LINES] + [f"… {len(rows) - DIFF_LINES} more lines"]
    return rows


def _link_targets(text: str) -> List[str]:
    from .lore_import import wiki_targets
    return wiki_targets(text)


def _known_names(world_dir: str) -> Dict[str, List[str]]:
    """Every page title and imported alias in the Compendium, once per review."""
    from .lore_import import existing_names
    try:
        return existing_names(world_dir)[0]
    except (OSError, ValueError):
        return {}


def _resolve_links(names: Dict[str, List[str]], text: str, new_titles: Dict[str, str]) -> List[dict]:
    """Where each ``[[link]]`` on a page goes: page titles and imported aliases."""
    rows = []
    for target in _link_targets(text):
        stem = target.split("#", 1)[0].strip().rsplit("/", 1)[-1]
        paths = list(names.get(stem.casefold(), []))
        if stem.casefold() in new_titles and new_titles[stem.casefold()] not in paths:
            paths.append(new_titles[stem.casefold()])
        rows.append({"target": target, "paths": paths[:5],
                     "status": "found" if len(paths) == 1 else "ambiguous" if paths else "missing"})
    return rows


def _item_id(path: str) -> str:
    return "v" + _sha(path.encode("utf-8"))[:14]


def _located(world_dir: str, relative: str) -> str:
    """A vault path in the Compendium, in the spelling it has on disk."""
    current = _codex(world_dir)
    for part in relative.split("/"):
        current = os.path.join(current, _spelling(current, part))
    return current


def _exists(world_dir: str, relative: str) -> bool:
    """Whether a vault path is taken in the Compendium, in either spelling."""
    return os.path.exists(_located(world_dir, relative))


def _destination(world_dir: str, relative: str, owner: str, copy: bool = False) -> str:
    """Where a page of the author's lands in the Compendium."""
    # CartoVox's own folders (generated pages, import batches, books) keep
    # only what CartoVox put there; the author's new pages go beside them.
    if owner in ("generated", "imported", "chapter") or relative.startswith(
            (GENERATED + "/", IMPORTED + "/", "novels/")):
        rest = relative.split("/", 1)[1] if relative.startswith(GENERATED + "/") else relative
        relative = f"{FROM_VAULT}/{rest}"
    # A page written on a Mac may be called Aux.md, which Windows reads as a
    # device: the Compendium keeps it as Aux_.md, so it opens everywhere.
    relative = "/".join(windows_safe_name(part) or "_" for part in relative.split("/"))
    if not copy and not _exists(world_dir, relative):
        return relative
    stem, extension = os.path.splitext(relative)
    for number in range(1, 100):
        label = " (from vault)" if number == 1 else f" (from vault {number})"
        candidate = f"{stem}{label}{extension}"
        if not _exists(world_dir, candidate):
            return candidate
    raise ValueError(f"{relative}: too many copies already")


def _chapter_of(world_dir: str, relative: str) -> Optional[Tuple[str, str]]:
    parts = relative.split("/")
    if len(parts) != 3 or parts[0] != "novels":
        return None
    try:
        from .manuscript.storage import _book_dir, _load_manifest
        manifest = _load_manifest(_book_dir(world_dir, parts[1]))
    except Exception:
        return None
    stem = parts[2][:-3]
    if any(row.get("file") == stem for row in manifest.get("chapters") or []):
        return parts[1], stem
    return None


def _imported_page(world_dir: str, relative: str) -> Optional[Tuple[str, str]]:
    parts = relative.split("/")
    if owner_of(relative) != "imported":
        return None
    try:
        from .lore_import import batch_folder, report_at
        report = report_at(batch_folder(world_dir, parts[1]))
    except (OSError, ValueError, KeyError):
        return None
    page = next((row for row in report["pages"] if row.get("file") == parts[2]
                 and row.get("id") in report.get("selected", [])), None)
    return (parts[1], page["id"]) if page else None


def _owner(world_dir: str, relative: str) -> str:
    owner = owner_of(relative)
    if owner == "chapter" and not _chapter_of(world_dir, relative):
        return "author"
    if owner == "imported" and not _imported_page(world_dir, relative):
        return "author"
    return owner


OWNER_LABELS = {"generated": "CartoVox page", "imported": "Imported lore", "chapter": "Chapter",
                "author": "Your page", "author-file": "Image"}


def _plan(world_dir: str, upload: Dict[str, Any], record: Optional[dict] = None) -> Dict[str, Any]:
    """The review of an upload. ``record`` stands in for the export record: a
    live vault (world/live_vault.py) compares with what it last synced, not
    with a zip CartoVox packed."""
    lore, summary = _load_world(world_dir)
    manifest, found = upload.get("manifest"), "vault"
    notes = []
    if record is not None:
        manifest, found = record["manifest"], "live"
    else:
        record = _export_record(world_dir, manifest.get("id")) if manifest else None
    if manifest is None:
        record = _export_record(world_dir)
        manifest = record["manifest"] if record else None
        found = "library" if manifest else "none"
        if manifest:
            notes.append("This vault carries no export record, so it was compared with the last vault "
                         "CartoVox exported: " + time.strftime("%d %B %Y", time.localtime(record["modified"])) + ".")
        else:
            notes.append("This vault carries no export record and CartoVox has none either, so every page "
                         "that differs is listed as changed on both sides for you to choose.")
    elif manifest.get("world_id") and manifest["world_id"] not in _own_ids(world_dir):
        notes.append("This vault was exported from another world; pages it shares with this one are "
                     "compared all the same.")
    exported = (manifest or {}).get("pages") or {}
    texts = (record or {}).get("texts") or {}
    codex = _codex(world_dir)
    current = {relative: path for relative, path in vault_files(world_dir)}

    def current_text(relative):
        return _text(_read_bytes(current[relative])) if relative in current else None

    def current_sha(relative):
        data = _read_bytes(current[relative]) if relative in current else None
        return _sha(data) if data is not None else None

    pages, images = upload["pages"], upload["images"]
    items: List[Dict[str, Any]] = []
    cache: Dict[str, Any] = {}

    def known():
        if "names" not in cache:
            cache["names"] = _known_names(world_dir)
        return cache["names"]

    new_titles = {os.path.splitext(path.rsplit("/", 1)[-1])[0].casefold(): path
                  for path in pages if path not in exported}

    # A generated entity page the author renamed in Obsidian: gone under its
    # old name, new under another, much the same text.
    moved: Dict[str, str] = {}
    missing_generated = [path for path in exported if owner_of(path) == "generated" and path not in pages
                         and path.split("/")[1:2] and path.split("/")[1] in ENTITY_FOLDERS]
    for path in sorted(pages):
        if path in exported or owner_of(path) != "generated" or len(path.split("/")) != 3:
            continue
        folder = path.split("/")[1]
        best, ratio = None, 0.6
        for old in missing_generated:
            if old.split("/")[1] != folder or old in moved.values():
                continue
            base = texts.get(old) or (current_text(old) if current_sha(old) == exported.get(old) else None)
            if base is None:
                continue
            score = difflib.SequenceMatcher(None, _lines(base), _lines(pages[path]), autojunk=False).ratio()
            if score > ratio:
                best, ratio = old, score
        if best:
            moved[path] = best

    # One of the author's own pages moved to another folder: gone from where
    # it left, and a page with the very text it left with somewhere new.
    # Known by its text, so a move is not read as a new page and a deleted one.
    relocated: Dict[str, str] = {}
    gone: Dict[str, List[str]] = {}
    for path in sorted(exported):
        if path not in pages and owner_of(path) == "author" and _owner(world_dir, path) == "author" \
                and current_sha(path) is not None:
            gone.setdefault(exported[path], []).append(path)
            if texts.get(path) is not None:
                gone.setdefault("text:" + _sha(_normal(texts[path]).encode("utf-8")), []).append(path)
    if gone:
        for path in sorted(pages):
            if path in exported or path in moved:
                continue
            text = pages[path]
            for digest in (_sha(text.encode("utf-8")), "text:" + _sha(_normal(text).encode("utf-8"))):
                old = next((row for row in gone.get(digest, []) if row not in relocated.values()), None)
                if old:
                    relocated[path] = old
                    break

    # First pass: every page's status and its base.
    rows = []
    for path in sorted(set(pages) | set(exported) | set(images)):
        owner = _owner(world_dir, path) if (path in pages or path in exported) else owner_of(path)
        if owner not in PAGE_OWNERS and owner != "author-file":
            continue
        if path in moved.values() or path in relocated.values():
            continue
        if path in relocated:
            old = relocated[path]
            rows.append({"path": old, "vault_path": path, "owner": "author", "status": "moved",
                         "text": pages[path], "now": current_text(old)})
            continue
        vault_path = path
        source_path = moved.get(path)
        if source_path:
            path = source_path
        if owner == "author-file":
            if path not in images:
                continue
            data = images[path]
            if path in exported and _sha(data) == exported[path]:
                continue
            if current_sha(path) == _sha(data):
                continue
            status = "new" if path not in exported else (
                "edited" if current_sha(path) == exported[path] else "conflict")
            rows.append({"path": path, "owner": owner, "status": status, "image": data})
            continue
        vault_text = pages.get(vault_path)
        if vault_text is None:
            if path in exported and owner in PAGE_OWNERS and current_sha(path) is not None:
                rows.append({"path": path, "owner": owner, "status": "missing",
                             "base": texts.get(path), "now": current_text(path)})
            continue
        now_sha, now_text = current_sha(path), current_text(path)
        if path in exported:
            digest = exported[path]
            if _sha(vault_text.encode("utf-8")) == digest and not source_path:
                continue
            base = texts.get(path) or (now_text if now_sha == digest else None)
            if base is not None and _normal(base) == _normal(vault_text) and not source_path:
                continue
            if now_text is not None and _normal(now_text) == _normal(vault_text) and not source_path:
                continue
            status = "edited" if now_sha == digest else "conflict"
            if source_path and status == "edited":
                status = "renamed"
            rows.append({"path": path, "vault_path": vault_path, "owner": owner, "status": status,
                         "text": vault_text, "base": base, "now": now_text})
        else:
            if not _normal(vault_text):
                continue
            if now_text is not None:
                if _normal(now_text) == _normal(vault_text):
                    continue
                status = "conflict"
            else:
                status = "new"
            rows.append({"path": path, "owner": owner, "status": status, "text": vault_text,
                         "base": now_text if manifest is None else None, "now": now_text})

    # Renames the sync makes, so the links Obsidian rewrote for them are not
    # mistaken for the author's own lines.
    subs: Dict[str, str] = {}
    for row in rows:
        if row["owner"] != "generated" or row["status"] not in ("edited", "renamed") or row.get("base") is None:
            continue
        heading = _heading(_lines(row["base"]))
        entity = _entity_for(row["path"], heading[1] if heading else None, lore, summary)
        if not entity:
            continue
        if row["status"] == "renamed":
            new_name = _name_of_stem(os.path.splitext(row["vault_path"].rsplit("/", 1)[-1])[0],
                                     row["path"].split("/")[1])
            new_heading = _heading(_lines(row["text"]))
            if new_heading and new_heading[1] != heading[1]:
                new_name = new_heading[1]
            row["rename_to"] = new_name
            if new_name != heading[1]:
                subs[heading[1]] = new_name
        else:
            new_heading = _heading(_lines(row["text"]))
            if new_heading and heading and new_heading[1] != heading[1]:
                subs[heading[1]] = new_heading[1]

    for row in rows:
        path, owner, status = row["path"], row["owner"], row["status"]
        item: Dict[str, Any] = {"id": _item_id(path), "path": path, "owner": owner,
                                "owner_label": OWNER_LABELS.get(owner, owner),
                                "title": os.path.splitext(path.rsplit("/", 1)[-1])[0], "status": status,
                                "changes": [], "diff": [], "links": []}
        internal: Dict[str, Any] = {}
        if status == "missing":
            # A deletion is never carried out on its own: the author may have
            # left the page out of the copy they took to Obsidian.
            changed = (" CartoVox’s copy changed since the export." if current_sha(path) != exported.get(path)
                       else "")
            if owner == "author":
                item.update(options=["keep", "trash"], default="keep",
                            summary="Deleted in your vault. CartoVox keeps its copy unless you move it to the "
                                    "Compendium’s trash; undoing the sync brings it back." + changed)
            elif owner == "generated":
                heading = _heading(_lines(row.get("base") or row.get("now") or ""))
                entity = _entity_for(path, heading[1] if heading else None, lore, summary)
                internal["hide"] = ({"folder": path.split("/")[1], "bucket": entity["bucket"],
                                     "key": entity["key"], "name": entity["name"]} if entity
                                    else {"path": path})
                item.update(options=["keep", "hide"], default="keep",
                            summary="Deleted in your vault. CartoVox keeps drawing it unless you leave it out "
                                    "of the vault; the Compendium panel can show it again.")
            else:
                item.update(options=["keep"], default="keep",
                            summary="Not in your vault. CartoVox keeps its copy.")
        elif status == "moved":
            destination = _destination(world_dir, row["vault_path"], "author")
            item.update(options=["move", "skip"], default="move", destination=destination,
                        vault_path=row["vault_path"],
                        summary=f"Moved in your vault to {row['vault_path']}. CartoVox moves its page to "
                                f"{destination} too." + (" Its copy changed since the export and moves as it is now."
                                                         if current_sha(path) != exported.get(path) else ""))
            internal["move"] = (path, destination)
        elif owner == "author-file":
            destination = _destination(world_dir, path, owner) if status == "new" else path
            item.update(options=["apply", "skip"] if status != "conflict" else ["keep", "mine"],
                        default="apply" if status != "conflict" else "keep", destination=destination,
                        bytes=len(row["image"]),
                        summary=("A new image, kept at " + destination + "." if status == "new" else
                                 "Your copy of this image replaces CartoVox's." if status == "edited" else
                                 "This image changed in your vault and in CartoVox."))
            internal["image"] = row["image"]
        elif owner == "generated":
            text, base = row["text"], row.get("base")
            item["diff"] = _diff(base if base is not None else row.get("now"), text)
            if status == "new":
                destination = _destination(world_dir, path, owner)
                item.update(options=["apply", "skip"], default="apply", destination=destination,
                            summary=f"A page you wrote in CartoVox's folder. It becomes yours at {destination}.")
                item["links"] = _resolve_links(known(), text, new_titles)
                internal["write"] = (destination, text)
            elif base is None:
                copy_to = _destination(world_dir, path, owner, copy=True)
                item.update(options=["keep", "copy"], default="keep", destination=copy_to,
                            summary=("CartoVox redrew this page since the export and no longer has the page as it "
                                     "left, so your edits cannot be laid on it line by line. Keep CartoVox's, or "
                                     f"keep your whole page as {copy_to}."))
                internal["copy"] = (copy_to, text)
            else:
                plan = plan_generated(path, base, text, lore, summary, subs, row.get("rename_to"))
                fields = [change for change in plan["changes"] if change["kind"] == "field"]
                renames = [change for change in plan["changes"] if change["kind"] == "rename"]
                parts = []
                if renames:
                    parts.append("; ".join(change["label"] for change in renames))
                if fields:
                    parts.append(f"{len(fields)} lore edit{'s' if len(fields) != 1 else ''} "
                                 f"({', '.join(change['label'] for change in fields[:4])}"
                                 f"{'…' if len(fields) > 4 else ''})")
                note_changes = [change for change in plan["changes"] if change["kind"] == "note"]
                if note_changes:
                    parts.append(f"{len(note_changes)} change{'s' if len(note_changes) != 1 else ''} "
                                 "to your author's notes")
                if plan["hunks"]:
                    count = len(plan["hunks"])
                    parts.append(f"{count} change{'s' if count != 1 else ''} kept on the page through every rebuild")
                if not parts:
                    continue
                # A note's heading is its label already.
                item["changes"] = [
                    {"kind": change["kind"], "label": change["label"],
                     "value": (re.sub(r"^#\s+[^\n]*\n+", "", str(change.get("new") or ""))
                               if change["kind"] == "note" else str(change.get("new") or ""))[:400]}
                    for change in plan["changes"]]
                if plan["hunks"]:
                    item["changes"].append({"kind": "page", "label": "Kept on the page",
                                            "value": f"{len(plan['hunks'])} line change"
                                                     f"{'s' if len(plan['hunks']) != 1 else ''}"})
                internal["plan"] = plan
                if status == "conflict":
                    copy_to = _destination(world_dir, path, owner, copy=True)
                    item.update(options=["keep", "mine", "copy"], default="keep", destination=copy_to,
                                summary=("Changed in your vault and redrawn by CartoVox since the export. "
                                         "Yours becomes " + ", ".join(parts) + "; lines that no longer fit are "
                                         "kept at the foot of the page."))
                    internal["copy"] = (copy_to, text)
                else:
                    item.update(options=["apply", "skip"], default="apply",
                                summary="Becomes " + ", ".join(parts) + ".")
                    if status == "renamed":
                        item["vault_path"] = row["vault_path"]
        else:
            text, now = row["text"], row.get("now")
            item["diff"] = _diff(row.get("base") if row.get("base") is not None else now, text)
            item["links"] = _resolve_links(known(), text, new_titles)
            where = {"imported": "the imported page (one undo step in its batch)",
                     "chapter": "the chapter (its history keeps the old text)",
                     "author": "your page"}[owner]
            if status == "new":
                destination = _destination(world_dir, path, owner)
                item.update(options=["apply", "skip"], default="apply", destination=destination,
                            summary=f"A new page of yours, kept at {destination}.")
                internal["write"] = (destination, text)
            elif status == "edited":
                item.update(options=["apply", "skip"], default="apply",
                            summary=f"Your changes replace {where}.")
                internal["replace"] = text
            else:
                copy_to = _destination(world_dir, path, "author", copy=True)
                item.update(options=["keep", "mine", "copy"], default="keep", destination=copy_to,
                            summary=("Changed in your vault and in CartoVox since the export. Keep CartoVox's, "
                                     f"use yours (the other is kept in the undo), or keep yours as {copy_to}."))
                internal["replace"] = text
                internal["copy"] = (copy_to, text)
            if (manifest or {}).get("capture") == "notes-inbox" and status == "conflict":
                item.update(options=["keep", "copy"], default="keep",
                            summary=f"This imported capture was edited here. Keep it, or keep the incoming text as {copy_to}.")
            internal["current"] = now
        internal["now_sha"] = current_sha(path)
        items.append((item, internal))

    order = {"conflict": 0, "edited": 1, "renamed": 1, "moved": 1, "new": 2, "missing": 3}
    items.sort(key=lambda pair: (order.get(pair[0]["status"], 9), pair[0]["path"]))
    counts: Dict[str, int] = {}
    for item, _ in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    overrides_sha = _sha(_read_bytes(os.path.join(world_dir, "lore_overrides.json")) or b"")
    edits_sha = _sha(_read_bytes(_state(world_dir, PAGE_EDITS)) or b"")
    hidden_sha = _sha(_read_bytes(_state(world_dir, HIDDEN)) or b"")
    token = _sha(_encoded([
        (manifest or {}).get("id"), overrides_sha, edits_sha, hidden_sha,
        [(item["id"], item["status"], item.get("destination"), internal.get("now_sha"),
          _sha(_encoded(internal.get("plan", {}).get("changes", []))),
          _sha(_encoded(internal.get("plan", {}).get("hunks", []))),
          _sha((internal.get("replace") or internal.get("write", ("", ""))[1] or "").encode("utf-8")))
         for item, internal in items]]))[:32]
    review = {"token": token, "export": {"id": (manifest or {}).get("id"), "found": found},
              "notes": notes, "counts": counts, "items": [item for item, _ in items],
              "ignored": upload.get("ignored") or []}
    return {"review": review, "internal": {item["id"]: internal for item, internal in items},
            "items": {item["id"]: item for item, _ in items}}


@synchronized
def prepare(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Read an edited vault and say what bringing it back would do. Writes nothing."""
    return _plan(world_dir, read_upload(body))["review"]


# ---------------------------------------------------------------------------
# Applying the review
# ---------------------------------------------------------------------------

def _set_override(overrides: dict, change: dict) -> None:
    bucket, key, field, value = change["bucket"], change["key"], change.get("field"), change["new"]
    if change["kind"] == "rename":
        overrides.setdefault("renames", {}).setdefault(bucket, {})[key] = value
    elif change["kind"] == "note":
        if value is None:
            overrides.setdefault("notes", {}).pop(key, None)
        else:
            overrides.setdefault("notes", {})[key] = value
        if value is not None and "tags" in change:
            meta = overrides.setdefault("note_meta", {})
            if not isinstance(meta.get(key), dict):
                meta[key] = {}
            meta[key]["tags"] = list(change["tags"])
    elif bucket == "trade":
        overrides.setdefault("trade", {})[field] = value
    elif bucket == "timeline":
        overrides.setdefault("timeline", {}).setdefault("eras", {}).setdefault(key, {})["summary"] = value
    elif "." in field:
        head, tail = field.split(".", 1)
        overrides.setdefault(bucket, {}).setdefault(key, {}).setdefault(head, {})[tail] = value
    else:
        overrides.setdefault(bucket, {}).setdefault(key, {})[field] = value


def _history(world_dir: str) -> dict:
    data = read_json(_state(world_dir, HISTORY), None)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("syncs"), list):
        return {"version": 1, "syncs": []}
    return data


def _save_history(world_dir: str, history: dict) -> None:
    history["syncs"] = history["syncs"][-KEEP_SYNCS:]
    while len(_encoded(history)) > MAX_HISTORY_BYTES and len(history["syncs"]) > 1:
        history["syncs"].pop(0)
    path = _state(world_dir, HISTORY)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, history)


def _edits_digest(world_dir: str) -> str:
    """The kept lines themselves; where each build laid them is not an edit."""
    pages = _page_edits(world_dir)["pages"]
    return _sha(_encoded(sorted((key, entry.get("hunks")) for key, entry in pages.items())))


def _save_page_edits(world_dir: str, data: dict) -> None:
    path = _state(world_dir, PAGE_EDITS)
    if not data["pages"]:
        if os.path.isfile(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, data)


def _prune_folders(world_dir: str, relative: str) -> None:
    """Remove the folders a moved or deleted page of the author's leaves
    empty, as Obsidian did; CartoVox's own folders stay."""
    parts = relative.split("/")[:-1]
    if not parts or parts[0] in (GENERATED, IMPORTED, "novels"):
        return
    while parts:
        folder = _located(world_dir, "/".join(parts))
        try:
            os.rmdir(folder)
        except OSError:
            return
        parts.pop()


def _rebuild(world_dir: str) -> None:
    from .lore_override import reapply_to_world
    reapply_to_world(world_dir)


@synchronized
def apply(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """Apply the reviewed choices, if the vault and the world are as reviewed.

    Everything one sync writes is recorded as it is written, so a failure part
    way puts back what was already done, and a finished sync can be undone.
    """
    upload = read_upload(body)
    planned = _plan(world_dir, upload)
    if body.get("token") != planned["review"]["token"]:
        raise Conflict("The world or the vault changed since the review. Read the vault again.")
    decisions = body.get("decisions") or {}
    if not isinstance(decisions, dict) or not set(decisions) <= set(planned["items"]):
        raise ValueError("Choices must refer to pages in the review")
    for key, choice in decisions.items():
        if choice not in planned["items"][key]["options"]:
            raise ValueError(f"{planned['items'][key]['path']}: choose one of its offered actions")
    return apply_planned(world_dir, planned, decisions)


def apply_planned(world_dir: str, planned: Dict[str, Any], decisions: Mapping[str, str]) -> Dict[str, Any]:
    """Carry out a plan from :func:`_plan` with checked choices (a review's,
    or a live vault's). The caller holds the world's document lock."""
    from .lore_import import edit_page, batch_folder, revision
    from .lore_override import get_lore_overrides, save_lore_overrides
    overrides_path = os.path.join(world_dir, "lore_overrides.json")
    edits = _page_edits(world_dir)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {"at": stamp, "export": planned["review"]["export"]["id"], "files": [],
             "overrides": {"before": _text(_read_bytes(overrides_path)), "after": None},
             "page_edits": {"before": _text(_read_bytes(_state(world_dir, PAGE_EDITS))), "after": None},
             "hidden": {"before": _text(_read_bytes(_state(world_dir, HIDDEN))), "after": None}}
    files = entry["files"]
    overrides = None
    hidden = None
    done: List[dict] = []
    rebuild = False

    def record_file(relative, before, after, via=None):
        files.append({"path": relative, "before": before, "after": _sha(after) if after is not None else None,
                      **({"via": via} if via else {})})

    def new_page(destination, text):
        target = _safe_target(world_dir, destination)
        if os.path.exists(target):
            raise Conflict(f"{destination} appeared since the review. Read the vault again.")
        _write_text(target, text)
        record_file(destination, None, text.encode("utf-8"))

    try:
        for item_id, item in planned["items"].items():
            choice = decisions.get(item_id, item["default"])
            internal = planned["internal"][item_id]
            path, owner = item["path"], item["owner"]
            if choice in ("keep", "skip"):
                continue
            if choice == "move":
                # The author's page moves where they moved it, as CartoVox has it now.
                source, destination = internal["move"]
                target = _safe_target(world_dir, destination)
                if os.path.exists(target):
                    raise Conflict(f"{destination} appeared since the review. Read the vault again.")
                before = _read_bytes(_safe_target(world_dir, source))
                if before is None:
                    raise Conflict(f"{source} is gone since the review. Read the vault again.")
                _write_bytes(target, before)
                record_file(destination, None, before)
                os.remove(_safe_target(world_dir, source))
                files.append({"path": source, "before": _text(before), "after": None})
                _prune_folders(world_dir, source)
                done.append({"path": path, "action": "move", "to": destination})
                continue
            if choice in ("trash", "hide"):
                target = _safe_target(world_dir, path)
                before = _text(_read_bytes(target))
                if before is None:
                    raise Conflict(f"{path} is gone since the review. Read the vault again.")
                row = {"path": path, "before": before, "after": None}
                if choice == "trash":
                    # Kept in the Compendium's own hidden folder, out of the vault,
                    # where the sync's undo finds it.
                    row["trashed"] = f"{TRASH}/{stamp.replace(':', '')}/{path}"
                    _write_text(_state(world_dir, row["trashed"]), before)
                else:
                    if hidden is None:
                        hidden = _hidden(world_dir)
                    hidden["pages"][path.split("/", 1)[1]] = dict(internal["hide"], at=stamp)
                os.remove(target)
                files.append(row)
                _prune_folders(world_dir, path)
                done.append({"path": path, "action": choice})
                continue
            if choice == "copy":
                new_page(*internal["copy"])
                done.append({"path": path, "action": "copy", "to": internal["copy"][0]})
            elif owner == "author-file":
                destination = item.get("destination") or path
                target = _safe_target(world_dir, destination)
                before = _read_bytes(target)
                _write_bytes(target, internal["image"])
                files.append({"path": destination, "binary": True, "after": _sha(internal["image"]),
                              "before_b64": base64.b64encode(before).decode("ascii") if before is not None else None})
                done.append({"path": path, "action": "image", "to": destination})
            elif "write" in internal:
                new_page(*internal["write"])
                done.append({"path": path, "action": "new", "to": internal["write"][0]})
            elif "plan" in internal:
                plan = internal["plan"]
                if overrides is None:
                    overrides = get_lore_overrides(world_dir)
                for change in plan["changes"]:
                    _set_override(overrides, change)
                if plan["hunks"]:
                    key = path.split("/", 1)[1]
                    rename = next((change for change in plan["changes"] if change["kind"] == "rename"), None)
                    if rename and "/" in key:
                        # The page is drawn under its new name from now on.
                        from .codex import _slug
                        key = key.rsplit("/", 1)[0] + "/" + (_slug(rename["new"]) or rename["new"]) + ".md"
                    kept = edits["pages"].get(key) or {"hunks": []}
                    kept["hunks"] = list(kept.get("hunks") or []) + plan["hunks"]
                    kept.update({"at": stamp, "export": entry["export"]})
                    kept.pop("result", None)
                    edits["pages"][key] = kept
                rebuild = True
                done.append({"path": path, "action": "lore", "changes": len(plan["changes"]),
                             "kept": len(plan["hunks"])})
            else:
                # A page of the author's own, replaced.
                text = internal["replace"]
                if owner == "imported":
                    batch, page_id = _imported_page(world_dir, path)
                    edit_page(world_dir, batch, revision(batch_folder(world_dir, batch)), page_id=page_id,
                              markdown=text)
                    record_file(path, internal.get("current"), text.encode("utf-8"), via="imported")
                elif owner == "chapter":
                    from .manuscript.books import save_chapter
                    book, chapter = _chapter_of(world_dir, path)
                    save_chapter(world_dir, book, chapter, text)
                    record_file(path, internal.get("current"), text.encode("utf-8"), via="chapter")
                else:
                    target = _safe_target(world_dir, path)
                    before = _text(_read_bytes(target))
                    _write_text(target, text)
                    record_file(path, before, text.encode("utf-8"))
                done.append({"path": path, "action": "replace"})

        if hidden is not None:
            _save_hidden(world_dir, hidden)
            entry["hidden"]["after"] = _sha(_read_bytes(_state(world_dir, HIDDEN)) or b"")
        if overrides is not None:
            save_lore_overrides(world_dir, overrides)
            entry["overrides"]["after"] = _sha(_read_bytes(overrides_path) or b"")
        if rebuild:
            _save_page_edits(world_dir, edits)
            entry["page_edits"]["after"] = _edits_digest(world_dir)
            _rebuild(world_dir)
    except Exception:
        # Nothing half-done: put back what this sync had already written.
        try:
            if _put_back(world_dir, entry):
                _rebuild(world_dir)
        except Exception:
            pass
        raise
    if not done:
        return {"applied": [], "status": status(world_dir)}
    history = _history(world_dir)
    history["syncs"].append(entry)
    _save_history(world_dir, history)
    return {"applied": done, "status": status(world_dir)}


def _put_back(world_dir: str, entry: dict) -> bool:
    """Restore what one sync wrote; say whether the Compendium must be redrawn."""
    from .lore_import import edit_page, batch_folder, revision
    overrides_path = os.path.join(world_dir, "lore_overrides.json")
    for row in reversed(entry["files"]):
        path = row["path"]
        target = _safe_target(world_dir, path)
        if row.get("binary"):
            if row.get("before_b64") is None:
                os.remove(target)
            else:
                _write_bytes(target, base64.b64decode(row["before_b64"]))
        elif row.get("via") == "imported":
            batch, page_id = _imported_page(world_dir, path)
            edit_page(world_dir, batch, revision(batch_folder(world_dir, batch)),
                      page_id=page_id, markdown=row["before"] or "")
        elif row.get("via") == "chapter":
            from .manuscript.books import save_chapter
            book, chapter = _chapter_of(world_dir, path)
            save_chapter(world_dir, book, chapter, row["before"] or "")
        elif row["before"] is None:
            # A page the sync added, still exactly as it wrote it.
            os.remove(target)
            _prune_folders(world_dir, path)
        else:
            _write_text(target, row["before"])
            if row.get("trashed") and os.path.isfile(_state(world_dir, row["trashed"])):
                os.remove(_state(world_dir, row["trashed"]))
    hidden = entry.get("hidden") or {}
    if hidden.get("after"):
        path = _state(world_dir, HIDDEN)
        if hidden.get("before") is None:
            if os.path.isfile(path):
                os.remove(path)
        else:
            _write_text(path, hidden["before"])
    rebuild = False
    if entry["overrides"].get("after"):
        if entry["overrides"]["before"] is None:
            os.remove(overrides_path)
        else:
            _write_text(overrides_path, entry["overrides"]["before"])
        rebuild = True
    if entry["page_edits"].get("after"):
        path = _state(world_dir, PAGE_EDITS)
        if entry["page_edits"]["before"] is None:
            if os.path.isfile(path):
                os.remove(path)
        else:
            _write_text(path, entry["page_edits"]["before"])
        rebuild = True
    return rebuild


@synchronized
def undo(world_dir: str) -> Dict[str, Any]:
    """Put back what the last sync changed, unless it has been changed since."""
    from .lore_import import edit_page, batch_folder, revision
    history = _history(world_dir)
    if not history["syncs"]:
        raise ValueError("No vault sync to undo")
    last = history["syncs"][-1]
    changed = []
    for row in last["files"]:
        data = _read_bytes(_located(world_dir, row["path"]))
        if row.get("after") and (data is None or _sha(data) != row["after"]):
            changed.append(row["path"])
        elif not row.get("after") and not row.get("binary") and data is not None:
            # A page the sync moved or took away is back: undoing would write over it.
            changed.append(row["path"])
    overrides_path = os.path.join(world_dir, "lore_overrides.json")
    if last["overrides"].get("after") and _sha(_read_bytes(overrides_path) or b"") != last["overrides"]["after"]:
        changed.append("the lore edits")
    if last["page_edits"].get("after") and _edits_digest(world_dir) != last["page_edits"]["after"]:
        changed.append("the kept page edits")
    if (last.get("hidden") or {}).get("after") and \
            _sha(_read_bytes(_state(world_dir, HIDDEN)) or b"") != last["hidden"]["after"]:
        changed.append("the pages left out of the vault")
    if changed:
        raise Conflict("Changed since the sync, so it cannot be undone without losing that: "
                       + ", ".join(changed[:6]) + ("…" if len(changed) > 6 else ""))
    rebuild = _put_back(world_dir, last)
    history["syncs"].pop()
    _save_history(world_dir, history)
    if rebuild:
        _rebuild(world_dir)
    return {"undone": len(last["files"]), "status": status(world_dir)}


@synchronized
def forget(world_dir: str, page: Any) -> Dict[str, Any]:
    """Stop laying one page's kept vault edits on it; its lore edits stay."""
    edits = _page_edits(world_dir)
    if not isinstance(page, str) or page not in edits["pages"]:
        raise ValueError("Choose a page with kept vault edits")
    edits["pages"].pop(page)
    _save_page_edits(world_dir, edits)
    _rebuild(world_dir)
    return status(world_dir)


@synchronized
def unhide(world_dir: str, page: Any) -> Dict[str, Any]:
    """Draw a page the author left out of the vault into it again."""
    hidden = _hidden(world_dir)
    if not isinstance(page, str) or page not in hidden["pages"]:
        raise ValueError("Choose a page left out of the vault")
    hidden["pages"].pop(page)
    _save_hidden(world_dir, hidden)
    _rebuild(world_dir)
    return status(world_dir)


def status(world_dir: str) -> Dict[str, Any]:
    """The kept page edits, the pages left out and the last sync, for the Compendium panel."""
    edits = _page_edits(world_dir)
    history = _history(world_dir)
    last = history["syncs"][-1] if history["syncs"] else None
    hidden = _hidden(world_dir)["pages"]
    return {
        "pages": [{"page": key, "changes": len(entry.get("hunks") or []), "at": entry.get("at"),
                   **(entry.get("result") or {})}
                  for key, entry in sorted(edits["pages"].items())],
        "hidden": [{"page": key, "name": str(record.get("name") or os.path.splitext(key.rsplit("/", 1)[-1])[0]),
                    "at": record.get("at")} for key, record in sorted(hidden.items())],
        "last_sync": ({"at": last["at"], "files": len(last["files"]),
                       "lore": bool(last["overrides"].get("after") or last["page_edits"].get("after"))}
                      if last else None),
    }
