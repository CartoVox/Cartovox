"""Sculpting a refined child map's ground.

The Sculptor shapes a world's terrain and the world is simulated again.
On a refined child map (world/regional_refinement.py) the same brushes
shape the *refined* ground instead: a stroke is kept with the child map, in
longitude and latitude, and the refinement is simulated again with it, so
the refined rivers, climate, biomes, realm borders, roads and towns all
follow the new ground. The world itself is never touched.

A stroke is laid on the generated fine relief before the river corridors
are cut and the ground is eroded, and the refinement's per-cell height
targets move with it: a raised ridge keeps its height instead of being
averaged back down to the world's cell means. The coast rules still hold
(ground well inside the world's land stays land, open sea stays sea), so a
stroke cannot move the world's coast by more than the coastal band a
refinement may already move it in.

Because strokes are kept in longitude and latitude, they outlive the
refinement they were made on: after a world rebuild the refinement is
stale, the strokes are kept, and refining again lays them on the new
refined ground. The same holds for a different refinement factor.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from . import sculpt_height

TOOLS = ("raise", "lower", "flatten", "smooth")
MAX_EDITS = 200
MAX_POINTS = 400
MIN_RADIUS_KM = 0.5
MAX_RADIUS_KM = 400.0
MAX_DELTA_M = 3000.0
DEFAULT_DELTA_M = 300.0


def _finite(value, low, high, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        if default is None:
            raise ValueError("A sculpting stroke needs numbers") from None
        return default
    if not math.isfinite(number):
        if default is None:
            raise ValueError("A sculpting stroke needs finite numbers")
        return default
    return min(max(number, low), high)


def normalise_edit(value: Any) -> Dict[str, Any]:
    """One stroke, bounded and JSON-clean; ValueError when it is not one."""
    if not isinstance(value, Mapping):
        raise ValueError("A sculpting stroke is an object")
    tool = str(value.get("tool") or "")
    if tool not in TOOLS:
        raise ValueError(f"A sculpting stroke is one of {', '.join(TOOLS)}")
    raw = value.get("path") or []
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("A sculpting stroke needs at least one point")
    path: List[List[float]] = []
    for point in list(raw)[:MAX_POINTS]:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Stroke points are [longitude, latitude]")
        lon = _finite(point[0], -540.0, 540.0)
        lat = _finite(point[1], -90.0, 90.0)
        path.append([round(((lon + 180.0) % 360.0) - 180.0, 5), round(lat, 5)])
    edit = {
        "id": str(value.get("id") or "")[:80] or "stroke_" + hashlib.sha1(
            json.dumps(path).encode()).hexdigest()[:10],
        "tool": tool,
        "path": path,
        "radius_km": round(_finite(value.get("radius_km"), MIN_RADIUS_KM, MAX_RADIUS_KM), 3),
        "strength": round(_finite(value.get("strength"), 0.05, 1.0, 0.6), 3),
    }
    if tool in ("raise", "lower"):
        edit["delta_m"] = round(_finite(value.get("delta_m"), 1.0, MAX_DELTA_M, DEFAULT_DELTA_M), 1)
    if tool == "flatten" and value.get("target_m") is not None:
        edit["target_m"] = round(_finite(value.get("target_m"), -11000.0, 9000.0), 1)
    edit.update(sculpt_height.target_fields(value, tool))
    return edit


def normalise_edits(value: Any) -> List[Dict[str, Any]]:
    """The strokes a child map keeps; the malformed ones are dropped."""
    out = []
    for row in list(value or [])[:MAX_EDITS] if isinstance(value, (list, tuple)) else []:
        try:
            out.append(normalise_edit(row))
        except ValueError:
            continue
    return out


def digest(edits: Sequence[Mapping[str, Any]]) -> str:
    """What a refinement's ground was sculpted with, as a short stamp."""
    if not edits:
        return ""
    return hashlib.sha256(json.dumps(list(edits), sort_keys=True).encode()).hexdigest()[:16]


