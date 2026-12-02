"""Where the map symbols stand, from a map's saved fields, at every zoom.

The map draws its mountains, forests, marshes and the rest from the vector
library in ``world/map_symbols.py``. This module chooses where each one
stands. Placement is in **levels**, tiled the way the deep-zoom map is
(``world/map_tiles.py``): level ``L`` cuts the frame into
``base_tiles(frame) * 2**L`` tiles and each tile into a ``LATTICE`` square
of candidate cells, one candidate per cell at a seeded spot inside it, a
jittered lattice whose points keep their distance (blue noise).

A candidate becomes a symbol when the fields there call for one (density and
size follow slope, height, canopy and biome) and it does not crowd a symbol
of a coarser level. So:

* a symbol of level ``n`` depends only on the fields, the seed and the
  symbols of levels below ``n``: it is the same symbol, in the same place,
  whatever level is asked for;
* a finer level only adds smaller symbols between the coarser ones.

That is rule 9 of docs/continent-maps.md: a symbol stays where it first
appears, at every zoom below.

A land symbol never stands on water or across a coast: every saved cell under
its footprint, and the cells either side whose heights the coastline is drawn
between, must be dry land. A reef is the other way round.

Placement reads its fields through a field source (``world/field_source.py``)
on its frame (``world/frames.py``), so a continent's frame and tiles plug in
as the world's do. A world's tiles are kept in its derived tile cache
(``.map-tiles/symbols``), keyed by the saved files they were placed from.
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import map_symbols
from .windows_safe import replace_file

#: Bumped whenever placement changes, so cached tiles are placed again.
VERSION = 2
#: Candidate cells across one tile at its own level.
LATTICE = 16
#: The finest level: about 2.4 km a candidate cell on an Earth-sized world,
#: the continent maps' Finest detail.
MAX_LEVEL = 9
#: A candidate stands within this much of its cell's centre (in cells).
JITTER = 0.3
#: A coarser symbol crowds a finer level's candidates by its size, up to this
#: many of the finer level's cells: the browser draws it no larger than that.
CAP = 2.0
#: How far two symbols' footprints may overlap before the finer one gives way.
OVERLAP = 0.8
#: Candidate cells a level is worked beyond its tile, for the crowding test.
MARGIN = 3
#: Every saved file placement reads.
DEPENDENCIES = ("world_data.npz", "world_config.json")
FIELDS = ("elevation", "land", "lake", "salt_pan", "is_river", "stream_order",
          "biome_id", "canopy", "ice_thickness_m",
          "farming_potential", "boundary_type", "igneous", "fantasy_id", "dune_type", "flat_inside")
CACHE_BYTES = 24 * 1024 * 1024
_LOCK = threading.RLock()
_SOURCES: OrderedDict = OrderedDict()

_KIND = {name: index for index, name in enumerate(map_symbols.KINDS)}
#: Each subject's size in its own level's cells, before the fields vary it.
_SIZE = {
    "mountain": 1.3, "peak": 1.2, "hill": 0.9, "ridge": 1.2, "volcano": 1.4,
    "conifer": 1.05, "broadleaf": 1.05, "jungle": 1.1, "taiga": 1.0,
    "marsh": 0.9, "reeds": 0.8, "dunes": 1.05, "scrub": 0.8, "grass": 0.75,
    "farmland": 1.0, "glacier": 1.1, "cliff": 1.1, "reef": 1.05,
}
#: Slope from which a mountain is drawn as a steep peak, and ground is a
#: cliff, in metres of height per km.
STEEP_M_PER_KM = 45.0
CLIFF_M_PER_KM = 60.0
#: Rivers of this Strahler order and above keep symbols off their channel,
#: within this share of a symbol's radius of its foot (SymbolFields.off_rivers).
RIVER_ORDER = 2
RIVER_CLEAR = 0.6


def _biome_set(*names):
    from .biomes import BIOME_INDEX, BIOMES
    out = np.zeros(len(BIOMES), dtype=bool)
    for name in names:
        if name in BIOME_INDEX:
            out[BIOME_INDEX[name]] = True
    return out


def _biome_tables():
    from .biomes import BIOME_INDEX, BIOMES
    tables = {
        "count": len(BIOMES),
        "treeless": _biome_set("ocean", "shelf", "reef", "lake", "salt_pan", "ice_cap", "polar_desert",
                               "hot_desert", "cold_desert", "sand_dunes", "built_ground"),
        "taiga": _biome_set("taiga"),
        "conifer": _biome_set("alpine", "tundra", "bog", "montane_grassland", "cold_steppe"),
        "jungle": _biome_set("tropical_rain", "monsoon_forest", "mangrove"),
        "marsh": _biome_set("marsh", "swamp", "bog", "mangrove"),
        "reeds": _biome_set("salt_marsh", "flooded_grassland"),
        "dunes": _biome_set("hot_desert", "cold_desert", "sand_dunes"),
        "scrub": _biome_set("semi_arid", "mediterranean", "hot_desert"),
        "grass": _biome_set("temperate_grass", "cold_steppe", "tall_grass_prairie", "short_grass_prairie",
                            "savanna", "montane_grassland", "tundra"),
        "farm": _biome_set("temperate_grass", "temperate_forest", "mediterranean", "tall_grass_prairie",
                           "short_grass_prairie", "savanna", "monsoon_forest", "temperate_rain"),
        "ice": BIOME_INDEX.get("ice_cap", -1),
        "reef": BIOME_INDEX.get("reef", -1),
    }
    _follow_custom_biomes(tables)
    return tables


#: The symbol set an author's map symbol draws its biome with.
_CUSTOM_SYMBOL_SET = {"conifer": "conifer", "palm": "jungle", "reed": "reeds",
                      "dune": "dunes", "shrub": "scrub", "grass": "grass"}


def _follow_custom_biomes(tables) -> None:
    """An author's biome carries its host's symbols, or the ones its map
    symbol names (world/custom_biomes.py); rock and snow carry no trees."""
    from .biomes import BIOME_HOSTS
    from .custom_biomes import slot_ids, spec_for
    sets = [name for name, value in tables.items() if isinstance(value, np.ndarray)]
    for index in slot_ids():
        host = int(BIOME_HOSTS[index])
        for name in sets:
            tables[name][index] = tables[name][host]
        symbol = (spec_for(index) or {}).get("symbol", "none")
        if symbol in _CUSTOM_SYMBOL_SET:
            for name in ("treeless", "taiga", "conifer", "jungle", "marsh", "reeds",
                         "dunes", "scrub", "grass"):
                tables[name][index] = False
            tables[_CUSTOM_SYMBOL_SET[symbol]][index] = True
        elif symbol == "broadleaf":
            for name in ("treeless", "taiga", "conifer", "jungle", "dunes"):
                tables[name][index] = False
        elif symbol in ("rock", "snow"):
            tables["treeless"][index] = True


# ---------------------------------------------------------------------------
# Tiling and the seeded lattice
# ---------------------------------------------------------------------------

def base_tiles(frame) -> Tuple[int, int]:
    """Tiles across and down at level 0: the deep-zoom map's 2 x 1 for the
    world, near-square tiles for a frame that does not wrap."""
    if frame.wraps and not getattr(getattr(frame, "grid", None), "plane", False):
        return 2, 1
    return max(1, int(round(frame.w / frame.h))), max(1, int(round(frame.h / frame.w)))


def tile_count(frame, level: int) -> Tuple[int, int]:
    columns, rows = base_tiles(frame)
    return columns * 2 ** level, rows * 2 ** level


def lattice_size(frame, level: int) -> Tuple[int, int]:
    columns, rows = tile_count(frame, level)
    return columns * LATTICE, rows * LATTICE


def check_tile(frame, level, x, y) -> None:
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_LEVEL:
        raise ValueError(f"symbol level must be an integer from 0 to {MAX_LEVEL}")
    columns, rows = tile_count(frame, level)
    if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the map")


def _mix(values: np.ndarray) -> np.ndarray:
    """splitmix64: the same 64-bit hash on every platform."""
    z = values.astype(np.uint64)
    with np.errstate(over="ignore"):
        z = z + np.uint64(0x9E3779B97F4A7C15)
        z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
        z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
        return z ^ (z >> np.uint64(31))


def _draws(seed: int, level: int, rows: np.ndarray, cols: np.ndarray, count: int) -> np.ndarray:
    """``count`` uniform draws in [0, 1) per lattice cell, from its address alone."""
    with np.errstate(over="ignore"):
        key = _mix(np.full(rows.shape, int(seed) & 0xFFFFFFFF, dtype=np.uint64) * np.uint64(1000003)
                   + np.uint64(level))
        key = _mix(key ^ (rows.astype(np.uint64) * np.uint64(0x100000001B3)))
        key = _mix(key ^ (cols.astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)))
        out = np.empty(rows.shape + (count,), dtype=np.float64)
        for index in range(count):
            key = _mix(key + np.uint64(index + 1))
            out[..., index] = (key >> np.uint64(11)).astype(np.float64) / float(1 << 53)
    return out


# ---------------------------------------------------------------------------
# Fields, ready to sample
# ---------------------------------------------------------------------------

def _pool(a: np.ndarray, mode: str) -> np.ndarray:
    h, w = a.shape
    if h % 2 or w % 2:
        a = np.pad(a, ((0, h % 2), (0, w % 2)), mode="edge")
    blocks = a.reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2)
    mean = blocks.mean(axis=(1, 3))
    if mode == "mean":
        return mean.astype(np.float32)
    return (0.5 * (mean + blocks.max(axis=(1, 3)))).astype(np.float32)


def _pyramid(a: np.ndarray, mode: str = "mean") -> List[np.ndarray]:
    levels = [np.asarray(a, dtype=np.float32)]
    while min(levels[-1].shape) > 2:
        levels.append(_pool(levels[-1], mode))
    return levels


def _summed(mask: np.ndarray) -> np.ndarray:
    out = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), dtype=np.int64)
    out[1:, 1:] = np.cumsum(np.cumsum(mask.astype(np.int64), axis=0), axis=1)
    return out


class SymbolFields:
    """One map's fields, pooled for sampling at every level's scale.

    Built once per source; a tile then needs only a few thousand samples.
    """

    def __init__(self, source, *, seed: Optional[int] = None):
        from . import map_illustration as ill
        self.frame = source.frame
        self.h, self.w = self.frame.shape
        grid = getattr(self.frame, "grid", None)
        self.plane = grid if getattr(grid, "plane", False) else None
        self.wraps = self.plane.wraps if self.plane is not None else self.frame.wraps
        self.wraps_y = self.plane is not None and getattr(self.plane, "wraps_y", self.plane.wraps)
        if seed is None:
            config = source.json("world_config.json", {}) or {}
            seed = int(config.get("seed", 0) or 0)
        self.seed = int(seed)
        fields = source.fields([name for name in FIELDS if name in source.available()])
        elevation = np.asarray(fields["elevation"], dtype=np.float32)
        shape = elevation.shape

        def get(name, default=0.0):
            return np.asarray(fields[name]) if name in fields else np.full(shape, default)

        land = get("land", 0).astype(bool) if "land" in fields else elevation > 0
        water = ~land | get("lake", 0).astype(bool) | get("salt_pan", 0).astype(bool)
        ice = np.asarray(get("ice_thickness_m"), dtype=np.float32)
        surface = elevation
        if "ice_thickness_m" in fields:
            from .ice_sheets import ice_surface
            surface = np.asarray(ice_surface(elevation, land, ice), dtype=np.float32)
        tables = _biome_tables()
        self.tables = tables
        biome = np.clip(get("biome_id", 0).astype(np.int64), 0, tables["count"] - 1)
        self.biome = biome
        outside = ~np.asarray(fields["flat_inside"], dtype=bool) if "flat_inside" in fields else False
        self.water_count = _summed(water | outside)
        self.land_count = _summed(land | outside)  # neither terrain nor reef extends into the void
        # The rivers a symbol keeps off: every channel from the second order
        # down (a first-order creek is a hair line a symbol may cross). A
        # map without orders keeps off every river cell.
        river = get("is_river", 0).astype(bool) & land
        if "stream_order" in fields:
            river &= np.asarray(fields["stream_order"]) >= RIVER_ORDER
        self.river_count = _summed(river)
        # Height per km across the ground, east and south, on the frame.
        across = np.asarray(self.frame.cell_width_km, dtype=np.float32)
        down = np.asarray(self.frame.cell_height_km, dtype=np.float32)
        shift_x = self.frame.shift_x if self.plane is None else self.plane.roll_x
        shift_y = self.frame.shift_y if self.plane is None else self.plane.roll_y
        gx = (shift_x(surface, -1) - shift_x(surface, 1)) / (2.0 * np.maximum(across, 1e-3))
        gy = (shift_y(surface, -1) - shift_y(surface, 1)) / (2.0 * np.maximum(down, 1e-3))
        gx = np.where(land, gx, 0.0).astype(np.float32)
        gy = np.where(land, gy, 0.0).astype(np.float32)
        illustrated = type("Ground", (), {})()
        illustrated.elevation = elevation
        illustrated.boundary_type = get("boundary_type", 0)
        illustrated.igneous = get("igneous", 0.0)
        illustrated.fantasy_id = get("fantasy_id", 0)
        icy = (biome == tables["ice"]) | (ice > 0.0)
        if self.plane is None:
            relief = ill.local_relief(surface)
        else:
            # Extend the sheet past the stencil before reading local relief.
            # Align its block reductions to the same saved cells.
            block = ill._block_size(self.w)
            pad = 2 * block
            padded = np.pad(surface, pad, mode="wrap" if self.wraps else "edge")
            low = ill._block_reduce(padded, block, "min")
            base = ill._upsample(ill._smooth3(low), padded.shape, block)
            relief = np.maximum(surface - base[pad:pad + self.h, pad:pad + self.w], 0.0)
        self.continuous = {
            "rise": _pyramid(relief, "blend"),
            "slope": _pyramid(np.hypot(gx, gy), "blend"),
            "gx": _pyramid(gx), "gy": _pyramid(gy),
            "surface": _pyramid(surface),
            "canopy": _pyramid(np.clip(get("canopy", 0.0), 0.0, 1.0)),
            "snow": _pyramid(ill.snow_cover(surface, biome)),
            "volcanic": _pyramid(ill.volcanic_ground(illustrated)),
            "farming": _pyramid(np.nan_to_num(np.clip(get("farming_potential", 0.0), 0.0, 1.0))),
            "ice": _pyramid(icy.astype(np.float32)),
        }
        dune_type = get("dune_type", 0)
        sand = np.zeros(shape, dtype=bool)
        if "dune_type" in fields:
            from .dune_fields import in_sand_sea
            sand = np.asarray(in_sand_sea(dune_type), dtype=bool)
        self.sand = sand

    # -- sampling ---------------------------------------------------------

    def sample(self, name: str, fx: np.ndarray, fy: np.ndarray, level: int) -> np.ndarray:
        """Bilinear sample of a pooled field at fractions of the frame, pooled
        to the size of ``level``'s candidate cells."""
        pyramid = self.continuous[name]
        across, _down = lattice_size(self.frame, level)
        cell = self.w / across
        index = int(np.clip(math.floor(math.log2(cell)) if cell >= 1 else 0, 0, len(pyramid) - 1))
        field = pyramid[index]
        h, w = field.shape
        sx, sy = fx * w - 0.5, fy * h - 0.5
        if not self.wraps_y:
            sy = np.clip(sy, 0.0, h - 1.0)
        x0, y0 = np.floor(sx).astype(np.int64), np.floor(sy).astype(np.int64)
        tx, ty = sx - x0, sy - y0
        if self.wraps_y:
            y0, y1 = y0 % h, (y0 + 1) % h
        else:
            y1 = np.minimum(y0 + 1, h - 1)
        if self.wraps:
            x1 = (x0 + 1) % w
            x0 = x0 % w
        else:
            x0, x1 = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1)
        top = field[y0, x0] * (1 - tx) + field[y0, x1] * tx
        bottom = field[y1, x0] * (1 - tx) + field[y1, x1] * tx
        return (top * (1 - ty) + bottom * ty).astype(np.float64)

    def nearest(self, values: np.ndarray, fx: np.ndarray, fy: np.ndarray) -> np.ndarray:
        col = np.floor(fx * self.w).astype(np.int64)
        col = col % self.w if self.wraps else np.clip(col, 0, self.w - 1)
        row = np.floor(fy * self.h).astype(np.int64)
        row = row % self.h if self.wraps_y else np.clip(row, 0, self.h - 1)
        return values[row, col]

    def _count(self, summed: np.ndarray, r0, r1, c0, c1, off_frame: bool) -> np.ndarray:
        """Cells of a mask in the inclusive boxes ``r0..r1`` x ``c0..c1``.

        Columns wrap on a frame that wraps; elsewhere a box reaching off the
        frame counts ``off_frame`` as one marked cell (a frame's edge is not
        known to be dry land)."""
        if self.wraps_y:
            # The integral of a periodic mask is whole sheets, two strips,
            # and the rectangle left over. Works across either or both seams.
            def prefix(y, x):
                sheets_y, y = np.divmod(y, self.h)
                sheets_x, x = np.divmod(x, self.w)
                return (sheets_y * sheets_x * summed[-1, -1] + sheets_y * summed[-1, x]
                        + sheets_x * summed[y, -1] + summed[y, x])
            return (prefix(r1 + 1, c1 + 1) - prefix(r0, c1 + 1)
                    - prefix(r1 + 1, c0) + prefix(r0, c0))
        outside_y = (r0 < 0) | (r1 >= self.h)
        r0, r1 = np.clip(r0, 0, self.h - 1), np.clip(r1, 0, self.h - 1)

        def span(a, b):
            return (summed[r1 + 1, b + 1] - summed[r0, b + 1] - summed[r1 + 1, a] + summed[r0, a])

        if not self.wraps:
            outside = (c0 < 0) | (c1 > self.w - 1)
            if self.plane is not None:
                outside |= outside_y
            inside = span(np.clip(c0, 0, self.w - 1), np.clip(c1, 0, self.w - 1))
            return inside + (outside & off_frame)
        length = np.minimum(c1 - c0 + 1, self.w)
        start = c0 % self.w
        first_end = np.minimum(start + length, self.w) - 1
        rest = start + length - self.w
        total = span(start, first_end)
        wrapped = rest > 0
        total = total + np.where(wrapped, span(np.zeros_like(rest), np.maximum(rest - 1, 0)), 0)
        return total

    def off_rivers(self, fx, fy, rx, ry) -> np.ndarray:
        """Whether no river's channel runs through the middle of each
        footprint: no river cell's centre within RIVER_CLEAR of its radius
        of its foot, nor within half a cell (the channel is drawn from one
        cell's centre to the next, so a symbol smaller than a cell between
        two centres still stands on it). A river drawn through a mountain or
        a tree reads as a mistake; a hand-drawn map leaves it its corridor."""
        cx, cy = fx * self.w, fy * self.h
        rx_cells = np.maximum(rx * self.w * RIVER_CLEAR, 0.5)
        ry_cells = np.maximum(ry * self.h * RIVER_CLEAR, 0.5)
        c0 = np.ceil(cx - rx_cells - 0.5).astype(np.int64)
        c1 = np.floor(cx + rx_cells - 0.5).astype(np.int64)
        r0 = np.ceil(cy - ry_cells - 0.5).astype(np.int64)
        r1 = np.floor(cy + ry_cells - 0.5).astype(np.int64)
        empty = (c1 < c0) | (r1 < r0)
        c1, r1 = np.maximum(c1, c0), np.maximum(r1, r0)
        return empty | (self._count(self.river_count, r0, r1, c0, c1, off_frame=False) == 0)

    def clear(self, fx, fy, rx, ry, *, of: str) -> np.ndarray:
        """Whether no cell of ``of`` ("water" or "land") lies under each
        footprint, nor beside it where the coastline is drawn."""
        cx, cy = fx * self.w, fy * self.h
        rx_cells, ry_cells = rx * self.w, ry * self.h
        c0 = np.floor(cx - rx_cells - 0.5).astype(np.int64)
        c1 = np.floor(cx + rx_cells + 0.5).astype(np.int64)
        r0 = np.floor(cy - ry_cells - 0.5).astype(np.int64)
        r1 = np.floor(cy + ry_cells + 0.5).astype(np.int64)
        summed = self.water_count if of == "water" else self.land_count
        return self._count(summed, r0, r1, c0, c1, off_frame=of == "water" or self.plane is not None) == 0


