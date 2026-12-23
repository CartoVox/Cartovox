"""A game-engine terrain pack: a saved world's, a continent's or a region's
ground in the files Unity, Unreal Engine and Godot import.

The pack is one zip:

* ``heightmap.r16``: the heights as raw 16-bit little-endian samples on a
  square grid of an engine's own size (Unity 513 to 4097, Unreal 505 to
  4033, Godot 1024 to 4096), resampled bilinearly from the open map's own
  grid, lowest black and highest white, with ``heightmap_16bit.png`` beside
  it (the same samples as a PNG, north up). Unreal can take it as tiles with
  shared edges, ``heightmap_x0_y0.r16`` and on (``tiles``).
* ``splatmap.png``: four ground layers as RGBA (rock, grass, sand, snow),
  their weights summing to 255 in every pixel, from the ground's slope, its
  biomes, canopy, snow, ice and coast; and each layer alone as a greyscale
  weightmap (``weight_rock.png`` …) for Unreal's paint layers.
* ``water_mask.png`` (sea, lakes and river channels white) and
  ``tree_density.png`` (canopy, 0 to 255).
* ``rivers.json``: each river as a spline of points in the heightmap's own
  pixels, source first, with its width in metres and pixels at each point.
* ``settlements.csv``: the towns and cities in the same pixels.
* ``terrain.json`` and ``README.md``: the scale (metres a pixel, the heights
  black and white stand for), the import steps for the engine, and what the
  detail is: everything finer than the step the map was simulated at is
  drawn or interpolated, not simulated.

Every file reads from what the map already saved: nothing is generated.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

#: Each engine's square heightmap sizes (samples a side), smallest first,
#: and the size offered first.
ENGINES: Dict[str, Dict[str, Any]] = {
    "unity": {"label": "Unity", "sizes": (513, 1025, 2049, 4097), "default": 2049},
    "unreal": {"label": "Unreal Engine", "sizes": (505, 1009, 2017, 4033), "default": 2017},
    "godot": {"label": "Godot (Terrain3D)", "sizes": (1024, 2048, 4096), "default": 2048},
}
DEFAULT_ENGINE = "unity"
#: Tiles a side an Unreal heightmap may be cut into, sharing their edges.
TILE_CHOICES = (1, 2, 4)
#: The splatmap's layers, in its R, G, B and A channels.
LAYERS = ("rock", "grass", "sand", "snow")

#: Slope (rise over run) where bare rock starts to show, and where it is all
#: rock: about 24 and 42 degrees.
ROCK_FROM_SLOPE = 0.45
ROCK_FULL_SLOPE = 0.9
#: Snow lying this deep (water equivalent, mm) covers the ground whole.
SNOW_FULL_MM = 150.0
#: Land this low beside the sea is beach sand.
BEACH_HEIGHT_M = 4.0
#: Pixels round the sea a beach reaches.
BEACH_PIXELS = 2
#: Biome ids by name are read from world/biomes.py; each of these is
#: a share of a layer.
BIOME_LAYERS = {
    "ice_cap": ("snow", 1.0), "polar_desert": ("rock", 0.5), "alpine": ("rock", 0.45),
    "hot_desert": ("sand", 1.0), "cold_desert": ("sand", 0.8), "sand_dunes": ("sand", 1.0),
    "salt_pan": ("sand", 1.0), "semi_arid": ("sand", 0.4), "built_ground": ("rock", 1.0),
}
#: The rivers kept in rivers.json, largest first: a continent's or region's
#: reach graph holds every stream.
MAX_RIVERS = 4000
#: Reaches carrying less than this (m3/s) are left out of a continent's or
#: region's splines.
MIN_REACH_DISCHARGE_M3S = 0.5
#: Settlement classes written to settlements.csv.
SETTLEMENT_CLASSES = ("capital", "city", "town", "village", "hamlet", "castle")


@dataclass
class Ground:
    """The open map's ground on its own grid: what a pack is made from.

    Rivers' and places' ``col``/``row`` are positions on that grid, a cell's
    centre at whole numbers (column 0 is the west edge's centre)."""
    name: str
    scope: str
    elevation: np.ndarray
    land: np.ndarray
    cell_m: float
    biome_id: Optional[np.ndarray] = None
    canopy: Optional[np.ndarray] = None
    snow_mm: Optional[np.ndarray] = None
    ice: Optional[np.ndarray] = None
    water: Optional[np.ndarray] = None
    #: The lakes alone (``water`` holds the river cells too), where known:
    #: Explore in 3D draws the rivers as lines from ``rivers`` instead.
    lake: Optional[np.ndarray] = None
    #: The latitude of each row (the World map's sheet, whose cells narrow
    #: toward the poles), or None on an equal-area plane.
    row_lat: Optional[np.ndarray] = None
    rivers: List[Dict[str, Any]] = field(default_factory=list)
    places: List[Dict[str, Any]] = field(default_factory=list)
    #: What the detail is: the simulated cell (m) and plain sentences.
    simulated_m: Optional[float] = None
    detail_notes: List[str] = field(default_factory=list)
    frame: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Where each output pixel reads the ground
# ---------------------------------------------------------------------------

class Placement:
    """The source grid laid on a square of ``size`` samples, its longer side
    corner to corner, centred, at one scale both ways: sample ``(x, y)``
    reads the source at column ``x * step - ox`` and row ``y * step - oy``."""

    def __init__(self, width: int, height: int, size: int):
        self.width, self.height, self.size = int(width), int(height), int(size)
        self.step = max(self.width - 1, self.height - 1, 1) / (self.size - 1)
        self.ox = ((self.size - 1) * self.step - (self.width - 1)) / 2.0
        self.oy = ((self.size - 1) * self.step - (self.height - 1)) / 2.0

    def to_pixels(self, col, row):
        """Source column and row as the square's pixels (x right, y down)."""
        return ((np.asarray(col, dtype=float) + self.ox) / self.step,
                (np.asarray(row, dtype=float) + self.oy) / self.step)

    def occupied(self) -> Dict[str, float]:
        """The rectangle of the square the map covers, in pixels."""
        x0, y0 = self.to_pixels(0.0, 0.0)
        x1, y1 = self.to_pixels(self.width - 1.0, self.height - 1.0)
        return {"x0": round(float(x0), 3), "y0": round(float(y0), 3),
                "x1": round(float(x1), 3), "y1": round(float(y1), 3)}

    def _axis(self, n_src: int, offset: float):
        pos = np.arange(self.size) * self.step - offset
        inside = (pos >= -1e-6) & (pos <= n_src - 1 + 1e-6)
        clipped = np.clip(pos, 0.0, n_src - 1.0)
        low = np.minimum(np.floor(clipped).astype(np.intp), max(n_src - 2, 0))
        t = (clipped - low).astype(np.float32) if n_src > 1 else np.zeros(self.size, np.float32)
        high = np.minimum(low + 1, n_src - 1)
        nearest = np.rint(clipped).astype(np.intp)
        return low, high, t, nearest, inside

    def axes(self):
        if not hasattr(self, "_axes"):
            self._axes = (self._axis(self.height, self.oy), self._axis(self.width, self.ox))
        return self._axes

    def inside(self) -> np.ndarray:
        (_r0, _r1, _tr, _rn, rows), (_c0, _c1, _tc, _cn, cols) = self.axes()
        return rows[:, None] & cols[None, :]

    def bilinear(self, values: np.ndarray) -> np.ndarray:
        """``values`` read between the source cells' centres (float32)."""
        (r0, r1, tr, _rn, _ri), (c0, c1, tc, _cn, _ci) = self.axes()
        source = np.asarray(values, dtype=np.float32)
        top = source[np.ix_(r0, c0)] * (1.0 - tc) + source[np.ix_(r0, c1)] * tc
        bottom = source[np.ix_(r1, c0)] * (1.0 - tc) + source[np.ix_(r1, c1)] * tc
        return top * (1.0 - tr)[:, None] + bottom * tr[:, None]

    def nearest(self, values: np.ndarray) -> np.ndarray:
        """``values`` of the nearest source cell (classes and masks)."""
        (_r0, _r1, _tr, rn, _ri), (_c0, _c1, _tc, cn, _ci) = self.axes()
        return np.asarray(values)[np.ix_(rn, cn)]


# ---------------------------------------------------------------------------
# The pictures
# ---------------------------------------------------------------------------

def heights(ground: Ground, placement: Placement):
    """The heights on the square, the outside at the lowest point, and the
    16-bit levels with their scale (world/heightmap.py ``heightmap_levels``)."""
    from .heightmap import heightmap_levels
    elevation = np.asarray(ground.elevation, dtype=np.float32)
    finite = np.isfinite(elevation)
    low = float(elevation[finite].min()) if finite.any() else 0.0
    out = placement.bilinear(np.where(finite, elevation, low))
    out = np.where(placement.inside(), out, low).astype(np.float32)
    levels, scale = heightmap_levels(out, 16)
    return out, levels.astype(np.uint16), scale


def raw16(levels: np.ndarray, *, south_first: bool = False) -> bytes:
    """16-bit little-endian samples row by row, north row first (or south
    first, as Unity's importer lays them)."""
    rows = levels[::-1] if south_first else levels
    return np.ascontiguousarray(rows, dtype="<u2").tobytes()


def _png(array: np.ndarray, mode: Optional[str] = None) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(array), mode).save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def png16(levels: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(levels, dtype=np.uint16)).save(buffer, format="PNG")
    return buffer.getvalue()


