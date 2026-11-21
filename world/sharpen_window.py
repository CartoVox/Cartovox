"""A generated continent or region map's own ground over a window of the
World map, for the map that sharpens as the author zooms into it
(web/map-sharpen.js).

Zoomed in past the saved cells, the World map lays finer ground over the
window on screen. Where the author has generated a continent or region map
that holds the whole window, that map's ground is the finer truth, built
and kept: it is drawn here, reprojected from the map's own frame to the
World map's latitude and longitude, in the view the World map shows (its
relief, biomes, temperature or rainfall), with the map's own coast and
rivers as lines over it. Anywhere else the window is re-simulated as the HD
region re-simulates it (world/downscale.py) and drawn as that view.

Nothing here writes: the plate is returned as PNG bytes.
"""

from __future__ import annotations

import io
import math
import os
from collections import OrderedDict
from typing import Any, Dict, Tuple

import numpy as np

#: Points along each side of a window tested against a map's frame.
PROBES = 9
#: The share of them a map's frame must hold for the window to be drawn
#: from it. The window is the view and a margin around it, so a map that
#: holds nearly all of it holds the view; the rest of the plate is clear and
#: the World map shows there (a frame's edge is its sea margin).
HOLD_SHARE = 0.85
#: The widest plate drawn, in pixels.
MAX_PX = 2048
#: The most pixels of a map's own picture read for one plate: a window deep
#: in a large continent reads only its own corner of the frame.
MAX_BLOCK_PIXELS = 2048 * 2048
#: Pixels of the map's own picture per pixel of the plate, so sampling it
#: back to latitude and longitude reads between pixels without blurring
#: (world/continent_projections.py OVERSAMPLE).
OVERSAMPLE = 1.25
#: The most pixels a map's own cell is drawn with: its painters draw the
#: coast and shading between cells, as its own viewer does zoomed in.
MAX_CELL_PX = 8.0

#: Opened maps, by what they were opened from: a pan asks again at once.
_SUBJECTS: "OrderedDict[tuple, Any]" = OrderedDict()
_SUBJECTS_KEPT = 6


def _stamp(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def generated_maps(world_dir: str):
    """Every generated continent and region map of the world, as
    ``(kind, key, level, stamp)``, read from their records alone: a world
    with none opens nothing."""
    from .continents import CACHE_DIR as CONTINENTS, record_path
    from .manifest import read_json
    from .region_generation import build_path
    from .region_maps import CACHE_DIR as REGIONS, LEVEL_ORDER

    found = []
    root = os.path.join(world_dir, CONTINENTS)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        if not name.isdigit():
            continue
        path = record_path(world_dir, int(name))
        stored = read_json(path, None)
        if isinstance(stored, dict) and stored.get("generated_levels"):
            found.append(("continent", int(name), None, _stamp(path)))
    root = os.path.join(world_dir, REGIONS)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        # The finest level built is the one drawn.
        for level in reversed(LEVEL_ORDER):
            try:
                path = build_path(world_dir, name, level)
            except (KeyError, ValueError):
                break
            stored = read_json(path, None)
            if isinstance(stored, dict) and stored.get("status") == "generated":
                found.append(("region", name, level, _stamp(path)))
                break
    return found


def _open(world_dir: str, kind: str, key, level, stamp):
    from .large_maps import ContinentSubject, LargeMapError, RegionSubject

    cache_key = (os.path.realpath(world_dir), kind, key, level, stamp)
    if cache_key in _SUBJECTS:
        _SUBJECTS.move_to_end(cache_key)
        return _SUBJECTS[cache_key]
    try:
        subject = (ContinentSubject(world_dir, key) if kind == "continent"
                   else RegionSubject(world_dir, key, level))
    except (LargeMapError, FileNotFoundError, KeyError, ValueError, OSError):
        subject = None
    # A disc world's region is drawn as the disc, not on the sphere's grid.
    if subject is not None and getattr(subject, "disc", None):
        subject = None
    _SUBJECTS[cache_key] = subject
    while len(_SUBJECTS) > _SUBJECTS_KEPT:
        _SUBJECTS.popitem(last=False)
    return subject


def _probe(bounds) -> Tuple[np.ndarray, np.ndarray]:
    north, south, west, east = bounds
    lat = np.linspace(south, north, PROBES)
    lon = np.linspace(west, east, PROBES)
    glon, glat = np.meshgrid(lon, lat)
    return glat, (glon + 180.0) % 360.0 - 180.0


def held_share(frame, lat: np.ndarray, lon: np.ndarray) -> float:
    """The share of points (``lat``, ``lon``) inside a map's frame."""
    fx, fy = frame.fractions(lat, lon)
    fx, fy = np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)
    inside = (np.isfinite(fx) & np.isfinite(fy)
              & (fx >= 0.0) & (fx <= 1.0) & (fy >= 0.0) & (fy <= 1.0))
    return float(inside.mean())