# ---------------------------------------------------------------------------
# Choosing the symbols of one level
# ---------------------------------------------------------------------------

def _choose(f: SymbolFields, fx, fy, level: int, u: np.ndarray):
    """The subject, size (own-level cells), snow and turn of each candidate;
    kind -1 is none. ``u`` holds each candidate's seeded draws."""
    t = f.tables
    n = fx.shape[0]
    rise = f.sample("rise", fx, fy, level)
    slope = f.sample("slope", fx, fy, level)
    height = f.sample("surface", fx, fy, level)
    canopy = f.sample("canopy", fx, fy, level)
    snow = f.sample("snow", fx, fy, level)
    volcanic = f.sample("volcanic", fx, fy, level)
    farming = f.sample("farming", fx, fy, level)
    ice = f.sample("ice", fx, fy, level)
    biome = f.nearest(f.biome, fx, fy)
    sand = f.nearest(f.sand, fx, fy)
    kind = np.full(n, -1, dtype=np.int64)
    size = np.zeros(n)

    def take(mask, name, grow=1.0):
        free = mask & (kind < 0)
        kind[free] = _KIND[name]
        size[free] = (_SIZE[name] * np.broadcast_to(grow, (n,)) * (0.9 + 0.2 * u[:, 1]))[free]

    reef = biome == t["reef"]
    take(reef & (u[:, 0] < 0.6), "reef")
    land = ~reef
    # Mountains by how far they stand above their surroundings, as the
    # Illustrated relief reads them (map_illustration.relief_placements).
    score = np.clip(rise / 700.0, 0.0, 1.0) * np.clip((height - 250.0) / 400.0, 0.0, 1.0)
    icy = ice > 0.5
    score = np.where(icy, score * np.clip((rise - 900.0) / 900.0, 0.0, 1.0), score)
    mountain = land & (score > 0.22) & (u[:, 0] < score * 1.15)
    take(mountain & (volcanic > 0.35) & (u[:, 3] < 0.2 * volcanic), "volcano", 1.0)
    take(land & (volcanic > 0.6) & (height > 100.0) & (u[:, 3] < 0.05), "volcano", 0.8)
    grow = 0.8 + 0.7 * np.clip(rise / 1600.0, 0.0, 1.0)
    take(mountain & (slope > STEEP_M_PER_KM), "peak", grow)
    take(mountain, "mountain", grow)
    take(land & icy & (u[:, 0] < 0.3), "glacier")
    take(land & (slope > CLIFF_M_PER_KM) & (u[:, 0] < 0.45), "cliff")
    hill = land & ~icy & (height > 20.0) & (u[:, 0] < np.clip((rise - 60.0) / 350.0, 0.0, 1.0) * 0.9)
    take(hill & (rise > 200.0) & (u[:, 3] < 0.35), "ridge")
    take(hill, "hill")
    take(land & (t["dunes"][biome] | sand) & (snow < 0.2) & (u[:, 0] < np.where(sand, 0.45, 0.25)), "dunes")
    take(land & t["marsh"][biome] & (u[:, 0] < 0.55), "marsh")
    take(land & t["reeds"][biome] & (u[:, 0] < 0.5), "reeds")
    trees = land & ~t["treeless"][biome] & (canopy > 0.18) \
        & (u[:, 0] < np.clip(canopy, 0.0, 1.0) ** 0.85 * 1.1 * (1.0 - snow))
    tree_size = 0.85 + 0.3 * canopy
    take(trees & t["jungle"][biome], "jungle", tree_size)
    take(trees & t["taiga"][biome], "taiga", tree_size)
    take(trees & (t["conifer"][biome] | (u[:, 3] < 0.25 * (height > 1200.0))), "conifer", tree_size)
    take(trees, "broadleaf", tree_size)
    take(land & t["farm"][biome] & (farming > 0.55) & (canopy < 0.4) & (u[:, 0] < 0.4 * farming), "farmland")
    take(land & t["scrub"][biome] & (canopy < 0.3) & (u[:, 0] < 0.3), "scrub")
    take(land & t["grass"][biome] & (canopy < 0.35) & (snow < 0.3) & (u[:, 0] < 0.25), "grass")
    snow_level = np.select([snow < 0.1, snow < 0.5], [0, 1], 2)
    # A ridge's crest runs across its slope; a cliff's ticks fall down it.
    gx, gy = f.sample("gx", fx, fy, level), f.sample("gy", fx, fy, level)
    across = np.degrees(np.arctan2(gy, gx)) + 90.0
    across = (across + 90.0) % 180.0 - 90.0
    downhill = np.degrees(np.arctan2(gx, -gy))
    turn = np.where(kind == _KIND["ridge"], across,
                    np.where(kind == _KIND["cliff"], downhill,
                             np.where(kind == _KIND["dunes"], (u[:, 5] - 0.5) * 50.0, 0.0)))
    return kind, size, snow_level, turn


