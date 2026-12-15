"""Project-owned compositions with atomic saves and immutable shared artwork.

The small document manifest is the commit point. Assets and version snapshots
are published before it, so an interrupted save leaves the previous document
readable. The same lock covers backup enumeration and saves.
"""
from __future__ import annotations

import base64
import copy
from functools import wraps
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import time

from PIL import Image

from .manifest import atomic_write_json
from .windows_safe import atomic_write_bytes

FORMAT = "atlas-map-document"
MAX_DOCUMENTS = 50
MAX_HISTORY = 20
MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
MAX_STORE_BYTES = 256 * 1024 * 1024
MAX_TEXTURE_BYTES = 16 * 1024 * 1024
from .document_lock import TRANSACTIONS as LOCK


class DocumentConflict(ValueError):
    """A save from an older editor must not overwrite a newer version."""


def synchronized(function):
    import inspect
    first_parameter = next(iter(inspect.signature(function).parameters))
    @wraps(function)
    def run(*args, **kwargs):
        from contextlib import nullcontext
        from .document_lock import document_lock
        from .scene_library_lock import current_root, library_lock
        value = args[0] if args else kwargs.get(first_parameter)
        first = value if first_parameter in ('world_dir', 'root', 'directory', 'scene_dir', 'scenes_dir') else None
        guard, scene_path = nullcontext(), None
        if first is not None:
            path = Path(first).absolute()
            if re.fullmatch(r'scene_[0-9a-f]{32}', path.name):
                parent = path.parent
                library = parent if parent.name == 'scenes' else parent.parent if parent.name == '.trash' and parent.parent.name == 'scenes' else None
                if library is not None:
                    scene_path = path
                    guard = library_lock(library)
        elif (first_parameter in ('identifier', 'parent_id') and isinstance(value, str)
              and re.fullmatch(r'scene_[0-9a-f]{32}', value) and current_root() is None):
            guard = library_lock()
        with guard:
            if scene_path is not None:
                if scene_path.is_symlink() or scene_path.parent.is_symlink():
                    raise ValueError('Scene projects must stay inside their library')
                if not scene_path.is_dir():
                    raise FileNotFoundError('Scene project was moved or removed. Refresh the scene library before saving.')
            with document_lock(first), LOCK:
                return function(*args, **kwargs)
    return run


def _folder(world_dir):
    folder = Path(world_dir) / "map_documents"
    if folder.is_symlink():
        raise ValueError("Map documents must be stored inside their project")
    return folder


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value):
        raise ValueError("Invalid map document ID")
    return value


def _file(world_dir, name):
    folder = _folder(world_dir)
    path = folder / name
    if path.resolve().parent != folder.resolve() or path.is_symlink():
        raise ValueError("Map document file resolved outside its project")
    return path


def _json(path, limit):
    if path.stat().st_size > limit:
        raise ValueError("Map document exceeds its supported size")
    return json.loads(path.read_text(encoding="utf-8"))


def _manifest(world_dir, identifier):
    raw = _json(_file(world_dir, f"map-{_id(identifier)}.json"), 32768)
    if (not isinstance(raw, dict) or raw.get("format") != FORMAT
            or raw.get("version") != 1 or raw.get("id") != identifier
            or type(raw.get("revision")) is not int or raw["revision"] < 1
            or not isinstance(raw.get("name"), str)
            or not isinstance(raw.get("history"), list)
            or not 1 <= len(raw["history"]) <= MAX_HISTORY):
        raise ValueError("Map document metadata is damaged or unsupported")
    previous = 0
    for item in raw["history"]:
        if (not isinstance(item, dict) or type(item.get("revision")) is not int
                or item["revision"] <= previous
                or not re.fullmatch(r"snapshot-[0-9a-f]{64}\.json", str(item.get("file")))
                or not isinstance(item.get("saved_at"), (int, float))):
            raise ValueError("Map document history is damaged")
        previous = item["revision"]
    if previous != raw["revision"]:
        raise ValueError("Map document revision does not match its history")
    return raw


def _verified_bytes(world_dir, name, prefix, suffix, limit):
    if not re.fullmatch(rf"{prefix}-[0-9a-f]{{64}}\.{suffix}", name):
        raise ValueError("Invalid map document asset reference")
    path = _file(world_dir, name)
    if path.stat().st_size > limit:
        raise ValueError("Map document asset exceeds its supported size")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != name[len(prefix) + 1:].split(".")[0]:
        raise ValueError("Map document asset is damaged")
    return data


def resolve_texture(world_dir, name):
    _verified_bytes(world_dir, name, "document", "png", MAX_TEXTURE_BYTES)
    return str(_file(world_dir, name))


