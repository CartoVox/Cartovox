"""Continent maps on screen: views, tiles, readings and overlays (C7-lite, C10).

A generated continent (world/continent_generation.py) keeps its fields in
tiles on its own Lambert azimuthal equal-area frame. This module draws them
for the World map's continent scope (web/continent-maps.js):

* **Views.** Relief, temperature and rainfall (the year or a season),
  Köppen, bedrock, rock types and plates, each drawn from the continent's
  own fine fields through its ``ContinentFieldSource``. Views whose inputs
  the tiles do not keep yet (biomes, natural colour and the rest) are not on
  offer; the layer browser greys them out.
* **Tiles.** A pyramid of 512-pixel tiles over the frame: level 0 holds the
  whole frame in one tile, each level doubles it, down to
  :data:`MAX_PIXELS_PER_CELL` pixels a fine cell. Every pixel is sampled from
  the fine fields between cell centres (bilinear for measures, nearest for
  classes), so deep zoom stays smooth; the coast is a vector traced from the
  same samples (:func:`render_geography`).
* **Readings.** One fine cell's height, climate, rock and Köppen class, with
  the world cell it lies in (:func:`read_cell`).
* **Overlays.** The world's rivers and realm borders in latitude and
  longitude, for the browser to project through the frame
  (:func:`overlays`); the places come from the lore map.

Nothing here writes to the world: tiles are kept in memory only.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

#: Bumped when a view's drawing changes, so browsers fetch tiles afresh.
VERSION = 1
TILE_SIZE = 512
#: The deepest level shows a fine cell this many pixels across.
MAX_PIXELS_PER_CELL = 16.0
SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: The continent's views, each with the tile fields it needs.
VIEWS: Dict[str, Dict[str, Any]] = {
    "relief": {"title": "Physical relief", "fields": ("elevation", "land")},
    "temperature": {"title": "Temperature", "fields": ("temp_annual", "elevation", "land"),
                    "seasonal": True},
    "precipitation": {"title": "Rainfall", "fields": ("precip_annual", "elevation", "land"),
                      "seasonal": True},
    "koppen": {"title": "Köppen climates", "fields": (
        "temp_annual", "temp_warmest", "temp_coldest", "precip_annual", "aridity",
        *(f"season_{s}_temperature" for s in SEASONS),
        *(f"season_{s}_precip_mm" for s in SEASONS), "elevation", "land")},
    "bedrock": {"title": "Bedrock", "fields": ("bedrock_id", "elevation", "land")},
    "rock_types": {"title": "Rock types", "fields": ("lithology_id", "elevation", "land")},
    "plates": {"title": "Tectonic plates", "fields": (
        "plate_id", "plate_boundary_distance_km", "elevation", "land")},
}

#: Which of the World map's catalogue views each continent view stands for.
#: A catalogue view not named here is not on continent maps yet.
CATALOG_VIEWS: Dict[str, Tuple[str, Optional[str]]] = {
    "relief": ("relief", None),
    "temperature": ("temperature", None),
    "seasonal_temperature": ("temperature", "midwinter"),
    "precipitation": ("precipitation", None),
    "seasonal_precipitation": ("precipitation", "midwinter"),
    "koppen": ("koppen", None),
    "bedrock": ("bedrock", None),
    "rock_types": ("rock_types", None),
    "tectonics": ("plates", None),
}

#: Whole-frame arrays kept between tiles, by bytes.
_ARRAY_BYTES = 640 * 1024 ** 2
#: Drawn tiles kept, by bytes of PNG and JSON.
_TILE_BYTES = 96 * 1024 ** 2
_LOCK = threading.RLock()
_ARRAYS: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_TILES: "OrderedDict[tuple, bytes]" = OrderedDict()


# ---------------------------------------------------------------------------
# The continent's fields, whole frame
# ---------------------------------------------------------------------------

def _record(world_dir: str, number: int) -> Dict[str, Any]:
    from .continents import continent_record
    record = continent_record(world_dir, number)
    if record.get("status") not in ("generated", "partial", "out_of_date"):
        raise FileNotFoundError("This continent's map has not been generated yet")
    return record


def revision(world_dir: str, number: int, record: Optional[Mapping[str, Any]] = None) -> str:
    """Changes whenever a tile, the world or the drawing rules change."""
    from .continent_generation import LEVEL
    record = record if record is not None else _record(world_dir, number)
    tiles = [(t.get("id"), t.get("digest"))
             for t in ((record.get("levels") or {}).get(LEVEL) or {}).get("tiles") or []]
    key = json.dumps([VERSION, (record.get("world") or {}).get("generation_digest"), tiles])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def _size(value) -> int:
    return int(value.nbytes) if isinstance(value, np.ndarray) else len(value)


def _remember(cache: OrderedDict, key, value, budget: int) -> None:
    """Keep ``value``, dropping the longest unused entries past ``budget``."""
    cache[key] = value
    cache.move_to_end(key)
    total = sum(_size(v) for v in cache.values())
    while total > budget and len(cache) > 1:
        _old, dropped = cache.popitem(last=False)
        total -= _size(dropped)


def arrays(world_dir: str, number: int, names: Iterable[str],
           rev: Optional[str] = None) -> Dict[str, np.ndarray]:
    """Whole-frame fields of a generated continent, read through its
    ``ContinentFieldSource`` and kept for the next tile."""
    from .field_source import ContinentFieldSource, WorldFieldSource
    world_dir = os.path.realpath(world_dir)
    rev = rev or revision(world_dir, number)
    names = list(dict.fromkeys(names))
    out: Dict[str, np.ndarray] = {}
    missing = []
    with _LOCK:
        for name in names:
            key = (world_dir, int(number), rev, name)
            if key in _ARRAYS:
                _ARRAYS.move_to_end(key)
                out[name] = _ARRAYS[key]
            else:
                missing.append(name)
    derived = [name for name in missing if name.startswith("_")]
    stored = [name for name in missing if not name.startswith("_")]
    if stored:
        source = ContinentFieldSource(WorldFieldSource(world_dir), number)
        loaded = source.fields(stored)
        for name in stored:
            if name in loaded.files:
                out[name] = np.asarray(loaded[name])
    for name in derived:
        out[name] = _derive(world_dir, number, rev, name)
    with _LOCK:
        for name in missing:
            if name in out:
                _remember(_ARRAYS, (world_dir, int(number), rev, name), out[name],
                          _ARRAY_BYTES)
    return out


def _frame(world_dir: str, number: int):
    from .continents import frame_continent
    return frame_continent(world_dir, number).frame


def _derive(world_dir: str, number: int, rev: str, name: str) -> np.ndarray:
    """Fields drawn from the stored ones: the coast's signed height, the
    hill shading and the Köppen classes."""
    if name == "_signed":
        base = arrays(world_dir, number, ("elevation", "land"), rev)
        return signed_height(base["elevation"], base["land"])
    if name == "_shade":
        signed = arrays(world_dir, number, ("_signed",), rev)["_signed"]
        return hill_shade(signed, _frame(world_dir, number).cell_km)
    if name == "_koppen":
        return koppen_classes(arrays(world_dir, number, VIEWS["koppen"]["fields"], rev),
                              _season_weights(world_dir))
    raise KeyError(name)


def signed_height(elevation: np.ndarray, land: np.ndarray) -> np.ndarray:
    """Height signed by the saved land: land at least half a metre above
    zero and sea half a metre below, so the coast traced at zero between
    cell centres agrees with the land every cell keeps."""
    elevation = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    return np.where(land, np.maximum(elevation, 0.5), np.minimum(elevation, -0.5)).astype(np.float32)


def hill_shade(height: np.ndarray, cell_km: float, *, exaggeration: float = 4.0) -> np.ndarray:
    """Light from the north-west on square ``cell_km`` cells, 0..1; the sea
    floor is shaded more softly than the land."""
    z = np.where(height > 0, height, height * 0.35).astype(np.float64)
    dy, dx = np.gradient(z, cell_km * 1000.0)
    dzdx, dzdy = dx * exaggeration, -dy * exaggeration
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    azimuth = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude = np.deg2rad(42.0)
    shade = (np.sin(altitude) * np.cos(slope)
             + np.cos(altitude) * np.sin(slope) * np.cos(azimuth - aspect))
    return np.clip(shade, 0.0, 1.0).astype(np.float32)


def _season_weights(world_dir: str) -> np.ndarray:
    from .field_source import WorldFieldSource
    from .koppen import season_weights_from
    return season_weights_from(WorldFieldSource(world_dir))


def koppen_classes(fields: Mapping[str, np.ndarray], weights) -> np.ndarray:
    """Köppen codes of the fine cells, by the world's own rules
    (``koppen.classify_arrays``) on the continent's fine climate. The tiles
    keep each season's rain as a rate already; land with no seasonal pattern
    reads the year's rain in every season."""
    from .koppen import classify_arrays
    land = np.asarray(fields["land"], dtype=bool)
    annual = np.maximum(np.asarray(fields["precip_annual"], dtype=float), 0.0)
    seasonal_t = np.stack([np.asarray(fields[f"season_{s}_temperature"], dtype=float)
                           for s in SEASONS])
    seasonal_p = np.stack([np.maximum(np.asarray(fields[f"season_{s}_precip_mm"], dtype=float), 0.0)
                           for s in SEASONS])
    flat = seasonal_p.max(axis=0) <= 0
    seasonal_p = np.where(flat[None], np.maximum(annual, 1e-6)[None], seasonal_p)
    return classify_arrays(
        land=land, temp_annual=fields["temp_annual"], temp_warmest=fields["temp_warmest"],
        temp_coldest=fields["temp_coldest"], precip_annual=annual,
        aridity=fields["aridity"], seasonal_temperature=seasonal_t,
        seasonal_precip_raw=seasonal_p, season_weights=weights)


