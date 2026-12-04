"""The ground Explore in 3D flies over (web/flythrough.js).

A continent's or a region's ground (world/engine_pack.py ``continent_ground``
and ``region_ground``, the cells its heightmap is drawn from) resampled onto
a grid of nodes no more than ``nodes`` a side, and packed for the browser:

* the node grid spans the map's whole frame, edge to edge: node 0 stands on
  the frame's west (north) edge and the last node on its east (south) edge,
  so the map's own tile pictures lie on it with no offset;
* heights in metres, signed by the saved land (sea below zero, land above:
  world/continent_views.py ``signed_height``);
* a water class per node: 0 land, 1 sea, 2 a lake or river.

The body is ``CVXT``, the header's length (uint32, little-endian), the
header as JSON, padding to four bytes, the heights (float32, row by row,
north first) and the water classes (uint8). Nothing is generated: every
value is read from what the map saved.
"""
from __future__ import annotations

import json
import math
import os
import struct
from typing import Any, Dict, Mapping, Optional

import numpy as np

#: Nodes along the grid's longer side the viewer may ask for.
NODE_CHOICES = (257, 513, 1025, 2049)
DEFAULT_NODES = 1025
MAGIC = b"CVXT"
#: Water classes.
LAND, SEA, INLAND = 0, 1, 2
#: A latitude for a map whose frame has none (a flat world's sheet).
FLAT_LATITUDE = 45.0


def choose_nodes(value: Any) -> int:
    if value in (None, ""):
        return DEFAULT_NODES
    try:
        nodes = int(str(value))
    except ValueError:
        raise ValueError("Choose 257, 513, 1,025 or 2,049 nodes a side.") from None
    if nodes not in NODE_CHOICES:
        raise ValueError("Choose 257, 513, 1,025 or 2,049 nodes a side.")
    return nodes


def node_shape(width: int, height: int, nodes: int) -> tuple:
    """Nodes across and down for a ``width`` x ``height`` cell frame: the
    longer side gets at most ``nodes`` (fewer when the frame has fewer
    cells: never more than one node a cell, plus one), the shorter keeps
    the frame's shape."""
    long_side = max(width, height)
    quads = max(1, min(nodes - 1, long_side))
    step = long_side / quads
    across = max(2, int(round(width / step)) + 1)
    down = max(2, int(round(height / step)) + 1)
    return across, down


def _positions(cells: int, count: int) -> np.ndarray:
    """Cell-index positions (centres at whole numbers) of ``count`` nodes
    spread from the frame's first edge (-0.5) to its last (cells - 0.5)."""
    return -0.5 + np.arange(count, dtype=np.float64) * (cells / (count - 1))


def resample(values: np.ndarray, across: int, down: int, wrap: bool = False) -> np.ndarray:
    """``values`` (rows x columns, a value a cell centre) bilinearly at the
    nodes, clamped at the frame's edges; with ``wrap`` the east and west
    edges are one seam, so the first and last columns of nodes are equal."""
    rows, cols = values.shape
    ys = np.clip(_positions(rows, down), 0.0, rows - 1.0)
    y0 = np.minimum(np.floor(ys).astype(np.int64), rows - 1)
    y1 = np.minimum(y0 + 1, rows - 1)
    if wrap:
        xs = _positions(cols, across)
        x0 = np.floor(xs).astype(np.int64)
        u = (xs - x0)[None, :]
        x1 = (x0 + 1) % cols
        x0 = x0 % cols
    else:
        xs = np.clip(_positions(cols, across), 0.0, cols - 1.0)
        x0 = np.minimum(np.floor(xs).astype(np.int64), cols - 1)
        x1 = np.minimum(x0 + 1, cols - 1)
        u = (xs - x0)[None, :]
    v = (ys - y0)[:, None]
    top = values[y0][:, x0] * (1 - u) + values[y0][:, x1] * u
    bottom = values[y1][:, x0] * (1 - u) + values[y1][:, x1] * u
    return (top * (1 - v) + bottom * v).astype(np.float32)


def nearest(values: np.ndarray, across: int, down: int, wrap: bool = False) -> np.ndarray:
    """``values`` at the cell nearest each node (round the seam with ``wrap``)."""
    rows, cols = values.shape
    ys = np.clip(np.rint(_positions(rows, down)), 0, rows - 1).astype(np.int64)
    if wrap:
        # Both seam nodes read the same cell, so the closed ring agrees.
        xs = np.floor(_positions(cols, across) + 0.5).astype(np.int64) % cols
    else:
        xs = np.clip(np.rint(_positions(cols, across)), 0, cols - 1).astype(np.int64)
    return values[ys][:, xs]


def grid(elevation: np.ndarray, land: np.ndarray, water: Optional[np.ndarray],
         nodes: int, wrap: bool = False) -> Dict[str, np.ndarray]:
    """The node grid of a ground: heights (metres, sea below zero) and the
    water class of each node."""
    from .continent_views import signed_height
    elevation = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    finite = np.isfinite(elevation)
    low = float(elevation[finite].min()) if finite.any() else 0.0
    signed = signed_height(np.where(finite, elevation, low), land)
    rows, cols = signed.shape
    across, down = node_shape(cols, rows, nodes)
    heights = resample(signed.astype(np.float64), across, down, wrap)
    classes = np.where(land, LAND, SEA).astype(np.uint8)
    if water is not None:
        classes = np.where(np.asarray(water, dtype=bool) & land, INLAND, classes).astype(np.uint8)
    return {"heights": heights, "water": nearest(classes, across, down, wrap)}