def _level_candidates(f: SymbolFields, level: int, columns: Tuple[int, int], rows: Tuple[int, int]):
    across, down = lattice_size(f.frame, level)
    start, stop = rows if f.wraps_y else (max(0, rows[0]), min(down, rows[1]))
    r = np.arange(start, stop, dtype=np.int64)
    c = np.arange(columns[0], columns[1], dtype=np.int64)
    if not f.wraps:
        c = c[(c >= 0) & (c < across)]
    rr, cc = np.meshgrid(r, c, indexing="ij")
    rr, cc = rr.ravel(), cc.ravel()
    u = _draws(f.seed, level, rr % down, cc % across, 8)
    # Unwrapped positions within one region keep every distance honest
    # across the date line; they wrap only when written out.
    fx = (cc + 0.5 + (u[:, 6] * 2 - 1) * JITTER) / across
    fy = (rr + 0.5 + (u[:, 7] * 2 - 1) * JITTER) / down
    return fx, fy, u


def place_tile(f: SymbolFields, level: int, x: int, y: int) -> List[Dict]:
    """Every symbol whose foot is in tile (``level``, ``x``, ``y``): those of
    this level and of every coarser one."""
    check_tile(f.frame, level, x, y)
    kept = []  # per level: fx, fy, size in that level's cells
    out: List[Dict] = []
    tiles_x, tiles_y = tile_count(f.frame, level)
    for k in range(level + 1):
        scale = 2 ** (k - level)
        c0 = int(math.floor(x * LATTICE * scale)) - MARGIN
        c1 = int(math.ceil((x + 1) * LATTICE * scale)) + MARGIN
        r0 = int(math.floor(y * LATTICE * scale)) - MARGIN
        r1 = int(math.ceil((y + 1) * LATTICE * scale)) + MARGIN
        fx, fy, u = _level_candidates(f, k, (c0, c1), (r0, r1))
        if fx.size == 0:
            kept.append((fx, fy, fx))
            continue
        kind, size, snow, turn = _choose(f, fx, fy, k, u)
        across, down = lattice_size(f.frame, k)
        # Crowding: a coarser symbol keeps its ground, measured in this
        # level's cells and no larger than the browser draws it.
        live = kind >= 0
        for j, (ax, ay, asize) in enumerate(kept):
            if not ax.size or not live.any():
                continue
            foot = np.minimum(asize * 2 ** (k - j), CAP)
            dx = (fx[live, None] - ax[None, :]) * across
            dy = (fy[live, None] - ay[None, :]) * down
            reach = (foot[None, :] + size[live, None]) * 0.5 * OVERLAP
            crowded = ((dx * dx + dy * dy) < reach * reach).any(axis=1)
            index = np.flatnonzero(live)
            live[index[crowded]] = False
        if live.any():
            # The footprint, as fractions of the frame: a symbol is one size
            # across, centred on its foot.
            rx = size * 0.5 / across
            ry = size * 0.5 / down
            reef = kind == _KIND["reef"]
            dry = f.clear(fx, fy, rx, ry, of="water")
            wet = f.clear(fx, fy, rx, ry, of="land")
            # Marsh and reeds belong on the river; nothing else stands on it.
            wetland = (kind == _KIND["marsh"]) | (kind == _KIND["reeds"])
            dry &= wetland | f.off_rivers(fx, fy, rx, ry)
            live &= np.where(reef, wet, dry)
        kept.append((fx[live], fy[live], size[live]))
        wrapped = fx % 1.0
        mine = live & (np.floor(wrapped * tiles_x) == x) & (np.floor(fy * tiles_y) == y)
        if f.plane is not None:
            mine &= (fx >= 0.0) & (fx < 1.0)
        if not mine.any():
            continue
        lat, lon = f.frame.lonlat_at(wrapped[mine], fy[mine])
        names = map_symbols.KINDS
        for index, la, lo in zip(np.flatnonzero(mine), np.atleast_1d(lat), np.atleast_1d(lon)):
            name = names[kind[index]]
            variant = int(u[index, 2] * map_symbols.variants(name))
            record = {
                "id": map_symbols.symbol_id(name, variant, int(snow[index]) if name in ("mountain", "peak") else 0),
                "x": round(float(wrapped[index]), 7), "y": round(float(fy[index]), 7),
                "lat": round(float(la), 5), "lon": round(float(lo), 5),
                "s": round(float(size[index] / across), 7), "l": k,
            }
            if name in map_symbols.TURNED:
                record["r"] = round(float(turn[index]), 1)
            elif u[index, 4] < 0.5:
                record["m"] = 1
            out.append(record)
    out.sort(key=lambda row: (row["y"], row["x"]))
    return out


