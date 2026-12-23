"""The lakes a CartoVox heightmap carries, held when it is imported again.

A heightmap keeps the ground, not the climate: an imported world gets its own
star and rain, and a closed basin that held a lake under the old sky dries out
under a warmer one. So the PNG says where the world's lakes stood and how
high (one more text chunk, :data:`KEY`), the import carries them with the
ground through its cleanups, and the build holds water there.

The lakes travel as one grid of levels in metres, NaN where there is none,
and a second saying which of them were fresh: a lake that was fresh stays
fresh, for the hollow alone would turn to salt under a drier sky.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import zlib
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
from PIL import Image

#: The PNG text chunk that carries them.
KEY = "cartovox:lakes"
#: What the import's foundation (npz) calls them.
ARRAY = "lake_level_m"
#: And the cells of those that were fresh.
FRESH_ARRAY = "lake_fresh"
#: What a sheet being read calls the two.
SHEET = ("lakes", "lakes_fresh")
#: The lake classes that are fresh (world/hydrology.py ``LAKE_REGIME_NAMES``):
#: open, closed and fresh, and small.
FRESH_REGIMES = (1, 2, 4)
#: Levels are kept in centimetres.
STEP_M = 0.01
#: The most cells a heightmap's lakes are read from (a side of 8192 twice over).
MOST_CELLS = 8192 * 16384


def encode(levels: np.ndarray, fresh: Optional[np.ndarray] = None) -> str:
    """``levels`` as text for the PNG, or "" where there is no lake.
    ``fresh`` marks the cells of those known to be fresh."""
    levels = np.asarray(levels, dtype=np.float64)
    wet = np.isfinite(levels)
    if not wet.any():
        return ""
    # Whole centimetres, 0 for no lake, each cell against the one before it:
    # a level lake is a run of noughts.
    low = float(levels[wet].min())
    counts = np.zeros(levels.shape, dtype=np.int64)
    counts[wet] = np.rint((levels[wet] - low) / STEP_M).astype(np.int64) + 1
    steps = np.diff(counts.reshape(-1), prepend=0).astype("<i4")
    return json.dumps({
        "height": int(levels.shape[0]), "width": int(levels.shape[1]), "low_m": low,
        "step_m": STEP_M,
        "cells": base64.b64encode(zlib.compress(steps.tobytes(), 6)).decode("ascii"),
        **({"fresh": base64.b64encode(zlib.compress(
            np.packbits(np.asarray(fresh, dtype=bool) & wet).tobytes(), 6)).decode("ascii")}
           if fresh is not None else {})})


def decode(text: Any, shape: Tuple[int, int]) -> Optional[np.ndarray]:
    """The levels a heightmap of ``shape`` carries, or None where it carries
    none or its text cannot be read: the ground alone is still a map."""
    try:
        found = json.loads(str(text or ""))
        height, width = int(found["height"]), int(found["width"])
        low, step = float(found["low_m"]), float(found["step_m"])
        if (height, width) != tuple(int(v) for v in shape) or not 0 < height * width <= MOST_CELLS:
            return None
        size = height * width * 4
        reader = zlib.decompressobj()
        raw = reader.decompress(base64.b64decode(found["cells"], validate=True), size + 1)
        if len(raw) != size or not np.isfinite([low, step]).all() or step <= 0:
            return None
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError, binascii.Error, zlib.error):
        return None
    counts = np.cumsum(np.frombuffer(raw, dtype="<i4"), dtype=np.int64).reshape(height, width)
    levels = np.where(counts > 0, low + (counts - 1) * step, np.nan).astype(np.float32)
    return levels if (counts > 0).any() else None


def decode_fresh(text: Any, shape: Tuple[int, int]) -> Optional[np.ndarray]:
    """The cells of the lakes that heightmap says were fresh, or None where
    it does not say: this world's own water then decides."""
    try:
        found = json.loads(str(text or ""))
        height, width = int(shape[0]), int(shape[1])
        if (int(found["height"]), int(found["width"])) != (height, width):
            return None
        size = (height * width + 7) // 8
        raw = zlib.decompressobj().decompress(base64.b64decode(found["fresh"], validate=True), size + 1)
        if len(raw) != size:
            return None
    except (KeyError, TypeError, ValueError, OverflowError, binascii.Error, zlib.error):
        return None
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8), count=height * width).reshape(
        height, width).astype(bool)


def read_sheet(text: Any, original: Tuple[int, int], shape: Tuple[int, int]) -> Dict[str, np.ndarray]:
    """What a heightmap's text says of its lakes, on the sheet's working
    grid ``shape``, by the :data:`SHEET` names; empty where it says nothing."""
    levels = decode(text, original)
    if levels is None:
        return {}
    fresh = decode_fresh(text, original)
    return {"lakes": resized(levels, shape),
            **({"lakes_fresh": resized(fresh, shape) > 0.5} if fresh is not None else {})}


def saved_fresh(fields: Mapping[str, np.ndarray]) -> Optional[np.ndarray]:
    """The cells of a saved ground's lakes that are fresh, or None where
    their classes are not saved."""
    names = getattr(fields, "files", fields)
    if not {"lake", "lake_regime_id"} <= set(names):
        return None
    return np.asarray(fields["lake"], dtype=bool) & np.isin(fields["lake_regime_id"], FRESH_REGIMES)