# ---------------------------------------------------------------------------
# The tile pyramid
# ---------------------------------------------------------------------------

def pyramid(width: int, height: int) -> Dict[str, Any]:
    """Tile levels over a ``width`` x ``height`` cell frame: pixels per cell
    at level 0 (the whole frame in one tile) and the deepest level."""
    base = TILE_SIZE / float(max(width, height))
    deepest = max(0, int(math.ceil(math.log2(max(MAX_PIXELS_PER_CELL / base, 1.0)))))
    return {"tile_size": TILE_SIZE, "base_pixels_per_cell": base, "max_level": deepest}


def tile_window(width: int, height: int, level: int, x: int, y: int) -> Dict[str, float]:
    """A tile's place in cells: pixels per cell, and the cell-index position
    (centres at whole numbers) of its north-west pixel corner."""
    levels = pyramid(width, height)
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= levels["max_level"]:
        raise ValueError(f"tile level must be an integer from 0 to {levels['max_level']}")
    scale = levels["base_pixels_per_cell"] * 2 ** level
    columns = int(math.ceil(width * scale / TILE_SIZE))
    rows = int(math.ceil(height * scale / TILE_SIZE))
    if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the continent")
    return {"scale": scale, "x0": x * TILE_SIZE / scale - 0.5,
            "y0": y * TILE_SIZE / scale - 0.5, "columns": columns, "rows": rows}


