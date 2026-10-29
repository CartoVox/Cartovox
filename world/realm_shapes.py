"""Each realm's ground as outlines, so the map can tint realms by who they are to one another.

The realm map is a grid of owners. Its cells are traced into closed rings --
the outer edges of a realm and the holes in it, as [lon, lat] points in the
world's own frame -- simplified to about a tenth of a cell, so a browser can
draw any realm filled in any projection. Rings are read from the saved
world, and remembered for as long as its data file is unchanged.
"""
from __future__ import annotations

import functools
import json
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

#: The grid is traced at no more than this many cells across.
MAX_WIDTH = 720
TOLERANCE = 0.3          # in traced cells
MIN_CELLS = 2            # a speck smaller than this is left out


def _rings(mask: np.ndarray) -> List[List[Tuple[int, int]]]:
    """Closed rings round the cells of ``mask``, each cell kept on the left."""
    h, w = mask.shape
    padded = np.zeros((h + 2, w + 2), bool)
    padded[1:-1, 1:-1] = mask
    out: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}

    def add(a, b):
        out.setdefault(a, []).append(b)

    rows, cols = np.nonzero(mask)
    for r, c in zip(rows.tolist(), cols.tolist()):
        pr, pc = r + 1, c + 1
        # Corners (y, x) of cell (r, c): top-left (r, c) ... walked
        # counter-clockwise on screen with the cell on the left.
        if not padded[pr - 1, pc]:
            add((r, c + 1), (r, c))            # top edge, right to left
        if not padded[pr, pc - 1]:
            add((r, c), (r + 1, c))            # left edge, top to bottom
        if not padded[pr + 1, pc]:
            add((r + 1, c), (r + 1, c + 1))    # bottom edge, left to right
        if not padded[pr, pc + 1]:
            add((r + 1, c + 1), (r, c + 1))    # right edge, bottom to top
    rings = []
    while out:
        start = min(out)
        ring = [start]
        current = start
        previous = None
        while True:
            options = out.get(current)
            if not options:
                break
            if len(options) > 1 and previous is not None:
                # At a pinch (two cells touching at a corner) keep turning
                # the same way, so each ring stays one simple loop.
                dy, dx = current[0] - previous[0], current[1] - previous[1]
                left = (current[0] - dx, current[1] + dy)
                following = left if left in options else options[0]
            else:
                following = options[0]
            options.remove(following)
            if not options:
                del out[current]
            previous, current = current, following
            if current == start:
                break
            ring.append(current)
        if len(ring) >= 4:
            rings.append(ring)
    return rings


def _simplify(points: List[Tuple[float, float]], tolerance: float) -> List[Tuple[float, float]]:
    from .provinces import _simplify as simplify_line
    if len(points) < 5:
        return points
    # A closed ring is split at its farthest point from the start, so both
    # halves are simplified as lines with fixed ends.
    far = max(range(len(points)), key=lambda i: (points[i][0] - points[0][0]) ** 2 + (points[i][1] - points[0][1]) ** 2)
    first = simplify_line(points[:far + 1], tolerance)
    second = simplify_line(points[far:] + [points[0]], tolerance)
    return first[:-1] + second[:-1]


def trace(realm: np.ndarray, owners: Dict[int, Dict[str, str]]) -> Dict[str, Any]:
    h, w = realm.shape
    step = max(1, -(-w // MAX_WIDTH))
    grid = realm[::step, ::step]
    hq, wq = grid.shape
    rows = []
    for value in sorted(owners):
        mask = grid == value
        if int(mask.sum()) < MIN_CELLS:
            continue
        rings = []
        for ring in _rings(mask):
            if len(ring) < 4:
                continue
            simple = _simplify([(float(y), float(x)) for y, x in ring], TOLERANCE)
            if len(simple) >= 3:
                rings.append([[round(-180.0 + x * 360.0 / wq, 3), round(90.0 - y * 180.0 / hq, 3)] for y, x in simple])
        if rings:
            rows.append({**owners[value], "rings": rings})
    return {"schema_version": 1, "shape": [hq, wq], "realms": rows}


@functools.lru_cache(maxsize=48)
def _cached(path: str, stamp: Tuple, owners_json: str,
            reach_km: Optional[int] = None) -> Dict[str, Any]:
    with np.load(path, allow_pickle=False) as data:
        realm = np.asarray(data["realm"])
        reach = np.asarray(data["realm_growth_km"]) if "realm_growth_km" in data.files else None
    owners = {int(key): value for key, value in json.loads(owners_json).items()}
    from .settlement import fit_reach
    if reach is None:
        out = trace(realm, owners)
        out["growth"] = False
        return out
    fitted = fit_reach(reach, realm)
    held = fitted >= 0
    if reach_km is None:
        out = trace(realm, owners)
    else:
        # The realms as they stood when each had grown this far from its
        # seat, and the ground they had yet to take, as one shape.
        out = trace(np.where(held & (fitted <= reach_km), realm, -1), owners)
        later = trace(np.where(held & (fitted > reach_km), 0, -1).astype(np.int16), {0: {"id": "later"}})
        out["unheld"] = later["realms"][0]["rings"] if later["realms"] else []
        out["reach_km"] = reach_km
    out["growth"] = True
    out["max_reach_km"] = round(float(fitted[held].max()), 1) if held.any() else 0.0
    return out


def realm_shapes(world_dir: str, reach_km: Optional[float] = None) -> Dict[str, Any]:
    """Every realm of the saved world as rings, keyed by its lore id.

    With ``reach_km``, each realm as it stood when it had grown that far from
    its seat (the flood that drew the realms took the nearest ground first),
    and ``unheld``, the ground they had yet to take."""
    path = os.path.join(world_dir, "world_data.npz")
    try:
        with np.load(path, allow_pickle=False) as data:
            if "realm" not in data.files:
                return {"schema_version": 1, "shape": [0, 0], "realms": [], "growth": False}
    except (OSError, ValueError):
        return {"schema_version": 1, "shape": [0, 0], "realms": [], "growth": False}
    from .manifest import read_json
    from .provinces import _realm_rows
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    owners = {value: {"id": str(row["id"]), "key": f"C{value + 1}", "name": str(row.get("name") or row["id"])}
              for value, row in _realm_rows(lore).items()}
    from .freshness import stat_stamp
    if reach_km is not None and not np.isfinite(float(reach_km)):
        raise ValueError("A reach is a number of kilometres")
    reach = None if reach_km is None else max(0, int(round(float(reach_km))))
    # The file's whole identity, so a rebuild that replaces the data file
    # keeping its size and time is traced again, not answered from memory.
    return _cached(path, stat_stamp(path), json.dumps(owners, sort_keys=True), reach)
