"""Saved clipping masks: a shape on the sheet that objects and groups are cut to.

A mask is saved once in the composition (`appearance.clip_masks`) and used by
any number of objects (`clip` on the object) and groups (`clip` in
`object_groups`). It is a closed outline in percent of the sheet, so it
stays where it was drawn while the artwork clipped to it moves beneath it,
as a window does. Nothing is clipped unless an author asks, and a
composition with no masks draws exactly as it did before masks existed.
"""
from __future__ import annotations

from collections import OrderedDict
import threading
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image

MAX_CLIP_MASKS = 32
MAX_CLIP_POINTS = 256
#: A mask may reach one sheet beyond every edge, as a transform pivot may.
COORDINATE_RANGE = (-100.0, 200.0)
#: The raster edge is drawn at this many samples per pixel each way and
#: averaged, so a mask's edge is as smooth as the SVG clip path's.
SUPERSAMPLE = 4
MASK_KEYS = {"id", "name", "points"}


def clean_clip_masks(value):
    """Validate the composition's saved masks."""
    from .cartography import _number
    from .map_objects import IDENTIFIER
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_CLIP_MASKS:
        raise ValueError(f"use at most {MAX_CLIP_MASKS} clipping masks")
    seen, result = set(), []
    for raw in value:
        if not isinstance(raw, dict) or set(raw) != MASK_KEYS:
            raise ValueError("invalid clipping mask")
        identifier, name, points = raw["id"], raw["name"], raw["points"]
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in seen:
            raise ValueError("invalid or duplicate clipping mask ID")
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError("clipping masks need a printable name of 1–80 characters")
        if not isinstance(points, list) or not 3 <= len(points) <= MAX_CLIP_POINTS:
            raise ValueError(f"a clipping mask is an outline of 3–{MAX_CLIP_POINTS} points")
        clean = []
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
                raise ValueError("clipping mask points must be coordinate pairs")
            clean.append([_number(v, *COORDINATE_RANGE, "clipping mask point") for v in point])
        seen.add(identifier)
        result.append({"id": identifier, "name": name.strip(), "points": clean})
    return result


def check_uses(objects, groups, masks):
    """Every clip an object or group names must be a saved mask."""
    known = {mask["id"] for mask in masks}
    if any(item.get("clip") and item["clip"] not in known for item in objects):
        raise ValueError("an object is clipped to a missing clipping mask")
    if any(flags.get("clip") and flags["clip"] not in known for flags in groups.values()):
        raise ValueError("a group is clipped to a missing clipping mask")


def by_id(appearance):
    return {mask["id"]: mask for mask in appearance.get("clip_masks") or []}


def outline(mask, width, height):
    """The mask's outline in sheet pixels."""
    return np.asarray([[x * width / 100, y * height / 100] for x, y in mask["points"]], dtype=float)


def coverage(mask, origin, size, width, height):
    """How much of each pixel of a picture at `origin` lies inside the mask.

    Every pixel is sampled on a SUPERSAMPLE-square grid at absolute sheet
    positions, even-odd across the outline's edges, so a pixel gets the same
    value whichever tile or sprite it is drawn in: the sheet has no seams.
    """
    scale = SUPERSAMPLE
    left, top = (int(v) for v in origin)
    columns = size[0] * scale
    corners = outline(mask, width, height)
    ends = np.roll(corners, -1, axis=0)
    x0, y0, x1, y1 = corners[:, 0][None], corners[:, 1][None], ends[:, 0][None], ends[:, 1][None]
    result = np.zeros((size[1], size[0]), dtype=np.uint16)
    block = 64 * scale
    for start in range(0, size[1] * scale, block):
        rows = ((np.arange(start, min(start + block, size[1] * scale)) + top * scale + .5) / scale)[:, None]
        crossing = (y0 <= rows) != (y1 <= rows)
        with np.errstate(divide="ignore", invalid="ignore"):
            across = np.where(crossing, x0 + (rows - y0) / (y1 - y0) * (x1 - x0), np.inf)
        across.sort(axis=1)
        # The first sample column whose centre lies at or right of each crossing.
        first = np.clip(np.ceil(across * scale - .5) - left * scale, 0, columns).astype(np.int64)
        steps = np.zeros((rows.shape[0], columns + 1), dtype=np.int16)
        index = np.arange(rows.shape[0])
        for pair in range(0, first.shape[1] - 1, 2):
            steps[index, first[:, pair]] += 1
            steps[index, first[:, pair + 1]] -= 1
        inside = np.cumsum(steps[:, :-1], axis=1, dtype=np.int16) > 0
        counts = inside.reshape(-1, scale, size[0], scale).sum(axis=(1, 3))
        result[start // scale:start // scale + counts.shape[0]] = counts
    return Image.fromarray(np.rint(result * (255 / scale ** 2)).astype(np.uint8), "L")


#: Coverages lately computed. A group clipped to a mask is cut once for each
#: run of its members in the stack, and a tile of a crowded sheet can hold
#: hundreds of runs, all asking for the same window: the answer is kept.
_COVERAGES: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_COVERAGE_LOCK = threading.Lock()
_COVERAGES_KEPT = 4


def _inside(mask, origin, size, width, height):
    key = (tuple(map(tuple, mask["points"])), tuple(int(v) for v in origin), tuple(size), width, height)
    with _COVERAGE_LOCK:
        if key in _COVERAGES:
            _COVERAGES.move_to_end(key)
            return _COVERAGES[key]
    inside = np.asarray(coverage(mask, origin, size, width, height), dtype=np.uint16)
    inside.setflags(write=False)
    with _COVERAGE_LOCK:
        _COVERAGES[key] = inside
        while len(_COVERAGES) > _COVERAGES_KEPT:
            _COVERAGES.popitem(last=False)
    return inside


def apply(sprite, mask, origin, width, height):
    """Cut a picture to the mask, keeping only what lies inside it."""
    inside = _inside(mask, origin, sprite.size, width, height)
    pixels = np.array(sprite)
    pixels[..., 3] = ((pixels[..., 3].astype(np.uint16) * inside + 127) // 255).astype(np.uint8)
    return Image.fromarray(pixels, "RGBA")


def svg_clip_paths(defs, masks, used, width, height):
    """One clipPath per mask something uses, named `clip-<id>`."""
    for mask in masks:
        if mask["id"] not in used:
            continue
        clip = ET.SubElement(defs, "clipPath", {"id": "clip-" + mask["id"], "clipPathUnits": "userSpaceOnUse",
                                                "data-clip-name": mask["name"]})
        ET.SubElement(clip, "polygon", {"points": " ".join(f"{x:.4f},{y:.4f}" for x, y in outline(mask, width, height))})
