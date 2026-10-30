"""Region maps on screen: views, tiles, readings and overlays (R2 and the
viewer half of R5, docs/region-worlds.md).

A built region map (world/region_generation.py) keeps each nested step's
fields in tiles on one Lambert azimuthal equal-area plane. The continent
viewer (web/continent-maps.js) draws a region the way it draws a continent,
from the routes this module answers:

* **One frame, every step a level of detail.** The viewer's frame is the
  finest step's. A tile is drawn from the coarsest step whose cells are no
  larger than the tile's pixels, read only over the tile's window
  (``level_fields``), so a 16,384-cell Ultra region opens as fast as a
  Standard one and nothing reads the whole finest frame.
* **Views.** The continent views (world/continent_views.py ``VIEWS``):
  relief, temperature and rainfall (the year or a season), Köppen, bedrock,
  rock types and plates, coloured by the continent views' own rules. A
  procedural step's climate is read from the finest simulated step, as
  ``level_fields`` reads it. Natural colour, Satellite and the rest need
  inputs region tiles do not keep yet (C4, C5); the layer browser greys
  them out.
* **Readings.** One fine cell: its height, climate, rock and Köppen class,
  whether that detail is simulated or procedural, and the world cell it lies
  in.
* **Overlays.** The world's own rivers and realm borders near the region,
  in latitude and longitude, until region tiles carry their own (R3, R4).

Nothing here writes: tiles are drawn in memory and kept a while.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

from . import continent_views as cv
from . import region_maps as rm

#: Bumped when a region view's drawing changes.
VERSION = 1
TILE_SIZE = cv.TILE_SIZE
#: The deepest level shows a finest cell this many pixels across; below the
#: finest cell, the coast's vectors keep the edge crisp.
MAX_PIXELS_PER_CELL = 4.0
#: Step cells read round a tile's window, for the bilinear samples and the
#: hill shading at its edge.
HALO_CELLS = 3

_LOCK = threading.RLock()
_PLANS: "OrderedDict[tuple, tuple]" = OrderedDict()
_TILES: "OrderedDict[tuple, bytes]" = OrderedDict()
_TILE_BYTES = 96 * 1024 ** 2
_PLAN_COUNT = 8


# ---------------------------------------------------------------------------
# The built level
# ---------------------------------------------------------------------------

def _built(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    from .manifest import read_json
    from .region_generation import build_path
    record = read_json(build_path(world_dir, rid, level), None)
    if not isinstance(record, Mapping) or record.get("status") != "generated":
        raise FileNotFoundError("This region map has not been built at that level yet")
    return dict(record)


def _plan(world_dir: str, rid: str, level: str) -> tuple:
    """The level's plan (its steps on the plane) and build record, kept until
    the build changes."""
    from .region_generation import build_path
    world_dir = os.path.realpath(world_dir)
    if level not in rm.DETAIL_LEVELS:
        raise ValueError("A detail level is standard, high or ultra")
    try:
        stamp = os.stat(build_path(world_dir, rid, level)).st_mtime_ns
    except OSError:
        raise FileNotFoundError("This region map has not been built at that level yet") from None
    key = (world_dir, rid, level)
    with _LOCK:
        held = _PLANS.get(key)
        if held and held[0] == stamp:
            _PLANS.move_to_end(key)
            return held[1], held[2]
    record = _built(world_dir, rid, level)
    spec = rm.read_spec(world_dir, rid)
    plan = rm.plan_level(world_dir, spec, level)
    plan["spec"] = spec
    with _LOCK:
        _PLANS[key] = (stamp, plan, record)
        while len(_PLANS) > _PLAN_COUNT:
            _PLANS.popitem(last=False)
    return plan, record


def revision(world_dir: str, rid: str, level: str) -> str:
    """Changes whenever a tile, the world or the drawing rules change."""
    _plan_, record = _plan(world_dir, rid, level)
    tiles = [[t.get("id"), t.get("digest")] for s in record.get("steps") or []
             for t in s.get("tiles") or []]
    key = json.dumps([VERSION, cv.VERSION, (record.get("world") or {}).get("generation_digest"),
                      rid, level, tiles])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def pyramid(width: int, height: int) -> Dict[str, Any]:
    base = TILE_SIZE / float(max(width, height))
    deepest = max(0, int(math.ceil(math.log2(max(MAX_PIXELS_PER_CELL / base, 1.0)))))
    return {"tile_size": TILE_SIZE, "base_pixels_per_cell": base, "max_level": deepest}


def tile_window(width: int, height: int, level: int, x: int, y: int) -> Dict[str, float]:
    """A tile's place in finest cells (centres at whole numbers)."""
    levels = pyramid(width, height)
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= levels["max_level"]:
        raise ValueError(f"tile level must be an integer from 0 to {levels['max_level']}")
    scale = levels["base_pixels_per_cell"] * 2 ** level
    columns = int(math.ceil(width * scale / TILE_SIZE))
    rows = int(math.ceil(height * scale / TILE_SIZE))
    if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the region")
    return {"scale": scale, "x0": x * TILE_SIZE / scale - 0.5,
            "y0": y * TILE_SIZE / scale - 0.5, "columns": columns, "rows": rows}