def resized(levels: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """The levels on a grid of ``shape``, each cell the one at its middle, as
    the confirmed land and water are resized."""
    if levels.shape == tuple(shape):
        return np.asarray(levels, dtype=np.float32)
    return np.asarray(Image.fromarray(np.asarray(levels, dtype=np.float32), mode="F").resize(
        (int(shape[1]), int(shape[0])), Image.Resampling.NEAREST), dtype=np.float32)


def saved_levels(fields: Mapping[str, np.ndarray]) -> Optional[np.ndarray]:
    """The levels of a saved world's own lakes (its ``world_data.npz``):
    each cell's ground and the water over it."""
    names = getattr(fields, "files", fields)
    if not {"lake", "lake_depth_m", "elevation"} <= set(names):
        return None
    lake = np.asarray(fields["lake"], dtype=bool)
    if "land" in names:
        lake = lake & np.asarray(fields["land"], dtype=bool)
    if not lake.any():
        return None
    if "lake_id" in names:
        from .continent_hydrology import lake_levels
        return lake_levels({key: fields[key] for key in
                            ("land", "lake", "lake_id", "lake_depth_m", "elevation")})
    surface = (np.asarray(fields["elevation"], dtype=np.float64)
               + np.asarray(fields["lake_depth_m"], dtype=np.float64))
    return np.where(lake, surface, np.nan).astype(np.float32)


def for_build(cfg, grid) -> Optional[np.ndarray]:
    """The levels the world's imported foundation carries, on ``grid``, or
    None. A foundation's own sea level moves them with its ground."""
    levels = _foundation(cfg, ARRAY)
    if levels is None or not np.isfinite(levels).any():
        return None
    from .terrain_datum import numeric_source_level
    levels = resized(levels - np.float32(numeric_source_level(cfg) or 0.0), (grid.h, grid.w))
    return levels if np.isfinite(levels).any() else None


def fresh_for_build(cfg, grid) -> Optional[np.ndarray]:
    """The cells of those lakes that were fresh, on ``grid``, or None."""
    fresh = _foundation(cfg, FRESH_ARRAY)
    return None if fresh is None else resized(fresh, (grid.h, grid.w)) > 0.5


def _foundation(cfg, name: str) -> Optional[np.ndarray]:
    """One grid of the world's imported foundation, or None without it."""
    if not str(getattr(cfg, "terrain_heightmap_path", "") or "").strip():
        return None
    from .terrain_import import _resolve_source
    try:
        source = _resolve_source(cfg)
        if os.path.splitext(source)[1].lower() != ".npz":
            return None
        with np.load(source, allow_pickle=False) as archive:
            if name not in archive.files:
                return None
            grid = np.asarray(archive[name], dtype=np.float32)
    except (OSError, ValueError):
        return None
    return grid if grid.ndim == 2 else None


def fills(grid, levels: np.ndarray, elevation: np.ndarray, land: np.ndarray) -> List[Dict[str, float]]:
    """One held level per lake, at its deepest cell, as an author's own lake
    levels are given to the globe's water (world/lake_suggestions.py)."""
    wet = np.isfinite(levels) & np.asarray(land, dtype=bool)
    numbers, _count = _numbered(wet)
    # The seam at 180 degrees: a lake across it is one lake.
    for row in np.flatnonzero(wet[:, 0] & wet[:, -1]):
        first, last = numbers[row, 0], numbers[row, -1]
        if first != last:
            numbers[numbers == last] = first
    ground = np.asarray(elevation, dtype=np.float64).reshape(-1)
    cells = np.flatnonzero(wet)
    # Two lakes that touch keep a level each.
    height = np.rint(np.asarray(levels, dtype=np.float64).reshape(-1)[cells] * 10.0).astype(np.int64)
    order = np.lexsort((ground[cells], height, numbers.reshape(-1)[cells]))
    cells, height = cells[order], height[order]
    body = numbers.reshape(-1)[cells]
    first = np.flatnonzero(np.r_[True, (np.diff(body) != 0) | (np.diff(height) != 0)]) if cells.size else ()
    out = []
    for cell in (int(cells[at]) for at in first):
        level = float(levels.reshape(-1)[cell])
        if level > ground[cell]:
            row, col = divmod(cell, grid.w)
            out.append({"lat": float(grid.lat_deg[row]), "lon": float(grid.lon_deg[col]),
                        "level_m": level})
    return out


def _numbered(wet: np.ndarray) -> Tuple[np.ndarray, int]:
    """Each body of touching wet cells' number from 1, and how many."""
    import cv2
    total, numbers = cv2.connectedComponents(np.ascontiguousarray(wet, dtype=np.uint8), connectivity=8)
    return numbers, int(total) - 1


def carried(cleaned: Mapping[str, Any], land: np.ndarray, kind: str) -> Optional[np.ndarray]:
    """The lakes a reviewed import still carries, on its confirmed land, or
    None: only its own heights in metres have hollows for them."""
    levels = cleaned.get("lakes")
    if levels is None or kind != "elevation-metres" or np.shape(levels) != np.shape(land):
        return None
    levels = np.where(np.asarray(land, dtype=bool), levels, np.nan).astype(np.float32)
    return levels if np.isfinite(levels).any() else None


def count(levels: Optional[np.ndarray]) -> int:
    """How many lakes ``levels`` holds, touching cells as one."""
    if levels is None:
        return 0
    return _numbered(np.isfinite(levels))[1]
