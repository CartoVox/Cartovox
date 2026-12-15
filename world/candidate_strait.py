"""Registered land and water at the actual preview grids for a boxed passage."""
from __future__ import annotations

from functools import lru_cache
import json
import math
import threading

import numpy as np
from PIL import Image

from .brief import normalize_brief
from .generation_inputs import compiled_overrides, inputs_hash, intent_as_built, structural_inputs
from .generation_quality import TIER_MINIMUMS
from .preview import image_to_base64, preview_config, preview_structure
from .ui_text import Text

MAX_DEGREES = 60
MIN_DEGREES = 1
SUBCELL_STEPS = 8
MAX_TRACE_STEPS = 960
PALETTE = np.array(((67, 130, 154), (208, 180, 126), (154, 157, 135)), dtype=np.uint8)
# Own the masks instead of enlarging the candidate ranking or preview caches.
_SOLVE = threading.Lock()


def _selection(value):
    if not isinstance(value, list) or len(value) != 4 or any(
            type(item) not in (float, int) or not math.isfinite(item) for item in value):
        raise ValueError(Text("Draw a local box to compare the water passage."))
    left, top, wide, tall = map(float, value)
    if not (0 <= left < 1 and 0 <= top < 1 and top + tall <= 1 + 1e-10
            and MIN_DEGREES / 360 <= wide <= MAX_DEGREES / 360
            and MIN_DEGREES / 180 <= tall <= MAX_DEGREES / 180):
        raise ValueError(Text("Keep the box between 1° and 60° on each side."))
    return left, top, wide, min(tall, 1 - top)


@lru_cache(maxsize=4)
def _mask(seed, preset, width, height, tier, options_key):
    overrides, intent, guide, regions = json.loads(options_key)
    cfg, _ = preview_config(seed, preset, width, height, overrides, tier)
    guide = guide if guide and guide.get("strokes") else None
    grid, tec, elevation, land = preview_structure(cfg, seed, intent, guide, regions)
    if regions:
        from .thesis_places import preview_places
        elevation, land, _tint, _report = preview_places(cfg, grid, elevation, land, regions)
    land = np.array(land, dtype=bool, copy=True)
    land.flags.writeable = False
    surface = None
    if tier is not None:
        # Preserve the preview's authoritative water/land classification at
        # every native sample; only the elevation magnitudes position the
        # trace between samples. Zero-height native cells retain their class.
        magnitude = np.maximum(np.abs(np.asarray(elevation, dtype=np.float32)), np.float32(.001))
        surface = np.where(land, magnitude, -magnitude)
        surface.flags.writeable = False
    return land, tec.seam_shift_cells / grid.w, surface


def _opposite_edges(mask):
    import cv2

    # Label the rectangle itself. Its outer edges do not wrap or join at
    # corners, even when the longitude seam runs through its interior.
    _count, labels = cv2.connectedComponents(np.ascontiguousarray(mask, dtype=np.uint8), connectivity=4)

    def connected(first, last):
        return bool((set(first) & set(last)) - {0})

    return {"west_east": connected(labels[:, 0], labels[:, -1]) if mask.shape[1] > 1 else None,
            "north_south": connected(labels[0], labels[-1]) if mask.shape[0] > 1 else None}


def _registered_view(land, box, delta):
    left, top, wide, tall = box
    h, w = land.shape
    start = (left + delta) % 1
    # Ignore rounding fuzz when a box ends exactly on a native cell edge.
    col_first, col_stop = math.floor(start * w + 1e-10), math.ceil((start + wide) * w - 1e-10)
    row_first = math.floor(top * h + 1e-10)
    row_stop = min(h, math.ceil((top + tall) * h - 1e-10))
    patch = land[row_first:row_stop, np.arange(col_first, col_stop) % w]
    return {
        "resolution": [w, h],
        "cells": [patch.shape[1], patch.shape[0]],
        "picture": image_to_base64(Image.fromarray(PALETTE[patch.astype(np.uint8)]), format="PNG"),
        # Draw each native cell at its full extent, then clip both images
        # to the user's identical rectangle. Never stretch a partial cell.
        "placement": [(col_first / w - start) / wide, (row_first / h - top) / tall,
                      patch.shape[1] / w / wide, patch.shape[0] / h / tall],
        "water": _opposite_edges(~patch),
        "land": _opposite_edges(patch),
    }