def _pixel_cells(window: Mapping[str, float], halo: int = 0):
    step = 1.0 / window["scale"]
    offsets = (np.arange(-halo, TILE_SIZE + halo) + 0.5) * step
    return window["y0"] + offsets, window["x0"] + offsets


def sample(field: np.ndarray, rows: np.ndarray, cols: np.ndarray, *,
           nearest: bool = False) -> np.ndarray:
    """``field`` at fractional cell positions (centres at whole numbers,
    the grid of ``rows`` by ``cols``), edges clamped: the frame never wraps."""
    h, w = field.shape
    if nearest:
        r = np.clip(np.floor(rows + 0.5).astype(np.int64), 0, h - 1)
        c = np.clip(np.floor(cols + 0.5).astype(np.int64), 0, w - 1)
        return field[r[:, None], c[None, :]]
    r = np.clip(rows, 0, h - 1)
    c = np.clip(cols, 0, w - 1)
    r0 = np.minimum(np.floor(r).astype(np.int64), h - 2 if h > 1 else 0)
    c0 = np.minimum(np.floor(c).astype(np.int64), w - 2 if w > 1 else 0)
    r1 = np.minimum(r0 + 1, h - 1)
    c1 = np.minimum(c0 + 1, w - 1)
    fr = (r - r0)[:, None].astype(np.float32)
    fc = (c - c0)[None, :].astype(np.float32)
    f = np.asarray(field, dtype=np.float32)
    top = f[r0[:, None], c0[None, :]] * (1 - fc) + f[r0[:, None], c1[None, :]] * fc
    bottom = f[r1[:, None], c0[None, :]] * (1 - fc) + f[r1[:, None], c1[None, :]] * fc
    return top * (1 - fr) + bottom * fr