def built_cover(world_dir: str, bounds):
    """The finest generated continent or region map whose frame holds the
    window ``(north, south, west, east)``, all of it or HOLD_SHARE of it,
    opened; None when none does."""
    lat, lon = _probe(bounds)
    best = None
    for kind, key, level, stamp in generated_maps(world_dir):
        subject = _open(world_dir, kind, key, level, stamp)
        if subject is None or held_share(subject.frame, lat, lon) < HOLD_SHARE:
            continue
        if best is None or subject.frame.cell_km < best.frame.cell_km:
            best = subject
    return best


def subject_token(subject) -> str:
    """What names a map's plates in the tile cache: its kind, which map,
    and a revision that changes when it is built again."""
    if subject.kind == "continent":
        return f"continent{subject.number}-{subject.rev}"
    from .region_generation import build_path
    stamp = _stamp(build_path(subject.world_dir, subject.rid, subject.level))
    return f"region{subject.rid}-{subject.level}-{stamp}"


def plate_size(bounds, pixels: int) -> Tuple[int, int]:
    """The plate's width and height: ``pixels`` across (at most MAX_PX),
    as tall as the window is in degrees, as the World map stretches it."""
    north, south, west, east = bounds
    width = int(min(MAX_PX, max(64, int(pixels))))
    height = max(1, int(round(width * (north - south) / max(east - west, 1e-9))))
    return width, height


def has_view(subject, view: str) -> bool:
    """Whether the map draws the World map's ``view`` itself."""
    try:
        return any(row.get("id") == view for row in subject.views())
    except (OSError, KeyError, ValueError):
        return False


def _on_frame(frame, bounds, width: int, height: int, step: int = 1):
    """Every ``step``-th plate pixel's place on the map's frame, as fractions
    (``fx``, ``fy``), and whether the frame holds it."""
    north, south, west, east = bounds
    lat = north - (np.arange(0, height, step) + 0.5) / height * (north - south)
    lon = west + (np.arange(0, width, step) + 0.5) / width * (east - west)
    glon, glat = np.meshgrid(lon, lat)
    fx, fy = frame.fractions(glat, (glon + 180.0) % 360.0 - 180.0)
    fx, fy = np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)
    on_map = np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)
    return fx, fy, on_map


def built_plate(subject, bounds, pixels: int, view: str = "relief") -> bytes:
    """The map's ``view`` over the window as an RGBA PNG on the World map's
    latitude and longitude, clear where its frame does not reach."""
    from PIL import Image

    from .continent_projections import _bilinear
    from .large_maps import Layout, raster_block

    width, height = plate_size(bounds, pixels)
    season = dict(subject.choices.parameters).get("season") if getattr(subject, "choices", None) else None
    frame = subject.frame
    fx, fy, on_map = _on_frame(frame, bounds, width, height)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    if on_map.any():
        fx0, fx1 = float(np.min(fx[on_map])), float(np.max(fx[on_map]))
        fy0, fy1 = float(np.min(fy[on_map])), float(np.max(fy[on_map]))
        # Drawn about as finely as the plate shows it, at most MAX_CELL_PX
        # pixels a cell and never more than a block's worth of pixels.
        across = max((fx1 - fx0) * frame.w, (fy1 - fy0) * frame.h, 1e-9)
        scale = min(MAX_CELL_PX, OVERSAMPLE * max(width, height) / across)
        block = (fx1 - fx0) * frame.w * (fy1 - fy0) * frame.h * scale * scale
        if block > MAX_BLOCK_PIXELS:
            scale *= math.sqrt(MAX_BLOCK_PIXELS / block)
        layout = Layout(frame, max(1, int(round(scale * max(frame.w, frame.h)))), 1.0)
        x0 = max(0, int(math.floor(fx0 * layout.width)) - 1)
        x1 = min(layout.width, int(math.ceil(fx1 * layout.width)) + 1)
        y0 = max(0, int(math.floor(fy0 * layout.height)) - 1)
        y1 = min(layout.height, int(math.ceil(fy1 * layout.height)) + 1)
        picture = raster_block(subject, layout, view, season, x0, y0, x1 - x0, y1 - y0)
        drawn = _bilinear(picture, np.nan_to_num(fx) * layout.width - 0.5 - x0,
                          np.nan_to_num(fy) * layout.height - 0.5 - y0)
        rgba[..., :3] = np.clip(drawn + 0.5, 0, 255).astype(np.uint8)
        rgba[..., 3] = np.where(on_map, 255, 0).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


