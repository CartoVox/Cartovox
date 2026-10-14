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
COMPOUND_MASK_KEYS = {"id", "name", "rings"}
MAX_CLIP_RINGS = 32
MAX_CLIP_VERTICES = 1024
MAX_COMPOUND_CLIP_VERTICES = 8192


def clean_clip_rings(value):
    """Strict bounded sheet rings; reuse the artwork topology oracle.

    The permitted sheet interval maps to the local [-1, 1] frame solely for
    topology validation. Keep the original canonical numbers in the document.
    """
    import math
    from .map_compound import DECIMAL, clean_rings
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CLIP_RINGS:
        raise ValueError('compound clipping masks need 1–32 rings')
    if any(not isinstance(ring, list) or not 3 <= len(ring) <= MAX_CLIP_POINTS for ring in value):
        raise ValueError('compound clipping rings need 3–256 points each')
    if sum(map(len, value)) > MAX_CLIP_VERTICES:
        raise ValueError('compound clipping masks are limited to 1024 points')
    result = []
    for ring in value:
        clean = []
        for p in ring:
            if not isinstance(p, list) or len(p) != 2 or any(
                    isinstance(v, bool) or not isinstance(v, (str, int, float)) or
                    isinstance(v, str) and not DECIMAL.fullmatch(v.strip(' \t\n\r\f\v')) for v in p):
                raise ValueError('invalid compound clipping point')
            try:
                point = [float(v) for v in p]
            except (ValueError, OverflowError) as exc:
                raise ValueError('invalid compound clipping point') from exc
            if any(not math.isfinite(v) or not COORDINATE_RANGE[0] <= v <= COORDINATE_RANGE[1] for v in point):
                raise ValueError('compound clipping points must lie within one sheet of the canvas')
            clean.append(point)
        result.append(clean)
    clean_rings([[[ (v - 50) / 150 for v in p] for p in r] for r in result], 'polygon', [], [])
    return result


def clean_clip_masks(value):
    """Validate the composition's saved masks."""
    from .cartography import _number
    from .map_objects import IDENTIFIER
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_CLIP_MASKS:
        raise ValueError(f"use at most {MAX_CLIP_MASKS} clipping masks")
    if sum(sum(len(r) for r in raw.get('rings', []) if isinstance(r, list))
           for raw in value if isinstance(raw, dict) and isinstance(raw.get('rings'), list)) > MAX_COMPOUND_CLIP_VERTICES:
        raise ValueError('composition compound clipping masks are limited to 8192 points')
    seen, result = set(), []
    for raw in value:
        if not isinstance(raw, dict) or set(raw) not in (MASK_KEYS, COMPOUND_MASK_KEYS):
            raise ValueError("invalid clipping mask")
        identifier, name = raw["id"], raw["name"]
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in seen:
            raise ValueError("invalid or duplicate clipping mask ID")
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError("clipping masks need a printable name of 1–80 characters")
        if 'rings' in raw:
            rings = clean_clip_rings(raw['rings'])
            seen.add(identifier)
            result.append({'id': identifier, 'name': name.strip(), 'rings': rings})
            continue
        points = raw['points']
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


def outlines(mask, width, height):
    return [outline({'points': ring}, width, height) for ring in mask['rings']] if 'rings' in mask else [outline(mask, width, height)]


def coverage(mask, origin, size, width, height):
    """How much of each pixel of a picture at `origin` lies inside the mask.

    Every pixel is sampled on a SUPERSAMPLE-square grid at absolute sheet
    positions, even-odd across the outline's edges, so a pixel gets the same
    value whichever tile or sprite it is drawn in: the sheet has no seams.
    """
    scale = SUPERSAMPLE
    left, top = (int(v) for v in origin)
    columns = size[0] * scale
    rings = outlines(mask, width, height)
    corners = np.concatenate(rings)
    ends = np.concatenate([np.roll(ring, -1, axis=0) for ring in rings])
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
    geometry = ('rings', tuple(tuple(map(tuple, ring)) for ring in mask['rings'])) if 'rings' in mask else tuple(map(tuple, mask['points']))
    key = (geometry, tuple(int(v) for v in origin), tuple(size), width, height)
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
        if 'rings' in mask:
            path = ' '.join('M ' + ' L '.join(f'{x:.17g},{y:.17g}' for x, y in ring) + ' Z'
                            for ring in outlines(mask, width, height))
            ET.SubElement(clip, 'path', {'d': path, 'fill-rule': 'evenodd', 'clip-rule': 'evenodd'})
        else:
            ET.SubElement(clip, "polygon", {"points": " ".join(f"{x:.4f},{y:.4f}" for x, y in outline(mask, width, height))})