def _subcell_surface(surface, box):
    """Sample the bilinear zero-height contour in the exact geographic box.

    The first and last sample stations lie on the selected edges. Longitude
    wraps inside the box and latitude ends at the outermost native row.
    Even step counts let the second spacing share these same four edges.
    """
    left, top, wide, tall = box
    h, w = surface.shape

    def count(native_cells):
        return min(MAX_TRACE_STEPS, 2 * math.ceil(native_cells * SUBCELL_STEPS / 2))

    nx, ny = count(wide * w), count(tall * h)
    x = np.linspace(left * w - .5, (left + wide) * w - .5, nx + 1, dtype=np.float32)
    y = np.linspace(top * h - .5, (top + tall) * h - .5, ny + 1, dtype=np.float32)
    y = np.clip(y, 0, h - 1)
    x0, y0 = np.floor(x).astype(np.intp), np.floor(y).astype(np.intp)
    dx = x - x0.astype(np.float32)
    dy = (y - y0.astype(np.float32))[:, None]
    x1 = (x0 + 1) % w
    x0 %= w
    y1 = np.minimum(y0 + 1, h - 1)
    north = surface[y0[:, None], x0] * (1 - dx) + surface[y0[:, None], x1] * dx
    south = surface[y1[:, None], x0] * (1 - dx) + surface[y1[:, None], x1] * dx
    return north * (1 - dy) + south * dy


def _traced_view(surface, box):
    trace = _subcell_surface(surface, box)
    # A zero-height point belongs to neither side. In particular, a saddle
    # where two shores only touch cannot create a diagonal crossing.
    def crossings(mask):
        fine, half = _opposite_edges(mask), _opposite_edges(mask[::2, ::2])
        return {edge: value if value == half[edge] else None for edge, value in fine.items()}

    wet, dry = trace < 0, trace > 0
    colors = np.where(wet, 0, np.where(dry, 1, 2)).astype(np.uint8)
    return {
        "picture": image_to_base64(Image.fromarray(PALETTE[colors]), format="PNG"),
        "placement": [0, 0, 1, 1],
        "water": crossings(wet),
        "land": crossings(dry),
    }


def _edited(seed, body, stamp, inputs):
    # Compare the immutable shortlist with the exact accepted surface.
    # Never accept a browser-supplied mask, even for the traced reading.
    from . import candidate_build, candidate_shape
    from .candidate_replay import replay_parsed

    size = body.get("size")
    if not isinstance(size, dict) or size.keys() - {
            "tier", "fit", "fit_budget_bytes", "memory_profile", "atlas"} or size.get("tier") != body["tier"]:
        raise ValueError("size")
    source, spec = candidate_shape.recipe(dict(
        inputs, **size, seed=seed, choice_id=body["choice_id"], preset=body["preset"], inputs_hash=stamp))
    accepted = candidate_build.validate(body["candidate_shape"], source=source)
    history = {key: accepted[key] for key in ("frame", "source", "version", "operations")}
    parsed = candidate_shape._history(history, source)
    with candidate_shape._serial:
        base = candidate_shape._prepare(source, spec)
        if base.frame != history["frame"]:
            raise ValueError("frame")
        result = replay_parsed(base.grid, base.elevation, base.index, source, parsed, dry=base.dry)
        magnitude = np.maximum(np.abs(result.elevation.astype(np.float32)), np.float32(.001))
        return result.land, base.frame["shift_turns"], np.where(result.land, magnitude, -magnitude)


def inspect(seed, body):
    if not 0 <= seed <= 2_147_483_647:
        raise ValueError(Text("Choose a seed between 0 and 2147483647"))
    box = _selection(body.get("box"))
    source = body.get("shortlist")
    if (not isinstance(source, list) or len(source) != 2 or any(type(n) is not int for n in source)
            or not (60 <= source[0] <= 480 and 30 <= source[1] <= 240)):
        raise ValueError(Text("Choose a candidate with a native shortlist grid."))
    tier = body.get("tier")
    if not isinstance(tier, str) or tier not in TIER_MINIMUMS:
        raise ValueError(Text("Choose a build size to inspect the passage."))
    inputs = structural_inputs(body)
    stamp = inputs_hash(inputs)
    if body.get("inputs_hash") != stamp:
        raise ValueError(Text("The candidate was drawn with different settings. Search again to compare this passage."))
    brief = normalize_brief(inputs["brief"])
    preset, overrides = compiled_overrides(inputs, preset=body.get("preset"))
    options = json.dumps([overrides, intent_as_built(inputs["tectonic_intent"]),
                          brief.get("mountain_guide"), brief.get("region_briefs")],
                         sort_keys=True, default=str)
    native = TIER_MINIMUMS[tier]
    if source[0] >= native["width"] or source[1] >= native["height"]:
        raise ValueError(Text("Choose a build grid finer than the candidate grid."))
    with _SOLVE:
        coarse, coarse_shift, _ = _mask(seed, preset, *source, None, options)
        if body.get("candidate_shape") is not None:
            from .candidate_shape import Unavailable
            try:
                fine, fine_shift, surface = _edited(seed, body, stamp, inputs)
            except (Unavailable, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
                raise ValueError(Text("The world or edits changed after review. Review again.")) from exc
        else:
            fine, fine_shift, surface = _mask(seed, preset, native["width"], native["height"], tier, options)
    return {"box": list(box), "shortlist": _registered_view(coarse, box, coarse_shift - fine_shift),
            "build": _registered_view(fine, box, 0), "trace": _traced_view(surface, box)}
