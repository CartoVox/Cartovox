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
        _height, land, _tint, _report = preview_places(cfg, grid, elevation, land, regions)
    land = np.array(land, dtype=bool, copy=True)
    land.flags.writeable = False
    return land, tec.seam_shift_cells / grid.w


def _crossings(land):
    import cv2

    # Label the rectangle itself. Its outer edges do not wrap or join at
    # corners, even when the longitude seam runs through its interior.
    _count, labels = cv2.connectedComponents(np.ascontiguousarray(~land, dtype=np.uint8), connectivity=4)

    def connected(first, last):
        return bool((set(first) & set(last)) - {0})

    return {"west_east": connected(labels[:, 0], labels[:, -1]) if land.shape[1] > 1 else None,
            "north_south": connected(labels[0], labels[-1]) if land.shape[0] > 1 else None}


def _registered_view(land, box, delta):
    left, top, wide, tall = box
    h, w = land.shape
    start = (left + delta) % 1
    # Ignore rounding fuzz when a box ends exactly on a native cell edge.
    col_first, col_stop = math.floor(start * w + 1e-10), math.ceil((start + wide) * w - 1e-10)
    row_first = math.floor(top * h + 1e-10)
    row_stop = min(h, math.ceil((top + tall) * h - 1e-10))
    patch = land[row_first:row_stop, np.arange(col_first, col_stop) % w]
    palette = np.array(((67, 130, 154), (208, 180, 126)), dtype=np.uint8)
    return {
        "resolution": [w, h],
        "cells": [patch.shape[1], patch.shape[0]],
        "picture": image_to_base64(Image.fromarray(palette[patch.astype(np.uint8)]), format="PNG"),
        # Draw each native cell at its full extent, then clip both images
        # to the user's identical rectangle. Never stretch a partial cell.
        "placement": [(col_first / w - start) / wide, (row_first / h - top) / tall,
                      patch.shape[1] / w / wide, patch.shape[0] / h / tall],
        "water": _crossings(patch),
    }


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
        coarse, coarse_shift = _mask(seed, preset, *source, None, options)
        fine, fine_shift = _mask(seed, preset, native["width"], native["height"], tier, options)
    return {"box": list(box), "shortlist": _registered_view(coarse, box, coarse_shift - fine_shift),
            "build": _registered_view(fine, box, 0)}
