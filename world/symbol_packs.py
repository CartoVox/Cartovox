"""Your own symbol packs: a folder or zip of pictures as a fourth symbol set.

Map-makers who own asset packs (Wonderdraft's PNG folders, a pack bought for
Inkarnate, their own drawings) bring them in as a pack. The folders a pack
arrives in say what each picture is: ``mountains/``, ``hills/``,
``volcanoes/``, ``trees/`` (``trees/conifer``, ``trees/palm``, ...),
``towns/`` and ``symbols/<group>``. Every picture is trimmed to its own
drawn pixels and kept at most ``STORED_SIDE`` pixels a side; one whose name
holds ``_tint`` takes the ground colour of the map it is drawn on.

A pack is the author's own: it is stored once per user beside the other
libraries (``<data root>/symbol-packs``), never inside a world, a bundle or
an export, and a sheet that names a pack this machine does not have draws
the built-in symbols instead.

Imports are bounded before a pixel is decoded. A zip is read member by
member from memory, never extracted by name: an absolute path, a ``..``, a
link or an encrypted member refuses the whole archive, and the member count,
each picture's size and the archive's unpacked size are capped, with a
ratio check for the small file that unpacks into gigabytes. What is kept is
re-encoded under names this module makes.
"""
from __future__ import annotations

import base64
import functools
import binascii
import io
import json
import re
import threading
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image

from .paths import data_root
from .ui_text import Figure, Text

DIRNAME = "symbol-packs"
#: Packs, pictures in one pack, and pictures and bytes across every pack.
MAX_PACKS = 60
MAX_PACK_SYMBOLS = 2000
MAX_SYMBOLS = 5000
MAX_STORE_BYTES = 512 * 1024 * 1024
#: One picture as it arrives, and the canvas its header may declare.
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_INPUT_SIDE = 8192
MAX_INPUT_PIXELS = 32_000_000
#: A picture is kept at most this many pixels a side, trimmed to its alpha.
STORED_SIDE = 512
#: Pixels at or below this alpha count as empty when a picture is trimmed.
TRIM_ALPHA = 8
#: A zip as uploaded, its members, and what they unpack to in all.
MAX_ZIP_BYTES = 160 * 1024 * 1024
MAX_ZIP_MEMBERS = 6000
MAX_ZIP_UNPACKED = 768 * 1024 * 1024
#: A member that unpacks to more than this many times its packed size, past
#: a megabyte, is a decompression bomb, not a picture.
MAX_ZIP_RATIO = 120
#: An SVG in a zip goes back to the browser to be drawn; this is its limit.
MAX_SVG_BYTES = 512 * 1024
MAX_SVGS = 2000
#: Pictures one request may add.
MAX_BATCH = 400

PICTURE_SUFFIXES = (".png", ".webp")
PACK_ID = re.compile(r"pack_[0-9a-f]{16}")
SYMBOL_ID = re.compile(r"s[0-9]{4}")

#: The folder names a pack's pictures arrive in, and what each one is.
KIND_FOLDERS = {
    "mountains": "mountains", "mountain": "mountains", "peaks": "mountains", "peak": "mountains",
    "hills": "hills", "hill": "hills",
    "volcanoes": "volcanoes", "volcanos": "volcanoes", "volcano": "volcanoes",
    "trees": "trees", "tree": "trees", "forest": "trees", "forests": "trees", "woods": "trees",
    "towns": "towns", "town": "towns", "cities": "towns", "city": "towns",
    "settlements": "towns", "villages": "towns",
    "symbols": "symbols", "symbol": "symbols", "icons": "symbols",
}
KINDS = ("mountains", "hills", "volcanoes", "trees", "towns", "symbols")
#: Tree groups by the words in their folder: Render Studio's tree kinds
#: (map_illustration: 0 conifer, 1 broadleaf, 2 tropical, 3 dead, 4 reeds).
TREE_WORDS = (
    (0, ("conifer", "pine", "fir", "spruce", "evergreen", "taiga")),
    (2, ("palm", "jungle", "tropical", "rainforest")),
    (3, ("dead", "bare", "snag", "burnt")),
    (4, ("reed", "marsh", "swamp", "rush")),
)
#: The World map's subjects (world/map_symbols.KINDS) each pack kind stands for.
WORLD_SUBJECTS = {
    "mountains": ("mountain", "peak", "ridge"),
    "hills": ("hill",),
    "volcanoes": ("volcano",),
    "trees": ("conifer", "broadleaf", "jungle", "taiga"),
}
#: Heights (m) whose land colour a ``_tint`` picture takes, by kind.
TINT_HEIGHT = {"mountains": 1800.0, "hills": 600.0, "volcanoes": 1600.0, "trees": 250.0,
               "towns": 150.0, "symbols": 150.0}

LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def root(base: Optional[str] = None) -> Path:
    folder = Path(str(base or data_root())) / DIRNAME
    if folder.is_symlink():
        raise ValueError(Text("The symbol pack folder must not be a symbolic link"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _folder(pack_id: str, base: Optional[str] = None) -> Path:
    if not isinstance(pack_id, str) or not PACK_ID.fullmatch(pack_id):
        raise ValueError(Text("Unknown symbol pack"))
    folder = root(base) / pack_id
    if folder.is_symlink() or not (folder / "pack.json").is_file():
        raise FileNotFoundError(Text("That symbol pack is not on this computer"))
    return folder


def load(pack_id: str, base: Optional[str] = None) -> Dict[str, Any]:
    with open(_folder(pack_id, base) / "pack.json", encoding="utf-8") as handle:
        return json.load(handle)


def _save(folder: Path, manifest: Dict[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(str(folder / "pack.json"), manifest)


def _summary(manifest: Dict[str, Any]) -> Dict[str, Any]:
    kinds: Dict[str, int] = {}
    for symbol in manifest["symbols"]:
        kinds[symbol["kind"]] = kinds.get(symbol["kind"], 0) + 1
    return {"id": manifest["id"], "name": manifest["name"], "count": len(manifest["symbols"]),
            "kinds": kinds, "bytes": manifest.get("bytes", 0)}


def listing(base: Optional[str] = None) -> Dict[str, Any]:
    """Every pack on this computer, with the store's totals and limits."""
    packs = []
    for folder in sorted(root(base).iterdir()):
        if folder.is_symlink() or not PACK_ID.fullmatch(folder.name):
            continue
        try:
            packs.append(_summary(load(folder.name, base)))
        except (OSError, ValueError, KeyError):
            continue
    packs.sort(key=lambda pack: pack["name"].lower())
    return {"packs": packs, "symbols": sum(pack["count"] for pack in packs),
            "bytes": sum(pack["bytes"] for pack in packs),
            "limits": {"packs": MAX_PACKS, "pack_symbols": MAX_PACK_SYMBOLS, "symbols": MAX_SYMBOLS,
                       "bytes": MAX_STORE_BYTES, "file_bytes": MAX_FILE_BYTES,
                       "zip_bytes": MAX_ZIP_BYTES, "batch": MAX_BATCH}}


def symbols(pack_id: str, base: Optional[str] = None) -> Dict[str, Any]:
    """A pack's pictures, for the page to list."""
    manifest = load(pack_id, base)
    return {**_summary(manifest), "symbols": manifest["symbols"]}


def delete(pack_id: str, base: Optional[str] = None) -> Dict[str, Any]:
    from .windows_safe import remove_tree
    with LOCK:
        folder = _folder(pack_id, base)
        for path in folder.iterdir():
            if path.is_symlink() or not path.is_file():
                raise ValueError(Text("Unsafe symbol pack contents"))
        remove_tree(folder)
    return {"ok": True}


def picture_path(pack_id: str, symbol_id: str, base: Optional[str] = None) -> Path:
    if not isinstance(symbol_id, str) or not SYMBOL_ID.fullmatch(symbol_id):
        raise ValueError(Text("Unknown symbol"))
    path = _folder(pack_id, base) / f"{symbol_id}.png"
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(Text("That symbol is not in the pack"))
    return path


@functools.lru_cache(maxsize=512)
def _picture(path: str, stamp: float) -> Image.Image:
    with Image.open(path) as image:
        image.load()
        return image.convert("RGBA")


def picture(pack_id: str, symbol_id: str, base: Optional[str] = None) -> Image.Image:
    path = picture_path(pack_id, symbol_id, base)
    return _picture(str(path), path.stat().st_mtime)


def picture_bytes(pack_id: str, symbol_id: str, tint: Optional[str] = None,
                  base: Optional[str] = None) -> bytes:
    """A picture as PNG, recoloured to ``tint`` (``#rrggbb``) when it asks for
    the ground's colour."""
    path = picture_path(pack_id, symbol_id, base)
    if not tint:
        return path.read_bytes()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(tint)):
        raise ValueError(Text("A tint is a six-digit hex colour"))
    out = io.BytesIO()
    tinted(picture(pack_id, symbol_id, base), tint).save(out, format="PNG")
    return out.getvalue()


def tinted(image: Image.Image, colour: str) -> Image.Image:
    """The picture in ``colour``'s hue at its own lightness, alpha kept."""
    import numpy as np
    from .cartography import recolour
    pixels = np.array(image.convert("RGBA"))
    pixels[..., :3] = recolour(pixels, colour)
    return Image.fromarray(pixels, "RGBA")


def tint_colour(kind: str, map_style: Optional[str]) -> str:
    """The land colour of a look at the height a ``_tint`` picture of this
    kind stands for."""
    from .map_appearance import ramp, ramp_stops
    rgb = ramp(TINT_HEIGHT.get(kind, 150.0), ramp_stops(map_style or "natural")[0])
    return "#{:02x}{:02x}{:02x}".format(*[int(round(value)) for value in rgb])


# ---------------------------------------------------------------------------
# Reading pictures and archives
# ---------------------------------------------------------------------------

def _safe_parts(name: str) -> List[str]:
    """A member's path as its folder names, or ValueError when it reaches
    outside the pack: absolute, a drive, or a ``..`` anywhere."""
    text = str(name).replace("\\", "/")
    if (not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text)
            or any(ord(character) < 32 for character in text)):
        raise ValueError(Text("The pack holds an unsafe path: {path}", path=repr(str(name)[:80])))
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValueError(Text("The pack holds an unsafe path: {path}", path=repr(str(name)[:80])))
    return parts


def _ignored(parts: List[str]) -> bool:
    """Folders and files an archiver adds that are not the pack's."""
    return any(part.startswith(".") or part == "__MACOSX" for part in parts)


def _classify(parts: List[str]) -> Tuple[str, str, str, bool]:
    """``(kind, group, name, tint)`` from a picture's folders and file name."""
    stem = parts[-1].rsplit(".", 1)[0]
    folders = [part.lower() for part in parts[:-1]]
    kind, group = "symbols", ""
    for index, folder in enumerate(folders):
        if folder in KIND_FOLDERS:
            kind = KIND_FOLDERS[folder]
            group = "/".join(parts[index + 1:-1])[:60]
            break
    else:
        if folders:
            group = parts[-2][:60]
    tint = "_tint" in stem.lower()
    name = re.sub(r"[_\s]+", " ", re.sub(r"_tint", "", stem, flags=re.I)).strip() or "symbol"
    return kind, group, name[:80], tint


def _read_picture(raw: bytes) -> Optional[Image.Image]:
    """A picture trimmed to its drawn pixels and reduced to STORED_SIDE, or
    None for an empty one. Refused before decoding when its header declares
    more than a picture can be."""
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(Text("Pictures can be at most {size} MiB", size=MAX_FILE_BYTES // (1024 * 1024)))
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            if probe.format not in ("PNG", "WEBP"):
                raise ValueError(Text("Only PNG and WebP pictures (and SVG drawings) go in a symbol pack"))
            if getattr(probe, "n_frames", 1) != 1:
                raise ValueError(Text("Animated pictures cannot be symbols"))
            width, height = probe.size
            if (min(width, height) < 1 or max(width, height) > MAX_INPUT_SIDE
                    or width * height > MAX_INPUT_PIXELS):
                raise ValueError(Text("Pictures can be at most {side} pixels a side", side=MAX_INPUT_SIDE))
            probe.load()
            image = probe.convert("RGBA")
    except Image.DecompressionBombError as error:
        raise ValueError(Text("This picture declares far more pixels than a symbol can have")) from error
    except (OSError, SyntaxError) as error:
        raise ValueError(Text("This file could not be read as a picture")) from error
    box = image.getchannel("A").point(lambda value: 255 if value > TRIM_ALPHA else 0).getbbox()
    if box is None:
        return None
    image = image.crop(box)
    if max(image.size) > STORED_SIDE:
        scale = STORED_SIDE / max(image.size)
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS)
    return image


def _zip_members(raw: bytes) -> Tuple[List[Tuple[List[str], bytes]], List[Dict[str, str]], List[str]]:
    """``(pictures, svgs, skipped)`` read from a zip in memory.

    ``pictures`` are (folders, bytes); ``svgs`` are the drawings the browser
    draws and sends back; ``skipped`` names what was left out and why.
    """
    if len(raw) > MAX_ZIP_BYTES:
        raise ValueError(Text("A symbol pack zip can be at most {size} MiB", size=MAX_ZIP_BYTES // (1024 * 1024)))
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as error:
        raise ValueError(Text("That file is not a zip archive")) from error
    with archive:
        members = archive.infolist()
        if len(members) > MAX_ZIP_MEMBERS:
            raise ValueError(Text("A symbol pack zip can hold at most {count} files", count=MAX_ZIP_MEMBERS))
        unpacked = 0
        for info in members:
            parts = _safe_parts(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(Text("The pack holds a link, which is not allowed: {path}", path=repr(info.filename[:80])))
            if info.flag_bits & 0x1:
                raise ValueError(Text("Encrypted zips cannot be imported"))
            unpacked += info.file_size
            if (info.file_size > 1024 * 1024
                    and info.file_size > MAX_ZIP_RATIO * max(info.compress_size, 1)):
                raise ValueError(Text("{name} unpacks to far more than its size: this zip is not a picture pack",
                                      name=parts[-1] if parts else "?"))
        if unpacked > MAX_ZIP_UNPACKED:
            raise ValueError(Text("This zip unpacks to more than {size} MiB", size=MAX_ZIP_UNPACKED // (1024 * 1024)))
        pictures, svgs, skipped = [], [], []
        for info in members:
            parts = _safe_parts(info.filename)
            if info.is_dir() or not parts or _ignored(parts):
                continue
            suffix = "." + parts[-1].rsplit(".", 1)[-1].lower() if "." in parts[-1] else ""
            if suffix not in PICTURE_SUFFIXES + (".svg",):
                skipped.append(Text("{path}: not a picture", path="/".join(parts)))
                continue
            limit = MAX_SVG_BYTES if suffix == ".svg" else MAX_FILE_BYTES
            if info.file_size > limit:
                skipped.append(Text("{path}: too large", path="/".join(parts)))
                continue
            # The header's size is the archive's claim; the read is bounded
            # by the limit whatever it says.
            with archive.open(info) as handle:
                data = handle.read(limit + 1)
            if len(data) > limit:
                skipped.append(Text("{path}: too large", path="/".join(parts)))
                continue
            if suffix == ".svg":
                if len(svgs) >= MAX_SVGS:
                    skipped.append(Text("{path}: too many drawings", path="/".join(parts)))
                    continue
                svgs.append({"path": "/".join(parts), "svg": data.decode("utf-8", "replace")})
            else:
                pictures.append((parts, data))
    return pictures, svgs, skipped


def _common_root(paths: List[List[str]]) -> int:
    """How many leading folders every path shares that are not a kind: a pack
    zipped as its own folder ("My Pack/mountains/a.png") reads like the folder."""
    if not paths:
        return 0
    depth = 0
    while all(len(parts) > depth + 1 for parts in paths):
        first = paths[0][depth]
        if first.lower() in KIND_FOLDERS or any(parts[depth] != first for parts in paths):
            break
        depth += 1
    return depth


def _decode_file(entry: Any) -> Tuple[List[str], bytes]:
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not isinstance(entry.get("data"), str):
        raise ValueError(Text("Each picture needs a path and its data"))
    data = entry["data"]
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    if len(data) > MAX_FILE_BYTES * 4 // 3 + 8:
        raise ValueError(Text("Pictures can be at most {size} MiB", size=MAX_FILE_BYTES // (1024 * 1024)))
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError(Text("A picture's data is not valid base64")) from error
    return _safe_parts(entry["path"]), raw


# ---------------------------------------------------------------------------
# Importing
# ---------------------------------------------------------------------------

def _clean_name(name: Any) -> str:
    text = " ".join(str(name or "").split())[:60]
    if not text or any(ord(character) < 32 for character in text):
        return "My symbols"
    return text


def _add(folder: Path, manifest: Dict[str, Any], items: Iterable[Tuple[List[str], bytes]],
         base: Optional[str]) -> Dict[str, Any]:
    """Add pictures to a pack within every cap; report what was left out."""
    totals = listing(base)
    room_symbols = MAX_SYMBOLS - totals["symbols"]
    room_bytes = MAX_STORE_BYTES - totals["bytes"]
    added, skipped = 0, []
    items = list(items)
    taken = {symbol["id"] for symbol in manifest["symbols"]}
    number = max([int(identifier[1:]) for identifier in taken] or [0])
    for parts, raw in items:
        label = "/".join(parts)
        if len(manifest["symbols"]) >= MAX_PACK_SYMBOLS:
            skipped.append(Text("{path}: the pack is full ({count} pictures)", path=label,
                                count=Figure(MAX_PACK_SYMBOLS, ",")))
            continue
        if room_symbols <= 0:
            skipped.append(Text("{path}: your symbol packs are full ({count} pictures)", path=label,
                                count=Figure(MAX_SYMBOLS, ",")))
            continue
        try:
            image = _read_picture(raw)
        except ValueError as error:
            # The picture's own reason is a message too (_read_picture).
            reason = error.args[0] if error.args and isinstance(error.args[0], Text) else str(error)
            skipped.append(Text("{path}: {reason}", path=label, reason=reason))
            continue
        if image is None:
            skipped.append(Text("{path}: the picture is empty", path=label))
            continue
        out = io.BytesIO()
        image.save(out, format="PNG", optimize=False, compress_level=6)
        data = out.getvalue()
        if len(data) > room_bytes:
            skipped.append(Text("{path}: your symbol packs are full ({size} MiB)", path=label,
                                size=MAX_STORE_BYTES // (1024 * 1024)))
            continue
        number += 1
        if number > 9999:
            skipped.append(Text("{path}: the pack is full", path=label))
            continue
        identifier = f"s{number:04d}"
        (folder / f"{identifier}.png").write_bytes(data)
        kind, group, name, tint = _classify(parts)
        manifest["symbols"].append({"id": identifier, "kind": kind, "group": group, "name": name,
                                    "tint": tint, "w": image.width, "h": image.height})
        manifest["bytes"] = manifest.get("bytes", 0) + len(data)
        room_symbols -= 1
        room_bytes -= len(data)
        added += 1
    _save(folder, manifest)
    return {"pack": _summary(manifest), "added": added, "skipped": skipped}


def import_pack(body: Dict[str, Any], base: Optional[str] = None) -> Dict[str, Any]:
    """A new pack from ``zip`` (base64) or ``files`` ([{path, data}]).

    SVG drawings in a zip come back as ``to_draw``: the browser draws each as
    a picture and sends it with ``add_files``, the way a folder's SVGs go."""
    zipped = body.get("zip")
    files = body.get("files")
    if (zipped is None) == (files is None):
        raise ValueError(Text("Send a zip or a folder's pictures"))
    svgs: List[Dict[str, str]] = []
    skipped: List[str] = []
    if zipped is not None:
        if not isinstance(zipped, str) or len(zipped) > MAX_ZIP_BYTES * 4 // 3 + 8:
            raise ValueError(Text("A symbol pack zip can be at most {size} MiB", size=MAX_ZIP_BYTES // (1024 * 1024)))
        try:
            raw = base64.b64decode(zipped.split(",", 1)[-1] if zipped.startswith("data:") else zipped,
                                   validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError(Text("The zip's data is not valid base64")) from error
        items, svgs, skipped = _zip_members(raw)
        # A pack zipped as its own folder reads like the folder: its
        # drawings come back from the browser under the same short paths.
        depth = _common_root([parts for parts, _ in items] + [entry["path"].split("/") for entry in svgs])
        items = [(parts[depth:], raw) for parts, raw in items]
        svgs = [{**entry, "path": "/".join(entry["path"].split("/")[depth:])} for entry in svgs]
    else:
        if not isinstance(files, list) or len(files) > MAX_BATCH:
            raise ValueError(Text("Send at most {count} pictures at a time", count=MAX_BATCH))
        items = [_decode_file(entry) for entry in files]
        items = [(parts, raw) for parts, raw in items if parts and not _ignored(parts)]
    if not items and not svgs:
        raise ValueError(Text("No PNG, WebP or SVG pictures were found"))
    with LOCK:
        if len(listing(base)["packs"]) >= MAX_PACKS:
            raise ValueError(Text("You can keep at most {count} symbol packs; remove one first", count=MAX_PACKS))
        pack_id = f"pack_{uuid.uuid4().hex[:16]}"
        folder = root(base) / pack_id
        folder.mkdir()
        manifest = {"format": "cartovox-symbol-pack", "version": 1, "id": pack_id,
                    "name": _clean_name(body.get("name")), "symbols": [], "bytes": 0}
        result = _add(folder, manifest, items, base)
    result["skipped"] = skipped + result["skipped"]
    result["to_draw"] = svgs
    return result


def add_files(pack_id: str, files: Any, base: Optional[str] = None) -> Dict[str, Any]:
    """More pictures for a pack: a folder sent in batches, or a zip's SVGs
    drawn by the browser."""
    if not isinstance(files, list) or len(files) > MAX_BATCH:
        raise ValueError(Text("Send at most {count} pictures at a time", count=MAX_BATCH))
    items = [_decode_file(entry) for entry in files]
    with LOCK:
        folder = _folder(pack_id, base)
        return _add(folder, load(pack_id, base),
                    [(parts, raw) for parts, raw in items if parts and not _ignored(parts)], base)


def rename(pack_id: str, name: Any, base: Optional[str] = None) -> Dict[str, Any]:
    with LOCK:
        folder = _folder(pack_id, base)
        manifest = load(pack_id, base)
        manifest["name"] = _clean_name(name)
        _save(folder, manifest)
    return {"pack": _summary(manifest)}


# ---------------------------------------------------------------------------
# Using a pack
# ---------------------------------------------------------------------------

def of_kind(manifest: Dict[str, Any], kind: str) -> List[Dict[str, Any]]:
    return [symbol for symbol in manifest["symbols"] if symbol["kind"] == kind]


def tree_kind(symbol: Dict[str, Any]) -> int:
    """Render Studio's tree kind for a tree picture, by its folder's words;
    broadleaf when it says nothing."""
    words = f"{symbol.get('group', '')} {symbol.get('name', '')}".lower()
    for kind, names in TREE_WORDS:
        if any(name in words for name in names):
            return kind
    return 1


def artwork(pack_id: str, symbol_id: str, base: Optional[str] = None) -> Dict[str, Any]:
    """A picture as a sheet's artwork asset (world/map_art.py), so the
    painting scatter brush lays it like any artwork."""
    from .map_art import working_copy
    manifest = load(pack_id, base)
    record = next((symbol for symbol in manifest["symbols"] if symbol["id"] == symbol_id), None)
    if record is None:
        raise FileNotFoundError(Text("That symbol is not in the pack"))
    image = picture(pack_id, symbol_id, base)
    side = max(image.size)
    canvas = Image.new("RGBA", (side, side))
    canvas.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return {"id": f"{pack_id[5:13]}-{symbol_id}", "name": record["name"][:80],
            "tags": " ".join(filter(None, (record["kind"], record["group"])))[:160],
            "pack": manifest["name"][:40], "data": working_copy(canvas)}


class PackStamps:
    """Render Studio's mountain and forest stamps from a pack, standing in for
    the sheet's own kit wherever the pack has pictures of that kind.

    The calls are ``map_illustration.Stamps``'s: each returns ``(image,
    anchor_x, anchor_y)``, the anchor at the picture's foot. A picture is
    sized to the stamp it replaces and kept within the reach the layers
    allow, so a tall picture never runs past a tile's edge.
    """

    def __init__(self, pack_id: str, base_kit: Any, map_style: Optional[str] = None,
                 base: Optional[str] = None):
        self.base_kit = base_kit
        self.painted = getattr(base_kit, "painted", False)
        self.pack_id = pack_id
        self.base = base
        self.cache: Dict[Any, Tuple[Image.Image, int, int]] = {}
        try:
            manifest = load(pack_id, base)
        except (OSError, ValueError):
            manifest = {"symbols": []}
        self.by_kind = {kind: of_kind(manifest, kind) for kind in KINDS}
        self.trees: Dict[int, List[Dict[str, Any]]] = {}
        for symbol in self.by_kind["trees"]:
            self.trees.setdefault(tree_kind(symbol), []).append(symbol)
        self.tints = {kind: tint_colour(kind, map_style) for kind in KINDS}

    def __getattr__(self, name):
        return getattr(self.base_kit, name)

    def _sprite(self, symbol: Dict[str, Any], kind: str, width: float, height: float,
                foot: float, mirror: bool):
        """The picture scaled to fit ``width`` × ``height`` pixels, anchored
        ``foot`` of the way down."""
        key = (symbol["id"], round(width), round(height), bool(mirror))
        if key not in self.cache:
            if len(self.cache) > 4096:
                self.cache.clear()
            image = picture(self.pack_id, symbol["id"], self.base)
            if symbol.get("tint"):
                image = tinted(image, self.tints[kind])
            scale = min(width / image.width, height / image.height)
            size = (max(2, round(image.width * scale)), max(2, round(image.height * scale)))
            image = image.resize(size, Image.Resampling.LANCZOS)
            if mirror:
                image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            self.cache[key] = (image, image.width // 2, int(round((image.height - 1) * foot)))
        return self.cache[key]

    def tree(self, kind: int, variant: int, height: int, mirror: bool):
        choices = self.trees.get(int(kind)) or self.by_kind["trees"]
        if not choices:
            return self.base_kit.tree(kind, variant, height, mirror)
        height = max(int(height), 2)
        symbol = choices[int(variant) % len(choices)]
        return self._sprite(symbol, "trees", height * 1.4, height * 1.5, 1.0, mirror)

    def _relief(self, kind: str, variant: int, width: int, mirror: bool, fallback):
        choices = self.by_kind[kind]
        if not choices:
            return fallback()
        width = max(int(width), 4)
        symbol = choices[int(variant) % len(choices)]
        return self._sprite(symbol, kind, width * 1.15, width * 1.2, 0.92, mirror)

    def mountain(self, variant: int, width: int, snow: int, mirror: bool):
        return self._relief("mountains", variant + 4 * int(snow), width, mirror,
                            lambda: self.base_kit.mountain(variant, width, snow, mirror))

    def hill(self, variant: int, width: int, mirror: bool):
        return self._relief("hills", variant, width, mirror,
                            lambda: self.base_kit.hill(variant, width, mirror))

    def volcano(self, variant: int, width: int, mirror: bool):
        return self._relief("volcanoes", variant, width, mirror,
                            lambda: self.base_kit.volcano(variant, width, mirror))

    def dune(self, variant: int, width: int, mirror: bool):
        return self.base_kit.dune(variant, width, mirror)


def world_library(library: Dict[str, Any], pack_id: str, map_style: Optional[str],
                  base: Optional[str] = None) -> Dict[str, Any]:
    """The World map's symbol library (world/map_symbols.library) with a
    pack's pictures standing in for every subject the pack has pictures of.

    A picture symbol is one ``image`` layer: the page draws the picture from
    ``href``, ``w`` units wide and ``h`` tall, its foot at the symbol's place.
    """
    manifest = load(pack_id, base)
    out = dict(library)
    out["set"] = f"pack:{pack_id}"
    drawings = dict(library["symbols"])
    for kind, subjects in WORLD_SUBJECTS.items():
        choices = of_kind(manifest, kind)
        if not choices:
            continue
        tint = tint_colour(kind, map_style)
        for identifier, drawing in library["symbols"].items():
            if drawing["kind"] not in subjects:
                continue
            symbol = choices[(drawing["variant"] + 4 * drawing.get("snow", 0)) % len(choices)]
            aspect = symbol["h"] / max(symbol["w"], 1)
            w = 1.0 if aspect <= 1.0 else 1.0 / aspect
            href = f"/api/symbol-packs/picture?pack={pack_id}&id={symbol['id']}"
            if symbol.get("tint"):
                href += f"&tint={tint[1:]}"
            drawings[identifier] = {**drawing, "layers": [
                {"role": "image", "lod": 0, "href": href, "w": round(w, 4), "h": round(w * aspect, 4)}]}
    out["symbols"] = drawings
    return out