def step_for(steps: Sequence[rm.StepFrame], scale: float) -> rm.StepFrame:
    """The coarsest step whose cells are no larger than a pixel at ``scale``
    pixels per finest cell (the finest step when none is)."""
    pixel = 1.0 / max(scale, 1e-9)
    for sf in steps:
        if sf.units <= max(pixel, 1.0):
            return sf
    return steps[-1]


def _on_step(finest: rm.StepFrame, sf: rm.StepFrame, rows: np.ndarray, cols: np.ndarray):
    """Finest-cell positions (centres at whole numbers) as positions on a
    coarser step's cells, through the plane's shared lattice."""
    col = (finest.x_units + cols + 0.5 - sf.x_units) / sf.units - 0.5
    row = (sf.y_units - finest.y_units + rows + 0.5) / sf.units - 0.5
    return row, col


def _read(world_dir: str, rid: str, level: str, plan, sf: rm.StepFrame, rows: np.ndarray,
          cols: np.ndarray, names: Sequence[str]):
    """Step ``sf``'s fields over the window the positions need, and the
    positions within it."""
    from .region_generation import level_fields
    f = sf.frame
    r0 = max(int(math.floor(float(rows.min()))) - HALO_CELLS, 0)
    r1 = min(int(math.ceil(float(rows.max()))) + HALO_CELLS + 1, f.h)
    c0 = max(int(math.floor(float(cols.min()))) - HALO_CELLS, 0)
    c1 = min(int(math.ceil(float(cols.max()))) + HALO_CELLS + 1, f.w)
    r1, c1 = max(r1, r0 + 1), max(c1, c0 + 1)
    stored = [name for name in names if not name.startswith("_")]
    fields = level_fields(world_dir, rid, level, stored, step=sf.step,
                          window=(r0, r1, c0, c1), plan=plan)
    return fields, rows - r0, cols - c0


def _derived(fields: Dict[str, np.ndarray], names: Sequence[str], cell_km: float,
             world_dir: str) -> None:
    if "_signed" in names or "_shade" in names:
        fields["_signed"] = cv.signed_height(fields["elevation"], fields["land"])
    if "_shade" in names:
        fields["_shade"] = cv.hill_shade(fields["_signed"], cell_km)
    if "_koppen" in names:
        fields["_koppen"] = cv.koppen_classes(fields, cv._season_weights(world_dir))


def _view_names(view: str, season: Optional[str]) -> list:
    names = list(cv._field_names(view, season))
    if "elevation" not in names:
        names.append("elevation")
    if "land" not in names:
        names.append("land")
    if view == "koppen":
        names.append("_koppen")
    return names + ["_signed", "_shade"]