#: Plate pixels between the samples a built map's coast is traced through.
COAST_STEP_PX = 2
#: A built map's coast is drawn as lines once its cell is at least this many
#: plate pixels across; finer, its picture draws it as sharp as the screen.
COAST_LINES_FROM_PX = 1.0
#: The plate's lines in a re-simulated window's inks
#: (world/downscale.py window_geography).
COAST_INK = "#364a39"
RIVER_INK = "#4076b0"
#: The views whose plates carry rivers, as the World map's tiles do; its
#: temperature and rainfall sheets draw none.
RIVER_VIEWS = ("relief", "biomes")


def _plate_px(lat, lon, bounds, width: int, height: int) -> np.ndarray:
    """Latitude and longitude as plate pixels (x across, y down)."""
    north, south, west, east = bounds
    # Longitude from the window's west edge the short way round, so a line
    # across the date line is not drawn back across the plate.
    east_of = (np.asarray(lon, dtype=float) - west + 180.0) % 360.0 - 180.0
    x = east_of / (east - west) * width
    y = (north - np.asarray(lat, dtype=float)) / (north - south) * height
    return np.stack([x, y], axis=-1)


def _cells_per_px(frame, fx, fy, on_map, width: float) -> float:
    """About how many of the map's cells one of ``width`` pixels across the
    plate spans."""
    if not on_map.any():
        return 0.0
    across = max((float(fx[on_map].max()) - float(fx[on_map].min())) * frame.w,
                 (float(fy[on_map].max()) - float(fy[on_map].min())) * frame.h)
    return across / max(float(width), 1.0)


def built_coast(subject, bounds, width: int, height: int) -> list:
    """The map's coast over the window as lines in plate pixels: the zero
    of its signed height, as its own export traces it (world/large_maps.py
    coast_lines), sampled on the World map's latitude and longitude. None
    where the map's cells are finer than the plate's pixels."""
    from .continent_projections import _bilinear
    from .map_tiles import _contours

    frame = subject.frame
    step = COAST_STEP_PX
    fx, fy, on_map = _on_frame(frame, bounds, width, height, step)
    per_px = _cells_per_px(frame, fx, fy, on_map, width)
    if not on_map.any() or per_px <= 0 or per_px > 1.0 / COAST_LINES_FROM_PX:
        return []
    cx, cy = fx * frame.w - 0.5, fy * frame.h - 0.5
    r0 = max(0, int(math.floor(np.min(cy[on_map]))) - 1)
    r1 = min(frame.h, int(math.ceil(np.max(cy[on_map]))) + 2)
    c0 = max(0, int(math.floor(np.min(cx[on_map]))) - 1)
    c1 = min(frame.w, int(math.ceil(np.max(cx[on_map]))) + 2)
    if r1 - r0 < 2 or c1 - c0 < 2:
        return []
    signed = np.asarray(subject.cells(["_signed"], (r0, r1, c0, c1))["_signed"],
                        dtype=np.float32)
    sampled = _bilinear(signed[..., None], np.nan_to_num(cx) - c0,
                        np.nan_to_num(cy) - r0)[..., 0]
    field = np.ma.array(sampled, mask=~on_map)
    if not (field.count() and field.min() < 0.0 < field.max()):
        return []
    # A sample stands at the middle of its first pixel.
    return [line * step + 0.5 for line in _contours(field, 0.0) if len(line) >= 2]


#: What a reach graph (world/continent_hydrology.py reach_graph) is read with.
REACH_ARRAYS = ("points_km", "reach_start", "reach_count", "reach_order",
                "reach_discharge_m3s", "reach_drainage_km2", "reach_downstream")


def _reach_file(subject):
    """Where the map's reach graph is saved: a continent's, or the finest
    step of a region's that traced one."""
    if subject.kind == "continent":
        from .continent_generation import reaches_path
        return reaches_path(subject.world_dir, subject.number)
    from .region_generation import reaches_path
    for step in range(len(subject.steps) - 1, -1, -1):
        path = reaches_path(subject.world_dir, subject.rid, subject.level, step)
        if os.path.isfile(path):
            return path
    return None


