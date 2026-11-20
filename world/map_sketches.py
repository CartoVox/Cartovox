"""Private, revision-checked author layers independent of simulation revisions."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized
from .ui_text import Text
from .windows_safe import open_shared

FILENAME = "map_sketches.json"
MAX_BYTES = 4 * 1024 * 1024
KINDS = {"pen", "arrow", "route", "text", "rectangle", "ellipse"}
COLORS = {"#ffe194", "#ff967d", "#8eeac9", "#fff8ef", "#302421"}


def _invalid():
    return ValueError(Text("Invalid sketch layer"))


def _path(world_dir):
    root = Path(world_dir)
    path = root / FILENAME
    if root.is_symlink() or path.is_symlink():
        raise _invalid()
    return path


def _read(path):
    try:
        with open_shared(path) as handle:
            contents = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    if len(contents) > MAX_BYTES:
        raise _invalid()
    raw = json.loads(contents.decode("utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("layers"), dict):
        raise _invalid()
    return raw["layers"]


def layer_key(key):
    if (not isinstance(key, str) or not key.startswith(("map:", "plate:"))
            or not 4 < len(key) <= 300 or any(ord(c) < 32 for c in key)):
        raise _invalid()
    return key


def _marks(items, *, geographic):
    if not isinstance(items, list) or len(items) > 150:
        raise _invalid()
    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            raise _invalid()
        kind, color, points = (item.get(name) for name in ("kind", "color", "points"))
        if (not isinstance(kind, str) or kind not in KINDS
                or not isinstance(color, str) or color not in COLORS
                or not isinstance(points, list)):
            raise _invalid()
        minimum, maximum = (1, 1) if kind == "text" else (2, 2)
        if kind in ("pen", "route"):
            maximum = 800
        if not minimum <= len(points) <= maximum:
            raise _invalid()
        bounds = ((-180, 180), (-90, 90)) if geographic else ((0, 1), (0, 1))
        normalized = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                raise _invalid()
            pair = []
            for value, (low, high) in zip(point, bounds):
                if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
                    raise _invalid()
                pair.append(round(value, 6))
            normalized.append(pair)
        mark = {"kind": kind, "color": color, "points": normalized}
        if kind == "text":
            label = item.get("text")
            if not isinstance(label, str) or not label.strip() or len(label) > 180:
                raise _invalid()
            mark["text"] = " ".join(label.split())
        cleaned.append(mark)
    return cleaned


def read(world_dir, key):
    """Read one complete revision while a project write may be in progress."""
    key = layer_key(key)
    # The writer atomically replaces this single file. Its old revision is
    # valid while it saves, and save() rejects later edits from stale readers.
    return _read(_path(world_dir)).get(key, {"revision": 0, "marks": []})


@synchronized
def save(world_dir, key, revision, items):
    key = layer_key(key)
    marks = _marks(items, geographic=key.startswith("map:") and not key.startswith("map:frame:"))
    path = _path(world_dir)
    layers = _read(path)
    prior = layers.get(key, {"revision": 0, "marks": []})
    if type(revision) is not int or revision != prior["revision"]:
        raise DocumentConflict(Text("Sketches changed in another window. Reopen the map to continue."))
    if marks == prior["marks"]:
        return prior
    layers[key] = {"revision": revision + 1, "marks": marks}
    payload = {"version": 1, "layers": layers}
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise _invalid()
    atomic_write_json(str(path), payload, compact=True)
    return layers[key]