#: Tile pixels per fine cell from which class edges are drawn smooth.
SMOOTH_CLASSES_FROM = 3.0


def sample_classes(field: np.ndarray, rows: np.ndarray, cols: np.ndarray,
                   scale: float) -> np.ndarray:
    """Classes at fractional cell positions. Zoomed in past
    :data:`SMOOTH_CLASSES_FROM` pixels a cell, each pixel takes the class
    whose share, interpolated between cell centres, is largest there, so a
    class edge is a curve rather than a staircase of cells; a cell's centre
    keeps its own class."""
    nearest = sample(field, rows, cols, nearest=True)
    if scale < SMOOTH_CLASSES_FROM:
        return nearest
    h, w = field.shape
    r0 = max(int(np.floor(rows.min())) - 1, 0)
    r1 = min(int(np.ceil(rows.max())) + 2, h)
    c0 = max(int(np.floor(cols.min())) - 1, 0)
    c1 = min(int(np.ceil(cols.max())) + 2, w)
    part = field[r0:r1, c0:c1]
    best = np.full(nearest.shape, -1.0, dtype=np.float32)
    out = nearest.copy()
    for value in np.unique(part):
        weight = sample((part == value).astype(np.float32), rows - r0, cols - c0)
        wins = weight > best
        out[wins] = value
        best = np.where(wins, weight, best)
    return out


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

#: The sea under a non-relief view: quiet, shaded by its floor.
SEA_RGB = np.array((214, 224, 230), dtype=np.float32)


def _hex(colour: str) -> Tuple[int, int, int]:
    colour = colour.lstrip("#")
    return tuple(int(colour[i:i + 2], 16) for i in (0, 2, 4))


def _cmap(name: str, values: np.ndarray, low: float, high: float) -> np.ndarray:
    from matplotlib import colormaps
    t = np.clip((values - low) / (high - low), 0.0, 1.0)
    return colormaps[name](t)[..., :3].astype(np.float32) * 255.0


def _rain_rgb(values: np.ndarray) -> np.ndarray:
    from .render import (PRECIPITATION_BOUNDS_MM, PRECIPITATION_COLORS,
                         PRECIPITATION_OVER_COLOR)
    table = np.array([_hex(c) for c in PRECIPITATION_COLORS] + [_hex(PRECIPITATION_OVER_COLOR)],
                     dtype=np.float32)
    band = np.clip(np.searchsorted(PRECIPITATION_BOUNDS_MM, values, side="right") - 1,
                   0, len(table) - 1)
    return table[band]


def _class_rgb(values: np.ndarray, table: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.int64)
    known = (values >= 0) & (values < len(table))
    out = np.empty(values.shape + (3,), dtype=np.float32)
    out[...] = (171, 180, 188)
    out[known] = table[values[known]]
    return out


def _plate_rgb(ids: np.ndarray) -> np.ndarray:
    from matplotlib import colormaps
    palette = colormaps["tab20"](np.arange(20))[:, :3].astype(np.float32) * 255.0
    return palette[np.mod(np.asarray(ids, dtype=np.int64) * 7, 20)]


def koppen_table() -> np.ndarray:
    from .koppen import KOPPEN_CLASSES
    return np.array([row[2] for row in KOPPEN_CLASSES], dtype=np.float32)


def lithology_table() -> np.ndarray:
    from .lithology import ROCKS
    return np.array([_hex(row[4]) for row in ROCKS], dtype=np.float32)


def bedrock_table() -> np.ndarray:
    from .surface import BEDROCK_COLORS
    return np.asarray(BEDROCK_COLORS, dtype=np.float32)


def _field_names(view: str, season: Optional[str]) -> Tuple[str, ...]:
    if view not in VIEWS:
        raise ValueError(f"{view!r} is not on continent maps yet")
    if season is not None and (not VIEWS[view].get("seasonal") or season not in SEASONS):
        raise ValueError("a season is one of " + ", ".join(SEASONS))
    names = list(VIEWS[view]["fields"])
    if season is not None:
        names[0] = (f"season_{season}_temperature" if view == "temperature"
                    else f"season_{season}_precip_mm")
    return tuple(names)