def clean_settings(world_dir, value):
    from . import cartography, render_studio as rs
    if not isinstance(value, dict) or set(value) - {
            "base", "resolution", "layers", "layer_order", "detail", "appearance", "textures"}:
        raise ValueError("Invalid map document settings")
    base = value.get("base", "full")
    if base not in rs.BASE_IDS:
        raise ValueError("Unknown map starting style")
    layers = value.get("layers")
    if not isinstance(layers, list) or not all(isinstance(x, str) for x in layers):
        raise ValueError("Choose the map document's layers")
    layers = rs._clean_layers(layers, base)
    order = value.get("layer_order", list(rs.LAYER_IDS))
    if not isinstance(order, list) or len(order) != len(set(order)) or set(order) - set(rs.LAYER_IDS):
        raise ValueError("Invalid map layer order")
    detail = value.get("detail", 0)
    if type(detail) not in (float, int) or not math.isfinite(detail) or not 0 <= detail <= 1:
        raise ValueError("Decorative detail must be between zero and one")
    resolution = value.get("resolution", "4k")
    if resolution not in rs.RESOLUTION_IDS:
        raise ValueError("Choose a supported map output size")
    appearance = cartography.clean_appearance(value.get("appearance"), rs.LAYER_IDS)
    textures = value.get("textures", {})
    if not isinstance(textures, dict):
        raise ValueError("Invalid map textures")
    for spec in textures.values():
        if not isinstance(spec, dict) or set(spec) - {"name", "strength", "scale"}:
            raise ValueError("Invalid map texture settings")
        for key, lo, hi, default in (("strength", 0, 1, 1), ("scale", .05, 64, 1)):
            number = spec.get(key, default)
            if type(number) not in (int, float) or not math.isfinite(number) or not lo <= number <= hi:
                raise ValueError("Invalid texture strength or scale")
    resolved = rs._clean_textures(textures, world_dir=world_dir)
    return dict(base=base, resolution=resolution, layers=layers,
                layer_order=order + [x for x in rs.LAYER_IDS if x not in order],
                detail=detail, appearance=appearance,
                textures={slot: {k: v for k, v in spec.items() if k != "path"}
                          for slot, spec in resolved.items()})


def _blob(data, prefix, suffix, pending):
    name = f"{prefix}-{hashlib.sha256(data).hexdigest()}.{suffix}"
    pending[name] = data
    return name


def _references(appearance):
    """Every reference image a saved sheet holds, bottom first."""
    from .map_reference import every
    return every(appearance)