def _weights(window: Mapping[str, Any], shape, dy_km: float, dx_km: np.ndarray,
             edit: Mapping[str, Any]):
    """A stroke's weight on every fine cell it reaches, and that box.

    A capsule of the brush radius round the stroke's path, falling off
    smoothly to its edge ((1 - (d/r)^2)^2), in km on the ground.
    """
    from .regional_refinement_places import _to_fine

    height, width = shape
    radius = float(edit["radius_km"])
    points = [_to_fine(window, lon, lat) for lon, lat in edit["path"]]
    if len(points) == 1:
        points = points * 2
    reach_rows = int(math.ceil(radius / dy_km)) + 1
    rows = [p[0] for p in points]
    top = max(0, int(math.floor(min(rows))) - reach_rows)
    bottom = min(height, int(math.ceil(max(rows))) + reach_rows + 1)
    if top >= bottom:
        return None
    narrowest = float(np.min(np.asarray(dx_km)[top:bottom]))
    reach_cols = int(math.ceil(radius / max(narrowest, 1e-6))) + 1
    cols = [p[1] for p in points]
    left = max(0, int(math.floor(min(cols))) - reach_cols)
    right = min(width, int(math.ceil(max(cols))) + reach_cols + 1)
    if left >= right:
        return None
    yy, xx = np.mgrid[top:bottom, left:right].astype(float)
    yy += 0.5
    xx += 0.5
    dx = np.asarray(dx_km, dtype=float)[top:bottom][:, None]
    best = np.full(yy.shape, np.inf)
    for (ay, ax), (by, bx) in zip(points[:-1], points[1:]):
        vy, vx = (by - ay) * dy_km, (bx - ax) * dx
        py, px = (yy - ay) * dy_km, (xx - ax) * dx
        length = vy * vy + vx * vx
        t = np.clip(np.divide(py * vy + px * vx, length, out=np.zeros_like(yy),
                              where=length > 0), 0.0, 1.0)
        np.minimum(best, np.hypot(py - t * vy, px - t * vx), out=best)
    weight = np.clip(1.0 - (best / radius) ** 2, 0.0, 1.0) ** 2
    if not weight.any():
        return None
    return (slice(top, bottom), slice(left, right)), weight


def _smoothed(z: np.ndarray, box, cells: int) -> np.ndarray:
    """A box-blurred copy of `z` over `box`, padded by its own edge."""
    from .regional_refinement_places import _box_mean

    rows, cols = box
    pad = max(1, cells)
    top, bottom = max(0, rows.start - pad), min(z.shape[0], rows.stop + pad)
    left, right = max(0, cols.start - pad), min(z.shape[1], cols.stop + pad)
    local = z[top:bottom, left:right]
    blurred = _box_mean(_box_mean(local, pad), pad)
    return blurred[rows.start - top:rows.stop - top, cols.start - left:cols.stop - left]


def apply_edits(z: np.ndarray, edits: Sequence[Mapping[str, Any]], window: Mapping[str, Any],
                dy_km: float, dx_km: np.ndarray) -> np.ndarray:
    """The ground with every stroke laid on it, in the order they were made."""
    out = np.asarray(z, dtype=float).copy()
    for edit in edits:
        found = _weights(window, out.shape, dy_km, dx_km, edit)
        if found is None:
            continue
        box, weight = found
        weight = weight * float(edit["strength"])
        here = out[box]
        tool = edit["tool"]
        if edit.get("height_mode"):
            here += sculpt_height.height_gap(here, edit["height_mode"], edit["target_m"]) * weight
        elif tool == "raise":
            here += weight * float(edit["delta_m"])
        elif tool == "lower":
            here -= weight * float(edit["delta_m"])
        elif tool == "flatten":
            # To the height asked for, or to the mean under the brush's core.
            target = edit.get("target_m")
            if target is None:
                core = weight > 0.5 * float(edit["strength"])
                target = float(here[core].mean()) if core.any() else float(here.mean())
            here += weight * (float(target) - here)
        else:
            cells = max(1, int(round(float(edit["radius_km"]) / 3.0 / dy_km)))
            here += weight * (_smoothed(out, box, cells) - here)
        out[box] = here
    return out