def _reaches(subject):
    """The map's own reach graph and each reach's extent on its plane, read
    once and kept with the opened map; None when it has none."""
    if hasattr(subject, "_sharpen_reaches"):
        return subject._sharpen_reaches
    found = None
    path = _reach_file(subject)
    if path and os.path.isfile(path):
        with np.load(path, allow_pickle=False) as data:
            if all(name in data.files for name in REACH_ARRAYS):
                found = {name: np.asarray(data[name]) for name in REACH_ARRAYS}
    if found is not None and found["reach_start"].size and found["points_km"].size:
        points = found["points_km"].astype(float)
        starts = np.clip(found["reach_start"].astype(np.int64), 0, len(points) - 1)
        found["low"] = np.stack([np.minimum.reduceat(points[:, k], starts) for k in (0, 1)], 1)
        found["high"] = np.stack([np.maximum.reduceat(points[:, k], starts) for k in (0, 1)], 1)
        # Which reaches a picture draws, by the power of two of its scale.
        found["drawn"] = {}
    else:
        found = None
    subject._sharpen_reaches = found
    return found


def built_rivers(subject, bounds, width: int, height: int) -> list:
    """The map's own rivers over the window as ``(points, weight)`` in plate
    pixels: the reaches a picture at the plate's scale draws
    (world/river_display.py drawn_lines), weighted as its viewer weights
    them (world/large_maps.py _river_weight)."""
    from .large_maps import _chaikin, _river_weight
    from .river_display import drawn_lines

    reaches = _reaches(subject)
    if reaches is None:
        return []
    frame = subject.frame
    step = 16
    fx, fy, on_map = _on_frame(frame, bounds, width, height, step)
    if not on_map.any():
        return []
    # The window's edges on the map's plane, a little grown: only the
    # reaches that reach it are read back to latitude and longitude.
    north, south, west, east = bounds
    edge = np.linspace(0.0, 1.0, 17)
    lat = np.concatenate([np.full(17, north), np.full(17, south),
                          north - edge * (north - south), north - edge * (north - south)])
    lon = np.concatenate([west + edge * (east - west), west + edge * (east - west),
                          np.full(17, west), np.full(17, east)])
    x, y = frame.forward_km(lat, (lon + 180.0) % 360.0 - 180.0)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    if not ok.any():
        return []
    grow = 0.05 * max(float(np.ptp(x[ok])), float(np.ptp(y[ok])))
    low = np.array([x[ok].min() - grow, y[ok].min() - grow])
    high = np.array([x[ok].max() + grow, y[ok].max() + grow])
    km_per_px = frame.cell_km * _cells_per_px(frame, fx, fy, on_map, width)
    bucket = round(math.log2(max(km_per_px, 1e-6)))
    drawn = reaches["drawn"].get(bucket)
    if drawn is None:
        drawn = reaches["drawn"][bucket] = drawn_lines(reaches, 2.0 ** bucket)
    near = (drawn & (reaches["reach_count"] >= 2)
            & np.all(reaches["high"] >= low, axis=1) & np.all(reaches["low"] <= high, axis=1))
    points = reaches["points_km"]
    out = []
    for k in np.flatnonzero(near):
        start, count = int(reaches["reach_start"][k]), int(reaches["reach_count"][k])
        plane = points[start:start + count].astype(float)
        lat_r, lon_r = frame.inverse_km(plane[:, 0], plane[:, 1])
        line = _plate_px(lat_r, lon_r, bounds, width, height)
        line = line[np.isfinite(line).all(axis=1)]
        if len(line) < 2:
            continue
        weight = _river_weight(float(reaches["reach_order"][k]),
                               float(reaches["reach_discharge_m3s"][k]))
        out.append((_chaikin(line), weight))
    return out


def built_geography(subject, bounds, pixels: int, view: str = "relief") -> Dict[str, Any]:
    """What the browser draws over a built plate: the plate's size and where
    it lies, the map it came from, and the map's own coast and (on the
    relief and the biomes) rivers as lines in the plate's pixels, sharp at
    any zoom."""
    from .map_tiles import _path

    width, height = plate_size(bounds, pixels)
    paths = [{"d": _path(line), "kind": "coastline", "colour": COAST_INK, "width": 0.7}
             for line in built_coast(subject, bounds, width, height)]
    overlays = dict(subject.choices.overlays) if getattr(subject, "choices", None) else {}
    if view in RIVER_VIEWS and overlays.get("rivers", True):
        paths += [{"d": _path(line), "kind": "rivers", "colour": RIVER_INK,
                   "width": round(float(np.clip(0.8 * weight, 0.55, 3.2)), 2)}
                  for line, weight in built_rivers(subject, bounds, width, height)]
    return {"width": width, "height": height, "factor": 1, "paths": paths,
            "extent": [float(value) for value in bounds],
            "source": subject.kind, "name": subject.name, "view": view}