def _latitude(frame: Mapping[str, Any]) -> float:
    value = frame.get("lat0")
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else FLAT_LATITUDE


def payload(ground, nodes: int, axial_tilt_deg: float) -> bytes:
    """The packed ground of an engine-pack ``Ground``."""
    built = grid(ground.elevation, ground.land, ground.water, nodes)
    heights, water = built["heights"], built["water"]
    down, across = heights.shape
    rows, cols = np.asarray(ground.elevation).shape
    width_m = cols * float(ground.cell_m)
    height_m = rows * float(ground.cell_m)
    header = {
        "schema": 1, "name": ground.name, "scope": ground.scope,
        "width": int(across), "height": int(down),
        "extent_m": [round(width_m, 3), round(height_m, 3)],
        "spacing_m": [round(width_m / (across - 1), 6), round(height_m / (down - 1), 6)],
        "cells": [int(cols), int(rows)], "cell_m": round(float(ground.cell_m), 3),
        "min_m": round(float(heights.min()), 2), "max_m": round(float(heights.max()), 2),
        "latitude": round(_latitude(ground.frame), 4),
        "axial_tilt_deg": round(float(axial_tilt_deg), 3),
        "flat": "lat0" not in ground.frame,
    }
    text = json.dumps(header, ensure_ascii=False).encode("utf-8")
    pad = (-(8 + len(text))) % 4
    return b"".join((MAGIC, struct.pack("<I", len(text) + pad), text, b" " * pad,
                     np.ascontiguousarray(heights, dtype="<f4").tobytes(),
                     np.ascontiguousarray(water, dtype=np.uint8).tobytes()))


def continent_payload(world_dir: str, number: int, nodes: Any = None) -> bytes:
    from .animation_exports import axial_tilt
    from .engine_pack import continent_ground
    return payload(continent_ground(world_dir, number), choose_nodes(nodes), axial_tilt(world_dir))


def region_payload(world_dir: str, rid: str, level: str, nodes: Any = None) -> bytes:
    from .animation_exports import axial_tilt
    from .engine_pack import region_ground
    return payload(region_ground(world_dir, rid, level), choose_nodes(nodes), axial_tilt(world_dir))


def flat_payload(world_dir: str, nodes: Any = None) -> bytes:
    """A flat world's whole sheet as ground (``GET …/flat-world/terrain3d``).

    A ringworld's sheet is its inner floor unrolled: the nodes wrap round
    the seam (the first and last columns are one meridian), and the header
    carries what the viewer bends it with and lights it by (``ring``): the
    radius of the cylinder the floor closes into (its circumference over
    two pi, so the floor meets itself exactly), the rim walls' height and
    the light model of world/ringworld.py (its daylight share, shadow
    screens and their turning direction, the lighting cycle)."""
    from .config import load_saved_config
    from .manifest import read_json
    from .ringworld import properties
    from .ui_text import Text
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError(Text("This world has no saved heights. Rebuild it first."))
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    with np.load(data_path, allow_pickle=False) as archive:
        elevation = np.asarray(archive["elevation"], dtype=np.float32)
        land = np.asarray(archive["land"], dtype=bool)
        water = None
        for name in ("lake", "is_river"):
            if name in archive.files:
                found = np.asarray(archive[name], dtype=bool)
                water = found if water is None else water | found
    ring = str(getattr(cfg, "flat_edge", "")) == "ring"
    built = grid(elevation, land, water, choose_nodes(nodes), wrap=ring)
    heights, classes = built["heights"], built["water"]
    down, across = heights.shape
    rows, cols = elevation.shape
    width_m = float(cfg.flat_width_km) * 1000.0
    height_m = float(cfg.flat_height_km) * 1000.0
    header = {
        "schema": 1, "name": str(read_json(os.path.join(world_dir, "world.json"), {}).get("name") or ""),
        "scope": "ring" if ring else "flat",
        "width": int(across), "height": int(down),
        "extent_m": [round(width_m, 3), round(height_m, 3)],
        "spacing_m": [round(width_m / (across - 1), 6), round(height_m / (down - 1), 6)],
        "cells": [int(cols), int(rows)], "cell_m": round(width_m / cols, 3),
        "min_m": round(float(heights.min()), 2), "max_m": round(float(heights.max()), 2),
        "latitude": FLAT_LATITUDE, "axial_tilt_deg": 0.0, "flat": True,
    }
    if ring:
        habitat = properties(cfg)
        header["ring"] = {
            "radius_m": round(width_m / (2.0 * math.pi), 3),
            "rim_height_m": float(cfg.ring_rim_height_m),
            "light": habitat["light_source"],
            "daylight": float(habitat["daylight_fraction"]),
            "screens": int(habitat["screens"]) or 1,
            "direction": -1 if cfg.rotation_direction == "retrograde" else 1,
            "cycle_hours": float(habitat["cycle_hours"]),
        }
    text = json.dumps(header, ensure_ascii=False).encode("utf-8")
    pad = (-(8 + len(text))) % 4
    return b"".join((MAGIC, struct.pack("<I", len(text) + pad), text, b" " * pad,
                     np.ascontiguousarray(heights, dtype="<f4").tobytes(),
                     np.ascontiguousarray(classes, dtype=np.uint8).tobytes()))
