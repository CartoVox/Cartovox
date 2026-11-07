"""A generated continent or region map's own ground over a window of the
World map, for the map that sharpens as the author zooms into it
(web/map-sharpen.js).

Zoomed in past the saved cells, the World map lays finer ground over the
window on screen. Where the author has generated a continent or region map
that holds the whole window, that map's ground is the finer truth, built
and kept: it is drawn here, reprojected from the map's own frame to the
World map's latitude and longitude. Anywhere else the window is
re-simulated as the HD region re-simulates it (world/downscale.py).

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


def built_plate(subject, bounds, pixels: int, view: str = "relief") -> bytes:
    """The map's ``view`` over the window as an RGBA PNG on the World map's
    latitude and longitude, clear where its frame does not reach."""
    from PIL import Image

    from .continent_projections import _bilinear
    from .large_maps import Layout, raster_block

    north, south, west, east = bounds
    width, height = plate_size(bounds, pixels)
    lat = north - (np.arange(height) + 0.5) / height * (north - south)
    lon = west + (np.arange(width) + 0.5) / width * (east - west)
    glon, glat = np.meshgrid(lon, lat)
    frame = subject.frame
    fx, fy = frame.fractions(glat, (glon + 180.0) % 360.0 - 180.0)
    fx, fy = np.asarray(fx, dtype=float), np.asarray(fy, dtype=float)
    on_map = np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)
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
        picture = raster_block(subject, layout, view, None, x0, y0, x1 - x0, y1 - y0)
        drawn = _bilinear(picture, np.nan_to_num(fx) * layout.width - 0.5 - x0,
                          np.nan_to_num(fy) * layout.height - 0.5 - y0)
        rgba[..., :3] = np.clip(drawn + 0.5, 0, 255).astype(np.uint8)
        rgba[..., 3] = np.where(on_map, 255, 0).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


def built_geography(subject, bounds, pixels: int) -> Dict[str, Any]:
    """What the browser draws over a built plate: the plate's size and where
    it lies, and the map it came from. The map's coast is in its picture."""
    width, height = plate_size(bounds, pixels)
    return {"width": width, "height": height, "factor": 1, "paths": [],
            "extent": [float(value) for value in bounds],
            "source": subject.kind, "name": subject.name}