def _smoothstep(low: float, high: float, values: np.ndarray) -> np.ndarray:
    t = np.clip((values - low) / (high - low), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def slope(height: np.ndarray, metres_per_px: float,
          row_lat: Optional[np.ndarray] = None) -> np.ndarray:
    """Rise over run on the square, the World map's columns narrowed by the
    cosine of their latitude."""
    dy, dx = np.gradient(height.astype(np.float32))
    dy = dy / metres_per_px
    if row_lat is None:
        dx = dx / metres_per_px
    else:
        squeeze = np.maximum(np.cos(np.radians(row_lat)), 0.05).astype(np.float32)
        dx = dx / (metres_per_px * squeeze[:, None])
    return np.hypot(dx, dy)


def _near(mask: np.ndarray, pixels: int) -> np.ndarray:
    """Pixels within ``pixels`` (eight ways) of the mask."""
    out = mask.copy()
    for _ in range(pixels):
        grown = out.copy()
        grown[1:, :] |= out[:-1, :]
        grown[:-1, :] |= out[1:, :]
        grown[:, 1:] |= out[:, :-1]
        grown[:, :-1] |= out[:, 1:]
        out = grown
    return out


def layer_shares(ground: Ground, placement: Placement, height: np.ndarray,
                 metres_per_px: float, row_lat: Optional[np.ndarray] = None) -> np.ndarray:
    """Each pixel's share of rock, grass, sand and snow (summing to one), as
    ``(4, size, size)`` float32."""
    from .biomes import BIOME_INDEX
    inside = placement.inside()
    land = placement.nearest(ground.land).astype(bool) & inside
    size = placement.size
    snow = np.zeros((size, size), np.float32)
    rock = _smoothstep(ROCK_FROM_SLOPE, ROCK_FULL_SLOPE, slope(height, metres_per_px, row_lat))
    sand = np.zeros((size, size), np.float32)
    if ground.snow_mm is not None:
        snow = np.clip(placement.bilinear(np.nan_to_num(ground.snow_mm)) / SNOW_FULL_MM, 0.0, 1.0)
    if ground.ice is not None:
        snow = np.maximum(snow, placement.nearest(ground.ice).astype(np.float32))
    if ground.biome_id is not None:
        biome = placement.nearest(ground.biome_id)
        for name, (layer, share) in BIOME_LAYERS.items():
            where = biome == BIOME_INDEX.get(name, -999)
            if not where.any():
                continue
            target = {"snow": snow, "rock": rock, "sand": sand}[layer]
            target[where] = np.maximum(target[where], share)
    sea = ~land
    beach = land & (height < BEACH_HEIGHT_M) & _near(sea, BEACH_PIXELS)
    sand = np.where(beach, 1.0, sand)
    snow = np.where(land, snow, 0.0)
    rock = np.where(land, rock, 0.0)
    # Under water and outside the map: sea-floor sand.
    sand = np.where(land, sand, 1.0)
    w_snow = snow
    w_rock = (1.0 - w_snow) * rock
    w_sand = (1.0 - w_snow - w_rock) * sand
    w_grass = np.clip(1.0 - w_snow - w_rock - w_sand, 0.0, 1.0)
    return np.stack([w_rock, w_grass, w_sand, w_snow]).astype(np.float32)


def quantise(shares: np.ndarray) -> np.ndarray:
    """Shares summing to one as uint8 weights summing to exactly 255: each
    floored, and the few left over given to the largest remainders."""
    scaled = np.clip(shares, 0.0, None) * 255.0
    total = scaled.sum(axis=0, keepdims=True)
    scaled = np.where(total > 0, scaled * (255.0 / np.maximum(total, 1e-9)), 0.0)
    scaled[1] = np.where(total[0] > 0, scaled[1], 255.0)
    floor = np.floor(scaled)
    left = (255 - floor.sum(axis=0)).astype(np.int16)
    order = np.argsort(-(scaled - floor), axis=0, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(rank, order, np.arange(shares.shape[0])[:, None, None]
                      * np.ones_like(order), axis=0)
    floor += (rank < left[None]).astype(floor.dtype)
    return floor.astype(np.uint8)


# ---------------------------------------------------------------------------
# Rivers and places
# ---------------------------------------------------------------------------

def river_splines(ground: Ground, placement: Placement, metres_per_px: float) -> List[Dict[str, Any]]:
    """Each river's points in the square's pixels, source first, with its
    width at each point (world/city_site.py ``river_width_m``)."""
    from .city_site import river_width_m
    out = []
    rivers = sorted(ground.rivers, key=lambda r: -float(r.get("discharge_m3s") or 0.0))
    for river in rivers[:MAX_RIVERS]:
        cols = np.asarray(river["cols"], dtype=float)
        rows = np.asarray(river["rows"], dtype=float)
        if cols.size < 2:
            continue
        x, y = placement.to_pixels(cols, rows)
        flows = np.asarray(river.get("discharge") if river.get("discharge") is not None
                           else np.full(cols.size, float(river.get("discharge_m3s") or 0.0)),
                           dtype=float)
        widths = [river_width_m(q) for q in flows.tolist()]
        out.append({
            "id": river["id"], "name": river.get("name"),
            "discharge_m3s": round(float(river.get("discharge_m3s") or flows.max()), 2),
            "points": [[round(a, 2), round(b, 2)] for a, b in zip(x.tolist(), y.tolist())],
            "width_m": [round(w, 1) for w in widths],
            "width_px": [round(w / metres_per_px, 3) for w in widths],
        })
    return out


def settlement_rows(ground: Ground, placement: Placement, height: np.ndarray) -> List[Dict[str, Any]]:
    rows = []
    size = placement.size
    for place in ground.places:
        if place.get("class") not in SETTLEMENT_CLASSES:
            continue
        # The sheet ends at the middle of its outer cells; a town in the
        # outer half of one stands on the sheet's edge.
        col, row = (min(max(at, 0.0), n - 1.0) if -0.5 <= at <= n - 0.5 else at
                    for at, n in ((place["col"], placement.width), (place["row"], placement.height)))
        x, y = (round(float(at), 6) for at in placement.to_pixels(col, row))
        if not (0.0 <= x <= size - 1 and 0.0 <= y <= size - 1):
            continue
        rows.append({
            "id": place["id"], "name": place["name"], "class": place["class"],
            "x_px": round(x, 2), "y_px": round(y, 2),
            "height_m": round(float(height[int(round(y)), int(round(x))]), 1),
            "population": place.get("population") if place.get("population") is not None else "",
        })
    return rows


def _csv(rows: Sequence[Mapping[str, Any]]) -> bytes:
    buffer = io.StringIO()
    names = ("id", "name", "class", "x_px", "y_px", "height_m", "population")
    writer = csv.DictWriter(buffer, fieldnames=names, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key, "") for key in names})
    return buffer.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# The pack
# ---------------------------------------------------------------------------

def choose(engine: Any, size: Any, tiles: Any = 1) -> tuple:
    """The engine, size and tiles asked for, checked."""
    from .ui_text import Text
    engine = str(engine or DEFAULT_ENGINE).lower()
    if engine not in ENGINES:
        raise ValueError(Text("A game engine pack is for Unity, Unreal Engine or Godot."))
    sizes = ENGINES[engine]["sizes"]
    try:
        size = int(size or ENGINES[engine]["default"])
        tiles = int(tiles or 1)
    except (TypeError, ValueError):
        raise ValueError(Text("That heightmap size is not one this engine imports.")) from None
    if size not in sizes:
        raise ValueError(Text("That heightmap size is not one this engine imports."))
    if tiles not in TILE_CHOICES or (tiles > 1 and engine != "unreal"):
        raise ValueError(Text("Only an Unreal Engine heightmap is cut into tiles."))
    return engine, size, tiles


def tile_windows(size: int, tiles: int) -> List[tuple]:
    """``(x, y, r0, r1, c0, c1)`` of each tile, neighbours sharing an edge
    row or column, as Unreal's tiled import reads them."""
    side = (size - 1) // tiles
    return [(x, y, y * side, y * side + side + 1, x * side, x * side + side + 1)
            for y in range(tiles) for x in range(tiles)]