def _pack(world_dir, settings):
    from . import render_studio as rs
    from .map_objects import DEFAULT
    # Never deep-copy the full stamp library just to discard each
    # default field. The sparse rows below are only read by json.dumps.
    appearance = settings["appearance"]
    packed = copy.deepcopy({**settings, "appearance": {**appearance, "objects": []}})
    pending = {}
    # An object is stored as what differs from a new one: reading it back
    # fills in the rest (clean_objects), so the document is unchanged, and a
    # five-thousand-object map is a quarter of the size in every saved version.
    packed["appearance"]["objects"] = [{key: value for key, value in item.items()
                                        if key == "id" or key not in DEFAULT or DEFAULT[key] != value}
                                       for item in appearance["objects"]]
    for art in packed["appearance"]["assets"]:
        art["data"] = _blob(base64.b64decode(art["data"].split(",", 1)[1]), "art", "png", pending)
    for reference in _references(packed["appearance"]):
        reference["data"] = _blob(base64.b64decode(reference["data"].split(",", 1)[1]), "document", "png", pending)
    for spec in packed["textures"].values():
        if spec["name"].startswith("document-"):
            resolve_texture(world_dir, spec["name"])
            continue
        path = Path(rs.resolve_texture(spec["name"]))
        if path.stat().st_size > MAX_TEXTURE_BYTES:
            raise ValueError("Map textures must be at most 16 MiB")
        with Image.open(path) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Map textures must be single images of at most 16 million pixels")
            output = io.BytesIO()
            image.convert("RGBA").save(output, format="PNG")
        data = output.getvalue()
        if len(data) > MAX_TEXTURE_BYTES:
            raise ValueError("The portable map texture exceeds 16 MiB")
        spec["name"] = _blob(data, "document", "png", pending)
    data = json.dumps(packed, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    if len(data) > MAX_SNAPSHOT_BYTES:
        raise ValueError("The map document exceeds 32 MiB of composition data")
    snapshot = _blob(data, "snapshot", "json", pending)
    return snapshot, pending


def _unpack(world_dir, filename):
    raw = json.loads(_verified_bytes(world_dir, filename, "snapshot", "json", MAX_SNAPSHOT_BYTES))
    for art in raw["appearance"]["assets"]:
        data = _verified_bytes(world_dir, art["data"], "art", "png", 256 * 1024)
        art["data"] = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    for reference in _references(raw["appearance"]):
        data = _verified_bytes(world_dir, reference["data"], "document", "png", 8 * 1024 * 1024)
        reference["data"] = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    # A backup acquires a fresh world ID; label identities still belong to it.
    labels = raw["appearance"].get("label_edits", {})
    if labels.get("world"):
        labels["world"] = Path(world_dir).name
    return clean_settings(world_dir, raw)


def store_original(world_dir, data):
    """Keep an imported artwork's original with this project's maps."""
    from .map_art import store_original as store
    return store(_folder(world_dir), data)


def portable_originals(world_dir, body):
    """Originals for a portable file, read from or kept with this project's maps.

    ``read-originals`` answers the named files as data URLs; ``keep-originals``
    keeps the ones that are what their names say (content-named, so a copy
    from another project is the same file) and answers which it kept.
    """
    from .map_art import MAX_ASSETS, adopt_originals, decode_originals, encode_originals
    if body.get("action") == "read-originals":
        files = body.get("files")
        if not isinstance(files, list) or len(files) > MAX_ASSETS:
            raise ValueError(f"Choose up to {MAX_ASSETS} artwork originals")
        return {"originals": encode_originals(_folder(world_dir), files)}
    payload = decode_originals(body.get("originals"))
    adopt_originals(payload, world_dir)
    return {"kept": sorted(payload)}


@synchronized
def saved_version(world_dir, identifier):
    """The newest saved version of one map: its revision and when it was saved."""
    raw = _manifest(world_dir, identifier)
    return {"revision": raw["revision"], "saved_at": raw["history"][-1]["saved_at"]}


def list_documents(world_dir):
    rows, damaged = [], []
    for path in _folder(world_dir).glob("map-*.json"):
        try:
            raw = _manifest(world_dir, path.stem[4:])
            rows.append({k: raw[k] for k in ("id", "name", "revision")})
        except (OSError, ValueError, KeyError, TypeError):
            damaged.append(path.name)
    return {"documents": rows, "damaged": damaged}


@synchronized
def read_document(world_dir, identifier, revision=None):
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive saved map version")
    raw = _manifest(world_dir, identifier)
    chosen = next((x for x in raw["history"] if x["revision"] == (revision or raw["revision"])), None)
    if chosen is None:
        raise ValueError("That saved map version is no longer available")
    return {**{k: raw[k] for k in ("id", "name", "revision")},
            "loaded_revision": chosen["revision"], "saved_at": chosen["saved_at"],
            "history": [{k: row[k] for k in ("revision", "saved_at")} for row in raw["history"]],
            "settings": _unpack(world_dir, chosen["file"])}


def _prune(world_dir):
    """Collect only our unreferenced blobs; preserve all files if an index is damaged."""
    from .map_art import originals_in, prune_originals
    keep = set()
    try:
        for path in _folder(world_dir).glob("map-*.json"):
            for row in _manifest(world_dir, path.stem[4:])["history"]:
                keep.add(row["file"])
                settings = json.loads(_verified_bytes(world_dir, row["file"], "snapshot", "json", MAX_SNAPSHOT_BYTES))
                keep.update(art["data"] for art in settings["appearance"]["assets"])
                keep.update(originals_in(settings["appearance"]["assets"]))
                keep.update(spec["name"] for spec in settings["textures"].values())
                keep.update(reference["data"] for reference in _references(settings["appearance"]))
        for path in _folder(world_dir).iterdir():
            if (re.fullmatch(r"(?:snapshot-[0-9a-f]{64}\.json|(?:art|document)-[0-9a-f]{64}\.png)", path.name)
                    and path.name not in keep and not path.is_symlink()):
                path.unlink()
        prune_originals(_folder(world_dir), keep)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # A cleanup failure cannot turn an acknowledged save into a failure.


@synchronized
def save_document(world_dir, body):
    identifier = _id(body.get("id"))
    revision = body.get("revision")
    if type(revision) is not int or revision < 0:
        raise ValueError("A map document needs its current revision")
    path = _file(world_dir, f"map-{identifier}.json")
    old = _manifest(world_dir, identifier) if path.exists() else None
    if revision != (old["revision"] if old else 0):
        raise DocumentConflict("This map was updated in another window. Save a copy to keep your edits, or reopen the saved document.")
    if old is None and len(list(_folder(world_dir).glob("map-*.json"))) >= MAX_DOCUMENTS:
        raise ValueError("A world can contain up to 50 map documents")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise ValueError("Give the map a name of 1–80 characters")
    settings = clean_settings(world_dir, body.get("settings"))
    snapshot, pending = _pack(world_dir, settings)
    _folder(world_dir).mkdir(parents=True, exist_ok=True)
    _prune(world_dir)
    existing = sum(p.stat().st_size for p in _folder(world_dir).iterdir() if p.is_file())
    extra = sum(len(data) for filename, data in pending.items() if not _file(world_dir, filename).exists())
    if existing + extra > MAX_STORE_BYTES:
        raise ValueError("This world's map documents exceed 256 MiB. Export your recipe to keep unsaved edits.")
    # Publish immutable dependencies before atomically changing the manifest.
    for filename, data in pending.items():
        target = _file(world_dir, filename)
        if target.exists():
            if target.read_bytes() != data:
                raise ValueError("An existing map asset is damaged; the previous document was kept")
        else:
            atomic_write_bytes(target, data, fsync=True)
    entry = dict(revision=revision + 1, saved_at=time.time(), file=snapshot)
    history = ((old or {}).get("history", []) + [entry])[-MAX_HISTORY:]
    raw = dict(format=FORMAT, version=1, id=identifier, name=name.strip(),
               revision=entry["revision"], history=history)
    atomic_write_json(str(path), raw)
    _prune(world_dir)
    return read_document(world_dir, identifier)