def _remember(key, body: bytes) -> bytes:
    with _LOCK:
        cv._remember(_TILES, key, body, _TILE_BYTES)
    return body


def render_tile(world_dir: str, rid: str, level: str, view: str, z: int, x: int, y: int, *,
                season: Optional[str] = None, rev: Optional[str] = None) -> bytes:
    """One tile of a view as PNG bytes."""
    from PIL import Image
    if view in cv.SURFACE_VIEWS:
        raise ValueError(f"{view!r} is not on region maps yet")
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    key = ("png", os.path.realpath(world_dir), rid, level, rev, view, season, z, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    names = _view_names(view, season)
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y)
    rows, cols = cv._pixel_cells(window)
    sf = step_for(steps, window["scale"])
    srows, scols = _on_step(finest, sf, rows, cols)
    fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols, names)
    _derived(fields, names, sf.frame.cell_km, world_dir)
    scale = window["scale"] * sf.units
    drawn = ["_koppen", "_signed", "_shade"] if view == "koppen" else names
    sampled = {name: (cv.sample_classes(fields[name], wr, wc, scale)
                      if name in cv._CLASS_FIELDS else cv.sample(fields[name], wr, wc))
               for name in drawn if name in fields}
    land = sampled["_signed"] > 0
    sampled["elevation"] = sampled.get("elevation", sampled["_signed"])
    from .presentation import load_presentation
    style = load_presentation(world_dir).get("map_style") or "natural"
    rgb = cv.colour(view, sampled, land, sampled["_shade"], season, style=style)
    h, w = finest.frame.h, finest.frame.w
    outside = ((rows < -0.5) | (rows > h - 0.5))[:, None] | ((cols < -0.5) | (cols > w - 0.5))[None, :]
    alpha = np.where(outside, 0, 255).astype(np.uint8)
    image = Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha]), "RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False, compress_level=3)
    return _remember(key, buffer.getvalue())


def render_geography(world_dir: str, rid: str, level: str, z: int, x: int, y: int, *,
                     rev: Optional[str] = None) -> bytes:
    """One tile's coast as SVG path data in tile pixels (JSON bytes), traced
    from the same samples the tiles are painted from."""
    import contourpy
    plan, _record = _plan(world_dir, rid, level)
    rev = rev or revision(world_dir, rid, level)
    key = ("json", os.path.realpath(world_dir), rid, level, rev, z, x, y)
    with _LOCK:
        if key in _TILES:
            _TILES.move_to_end(key)
            return _TILES[key]
    steps = plan["steps"]
    finest = steps[-1]
    window = tile_window(finest.frame.w, finest.frame.h, z, x, y)
    halo = 4
    rows, cols = cv._pixel_cells(window, halo)
    sf = step_for(steps, window["scale"])
    srows, scols = _on_step(finest, sf, rows, cols)
    fields, wr, wc = _read(world_dir, rid, level, plan, sf, srows, scols, ("elevation", "land"))
    signed = cv.sample(cv.signed_height(fields["elevation"], fields["land"]), wr, wc)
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
    return _remember(key, body)


# ---------------------------------------------------------------------------
# What the viewer is told
# ---------------------------------------------------------------------------