# ---------------------------------------------------------------------------
# A saved world's tiles
# ---------------------------------------------------------------------------

def revision(world_dir: str) -> str:
    from .freshness import input_stamp
    from .render_cache import app_revision
    records = input_stamp(world_dir, DEPENDENCIES)
    return hashlib.sha256(json.dumps((VERSION, map_symbols.VERSION, app_revision(), records))
                          .encode()).hexdigest()[:24]


def _fields_for(world_dir: str, stamp: str) -> SymbolFields:
    key = (os.path.realpath(world_dir), stamp)
    with _LOCK:
        if key in _SOURCES:
            _SOURCES.move_to_end(key)
            return _SOURCES[key]
        from .field_source import WorldFieldSource
        built = SymbolFields(WorldFieldSource(world_dir))
        _SOURCES[key] = built
        while len(_SOURCES) > 2:
            _SOURCES.popitem(last=False)
        return built


def capability(world_dir: str) -> Dict:
    """What the browser needs to ask for and draw a world's symbols."""
    from .field_source import WorldFieldSource
    from .presentation import load_presentation
    style = load_presentation(world_dir)["map_style"]
    frame = WorldFieldSource(world_dir).frame
    return {"revision": revision(world_dir), "base_tiles": list(base_tiles(frame)),
            "lattice": LATTICE, "max_level": MAX_LEVEL, "cap": CAP,
            "set": map_symbols.set_for_style(style), "map_style": style,
            "shown_by_default": style in map_symbols.SHOWN_BY_DEFAULT}


