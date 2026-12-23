"""Which named sea every cell of a world's water belongs to.

A sea's name is lettered at one point, and that point says little about where
the sea ends: the nearest name to a river's mouth can be another sea's, across
a cape or behind an island. What a text says of a sea (the one a delta fans
into, the harbours on it, the lanes over it) is read here from the water
itself: an enclosed sea, a gulf, a bay or a strait is the water its coast
encloses, measured as it was named (worldbook.measure_water_bodies), and the
open water is the ocean's whose naming point is the shortest way off by water.
"""
from __future__ import annotations

import heapq
import math
import os
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

#: Cells round a place its own shore's water is looked for in.
SHORE_CELLS = 2
_STEPS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
#: Worlds kept: one is read for every page of a Compendium's export.
KEPT = 2
_KEPT: "OrderedDict[str, Tuple[Any, NamedWaters]]" = OrderedDict()


def _by_water(grid, open_water: np.ndarray, seeds: List[int]) -> np.ndarray:
    """For each open-water cell, which of ``seeds`` (flat cells) is the
    shortest way off by water; -1 where none can be sailed to."""
    height, width = open_water.shape
    flat = bool(getattr(grid, "plane", False))
    if flat:
        dy = float(grid.cell_km)
        dx = np.full(height, dy)
    else:
        dy = math.pi * float(grid.radius_km) / height
        dx = np.maximum(np.cos(np.radians(np.asarray(grid.lat_deg, dtype=float))), 1e-6) * dy
    wraps = bool(getattr(grid, "wraps", True)) if flat else True
    first: Dict[int, int] = {}
    for index, cell in enumerate(seeds):
        if open_water.flat[cell]:
            first.setdefault(int(cell), index)
    if not first:
        return np.full(open_water.shape, -1, dtype=np.int32)
    from .flood_kernel import nearest_seed
    found = nearest_seed(open_water, np.ones(open_water.shape), list(first), list(first.values()),
                         dy=dy, dx=dx, moves=_STEPS, wraps=wraps)
    if found is not None:
        return found
    reach = np.full(open_water.size, math.inf)
    owner = np.full(open_water.size, -1, dtype=np.int32)
    passable = open_water.reshape(-1).tolist()
    heap = []
    for cell, index in first.items():
        reach[cell], owner[cell] = 0.0, index
        heap.append((0.0, cell))
    heapq.heapify(heap)
    while heap:
        away, cell = heapq.heappop(heap)
        if away > reach[cell]:
            continue
        row, col = divmod(cell, width)
        for down, across in _STEPS:
            other_row, other_col = row + down, col + across
            if not 0 <= other_row < height or not (wraps or 0 <= other_col < width):
                continue
            other = other_row * width + other_col % width
            if not passable[other]:
                continue
            step = away + math.hypot(across * 0.5 * (dx[row] + dx[other_row]), down * dy)
            if step < reach[other]:
                reach[other], owner[other] = step, owner[cell]
                heapq.heappush(heap, (step, other))
    return owner.reshape(open_water.shape)


def _measured_at(site: Mapping[str, Any], measured: List[Dict[str, Any]], width: int
                 ) -> Optional[np.ndarray]:
    """The cells of the measured body a site names, taken from ``measured``:
    the one measured at the site's point, else the one of its size (a name's
    point may have been moved off a coast or another name) or round it."""
    def size(row):
        return abs(float(row["area_km2"]) - float(site.get("area_km2") or 0.0)) <= 1e-3 * float(row["area_km2"])

    def holds(row):
        cells = row["cells"]
        return bool(((cells[:, 0] == site.get("row")) & (cells[:, 1] == site.get("col"))).any())

    for same in (lambda row: (row["row"], row["col"]) == (site.get("row"), site.get("col")), size, holds):
        for index, row in enumerate(measured):
            if same(row):
                return measured.pop(index)["cells"]
    return None