def build(ground: Ground, engine: Any = DEFAULT_ENGINE, size: Any = None,
          tiles: Any = 1) -> Dict[str, Any]:
    """The pack's files (name to bytes) and its ``terrain.json`` facts."""
    engine, size, tiles = choose(engine, size, tiles)
    h, w = ground.elevation.shape
    placement = Placement(w, h, size)
    height, levels, scale = heights(ground, placement)
    metres_per_px = float(ground.cell_m) * placement.step
    row_lat = None
    if ground.row_lat is not None:
        rows = np.clip(np.arange(size) * placement.step - placement.oy, 0, h - 1)
        row_lat = np.interp(rows, np.arange(h), np.asarray(ground.row_lat, dtype=float))
    files: Dict[str, bytes] = {}
    files["heightmap.r16"] = raw16(levels, south_first=engine == "unity")
    files["heightmap_16bit.png"] = png16(levels)
    if tiles > 1:
        for x, y, r0, r1, c0, c1 in tile_windows(size, tiles):
            files[f"tiles/heightmap_x{x}_y{y}.r16"] = raw16(levels[r0:r1, c0:c1])
            files[f"tiles/heightmap_x{x}_y{y}.png"] = png16(levels[r0:r1, c0:c1])
    weights = quantise(layer_shares(ground, placement, height, metres_per_px, row_lat))
    files["splatmap.png"] = _png(np.moveaxis(weights, 0, -1), "RGBA")
    for index, name in enumerate(LAYERS):
        files[f"weight_{name}.png"] = _png(weights[index], "L")
    inside = placement.inside()
    land = placement.nearest(ground.land).astype(bool) & inside
    water = ~land
    if ground.water is not None:
        water |= placement.nearest(ground.water).astype(bool)
    files["water_mask.png"] = _png(np.where(water, 255, 0).astype(np.uint8), "L")
    canopy = (np.clip(placement.bilinear(np.nan_to_num(ground.canopy)), 0.0, 1.0)
              if ground.canopy is not None else np.zeros((size, size), np.float32))
    files["tree_density.png"] = _png(np.where(land, np.rint(canopy * 255.0), 0).astype(np.uint8), "L")
    rivers = river_splines(ground, placement, metres_per_px)
    places = settlement_rows(ground, placement, height)
    facts = {
        "name": ground.name, "scope": ground.scope, "engine": engine,
        "engine_label": ENGINES[engine]["label"], "size": size, "tiles": tiles,
        "metres_per_pixel": round(metres_per_px, 4),
        "extent_m": round(metres_per_px * (size - 1), 1),
        "low_m": round(scale["low_m"], 2), "high_m": round(scale["high_m"], 2),
        "metres_per_step": scale["metres_per_step"], "sea_level_grey": scale["sea_level_grey"],
        "source_cells": [int(w), int(h)], "source_cell_m": round(float(ground.cell_m), 3),
        "simulated_cell_m": (round(float(ground.simulated_m), 3)
                             if ground.simulated_m is not None else None),
        "occupied_px": placement.occupied(),
        "raw": {"bits": 16, "byte_order": "little-endian",
                "first_row": "south" if engine == "unity" else "north"},
        "layers": {"R": "rock", "G": "grass", "B": "sand", "A": "snow"},
        "frame": ground.frame, "rivers": len(rivers), "settlements": len(places),
        "detail": ground.detail_notes,
    }
    files["rivers.json"] = json.dumps({"pixel_space": "heightmap_16bit.png: x right from the west "
                                       "edge, y down from the north edge, a sample at each whole "
                                       "number", "size": size, "rivers": rivers},
                                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    files["settlements.csv"] = _csv(places)
    files["terrain.json"] = json.dumps(facts, indent=2, ensure_ascii=False).encode("utf-8")
    files["README.md"] = readme(facts).encode("utf-8")
    return {"files": files, "facts": facts}


def zip_bytes(pack: Mapping[str, Any]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in pack["files"].items():
            archive.writestr(name, body)
    return buffer.getvalue()


def _km(metres: float) -> str:
    if metres >= 999_500.0:
        # Three figures of "7,732 km" would be written 7.73e+03.
        return f"{metres / 1000.0:,.0f} km"
    return f"{metres / 1000.0:,.3g} km" if metres >= 1000.0 else f"{metres:,.3g} m"


def readme(facts: Mapping[str, Any]) -> str:
    """The pack's README: scale, import steps for its engine, and what its
    detail is."""
    size, mpp = facts["size"], facts["metres_per_pixel"]
    low, high = facts["low_m"], facts["high_m"]
    span = high - low
    scope = {"world": "the World map", "continent": "a continent map",
             "region": "a region map", "disc": "a disc world's map"}[facts["scope"]]
    lines = [
        f"# {facts['name'] or 'CartoVox'}: game engine terrain pack ({facts['engine_label']})",
        "",
        f"Exported by CartoVox from {scope}. The heightmap is {size} x {size} samples,",
        f"{mpp:,.4g} m apart ({_km(facts['extent_m'])} a side). Black is {low:,.1f} m and white",
        f"{high:,.1f} m, so the height range is {span:,.1f} m and each of the 65,536 grey",
        f"steps is {facts['metres_per_step']:.4g} m; sea level is grey {facts['sea_level_grey']}.",
        "",
        "The map fills the square from pixel "
        f"({facts['occupied_px']['x0']:g}, {facts['occupied_px']['y0']:g}) to "
        f"({facts['occupied_px']['x1']:g}, {facts['occupied_px']['y1']:g}); "
        "any border beyond it is the lowest ground.",
        "",
        "## Files",
        "",
        "- `heightmap.r16`: 16-bit little-endian RAW, "
        + ("south row first (as Unity lays it)." if facts["raw"]["first_row"] == "south"
           else "north row first."),
        "- `heightmap_16bit.png`: the same heights as a 16-bit PNG, north up.",
        "- `splatmap.png`: RGBA layer weights, R rock, G grass and forest floor, B sand, A snow;",
        "  the four add up to 255 in every pixel. `weight_<layer>.png` holds each alone.",
        "- `water_mask.png`: sea, lakes and river channels white.",
        "- `tree_density.png`: forest canopy, 0 (none) to 255 (closed).",
        "- `rivers.json`: each river as a spline, source first, in the heightmap's pixels",
        "  (x right from the west edge, y down from the north edge), with its width at each",
        "  point in metres and in pixels.",
        "- `settlements.csv`: every city, town, village and castle in the same pixels, with",
        "  its class and height.",
        "- `terrain.json`: every number in this file, for scripts.",
    ]
    if facts["tiles"] > 1:
        lines.append(f"- `tiles/heightmap_x<col>_y<row>`: the heightmap cut into "
                     f"{facts['tiles']} x {facts['tiles']} tiles sharing their edges.")
    lines += ["", "## Importing", ""]
    if facts["engine"] == "unity":
        lines += [
            "1. Create a Terrain and open its Terrain Settings.",
            f"2. Set Heightmap Resolution to {size}, then Import Raw: Depth 16 bit,",
            f"   Byte Order Windows, Resolution {size} x {size}. Leave Flip Vertically off",
            "   (the file is written south row first, so north lands at +Z); if north and",
            "   south come out swapped, tick it.",
            f"3. Terrain Size: width and length {facts['extent_m']:,.1f}, height {span:,.1f}.",
            f"   Move the terrain to Y = {low:,.1f} so sea level sits at Y = 0.",
            "4. Paint layers from `splatmap.png` with a script or the Terrain Tools package",
            "   (its image's bottom row is the terrain's south edge, as Unity reads textures).",
            "",
            "A river point (x, y) lies at X = x * "
            f"{mpp:,.4g}, Z = ({size - 1} - y) * {mpp:,.4g} on the terrain.",
        ]
    elif facts["engine"] == "unreal":
        zscale = span / 512.0 * 100.0
        lines += [
            "1. Landscape mode, Manage > Import from File: choose `heightmap.r16` (or "
            "`heightmap_16bit.png`).",
            f"2. Scale X and Y: {mpp * 100.0:,.4g} (centimetres a sample). Scale Z: {zscale:,.4g}",
            f"   (the {span:,.1f} m range over Unreal's 512 m at Z scale 100).",
            f"3. Location Z: {(low + high) / 2.0 * 100.0:,.1f} cm, so sea level sits at Z = 0.",
            "4. Add paint layers rock, grass, sand and snow and import each from its",
            "   `weight_<layer>.png`.",
        ]
        if facts["tiles"] > 1:
            lines += ["5. For World Partition, import the tiles folder as a tiled heightmap: the "
                      "`_x0_y0` names are Unreal's."]
        lines += ["", f"A river point (x, y) lies at X = x * {mpp * 100.0:,.4g} cm, "
                      f"Y = y * {mpp * 100.0:,.4g} cm from the landscape's corner."]
    else:
        lines += [
            "1. With Terrain3D, open the Importer and choose `heightmap.r16`.",
            f"2. R16 size {size} x {size}, R16 range {low:,.1f} to {high:,.1f} (metres).",
            f"3. Vertex spacing {mpp:,.4g} (metres a sample).",
            "4. Use `splatmap.png` or the weightmaps for the texture layers.",
            "",
            f"A river point (x, y) lies at X = x * {mpp:,.4g}, Z = y * {mpp:,.4g}.",
        ]
    lines += ["", "## What the detail is", ""]
    lines += [f"- {note}" for note in facts["detail"]]
    lines += [
        "- Samples finer than the map's own grid "
        f"({_km(facts['source_cell_m'])} a cell, {facts['source_cells'][0]} x "
        f"{facts['source_cells'][1]}) are read between its cells; they add no relief.",
        "  For erosion and detail at game scale, run the heightmap through an erosion tool.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The three maps' ground
# ---------------------------------------------------------------------------

def _summary(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    return read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}


def _world_places(summary: Mapping[str, Any], to_cell) -> List[Dict[str, Any]]:
    """The world's cradles, centres and towns, each at ``to_cell(row)``."""
    from .continent_places import SETTLEMENT_GROUPS
    names = (summary.get("names") or {}).get("cities") or {}
    out = []
    for group, prefix, kind in SETTLEMENT_GROUPS:
        for index, row in enumerate(summary.get(group) or [], 1):
            if not isinstance(row, Mapping) or row.get("row") is None:
                continue
            place_id = f"{prefix}{index}"
            name = names.get(place_id) or row.get("name")
            at = to_cell(row)
            if not name or at is None:
                continue
            out.append({"id": place_id, "name": str(name), "class": kind,
                        "col": at[0], "row": at[1], "population": row.get("population")})
    return out


def world_ground(world_dir: str) -> Ground:
    """The World map's ground: its saved grid, equirectangular; a disc
    world's own map, whose front it is on a disc of two faces."""
    from .disc_worlds import disc_of, saved_level
    disc = disc_of(world_dir)
    if disc is not None and disc.get("region"):
        return region_ground(world_dir, str(disc["region"]), saved_level(world_dir))
    from .hydrology_export import saved_river_records
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        from .ui_text import Text
        raise FileNotFoundError(Text("This world has no saved terrain to export"))
    names = ("elevation", "land", "biome_id", "canopy", "snowpack_mm", "ice_thickness_m",
             "lake", "is_river", "discharge_mean_m3s")
    with np.load(data_path, allow_pickle=False) as data:
        fields = {name: np.asarray(data[name]) for name in names if name in data.files}
    elevation = np.asarray(fields["elevation"], dtype=np.float32)
    land = np.asarray(fields.get("land", elevation > 0), dtype=bool)
    thickness = fields.get("ice_thickness_m")
    ice = None
    if thickness is not None and np.any(thickness > 0.0):
        from .ice_sheets import ice_surface
        elevation = np.asarray(ice_surface(elevation, land, thickness), dtype=np.float32)
        ice = land & (np.asarray(thickness) > 0.0)
    h, w = elevation.shape
    summary = _summary(world_dir)
    radius = float((summary.get("planet") or {}).get("radius_km") or 6371.0)
    cell_m = 2.0 * math.pi * radius * 1000.0 / w
    water = None
    if "lake" in fields or "is_river" in fields:
        water = np.zeros_like(land)
        for name in ("lake", "is_river"):
            if name in fields:
                water |= np.asarray(fields[name], dtype=bool)
    discharge = fields.get("discharge_mean_m3s")
    rivers = []
    from .manifest import read_json
    records = saved_river_records(read_json(os.path.join(world_dir, "hydrology_graph.json"), {}))
    river_names = (summary.get("names") or {}).get("rivers") or {}
    for index, river in enumerate((records or ([], []))[0], 1):
        path = np.asarray(river["path"], dtype=np.int64)
        path = path[(path >= 0) & (path < h * w)]
        if path.size < 2:
            continue
        rows, cols = np.divmod(path, w)
        flow = (np.asarray(discharge, dtype=float).reshape(-1)[path]
                if discharge is not None else np.zeros(path.size))
        # A river over the date line leaves the sheet at one edge and comes
        # back at the other: one spline for each part, not one that runs the
        # whole way across the world to join them.
        breaks = np.flatnonzero(np.abs(np.diff(cols)) > w / 2) + 1
        for part, run in enumerate(np.split(np.arange(path.size), breaks), 1):
            if run.size < 2:
                continue
            rivers.append({"id": f"R{index}" + (f"-{part}" if part > 1 else ""),
                           "name": river_names.get(f"R{index}"),
                           "cols": cols[run].tolist(), "rows": rows[run].tolist(),
                           "discharge": flow[run].tolist(), "discharge_m3s": float(flow.max())})

    def at(row):
        return (float(row.get("site_col", row["col"])), float(row.get("site_row", row["row"])))

    return Ground(
        name=str((summary.get("names") or {}).get("world") or ""), scope="world",
        elevation=elevation, land=land, cell_m=cell_m,
        biome_id=fields.get("biome_id"), canopy=fields.get("canopy"),
        snow_mm=fields.get("snowpack_mm"), ice=ice, water=water,
        row_lat=90.0 - (np.arange(h) + 0.5) * 180.0 / h,
        rivers=rivers, places=_world_places(summary, at), simulated_m=cell_m,
        detail_notes=[
            f"The world is simulated on cells {_km(cell_m)} wide at the equator, "
            "equirectangular: east-west distances shrink toward the poles, so the sheet is "
            "stretched there. A continent or region map gives a true-scale, finer pack."],
        frame={"projection": "equirectangular", "radius_km": radius})


def _reach_rivers(path: str, frame, discharge_floor: float = MIN_REACH_DISCHARGE_M3S
                  ) -> List[Dict[str, Any]]:
    """A continent's or region's reach graph (world/continent_hydrology
    ``reach_graph``) as rivers on ``frame``'s cells, each reach eased as the
    map draws it (world/continent_views.py ``_eased``)."""
    from .continent_views import _eased
    if not path or not os.path.isfile(path):
        return []
    names = ("points_km", "reach_start", "reach_count", "reach_discharge_m3s")
    with np.load(path, allow_pickle=False) as data:
        if not all(name in data.files for name in names):
            return []
        arrays = {name: np.asarray(data[name]) for name in names}
    points = _eased(arrays["points_km"].astype(float), arrays["reach_start"], arrays["reach_count"])
    cols = (points[:, 0] - frame.x_min_km) / frame.cell_km - 0.5
    rows = (frame.y_max_km - points[:, 1]) / frame.cell_km - 0.5
    out = []
    for index, (start, count, flow) in enumerate(zip(
            arrays["reach_start"].tolist(), arrays["reach_count"].tolist(),
            arrays["reach_discharge_m3s"].tolist())):
        if count < 2 or float(flow) < discharge_floor:
            continue
        span = slice(start, start + count)
        out.append({"id": f"reach-{index}", "cols": cols[span].tolist(),
                    "rows": rows[span].tolist(), "discharge_m3s": float(flow)})
    return out


def _name_continent_rivers(rivers: List[Dict[str, Any]],
                           features: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Give each continent reach the name the map letters on that water.

    The World pack reads ``names.rivers`` (``R1`` …). A continent map names
    its own rivers and tributaries in the catalogue (world/continent_gazetteer.py),
    along each feature's path. A reach takes the name of the named water
    whose path shares the most of its cells."""
    named = []
    for feature in features or ():
        if feature.get("kind") not in ("river", "tributary"):
            continue
        label = feature.get("name")
        name = label.get("name") if isinstance(label, Mapping) else label
        path = feature.get("path") or []
        if not name or len(path) < 2:
            continue
        cells = {(int(round(float(point[0]))), int(round(float(point[1]))))
                 for point in path if isinstance(point, (list, tuple)) and len(point) >= 2}
        if cells:
            named.append((cells, str(name)))
    if not named:
        return rivers
    nearby: Dict[tuple, List[str]] = {}
    for cells, name in named:
        for row, col in cells:
            for d_row in (-1, 0, 1):
                for d_col in (-1, 0, 1):
                    nearby.setdefault((row + d_row, col + d_col), []).append(name)
    for river in rivers:
        votes: Dict[str, int] = {}
        for col, row in zip(river.get("cols") or [], river.get("rows") or []):
            for name in nearby.get((int(round(float(row))), int(round(float(col)))), ()):
                votes[name] = votes.get(name, 0) + 1
        if votes:
            river["name"] = max(votes, key=votes.get)
    return rivers


def _densify_path(path: Sequence[Sequence[float]]) -> List[List[float]]:
    """Fill a projected course so neighbouring cells of a fine frame meet."""
    if len(path) < 2:
        return [list(point) for point in path]
    out = [[float(path[0][0]), float(path[0][1])]]
    for start, end in zip(path, path[1:]):
        steps = max(abs(float(end[0]) - float(start[0])),
                    abs(float(end[1]) - float(start[1])), 1.0)
        count = max(1, int(math.ceil(steps)))
        for step in range(1, count + 1):
            share = step / count
            out.append([float(start[0]) + (float(end[0]) - float(start[0])) * share,
                        float(start[1]) + (float(end[1]) - float(start[1])) * share])
    return out


_FLOW_OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
#: Reach ends that stop a named course: the sea, a lake, dry land, the
#: frame's edge, a closed sink (world/continent_hydrology.py ``REACH_ENDS``).
_COURSE_ENDS = {1, 2, 3, 4, 5}


def _feature_label(feature: Mapping[str, Any]) -> Optional[str]:
    label = feature.get("name")
    name = label.get("name") if isinstance(label, Mapping) else label
    return str(name) if name else None


def _snap_river_cell(river: Optional[np.ndarray], row: float, col: float
                     ) -> Optional[Tuple[int, int]]:
    """The named cell, or the nearest river cell within three steps."""
    if river is None:
        return int(round(float(row))), int(round(float(col)))
    height, width = river.shape
    start_row, start_col = int(round(float(row))), int(round(float(col)))
    if not (0 <= start_row < height and 0 <= start_col < width):
        return None
    if river[start_row, start_col]:
        return start_row, start_col
    for radius in range(1, 4):
        for d_row in range(-radius, radius + 1):
            for d_col in range(-radius, radius + 1):
                near_row, near_col = start_row + d_row, start_col + d_col
                if (0 <= near_row < height and 0 <= near_col < width
                        and river[near_row, near_col]):
                    return near_row, near_col
    return None


def _river_receivers(river: np.ndarray, flow: Optional[np.ndarray],
                     discharge: Optional[np.ndarray], lake: Optional[np.ndarray]
                     ) -> np.ndarray:
    """Where each river cell's water goes, as a flat index, or -1."""
    height, width = river.shape
    receiver = np.full(height * width, -1, dtype=np.int64)
    river_flat = np.asarray(river, dtype=bool).ravel()
    lake_flat = None if lake is None else np.asarray(lake, dtype=bool).ravel()
    flow_flat = None if flow is None else np.asarray(flow, dtype=np.int64).ravel()
    discharge_flat = None if discharge is None else np.asarray(discharge, dtype=float).ravel()
    rows, cols = np.nonzero(river)
    for row, col in zip(rows.tolist(), cols.tolist()):
        here = row * width + col
        nxt = -1
        if flow_flat is not None:
            code = int(flow_flat[here])
            if 0 <= code < len(_FLOW_OFFSETS):
                next_row = row + _FLOW_OFFSETS[code][0]
                next_col = col + _FLOW_OFFSETS[code][1]
                if 0 <= next_row < height and 0 <= next_col < width:
                    nxt = next_row * width + next_col
        elif discharge_flat is not None:
            best = None
            here_q = float(discharge_flat[here])
            for d_row, d_col in _FLOW_OFFSETS:
                next_row, next_col = row + d_row, col + d_col
                if not (0 <= next_row < height and 0 <= next_col < width):
                    continue
                there = next_row * width + next_col
                wet = river_flat[there] or (lake_flat is not None and lake_flat[there])
                if not wet:
                    continue
                flow_q = float(discharge_flat[there])
                if flow_q > here_q and (best is None or flow_q > best[0]):
                    best = (flow_q, there)
            if best is not None:
                nxt = best[1]
        receiver[here] = nxt
    return receiver


def _reaches_from_fields(fields: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Reaches traced on the heightmap's river mask, when no reach file is
    at hand: each from a head or a junction down to the next junction, the
    sea or a lake."""
    river = fields.get("is_river")
    if river is None:
        return []
    river = np.asarray(river, dtype=bool)
    height, width = river.shape
    lake = fields.get("lake")
    discharge = fields.get("discharge_mean_m3s")
    flow = fields.get("flow_direction")
    lake_mask = None if lake is None else np.asarray(lake, dtype=bool)
    discharge_grid = (np.zeros(river.shape, dtype=float) if discharge is None
                      else np.asarray(discharge, dtype=float))
    if flow is None and discharge is None:
        return _reaches_from_mask_chains(river)
    receiver = _river_receivers(river, None if flow is None else np.asarray(flow),
                                None if discharge is None else discharge_grid, lake_mask)
    river_flat = river.ravel()
    lake_flat = None if lake_mask is None else lake_mask.ravel()
    cells = np.flatnonzero(river_flat)
    targets = receiver[cells]
    feeding = cells[(targets >= 0) & river_flat[np.maximum(targets, 0)]]
    upstream = np.bincount(receiver[feeding], minlength=river.size)
    starts = cells[upstream[cells] != 1]
    starts_set = set(starts.tolist())
    reaches: List[Dict[str, Any]] = []
    first_cells: List[int] = []
    last_cells: List[int] = []
    along: Dict[int, int] = {}
    visited = np.zeros(river.size, dtype=bool)
    for start in starts.tolist():
        path = [start]
        cursor = start
        end = 0
        while True:
            visited[cursor] = True
            nxt = int(receiver[cursor])
            if nxt < 0:
                end = 4
                break
            if lake_flat is not None and lake_flat[nxt]:
                end = 2
                break
            if not river_flat[nxt]:
                end = 1
                break
            if upstream[nxt] != 1:
                path.append(nxt)
                end = 0
                break
            if visited[nxt]:
                end = 5
                break
            path.append(nxt)
            cursor = nxt
        cells_rc = [divmod(cell, width) for cell in path]
        own = path[:-1] if end == 0 and len(path) > 1 else path
        flow_q = float(discharge_grid.ravel()[own[-1]]) if own else 0.0
        reaches.append({
            "index": len(reaches),
            "cells": [(int(r), int(c)) for r, c in cells_rc],
            "discharge_m3s": flow_q,
            "downstream": -1,
            "end": end,
        })
        first_cells.append(path[0])
        last_cells.append(path[-1])
        for cell in path[1:]:
            along.setdefault(cell, len(first_cells) - 1)
    by_first = {cell: index for index, cell in enumerate(first_cells)}
    for index, (last, reach) in enumerate(zip(last_cells, reaches)):
        if reach["end"] == 0:
            reach["downstream"] = by_first.get(last, -1)
    return reaches


def _reaches_from_mask_chains(river: np.ndarray) -> List[Dict[str, Any]]:
    """Unbranched river chains, when the mask has no flow to tell the way."""
    height, width = river.shape
    neighbours: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    rows, cols = np.nonzero(river)
    for row, col in zip(rows.tolist(), cols.tolist()):
        near = []
        for d_row in (-1, 0, 1):
            for d_col in (-1, 0, 1):
                if d_row == 0 and d_col == 0:
                    continue
                next_row, next_col = row + d_row, col + d_col
                if (0 <= next_row < height and 0 <= next_col < width
                        and river[next_row, next_col]):
                    near.append((next_row, next_col))
        neighbours[(row, col)] = near
    junctions = {cell for cell, near in neighbours.items() if len(near) != 2}
    heads = [cell for cell, near in neighbours.items() if len(near) <= 1]
    seen = set()
    reaches: List[Dict[str, Any]] = []

    def walk(start: Tuple[int, int], first: Tuple[int, int]) -> List[Tuple[int, int]]:
        path = [start, first]
        seen.add(start)
        seen.add(first)
        previous, cursor = start, first
        while cursor not in junctions:
            nxt = [cell for cell in neighbours[cursor] if cell != previous]
            if len(nxt) != 1:
                break
            previous, cursor = cursor, nxt[0]
            path.append(cursor)
            seen.add(cursor)
            if cursor in junctions:
                break
        return path

    for head in heads:
        for first in neighbours[head]:
            if first in seen and head in seen:
                continue
            path = walk(head, first)
            reaches.append({"index": len(reaches), "cells": path, "discharge_m3s": 0.0,
                            "downstream": -1, "end": 4})
    for junction in junctions:
        for first in neighbours[junction]:
            if first in seen:
                continue
            path = walk(junction, first)
            reaches.append({"index": len(reaches), "cells": path, "discharge_m3s": 0.0,
                            "downstream": -1, "end": 4})
    return reaches


def _reaches_from_file(path: str, frame) -> List[Dict[str, Any]]:
    """The saved reach graph, with each reach's cells on ``frame``."""
    names = ("points_km", "reach_start", "reach_count", "reach_discharge_m3s",
             "reach_downstream", "reach_end")
    if not path or not os.path.isfile(path):
        return []
    with np.load(path, allow_pickle=False) as data:
        if not all(name in data.files for name in names[:4]):
            return []
        arrays = {name: np.asarray(data[name]) for name in names if name in data.files}
    points = arrays["points_km"].astype(float)
    cols = (points[:, 0] - frame.x_min_km) / frame.cell_km - 0.5
    rows = (frame.y_max_km - points[:, 1]) / frame.cell_km - 0.5
    downstream = arrays.get("reach_downstream")
    ends = arrays.get("reach_end")
    reaches = []
    for index, (start, count, flow) in enumerate(zip(
            arrays["reach_start"].tolist(), arrays["reach_count"].tolist(),
            arrays["reach_discharge_m3s"].tolist())):
        span = slice(int(start), int(start) + int(count))
        cells = [(int(round(float(row))), int(round(float(col))))
                 for row, col in zip(rows[span].tolist(), cols[span].tolist())]
        reaches.append({
            "index": index,
            "cells": cells,
            "discharge_m3s": float(flow),
            "downstream": int(downstream[index]) if downstream is not None else -1,
            "end": int(ends[index]) if ends is not None else 0,
        })
    if downstream is None:
        _link_reaches_by_cells(reaches)
    return reaches


def _link_reaches_by_cells(reaches: List[Dict[str, Any]]) -> None:
    """Join reaches whose last cell is another reach's first, when the file
    kept no downstream links."""
    by_first: Dict[Tuple[int, int], int] = {}
    for reach in reaches:
        if reach["cells"]:
            by_first.setdefault(reach["cells"][0], reach["index"])
    for reach in reaches:
        if reach["downstream"] >= 0 or not reach["cells"]:
            continue
        nxt = by_first.get(reach["cells"][-1], -1)
        if nxt != reach["index"]:
            reach["downstream"] = nxt
            if nxt >= 0:
                reach["end"] = 0


def _reach_index_at(reaches: Sequence[Mapping[str, Any]], row: int, col: int
                    ) -> Optional[int]:
    """The reach a labelled cell lies on: the one carrying the most water
    when several meet there."""
    found = [reach for reach in reaches if (row, col) in set(reach["cells"])]
    if not found:
        best = None
        for reach in reaches:
            for cell_row, cell_col in reach["cells"]:
                dist = max(abs(cell_row - row), abs(cell_col - col))
                if dist <= 3 and (best is None or dist < best[0]
                                  or (dist == best[0]
                                      and reach["discharge_m3s"] > best[1]["discharge_m3s"])):
                    best = (dist, reach)
        return None if best is None else int(best[1]["index"])
    return int(max(found, key=lambda reach: reach["discharge_m3s"])["index"])


def _feeders_of(reaches: Sequence[Mapping[str, Any]]) -> Dict[int, List[int]]:
    feeders: Dict[int, List[int]] = {int(reach["index"]): [] for reach in reaches}
    for reach in reaches:
        nxt = int(reach["downstream"])
        if nxt in feeders:
            feeders[nxt].append(int(reach["index"]))
    return feeders


def _main_feeder(index: int, feeders: Mapping[int, Sequence[int]],
                 by_index: Mapping[int, Mapping[str, Any]],
                 blocked: Optional[set] = None) -> Optional[int]:
    """The upstream reach that carries the most water into ``index``."""
    choices = [feeder for feeder in feeders.get(index, ())
               if blocked is None or feeder not in blocked]
    if not choices:
        return None
    return max(choices, key=lambda feeder: float(by_index[feeder]["discharge_m3s"]))


def _course_reaches(home: int, by_index: Mapping[int, Mapping[str, Any]],
                    feeders: Mapping[int, Sequence[int]],
                    stop_homes: Mapping[int, str], name: str) -> List[int]:
    """The labelled reach, downstream until another named river or the sea
    or a lake, and upstream along the main stem only."""
    claimed = [home]
    seen = {home}
    current = home
    while True:
        reach = by_index[current]
        nxt = int(reach["downstream"])
        if nxt < 0 or nxt not in by_index or nxt in seen:
            break
        other = stop_homes.get(nxt)
        if other and other != name:
            break
        # A tributary joining a larger river ends where that river takes over.
        main = _main_feeder(nxt, feeders, by_index)
        if main is not None and main != current:
            holder = stop_homes.get(nxt) or stop_homes.get(main)
            if holder and holder != name:
                break
        claimed.append(nxt)
        seen.add(nxt)
        current = nxt
        if int(by_index[current]["end"]) in _COURSE_ENDS:
            break
    current = home
    while True:
        feeder = _main_feeder(current, feeders, by_index)
        if feeder is None or feeder in seen:
            break
        other = stop_homes.get(feeder)
        if other and other != name:
            break
        claimed.append(feeder)
        seen.add(feeder)
        current = feeder
    return claimed


def _earth_river_labels(record: Mapping[str, Any], frame, fields: Mapping[str, Any]
                        ) -> List[Tuple[str, int, int]]:
    """Earth-map river names and the heightmap cell each is lettered on."""
    labels = []
    source = record.get("frame") or {}
    source_h = int(source.get("height") or frame.h)
    source_w = int(source.get("width") or frame.w)
    river = fields.get("is_river")
    river_mask = None if river is None else np.asarray(river, dtype=bool)
    for feature in record.get("earth_features") or ():
        if feature.get("kind") != "river":
            continue
        name = _feature_label(feature)
        if not name:
            continue
        cell = feature.get("cell")
        if not (isinstance(cell, (list, tuple)) and len(cell) >= 2):
            at = feature.get("at")
            if isinstance(at, (list, tuple)) and len(at) >= 2:
                cell = [float(at[1]) * source_h - 0.5, float(at[0]) * source_w - 0.5]
            else:
                continue
        row, col = _on_heightmap(float(cell[0]), float(cell[1]), source_h, source_w, frame)
        snapped = _snap_river_cell(river_mask, row, col)
        if snapped is None:
            continue
        labels.append((name, snapped[0], snapped[1]))
    return labels


def _region_reaches(frame, fields: Mapping[str, Any], reaches_file: Optional[str]
                    ) -> List[Dict[str, Any]]:
    if reaches_file:
        loaded = _reaches_from_file(reaches_file, frame)
        if loaded:
            if all(reach["discharge_m3s"] == 0.0 for reach in loaded):
                discharge = fields.get("discharge_mean_m3s")
                if discharge is not None:
                    grid = np.asarray(discharge, dtype=float)
                    height, width = grid.shape
                    for reach in loaded:
                        values = [float(grid[row, col]) for row, col in reach["cells"]
                                  if 0 <= row < height and 0 <= col < width]
                        if values:
                            reach["discharge_m3s"] = max(values)
            return loaded
    return _reaches_from_fields(fields)


def _path_of_reaches(reaches: Sequence[Mapping[str, Any]], indices: Sequence[int]
                     ) -> List[List[float]]:
    path = []
    seen = set()
    by_index = {int(reach["index"]): reach for reach in reaches}
    for index in indices:
        for row, col in by_index[index]["cells"]:
            if (row, col) in seen:
                continue
            seen.add((row, col))
            path.append([float(row), float(col)])
    return path if len(path) >= 2 else path + path


#: The World course is drawn on the World grid and projected onto the finer
#: region cells, so it can sit a few cells off the region's own channel.
_WORLD_COURSE_SNAP = 8


def _snap_course_reach(row: float, col: float, buckets: Mapping[Tuple[int, int], Sequence[int]],
                       by_index: Mapping[int, Mapping[str, Any]], radius: int
                       ) -> Optional[int]:
    """The reach nearest a projected World-course cell."""
    found = []
    centre_row, centre_col = int(round(float(row))), int(round(float(col)))
    for d_row in range(-radius, radius + 1):
        for d_col in range(-radius, radius + 1):
            for index in buckets.get((centre_row + d_row, centre_col + d_col), ()):
                dist = max(abs(centre_row + d_row - float(row)),
                           abs(centre_col + d_col - float(col)))
                found.append((dist, -float(by_index[index]["discharge_m3s"]), int(index)))
    if not found:
        return None
    found.sort()
    return found[0][2]


def _main_stem(root: int, by_index: Mapping[int, Mapping[str, Any]],
               feeders: Mapping[int, Sequence[int]]) -> List[int]:
    """``root``, upstream along the reach that carries the most water, and
    downstream to the sea or a lake."""
    upstream = []
    current = root
    seen = {root}
    while True:
        feeder = _main_feeder(current, feeders, by_index)
        if feeder is None or feeder in seen:
            break
        upstream.append(feeder)
        seen.add(feeder)
        current = feeder
    chain = list(reversed(upstream)) + [root]
    current = root
    while True:
        nxt = int(by_index[current]["downstream"])
        if nxt < 0 or nxt not in by_index or nxt in seen:
            break
        chain.append(nxt)
        seen.add(nxt)
        current = nxt
        if int(by_index[current]["end"]) in _COURSE_ENDS:
            break
    return chain


def _world_course_names(reaches: Sequence[Mapping[str, Any]],
                        features: Sequence[Mapping[str, Any]]) -> Dict[int, str]:
    """Reaches the World map's named course covers. That course decides."""
    by_index = {int(reach["index"]): reach for reach in reaches}
    feeders = _feeders_of(reaches)
    buckets: Dict[Tuple[int, int], List[int]] = {}
    for reach in reaches:
        for cell in reach["cells"]:
            buckets.setdefault(cell, []).append(int(reach["index"]))
    named: Dict[int, str] = {}
    for feature in features:
        name = _feature_label(feature)
        path = feature.get("path") or []
        if not name or len(path) < 2:
            continue
        votes: Dict[int, int] = {}
        for point in path:
            if not (isinstance(point, (list, tuple)) and len(point) >= 2):
                continue
            index = _snap_course_reach(float(point[0]), float(point[1]), buckets,
                                       by_index, _WORLD_COURSE_SNAP)
            if index is not None:
                votes[index] = votes.get(index, 0) + 1
        seeds = {index for index, count in votes.items() if count >= 2}
        if not seeds:
            continue
        root = max(seeds, key=lambda index: float(by_index[index]["discharge_m3s"]))
        stem = _main_stem(root, by_index, feeders)
        on_stem = [index for index in stem if index in seeds]
        if not on_stem:
            continue
        kept = stem[stem.index(on_stem[0]):stem.index(on_stem[-1]) + 1]
        for index in kept:
            named[index] = name
    return named


def _names_along_courses(reaches: Sequence[Mapping[str, Any]],
                         labels: Sequence[Tuple[str, int, int]],
                         world_features: Sequence[Mapping[str, Any]]
                         ) -> Dict[int, str]:
    """Each reach's name from the labelled courses, then the World course."""
    by_index = {int(reach["index"]): reach for reach in reaches}
    feeders = _feeders_of(reaches)
    homes: Dict[int, str] = {}
    homes_of_name: Dict[str, List[int]] = {}
    for name, row, col in labels:
        index = _reach_index_at(reaches, row, col)
        if index is None:
            continue
        homes[index] = name
        homes_of_name.setdefault(name, []).append(index)
    names: Dict[int, str] = {}
    for name, indexes in homes_of_name.items():
        claimed = []
        for home in indexes:
            claimed.extend(_course_reaches(home, by_index, feeders, homes, name))
        for index in claimed:
            names.setdefault(index, name)
    names.update(_world_course_names(reaches, world_features))
    return names


def _river_reach_index(river: Mapping[str, Any],
                       reaches: Sequence[Mapping[str, Any]]) -> Optional[int]:
    ident = str(river.get("id") or "")
    if ident.startswith("reach-"):
        try:
            index = int(ident.split("-", 1)[1])
        except ValueError:
            index = -1
        if any(int(reach["index"]) == index for reach in reaches):
            return index
    cells = {(int(round(float(row))), int(round(float(col))))
             for col, row in zip(river.get("cols") or [], river.get("rows") or [])}
    if not cells:
        return None
    best = None
    for reach in reaches:
        hit = len(cells & set(reach["cells"]))
        if hit and (best is None or hit > best[0]):
            best = (hit, int(reach["index"]))
    return None if best is None else best[1]


def _name_region_rivers(rivers: List[Dict[str, Any]], world_dir: str,
                        record: Mapping[str, Any], frame, fields: Mapping[str, Any],
                        reaches_file: Optional[str] = None) -> List[Dict[str, Any]]:
    """Name each region reach along its own course, as the map letters it."""
    reaches = _region_reaches(frame, fields, reaches_file)
    if not reaches:
        return rivers
    labels = _earth_river_labels(record, frame, fields)
    world_features: List[Dict[str, Any]] = []
    try:
        world_features = _world_rivers_on_region(world_dir, frame)
    except (LookupError, ValueError, OSError, KeyError):
        world_features = []
    names = _names_along_courses(reaches, labels, world_features)
    for river in rivers:
        index = _river_reach_index(river, reaches)
        if index is not None and index in names:
            river["name"] = names[index]
    return rivers


def _on_heightmap(row: float, col: float, source_h: int, source_w: int, frame
                  ) -> Tuple[float, float]:
    """A cell of another frame of the same map, on the heightmap's cells."""
    fraction_y = (float(row) + 0.5) / max(int(source_h), 1)
    fraction_x = (float(col) + 0.5) / max(int(source_w), 1)
    return fraction_y * frame.h - 0.5, fraction_x * frame.w - 0.5


def _world_rivers_on_region(world_dir: str, frame) -> List[Dict[str, Any]]:
    """Named World-map rivers whose courses cross this region, on its cells."""
    from .hydrology_export import saved_named_rivers
    from .manifest import read_json
    from .river_courses import course_stretches, numbered_courses
    from .world_labels import current_names
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return []
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = current_names(world_dir, summary)
    river_names = names.get("rivers") or {}
    if not river_names:
        return []
    with np.load(data_path, allow_pickle=False) as data:
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool) if "land" in data.files else None
    hydro = saved_named_rivers(world_dir, land)
    if hydro is None:
        return []
    order = (names.get("feature_order") or {}).get("rivers")
    features = []
    for number, course in numbered_courses(hydro, order):
        name = river_names.get(f"R{number}")
        if not name:
            continue
        for stretch in course_stretches(hydro, course):
            cells = np.asarray(stretch, dtype=np.int64).reshape(-1)
            cells = cells[(cells >= 0) & (cells < height * width)]
            if cells.size < 2:
                continue
            rows, cols = np.divmod(cells, width)
            lat = 90.0 - (rows.astype(float) + 0.5) * 180.0 / height
            lon = -180.0 + (cols.astype(float) + 0.5) * 360.0 / width
            xs, ys = frame.forward_km(lat, lon)
            path = []
            run = []
            for x, y in zip(np.asarray(xs, dtype=float).tolist(),
                            np.asarray(ys, dtype=float).tolist()):
                if not (math.isfinite(x) and math.isfinite(y)):
                    if len(run) >= 2:
                        path.extend(_densify_path(run))
                    run = []
                    continue
                col = (x - frame.x_min_km) / frame.cell_km - 0.5
                row = (frame.y_max_km - y) / frame.cell_km - 0.5
                if -1.0 <= row <= frame.h and -1.0 <= col <= frame.w:
                    run.append([row, col])
                else:
                    if len(run) >= 2:
                        path.extend(_densify_path(run))
                    run = []
            if len(run) >= 2:
                path.extend(_densify_path(run))
            if len(path) >= 2:
                features.append({"kind": "river", "name": str(name), "path": path})
    return features


def _region_river_features(world_dir: str, record: Mapping[str, Any], frame,
                           fields: Mapping[str, Any],
                           reaches_file: Optional[str] = None) -> List[Dict[str, Any]]:
    """The river names a region map letters, each along its own course."""
    features: List[Dict[str, Any]] = []
    reaches = _region_reaches(frame, fields, reaches_file)
    labels = _earth_river_labels(record, frame, fields)
    world_features: List[Dict[str, Any]] = []
    try:
        world_features = _world_rivers_on_region(world_dir, frame)
    except (LookupError, ValueError, OSError, KeyError):
        world_features = []
    names = _names_along_courses(reaches, labels, world_features) if reaches else {}
    by_name: Dict[str, List[int]] = {}
    for index, name in names.items():
        by_name.setdefault(name, []).append(index)
    for name, indexes in by_name.items():
        path = _path_of_reaches(reaches, indexes)
        if len(path) >= 2:
            features.append({"kind": "river", "name": name, "path": path})
    for feature in world_features:
        name = _feature_label(feature)
        if name and name not in by_name:
            features.append(feature)
    return features


def _frame_facts(frame) -> Dict[str, Any]:
    from .flat_closer import sheet_facts
    flat = sheet_facts(frame)
    if flat is not None:
        # A flat world's closer map: a window of its sheet, no projection.
        return {**flat, "projection": "Flat sheet (no projection)"}
    return {"projection": "Lambert azimuthal equal-area", "lat0": round(float(frame.lat0), 6),
            "lon0": round(float(frame.lon0), 6), "radius_km": float(frame.radius_km)}


def _water(fields: Mapping[str, np.ndarray]) -> Optional[np.ndarray]:
    present = [np.asarray(fields[name], dtype=bool) for name in ("lake", "is_river") if name in fields]
    return np.logical_or.reduce(present) if present else None


SURFACE_NAMES = ("elevation", "land", "biome_id", "canopy", "snowpack_mm", "land_ice",
                 "lake", "is_river")


def continent_ground(world_dir: str, number: int) -> Ground:
    """A continent map's ground: its Standard cells on its own plane, as its
    heightmap (world/continent_views.py ``continent_heightmap``)."""
    from .continent_generation import reaches_path
    from .continent_gazetteer import catalogue
    from .continent_views import arrays, revision, _record
    from .continents import _find, analyse, map_frame, world_cell_km
    record = _record(world_dir, number)
    analysis = analyse(world_dir)
    continent = _find(analysis, number)
    frame = map_frame(world_dir, number, record=record).frame
    fields = arrays(world_dir, number, SURFACE_NAMES, revision(world_dir, number, record))
    places = []
    try:
        cat = catalogue(world_dir, number)
    except (LookupError, ValueError, OSError):
        cat = {"places": []}
    for place in cat.get("places") or []:
        col, row = place["at"][0] * frame.w - 0.5, place["at"][1] * frame.h - 0.5
        places.append({"id": place["id"], "name": place["name"], "class": place["class"],
                       "col": col, "row": row,
                       "population": (place.get("city") or {}).get("people")})
    world_m = float(world_cell_km(analysis["grid"])) * 1000.0
    cell_m = float(frame.cell_km) * 1000.0
    return Ground(
        name=str(continent.get("name") or ""), scope="continent",
        elevation=np.asarray(fields["elevation"], dtype=np.float32),
        land=np.asarray(fields["land"], dtype=bool), cell_m=cell_m,
        biome_id=fields.get("biome_id"), canopy=fields.get("canopy"),
        snow_mm=fields.get("snowpack_mm"), ice=fields.get("land_ice"), water=_water(fields),
        lake=fields.get("lake"),
        rivers=_name_continent_rivers(
            _reach_rivers(reaches_path(world_dir, number), frame),
            cat.get("features") or []),
        places=places, simulated_m=world_m,
        detail_notes=[
            f"The world is simulated on cells about {_km(world_m)} wide. This continent's "
            f"ground is drawn finer, {_km(cell_m)} a cell, shaped to match the world's cells; "
            "its rivers are routed and its climate measured on that ground. Relief finer than "
            "the world's cells is drawn, not simulated."],
        frame=_frame_facts(frame))


def _held(ground: np.ndarray, row: float, col: float) -> bool:
    r, c = int(round(row)), int(round(col))
    return 0 <= r < ground.shape[0] and 0 <= c < ground.shape[1] and bool(ground[r, c])


def _rivers_inside(rivers: List[Dict[str, Any]], ground: np.ndarray) -> List[Dict[str, Any]]:
    """The parts of ``rivers`` that lie on ``ground``."""
    out = []
    for river in rivers:
        held = np.array([_held(ground, row, col) for row, col in zip(river["rows"], river["cols"])])
        if held.all():
            out.append(river)
            continue
        runs = np.split(np.arange(held.size), np.flatnonzero(np.diff(held)) + 1)
        for part, run in enumerate((run for run in runs if held[run[0]] and run.size > 1), 1):
            out.append({**river, "id": f"{river['id']}-{part}",
                        "cols": [river["cols"][i] for i in run], "rows": [river["rows"][i] for i in run]})
    return out


def region_ground(world_dir: str, rid: str, level: str) -> Ground:
    """A region map's ground: the finest step its heightmap is drawn from
    (world/region_views.py ``region_heightmap``)."""
    from .region_generation import level_fields, reaches_path
    from .region_views import HEIGHTMAP_MAX_CELLS, _plan
    plan, _record = _plan(world_dir, rid, level)
    steps = plan["steps"]
    sf = next((s for s in reversed(steps) if max(s.frame.w, s.frame.h) <= HEIGHTMAP_MAX_CELLS),
              steps[0])
    frame = sf.frame
    fields = level_fields(world_dir, rid, level, SURFACE_NAMES, step=sf.step, plan=plan)
    rivers = []
    reach_file = None
    for step in range(len(steps) - 1, -1, -1):
        path = reaches_path(world_dir, rid, level, step)
        if os.path.isfile(path):
            reach_file = path
            rivers = _reach_rivers(path, frame)
            break
    places = []
    record: Dict[str, Any] = {}
    try:
        from .region_peoples import read as read_peoples
        record = dict(read_peoples(world_dir, rid, level) or {})
        rows = record.get("places") or []
    except (LookupError, ValueError, OSError):
        rows = []
    name_fields = dict(fields)
    extra = [name for name in ("discharge_mean_m3s", "flow_direction") if name not in name_fields]
    if extra:
        try:
            name_fields.update(level_fields(world_dir, rid, level, extra, step=sf.step, plan=plan))
        except (LookupError, ValueError, OSError, KeyError):
            pass
    rivers = _name_region_rivers(rivers, world_dir, record, frame, name_fields, reach_file)
    for place in rows:
        x, y = frame.forward_km(np.array([place["lat"]]), np.array([place["lon"]]))
        places.append({"id": place["id"], "name": place["name"], "class": place["class"],
                       "col": float((x[0] - frame.x_min_km) / frame.cell_km - 0.5),
                       "row": float((frame.y_max_km - y[0]) / frame.cell_km - 0.5),
                       "population": place.get("population")})
    simulated = [s for s in steps if s.kind == "simulated"]
    simulated_m = (float(simulated[-1].frame.cell_km) * 1000.0 if simulated else None)
    cell_m = float(frame.cell_km) * 1000.0
    # A disc world's own map is a region map, but the disc is the world.
    from .disc_worlds import disc_for_region
    disc = disc_for_region(world_dir, rid)
    notes = []
    elevation = np.asarray(fields["elevation"], dtype=np.float32)
    land = np.asarray(fields["land"], dtype=bool)
    if disc is not None:
        # Past its rim lies only the ground of the globe it is simulated on.
        from .disc_worlds import lowered_past_rim, past_rim, plane_facts
        past = past_rim(frame, disc)
        elevation, land = lowered_past_rim(elevation, past), land & ~past
        for name in ("canopy", "snowpack_mm", "land_ice", "lake", "is_river"):
            if fields.get(name) is not None:
                fields[name] = np.where(past, 0, fields[name]).astype(np.asarray(fields[name]).dtype)
        rivers = _rivers_inside(rivers, ~past)
        places = [place for place in places if _held(~past, place["row"], place["col"])]
        notes.append(f"The disc is {float(disc['diameter_km']):,.6g} km across, its hub in the "
                     "middle of the map. Past the rim there is no ground: the heightmap is at its "
                     "lowest there and the water mask is white.")
    if simulated_m is not None and cell_m < simulated_m * 0.999:
        notes.append(
            f"{'Disc' if disc else 'Region'} detail finer than the simulated step is drawn, "
            f"not simulated: the climate and water are simulated on cells of "
            f"{_km(simulated_m)}, and this heightmap's {_km(cell_m)} cells are relief drawn "
            "to match them, with rivers and lakes carried down onto it. Nothing was eroded "
            "at that scale.")
    elif simulated_m is not None:
        notes.append(f"The {'disc' if disc else 'region'}'s ground, climate and water are "
                     f"simulated on cells of {_km(simulated_m)}, the cells this heightmap is "
                     "drawn from.")
    return Ground(
        name=str(plan["spec"].get("name") or ""), scope="disc" if disc else "region",
        elevation=elevation, land=land, cell_m=cell_m,
        biome_id=fields.get("biome_id"), canopy=fields.get("canopy"),
        snow_mm=fields.get("snowpack_mm"), ice=fields.get("land_ice"), water=_water(fields),
        lake=fields.get("lake"),
        rivers=rivers, places=places, simulated_m=simulated_m, detail_notes=notes,
        frame={**(_frame_facts(frame) if disc is None else
                  {key: value for key, value in plane_facts(disc, frame).items()
                   if key not in ("cell_m", "rim_deg")}), "detail": level})


def file_stem(name: str, fallback: str) -> str:
    import re
    import unicodedata
    plain = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or fallback


def write_pack(ground: Ground, directory: str, engine: Any = DEFAULT_ENGINE,
               size: Any = None, tiles: Any = 1) -> Dict[str, Any]:
    """The pack as a zip file in ``directory`` (removed by the caller once
    sent), with its download name."""
    import tempfile
    pack = build(ground, engine, size, tiles)
    os.makedirs(directory, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix=".engine-pack-", suffix=".zip", dir=directory)
    with os.fdopen(handle, "wb") as stream:
        stream.write(zip_bytes(pack))
    facts = pack["facts"]
    stem = file_stem(ground.name, ground.scope)
    return {"path": path, "facts": facts,
            "download_name": f"{stem}_{facts['engine']}_terrain_{facts['size']}.zip"}