def _frame_fields(frame) -> Dict[str, Any]:
    return {"lat0": frame.lat0, "lon0": frame.lon0, "radius_km": frame.radius_km,
            "cell_km": frame.cell_km, "width": frame.w, "height": frame.h,
            "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km}


def describe(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The frame, the tile pyramid, the views and the steps: what the
    browser needs to open a built region map."""
    plan, record = _plan(world_dir, rid, level)
    spec = plan["spec"]
    steps = plan["steps"]
    finest = steps[-1]
    shape = plan["shape"]
    x0, x1, y0, y1 = shape.bounds_km
    return {
        "region": rid, "level": level, "name": spec.get("name"), "status": record.get("status"),
        "revision": revision(world_dir, rid, level),
        "frame": _frame_fields(finest.frame),
        "size_km": [round(x1 - x0, 3), round(y1 - y0, 3)],
        **pyramid(finest.frame.w, finest.frame.h),
        "steps": [{"step": sf.step, "kind": sf.kind, "cell_km": round(sf.frame.cell_km, 6)}
                  for sf in steps],
        # A region's steps keep no surface yet (R3): its views are not offered.
        "views": [{"id": key, "title": row["title"], "seasonal": bool(row.get("seasonal"))}
                  for key, row in cv.VIEWS.items() if key not in cv.SURFACE_VIEWS],
        "seasons": list(cv.SEASONS),
        "catalog_views": {key: {"view": view, "season": season}
                          for key, (view, season) in cv.CATALOG_VIEWS.items()
                          if view not in cv.SURFACE_VIEWS},
    }


def read_cell(world_dir: str, rid: str, level: str, fx: float, fy: float) -> Dict[str, Any]:
    """The finest cell at fractions (fx, fy) of the frame, what of it is
    simulated, and the world cell it lies in."""
    from .koppen import KOPPEN_CLASSES
    from .lithology import ROCKS
    from .region_generation import level_fields
    from .surface import BEDROCK_NAMES
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        raise ValueError("the point is outside the region's frame")
    plan, _record = _plan(world_dir, rid, level)
    finest = plan["steps"][-1]
    frame = finest.frame
    row = min(frame.h - 1, int(fy * frame.h))
    col = min(frame.w - 1, int(fx * frame.w))
    names = list(cv.VIEWS["koppen"]["fields"]) + ["bedrock_id", "lithology_id", "plate_id"]
    fields = level_fields(world_dir, rid, level, names, step=finest.step,
                          window=(row, row + 1, col, col + 1), plan=plan)
    koppen = int(cv.koppen_classes(fields, cv._season_weights(world_dir))[0, 0])
    value = {name: fields[name][0, 0] for name in names if name in fields}
    lat, lon = frame.lonlat_at(np.array([(col + 0.5) / frame.w]), np.array([(row + 0.5) / frame.h]))
    lat, lon = float(np.asarray(lat).ravel()[0]), float(np.asarray(lon).ravel()[0])
    land = bool(value.get("land"))
    simulated = [sf for sf in plan["steps"] if sf.kind == "simulated"][-1]
    out: Dict[str, Any] = {
        "region": rid, "level": level, "row": row, "col": col,
        "latitude": round(lat, 4), "longitude": round(lon, 4),
        "cell_km": round(frame.cell_km, 5), "land": land, "detail": finest.kind,
        "climate_cell_km": round(simulated.frame.cell_km, 4),
        "elevation_m": round(float(value["elevation"]), 1),
        "temperature_c": round(float(value["temp_annual"]), 2),
        "warmest_c": round(float(value["temp_warmest"]), 2),
        "coldest_c": round(float(value["temp_coldest"]), 2),
        "precipitation_mm": round(float(value["precip_annual"]), 1),
    }
    if land:
        out.update({"rock": cv._names([r[1] for r in ROCKS], value["lithology_id"]),
                    "bedrock": cv._names(BEDROCK_NAMES, value["bedrock_id"]),
                    "plate": int(value["plate_id"])})
        if koppen >= 0:
            out["koppen"] = {"code": KOPPEN_CLASSES[koppen][0], "name": KOPPEN_CLASSES[koppen][1]}
    out["world_cell"] = cv.world_cell_reading(world_dir, frame.radius_km, lat, lon)
    return out


def overlays(world_dir: str, rid: str, level: str) -> Dict[str, Any]:
    """The world's rivers and realm borders near the region, in latitude and
    longitude: the world's own lines until region tiles carry theirs (R3,
    R4)."""
    plan, _record = _plan(world_dir, rid, level)
    return {"region": rid, "level": level, **cv.overlays_near(world_dir, plan["steps"][-1].frame)}