def colour(view: str, values: Mapping[str, np.ndarray], land: np.ndarray, shade: np.ndarray,
           season: Optional[str] = None, *, style: str = "natural") -> np.ndarray:
    """RGB (0..255, float) of sampled fields for one view."""
    lit = (0.62 + 0.5 * shade)[..., None]
    if view == "relief":
        from .map_appearance import land_ramp, ramp, ramp_stops
        land_stops, sea_stops = ramp_stops(style)
        z = values["elevation"]
        rgb = np.where(land[..., None], land_ramp(z, land_stops), ramp(np.minimum(z, 0.0), sea_stops))
        return rgb * np.where(land[..., None], lit, 0.85 + 0.25 * shade[..., None])
    sea = SEA_RGB * (0.9 + 0.12 * shade[..., None])
    name = _field_names(view, season)[0]
    if view == "temperature":
        rgb = _cmap("RdYlBu_r", values[name], -45.0, 35.0)
    elif view == "precipitation":
        rgb = _rain_rgb(values[name])
    elif view == "koppen":
        rgb = _class_rgb(values["_koppen"], koppen_table())
    elif view == "bedrock":
        rgb = _class_rgb(values["bedrock_id"], bedrock_table())
    elif view == "rock_types":
        rgb = _class_rgb(values["lithology_id"], lithology_table())
    elif view == "plates":
        rgb = _plate_rgb(values["plate_id"])
        edge = values["plate_boundary_distance_km"] < 25.0
        rgb = np.where(edge[..., None], rgb * 0.45, rgb)
        sea = rgb * 0.55 + SEA_RGB * 0.45
        return np.where(land[..., None], rgb * lit, sea)
    else:
        raise ValueError(f"{view!r} is not on continent maps yet")
    return np.where(land[..., None], rgb * (0.78 + 0.3 * shade[..., None]), sea)


_CLASS_FIELDS = frozenset(("land", "bedrock_id", "lithology_id", "plate_id", "_koppen"))