def _trim(folder: Path) -> None:
    files = []
    for path in folder.glob("*.json"):
        try:
            files.append((path.stat(), path))
        except FileNotFoundError:
            continue
    files.sort(key=lambda row: row[0].st_mtime_ns)
    total = sum(stat.st_size for stat, _path in files)
    for stat, path in files:
        if total <= CACHE_BYTES:
            break
        if stat.st_mtime < time.time() - 60:
            total -= stat.st_size
            path.unlink(missing_ok=True)


def symbol_tile(world_dir: str, level: int, x: int, y: int, *,
                expected_revision: Optional[str] = None) -> Path:
    """The kept placement of one tile of a saved world, placed if new.

    Nothing of the world is written: the tile goes in its derived cache."""
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_LEVEL:
        raise ValueError(f"symbol level must be an integer from 0 to {MAX_LEVEL}")
    stamp = revision(world_dir)
    if expected_revision and expected_revision != stamp:
        raise OSError("The world changed; ask for its map symbols again.")
    tiles = Path(world_dir) / ".map-tiles"
    folder = tiles / "symbols"
    if tiles.is_symlink() or folder.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    path = folder / f"{stamp}-{level}-{x}-{y}.json"
    if path.is_symlink():
        raise OSError("The tile cache must be inside the saved world.")
    if path.exists():
        return path
    fields = _fields_for(world_dir, stamp)
    check_tile(fields.frame, level, x, y)
    symbols = place_tile(fields, level, x, y)
    if revision(world_dir) != stamp:
        raise OSError("The world changed while its symbols were placed.")
    folder.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"revision": stamp, "level": level, "x": x, "y": y,
                       "symbols": symbols}, separators=(",", ":")).encode()
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as output:
        temporary = Path(output.name)
        output.write(body)
    try:
        replace_file(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    with _LOCK:
        _trim(folder)
    return path