class NamedWaters:
    """``rows[i]`` is ``(id, name)``; ``water`` holds each cell's ``i``, or -1
    on land and on water no name covers."""

    def __init__(self, grid, land: np.ndarray, names: Mapping[str, Any]):
        from worldbook import measure_water_bodies
        self.grid = grid
        self.land = np.asarray(land, dtype=bool)
        self.cell_km = (float(grid.cell_km) if getattr(grid, "plane", False)
                        else math.pi * float(grid.radius_km) / grid.h)
        self.rows: List[Tuple[str, str]] = []
        self.water = np.full(self.land.shape, -1, dtype=np.int32)
        inside = np.asarray(getattr(grid, "inside", np.ones_like(self.land)), dtype=bool)
        sea = ~self.land & inside
        flat = self.water.reshape(-1)
        sites = names.get("water_sites") or []
        measured = measure_water_bodies(grid, self.land, with_cells=True) if sites else []
        rest = sea.reshape(-1).copy()
        for index, site in enumerate(sites, 1):
            cells = _measured_at(site, measured, grid.w) if isinstance(site, Mapping) else None
            if cells is None:
                continue
            cells = cells[:, 0].astype(np.int64) * grid.w + cells[:, 1]
            rest[cells] = False
            if site.get("name"):
                flat[cells] = len(self.rows)
                self.rows.append((f"waters:W{index}", str(site["name"])))
        oceans, seeds = [], []
        for index, site in enumerate(names.get("ocean_sites") or [], 1):
            if isinstance(site, Mapping) and site.get("name") and site.get("row") is not None:
                oceans.append((f"oceans:O{index}", str(site["name"])))
                seeds.append(int(site["row"]) * grid.w + int(site["col"]) % grid.w)
        if oceans:
            # Sailed over every sea, a strait and a bay among them; only the
            # water no nearer name has is the ocean's.
            nearest = _by_water(grid, sea, seeds).reshape(-1)
            own = rest & (nearest >= 0)
            flat[own] = nearest[own] + len(self.rows)
            self.rows.extend(oceans)

    def cells(self, key: str) -> np.ndarray:
        """The flat cells of the water ``key``."""
        for index, (known, _name) in enumerate(self.rows):
            if known == key:
                return np.flatnonzero(self.water.reshape(-1) == index)
        return np.zeros(0, dtype=np.int64)

    def cell(self, lat: Any, lon: Any) -> Tuple[int, int]:
        h, w = self.land.shape
        row = min(h - 1, max(0, int((90.0 - float(lat)) / 180.0 * h)))
        return row, int(math.floor((float(lon) + 180.0) / 360.0 * w)) % w

    def among(self, cells: Iterable[int]) -> Optional[Tuple[str, str]]:
        """The named water most of these flat cells are of, or None."""
        found = self.water.reshape(-1)[np.unique(np.fromiter((int(c) for c in cells), dtype=np.int64))]
        found = found[found >= 0]
        return self.rows[int(np.bincount(found).argmax())] if found.size else None

    def beside(self, cells: Iterable[int]) -> Optional[Tuple[str, str]]:
        """The named water that touches these flat cells the most."""
        from .surface_topology import neighbours
        cells = np.unique(np.fromiter((int(c) for c in cells), dtype=np.int64))
        cells = cells[(cells >= 0) & (cells < self.land.size)]
        if not cells.size:
            return None
        found = self.water.reshape(-1)[neighbours(self.grid)[:, cells]]
        found = found[found >= 0]
        return self.rows[int(np.bincount(found).argmax())] if found.size else None

    def near(self, lat: Any, lon: Any, cells: int = SHORE_CELLS) -> Optional[Tuple[str, str]]:
        """The named water at a place, or on its shore: the nearest sea cell's
        within ``cells``. None where that sea has no name."""
        row, col = self.cell(lat, lon)
        h, w = self.land.shape
        wraps = not getattr(self.grid, "plane", False) or bool(getattr(self.grid, "wraps", False))
        squeeze = (1.0 if getattr(self.grid, "plane", False) else
                   max(math.cos(math.radians(float(self.grid.lat_deg[row]))), 0.05))
        best = None
        for down in range(-cells, cells + 1):
            for across in range(-cells, cells + 1):
                r, c = row + down, col + across
                if not 0 <= r < h or not (wraps or 0 <= c < w) or self.land[r, c % w]:
                    continue
                away = math.hypot(down, across * squeeze)
                if best is None or away < best[0]:
                    best = (away, int(self.water[r, c % w]))
        return self.rows[best[1]] if best is not None and best[1] >= 0 else None


def of_world(world_dir: str, names: Optional[Mapping[str, Any]] = None) -> Optional[NamedWaters]:
    """The saved world's named waters, or None where nothing was saved to read
    them from. Kept until the world's fields or names change."""
    from .manifest import read_shared_json
    key = os.path.realpath(world_dir)
    stamp = []
    for name in ("world_data.npz", "world_summary.json"):
        try:
            found = os.stat(os.path.join(key, name))
        except OSError:
            return None
        stamp.append((found.st_mtime_ns, found.st_size))
    held = _KEPT.get(key)
    if held is not None and held[0] == stamp:
        _KEPT.move_to_end(key)
        return held[1]
    if names is None:
        names = (read_shared_json(os.path.join(key, "world_summary.json"), {}) or {}).get("names") or {}
    try:
        from .region_maps import world_grid
        grid = world_grid(key)
        with np.load(os.path.join(key, "world_data.npz"), allow_pickle=False) as saved:
            land = np.asarray(saved["land"], dtype=bool)
        if land.shape != (grid.h, grid.w):
            return None
        waters = NamedWaters(grid, land, names)
    except (ImportError, OSError, KeyError, IndexError, TypeError, ValueError, AttributeError):
        return None
    _KEPT[key] = (stamp, waters)
    while len(_KEPT) > KEPT:
        _KEPT.popitem(last=False)
    return waters