def render_tile(world_dir: str, number: int, view: str, level: int, x: int, y: int, *,
                season: Optional[str] = None, rev: Optional[str] = None) -> bytes:
    """One tile of a view as PNG bytes."""
    from PIL import Image
    record = _record(world_dir, number)
    rev = rev or revision(world_dir, number, record)
    key = ("png", os.path.realpath(world_dir), int(number), rev, view, season, level, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    frame = _frame(world_dir, number)
    window = tile_window(frame.w, frame.h, level, x, y)
    names = list(_field_names(view, season)) + ["_signed", "_shade"]
    if view == "koppen":
        names = ["_koppen", "_signed", "_shade"]
    fields = arrays(world_dir, number, names, rev)
    rows, cols = _pixel_cells(window)
    sampled = {name: (sample_classes(fields[name], rows, cols, window["scale"])
                      if name in _CLASS_FIELDS else sample(fields[name], rows, cols))
               for name in names if name in fields}
    land = sampled["_signed"] > 0
    if "elevation" not in sampled:
        sampled["elevation"] = sampled["_signed"]
    from .presentation import load_presentation
    style = load_presentation(world_dir).get("map_style") or "natural"
    rgb = colour(view, sampled, land, sampled["_shade"], season, style=style)
    # Pixels past the frame's edge are left clear.
    outside = ((rows < -0.5) | (rows > frame.h - 0.5))[:, None] | \
              ((cols < -0.5) | (cols > frame.w - 0.5))[None, :]
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    body = buffer.getvalue()
    with _LOCK:
        _remember(_TILES, key, body, _TILE_BYTES)
    return body


def render_geography(world_dir: str, number: int, level: int, x: int, y: int, *,
                     rev: Optional[str] = None) -> bytes:
    """One tile's coast as SVG path data in tile pixels (JSON bytes),
    traced from the same samples the tiles are painted from."""
    import contourpy
    record = _record(world_dir, number)
    rev = rev or revision(world_dir, number, record)
    key = ("json", os.path.realpath(world_dir), int(number), rev, level, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    frame = _frame(world_dir, number)
    window = tile_window(frame.w, frame.h, level, x, y)
    halo = 4
    rows, cols = _pixel_cells(window, halo)
    signed = sample(arrays(world_dir, number, ("_signed",), rev)["_signed"], rows, cols)
    paths = []
    if signed.min() < 0 < signed.max():
        for points in contourpy.contour_generator(z=signed).lines(0.0):
            if len(points) < 2:
                continue
            points = points + 0.5 - halo
            paths.append({"d": " ".join(f"{'M' if i == 0 else 'L'}{px:.2f},{py:.2f}"
                                        for i, (px, py) in enumerate(points)),
                          "kind": "coastline"})
    body = json.dumps({"tile_size": TILE_SIZE, "paths": paths}, separators=(",", ":")).encode()
    with _LOCK:
        _remember(_TILES, key, body, _TILE_BYTES)
    return body


# ---------------------------------------------------------------------------
# What the viewer is told
# ---------------------------------------------------------------------------

def describe(world_dir: str, number: int) -> Dict[str, Any]:
    """The frame, the tile pyramid, the views on offer and the catalogue
    views each stands for: what the browser needs to open a continent."""
    from .continents import analyse, _find
    record = _record(world_dir, number)
    continent = _find(analyse(world_dir), number)
    cf = continent["frames"]["standard"]
    frame = cf.frame
    return {
        "number": int(number), "name": continent.get("name"),
        "status": record.get("status"), "revision": revision(world_dir, number, record),
        "frame": {"lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
                  "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
                  "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km,
                  "reach_km": cf.reach_km},
        **pyramid(frame.w, frame.h),
        "views": [{"id": key, "title": spec["title"], "seasonal": bool(spec.get("seasonal"))}
                  for key, spec in VIEWS.items()],
        "seasons": list(SEASONS),
        "catalog_views": {key: {"view": view, "season": season}
                          for key, (view, season) in CATALOG_VIEWS.items()},
    }


def _names(rows, value) -> Optional[str]:
    return rows[value] if 0 <= int(value) < len(rows) else None


def read_cell(world_dir: str, number: int, fx: float, fy: float) -> Dict[str, Any]:
    """The fine cell at fractions (fx, fy) of the frame, and the world cell
    it lies in."""
    from .koppen import KOPPEN_CLASSES
    from .lithology import ROCKS
    from .surface import BEDROCK_NAMES
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise ValueError("the point is outside the continent's frame")
    rev = revision(world_dir, number)
    frame = _frame(world_dir, number)
    row = min(frame.h - 1, int(fy * frame.h))
    col = min(frame.w - 1, int(fx * frame.w))
    names = ("elevation", "land", "temp_annual", "temp_warmest", "temp_coldest",
             "precip_annual", "bedrock_id", "lithology_id", "plate_id", "_koppen",
             "snowpack_mm", "aridity")
    fields = arrays(world_dir, number, names, rev)
    value = {name: fields[name][row, col] for name in names if name in fields}
    lat = float(frame.lat_deg[row, col])
    lon = float(frame.lon_deg[row, col])
    land = bool(value.get("land"))
    koppen = int(value["_koppen"]) if "_koppen" in value else -1
    out: Dict[str, Any] = {
        "number": int(number), "row": row, "col": col,
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "cell_km": round(frame.cell_km, 3), "land": land,
        "elevation_m": round(float(value["elevation"]), 1),
        "temperature_c": round(float(value["temp_annual"]), 2),
        "warmest_c": round(float(value["temp_warmest"]), 2),
        "coldest_c": round(float(value["temp_coldest"]), 2),
        "precipitation_mm": round(float(value["precip_annual"]), 1),
    }
    if land:
        rock = _names([r[1] for r in ROCKS], value["lithology_id"])
        out.update({"rock": rock, "bedrock": _names(BEDROCK_NAMES, value["bedrock_id"]),
                    "plate": int(value["plate_id"])})
        if koppen >= 0:
            out["koppen"] = {"code": KOPPEN_CLASSES[koppen][0], "name": KOPPEN_CLASSES[koppen][1]}
    out["world_cell"] = world_cell_reading(world_dir, frame.radius_km, lat, lon)
    return out


def world_cell_reading(world_dir: str, radius_km: float, lat: float, lon: float
                       ) -> Dict[str, Any]:
    """The world cell holding a point, and what the world says there."""
    from .continent_tiles import WorldCrop
    path = os.path.join(world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        height, width = data["elevation"].shape
        crop = WorldCrop(height, width, radius_km, 0, height, 0, width, {})
        wrow, wcol = (int(v) for v in crop.cell_of(lat, lon))
        world = {"row": wrow, "col": wcol,
                 "elevation_m": round(float(data["elevation"][wrow, wcol]), 1),
                 "temperature_c": round(float(data["temp_annual"][wrow, wcol]), 2),
                 "precipitation_mm": round(float(data["precip_annual"][wrow, wcol]), 1)}
        if "biome_id" in data.files:
            from .biomes import BIOME_NAMES
            biome = int(data["biome_id"][wrow, wcol])
            world["biome"] = _names(BIOME_NAMES, biome)
    return world


def overlays(world_dir: str, number: int) -> Dict[str, Any]:
    """The world's rivers and realm borders near the continent, in latitude
    and longitude, for the browser to project through the frame: the
    world's own lines until the continent's are built (C4, C6)."""
    from .continents import analyse, _find
    continent = _find(analyse(world_dir), number)
    return {"number": int(number), **overlays_near(world_dir, continent["frames"]["standard"].frame)}


def overlays_near(world_dir: str, frame) -> Dict[str, Any]:
    """The world's rivers and realm borders near a frame (a continent's or a
    region map's), in latitude and longitude."""
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        height, width = data["elevation"].shape
        land = np.asarray(data["land"], dtype=bool)
        realm = np.asarray(data["realm"]) if "realm" in data.files else None

    def near(lat, lon):
        fx, fy = frame.fractions(np.asarray(lat), np.asarray(lon))
        return np.isfinite(fx) & (fx > -0.02) & (fx < 1.02) & (fy > -0.02) & (fy < 1.02)

    from .render import _visible_river_reaches
    from .sphere import Grid
    from .upsample import saved_river_reaches
    rivers: List[Dict[str, Any]] = []
    # The courses the World map draws (map_tiles), in sheet cell units.
    reaches = saved_river_reaches(world_dir, Grid(width, height, frame.radius_km))
    for reach in _visible_river_reaches(reaches, width):
        points = np.asarray(reach.get("geometry_xy") or [], dtype=float)
        if points.ndim != 2 or len(points) < 2:
            continue
        lon = points[:, 0] / width * 360.0 - 180.0
        lat = 90.0 - points[:, 1] / height * 180.0
        if not near(lat, lon).any():
            continue
        q = max(float(reach.get("mean_discharge_m3s") or 0.0), 0.01)
        order = max(int(reach.get("stream_order") or 1), 1)
        rivers.append({"points": [[round(a, 4), round(b, 4)] for a, b in zip(lat, lon)],
                       "weight": round(float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(q + 1),
                                                     0.62, 2.8)), 2)})
    borders: List[List[List[float]]] = []
    if realm is not None:
        borders = _realm_borders(realm, land, height, width, near)
    return {"rivers": rivers, "borders": borders}


def _realm_borders(realm: np.ndarray, land: np.ndarray, height: int, width: int,
                   near) -> List[List[List[float]]]:
    """Each realm's edge on land as lines between cell centres (contours of
    its share), cut where the land meets the sea so no border runs along a
    coast."""
    import contourpy
    lat_c = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon_c = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    lat2, lon2 = np.meshgrid(lat_c, lon_c, indexing="ij")
    close = near(lat2, lon2)
    rows = np.flatnonzero(close.any(axis=1))
    if rows.size == 0:
        return []
    r0, r1 = max(int(rows[0]) - 1, 0), min(int(rows[-1]) + 2, height)
    # Every column, padded by one each side so a border across the date
    # line is traced whole.
    cols = np.arange(-1, width + 1) % width
    held = realm[r0:r1][:, cols]
    ground = land[r0:r1][:, cols] & (held >= 0)
    out: List[List[List[float]]] = []
    for value in np.unique(held[ground]):
        share = np.ma.array((held == value).astype(float), mask=~ground)
        for line in contourpy.contour_generator(z=share).lines(0.5):
            if len(line) < 2:
                continue
            col = line[:, 0] - 1.0
            row = line[:, 1] + r0
            lat = 90.0 - (row + 0.5) * 180.0 / height
            lon = -180.0 + (col + 0.5) * 360.0 / width
            if not near(lat, lon).any():
                continue
            out.append([[round(float(a), 4), round(float(b), 4)] for a, b in zip(lat, lon)])
    return out
