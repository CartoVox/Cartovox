"""The ground Explore in 3D flies over (web/flythrough.js).

A continent's or a region's ground (world/engine_pack.py ``continent_ground``
and ``region_ground``, the cells its heightmap is drawn from) resampled onto
a grid of nodes no more than ``nodes`` a side, and packed for the browser:

* the node grid spans the map's whole frame, edge to edge: node 0 stands on
  the frame's west (north) edge and the last node on its east (south) edge,
  so the map's own tile pictures lie on it with no offset;
* heights in metres, signed by the saved land (sea below zero, land above:
  world/continent_views.py ``signed_height``);
* a water class per node: 0 land, 1 sea, 2 a lake (or a river, where
  the map has no river lines);
* the rivers as lines (:func:`river_lines`), where the map draws them as
  lines: read from the river cells a node apart, a river was a row of dots.

The body is ``CVXT``, the header's length (uint32, little-endian), the
header as JSON, padding to four bytes, the heights (float32, row by row,
north first) and the water classes (uint8); with the header's ``rivers``
(``lines`` and ``points``), padding to four bytes, each line's first
point and the end (uint32, ``lines`` + 1) and the points (float32, four
each: x and y in nodes, the river's width in metres and its narrowing
toward its source, 0 to 1); and with the header's ``river_cells``
(columns and rows: a flat world's or a ring's, whose map pictures paint
their river cells), the map's river cells, its lake cells and its sea's,
a bit a cell each, row by row (numpy ``packbits``, least significant bit
first), so the viewer takes the water out of the picture the ground wears
(the lines are the rivers, the water's surface the lakes and the sea) and
its colour out of the ground beside it.
Nothing is generated: every value is read from what the map saved.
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
#: A river's points kept a node at most (its line eased first, then thinned).
RIVER_POINTS_PER_NODE = 2.0
#: The most river points a ground carries, the largest rivers first.
MAX_RIVER_POINTS = 400_000
#: How far (nodes along the line, at most half the line) a river narrows
#: to its source.
SOURCE_TAPER_NODES = 3.0
#: The narrowest share of its width a river keeps at its source.
SOURCE_SHARE = 0.15
#: The largest river is drawn at least this share of a map cell wide, the
#: others by the square root of their share of its flow (as a river's own
#: width goes): on a coarse sheet (a Sketch flat world's cells are 10 to
#: 20 km) a great river is a few hundred metres across and was a hairline
#: from any height, where the map draws it a cell wide.
MAP_WIDTH_SHARE = 0.25
#: 1-2-1 passes easing a flat world's river along its cells, as a
#: continent's reaches are (world/continent_views.py ``_eased``).
EASE_PASSES = 3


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


def resample(values: np.ndarray, across: int, down: int, wrap: bool = False,
             wrap_rows: bool = False) -> np.ndarray:
    """``values`` (rows x columns, a value a cell centre) bilinearly at the
    nodes, clamped at the frame's edges; with ``wrap`` the east and west
    edges are one seam, so the first and last columns of nodes are equal,
    and with ``wrap_rows`` (a doughnut planet's sheet) the north and south
    edges are one too."""
    rows, cols = values.shape
    if wrap_rows:
        ys = _positions(rows, down)
        y0 = np.floor(ys).astype(np.int64)
        v = (ys - y0)[:, None]
        y1 = (y0 + 1) % rows
        y0 = y0 % rows
    else:
        ys = np.clip(_positions(rows, down), 0.0, rows - 1.0)
        y0 = np.minimum(np.floor(ys).astype(np.int64), rows - 1)
        y1 = np.minimum(y0 + 1, rows - 1)
        v = (ys - y0)[:, None]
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
    top = values[y0][:, x0] * (1 - u) + values[y0][:, x1] * u
    bottom = values[y1][:, x0] * (1 - u) + values[y1][:, x1] * u
    return (top * (1 - v) + bottom * v).astype(np.float32)


def nearest(values: np.ndarray, across: int, down: int, wrap: bool = False,
            wrap_rows: bool = False) -> np.ndarray:
    """``values`` at the cell nearest each node (round the seam with
    ``wrap``, and round the north-south seam with ``wrap_rows``)."""
    rows, cols = values.shape
    if wrap_rows:
        ys = np.floor(_positions(rows, down) + 0.5).astype(np.int64) % rows
    else:
        ys = np.clip(np.rint(_positions(rows, down)), 0, rows - 1).astype(np.int64)
    if wrap:
        # Both seam nodes read the same cell, so the closed ring agrees.
        xs = np.floor(_positions(cols, across) + 0.5).astype(np.int64) % cols
    else:
        xs = np.clip(np.rint(_positions(cols, across)), 0, cols - 1).astype(np.int64)
    return values[ys][:, xs]


def touching(values: np.ndarray, across: int, down: int, wrap: bool = False,
             wrap_rows: bool = False) -> np.ndarray:
    """Whether any cell a node touches is set: the cell it stands in, or
    both cells where it stands on their shared edge (a node on a corner
    touches four). Round the seam with ``wrap`` (and ``wrap_rows``)."""
    values = np.asarray(values, dtype=bool)
    rows, cols = values.shape

    def sides(cells, count, seam):
        at = _positions(cells, count) + 0.5
        pair = [np.floor(at - 1e-6).astype(np.int64), np.floor(at + 1e-6).astype(np.int64)]
        return [p % cells if seam else np.clip(p, 0, cells - 1) for p in pair]

    ys, xs = sides(rows, down, wrap_rows), sides(cols, across, wrap)
    out = np.zeros((down, across), dtype=bool)
    for y in ys:
        for x in xs:
            out |= values[y][:, x]
    return out


def grid(elevation: np.ndarray, land: np.ndarray, water: Optional[np.ndarray],
         nodes: int, wrap: bool = False, spread: bool = False,
         wrap_rows: bool = False) -> Dict[str, np.ndarray]:
    """The node grid of a ground: heights (metres, sea below zero) and the
    water class of each node. With ``spread`` every land node touching a
    ``water`` cell is water (:func:`touching`), so the water's shore (half
    way to the next node, web/flythrough-ring.js ``shoreDistance``) lies
    at or past the map's own: a flat world's map pictures paint the
    water's cells whole, bled half a cell further where scaled smoothly,
    and the viewer gives the bled part back to the land
    (web/flythrough-core.js ``unpaintWater``), so the water's surface must
    cover all of that. The sea keeps the map's coast (spread, a one-cell
    island would sink): its cells are given back to the land whole, and
    the opaque sea hides them past its coast. ``wrap_rows`` joins the
    north and south edges as ``wrap`` joins the east and west (a doughnut
    planet's sheet), so the first and last rows of nodes are one seam."""
    from .continent_views import signed_height
    elevation = np.asarray(elevation, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    finite = np.isfinite(elevation)
    low = float(elevation[finite].min()) if finite.any() else 0.0
    signed = signed_height(np.where(finite, elevation, low), land)
    rows, cols = signed.shape
    across, down = node_shape(cols, rows, nodes)
    heights = resample(signed.astype(np.float64), across, down, wrap, wrap_rows)
    classes = np.where(land, LAND, SEA).astype(np.uint8)
    if water is not None:
        classes = np.where(np.asarray(water, dtype=bool) & land, INLAND, classes).astype(np.uint8)
    out = nearest(classes, across, down, wrap, wrap_rows)
    if water is not None and spread:
        reach = touching(np.asarray(water, dtype=bool) & land, across, down, wrap, wrap_rows)
        out = np.where(reach & (out == LAND), INLAND, out).astype(np.uint8)
    return {"heights": heights, "water": out}


def _width_m(discharge: np.ndarray) -> np.ndarray:
    """world/city_site.py ``river_width_m`` of each flow."""
    from .city_site import RIVER_WIDTH_PER_ROOT_Q
    flow = np.nan_to_num(np.asarray(discharge, dtype=np.float64), nan=0.0)
    return np.clip(RIVER_WIDTH_PER_ROOT_Q * np.sqrt(np.maximum(flow, 0.0)), 3.0, 2500.0)


def river_lines(rivers, cols: int, rows: int, across: int, down: int,
                wrap: bool = False, cell_m: float = 0.0,
                wrap_rows: bool = False) -> Optional[Dict[str, np.ndarray]]:
    """The map's rivers (engine_pack ``Ground.rivers``: each line's cell
    positions ``cols``/``rows``, a cell's centre at whole numbers, source
    first, with its flow ``discharge`` a point or ``discharge_m3s``) on
    the node grid: ``starts`` (each line's first point, and the end) and
    ``points`` (x and y in nodes, the width in metres, the narrowing to the
    source). A river's reaches (split at every confluence) are joined into
    one line through each confluence with the larger stream flowing in
    (:func:`_chains`), so the river turns there as one line and not two
    ends cut across it. Round a ring (``wrap``) a line crossing the seam
    runs on past it, so it stays one line, and round a doughnut's tube
    (``wrap_rows``) the same across the north-south seam. Points closer than half a node
    are thinned;
    a line starting where no other ends (a source, not a confluence)
    narrows to it. A river is as wide as its flow (world/city_site.py
    ``river_width_m``), and at least ``MAP_WIDTH_SHARE`` of a ``cell_m``
    cell times the root of its share of the largest river's flow. The
    largest rivers first, up to ``MAX_RIVER_POINTS``. None when there are
    none."""
    ends = set()
    lines = []
    for river in rivers or ():
        c = np.asarray(river.get("cols", ()), dtype=np.float64)
        r = np.asarray(river.get("rows", ()), dtype=np.float64)
        if c.size < 2 or c.size != r.size:
            continue
        if wrap:
            c = _unwrapped(c, cols)
        if wrap_rows:
            r = _unwrapped(r, rows)
        flow = river.get("discharge")
        flow = (np.asarray(flow, dtype=np.float64) if flow is not None and len(flow) == c.size
                else np.full(c.size, float(river.get("discharge_m3s") or 0.0)))
        lines.append((c, r, flow))
        ends.add(_key(c[-1], r[-1], cols, wrap, rows if wrap_rows else 0))
    if not lines:
        return None
    lines = _chains(lines, cols, wrap, rows if wrap_rows else 0)
    sx, sy = (across - 1) / cols, (down - 1) / rows
    lines.sort(key=lambda line: -float(np.nanmax(line[2])))
    most = max(float(np.nan_to_num(np.nanmax(lines[0][2]))), 1e-9)
    starts, points, total = [0], [], 0
    for c, r, flow in lines:
        x, y = (c + 0.5) * sx, (r + 0.5) * sy
        gap = np.hypot(np.diff(x), np.diff(y))
        along = np.concatenate(([0.0], np.cumsum(gap)))
        # Thinned to about RIVER_POINTS_PER_NODE a node, both ends kept.
        keep = np.unique(np.searchsorted(along, np.arange(0.0, along[-1], 1.0 / RIVER_POINTS_PER_NODE)))
        keep = np.union1d(keep, [0, x.size - 1])
        if keep.size < 2 or along[-1] <= 0.0:
            continue
        if total + keep.size > MAX_RIVER_POINTS:
            break
        width = np.maximum(_width_m(flow[keep]), MAP_WIDTH_SHARE * float(cell_m)
                           * np.sqrt(np.clip(np.nan_to_num(flow[keep]) / most, 0.0, 1.0)))
        if keep.size > 2:
            # The last point is the confluence or the mouth it flows into:
            # the river's own flow, not the water it joins.
            width[-1] = width[-2]
        taper = np.ones(keep.size)
        if _key(c[0], r[0], cols, wrap, rows if wrap_rows else 0) not in ends:
            reach = min(SOURCE_TAPER_NODES, 0.5 * along[-1])
            share = np.clip(along[keep] / max(reach, 1e-6), 0.0, 1.0)
            taper = SOURCE_SHARE + (1.0 - SOURCE_SHARE) * share * share * (3.0 - 2.0 * share)
        points.append(np.stack([x[keep], y[keep], width, taper], axis=1))
        total += keep.size
        starts.append(total)
    if not points:
        return None
    return {"starts": np.asarray(starts, dtype=np.uint32),
            "points": np.concatenate(points).astype(np.float32)}


def _unwrapped(values: np.ndarray, period: int) -> np.ndarray:
    """Positions along a line with every step taken the short way round a
    seam of ``period`` cells, so a line crossing it runs on past it."""
    step = np.diff(values)
    return values[0] + np.concatenate(([0.0], np.cumsum(step - period * np.round(step / period))))


def _key(col: float, row: float, cols: int, wrap: bool, rows: int = 0) -> tuple:
    """A point's key; ``rows`` the north-south period (0: no seam)."""
    return (round(float(col) % cols if wrap else float(col), 3),
            round(float(row) % rows if rows else float(row), 3))


def _chains(lines, cols: int, wrap: bool, rows: int = 0):
    """Reaches (``(cols, rows, flows)``, source or confluence first)
    joined into rivers: a reach runs on into the reach starting where it
    ends when it is the largest of the streams ending there, so each river
    is one line from its source to its mouth and its tributaries end on
    it."""
    starting: Dict[tuple, list] = {}
    ending: Dict[tuple, list] = {}
    for index, (c, r, flow) in enumerate(lines):
        starting.setdefault(_key(c[0], r[0], cols, wrap, rows), []).append(index)
        ending.setdefault(_key(c[-1], r[-1], cols, wrap, rows), []).append(index)
    onward: Dict[int, int] = {}
    for key, downstream in starting.items():
        upstream = ending.get(key)
        if upstream and len(downstream) == 1:
            # The largest by its own flow (its last point is the confluence's).
            onward[max(upstream, key=lambda k: float(np.nan_to_num(lines[k][2][-2])))] = downstream[0]
    fed = set(onward.values())
    out, used = [], set()
    for head in [k for k in range(len(lines)) if k not in fed] + [k for k in fed]:
        if head in used:
            continue
        c, r, flow = (np.copy(a) for a in lines[head])
        used.add(head)
        k = head
        while k in onward and onward[k] not in used:
            k = onward[k]
            used.add(k)
            nc, nr, nf = lines[k]
            shift = cols * np.round((c[-1] - nc[0]) / cols) if wrap else 0.0
            lift = rows * np.round((r[-1] - nr[0]) / rows) if rows else 0.0
            c = np.concatenate((c, nc[1:] + shift))
            r = np.concatenate((r, nr[1:] + lift))
            flow = np.concatenate((flow, nf[1:]))
        out.append((c, r, flow))
    return out


def flat_rivers(world_dir: str, river: np.ndarray, wrap: bool = False, wrap_rows: bool = False):
    """A flat world's rivers as the map draws them: each reach (world/flat_atlas.py
    ``river_reaches``, from a source or a confluence to the next one or its
    mouth, ending on the cell it flows into) through its cells' centres,
    eased along itself. Its receivers and flows are its archive's
    (``channel_receiver``, ``discharge_mean_m3s``), else its flat_world.npz's."""
    from .flat_atlas import river_reaches
    rows, cols = river.shape
    found = {}
    for name, keys in (("world_data.npz", ("channel_receiver", "discharge_mean_m3s")),
                       ("flat_world.npz", ("downstream", "discharge_m3s"))):
        path = os.path.join(world_dir, name)
        if len(found) == 2 or not os.path.isfile(path):
            continue
        with np.load(path, allow_pickle=False) as archive:
            for role, key in zip(("down", "flow"), keys):
                if role not in found and key in archive.files and archive[key].size == river.size:
                    found[role] = np.asarray(archive[key])
    if len(found) < 2 or not river.any():
        return []
    reaches = river_reaches(river, found["down"], np.zeros(river.size), found["flow"])
    flow = np.asarray(found["flow"], dtype=np.float64).reshape(-1)
    out = []
    for reach in reaches:
        path = np.asarray(reach["path"], dtype=np.int64)
        r, c = np.divmod(path, cols)
        r, c = r.astype(np.float64), c.astype(np.float64)
        if wrap:
            c = _unwrapped(c, cols)
        if wrap_rows:
            r = _unwrapped(r, rows)
        if path.size >= 3:
            for _ in range(EASE_PASSES):
                c[1:-1] = 0.25 * c[:-2] + 0.5 * c[1:-1] + 0.25 * c[2:]
                r[1:-1] = 0.25 * r[:-2] + 0.5 * r[1:-1] + 0.25 * r[2:]
        out.append({"cols": c, "rows": r, "discharge": flow[path]})
    return out


def _pack(header: Dict[str, Any], heights: np.ndarray, classes: np.ndarray,
          lines: Optional[Dict[str, np.ndarray]], cells: Optional[np.ndarray] = None,
          lakes: Optional[np.ndarray] = None, sea: Optional[np.ndarray] = None) -> bytes:
    if lines is not None:
        header["rivers"] = {"lines": int(lines["starts"].size - 1), "points": int(lines["points"].shape[0])}
    if lines is None:
        cells = None
    if cells is not None:
        header["river_cells"] = [int(cells.shape[1]), int(cells.shape[0])]
    text = json.dumps(header, ensure_ascii=False).encode("utf-8")
    pad = (-(8 + len(text))) % 4
    parts = [MAGIC, struct.pack("<I", len(text) + pad), text, b" " * pad,
             np.ascontiguousarray(heights, dtype="<f4").tobytes(),
             np.ascontiguousarray(classes, dtype=np.uint8).tobytes()]
    if lines is not None:
        parts.append(b"\0" * ((-classes.size) % 4))
        parts.append(np.ascontiguousarray(lines["starts"], dtype="<u4").tobytes())
        parts.append(np.ascontiguousarray(lines["points"], dtype="<f4").tobytes())
    if cells is not None:
        cells = np.asarray(cells, dtype=bool)
        lakes = np.zeros_like(cells) if lakes is None else np.asarray(lakes, dtype=bool)
        sea = np.zeros_like(cells) if sea is None else np.asarray(sea, dtype=bool)
        for mask in (cells, lakes, sea):
            parts.append(np.packbits(mask.reshape(-1), bitorder="little").tobytes())
    return b"".join(parts)


def _latitude(frame: Mapping[str, Any]) -> float:
    value = frame.get("lat0")
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else FLAT_LATITUDE


def payload(ground, nodes: int, axial_tilt_deg: float) -> bytes:
    """The packed ground of an engine-pack ``Ground``: its rivers as lines
    where it has them (its lakes alone as water), else as water nodes."""
    rows, cols = np.asarray(ground.elevation).shape
    across, down = node_shape(cols, rows, nodes)
    lines = (river_lines(ground.rivers, cols, rows, across, down, cell_m=float(ground.cell_m))
             if ground.lake is not None else None)
    built = grid(ground.elevation, ground.land, ground.lake if lines is not None else ground.water, nodes)
    heights, water = built["heights"], built["water"]
    down, across = heights.shape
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
    if ground.scope == "planet":
        header["frame"] = ground.frame
    return _pack(header, heights, water, lines)


def planet_payload(world_dir: str, lat: float, lon: float, nodes: Any = None) -> bytes:
    """A north-up patch centred on the title camera, including sea and poles."""
    from .animation_exports import axial_tilt
    from .engine_pack import Ground
    from .field_source import WorldFieldSource, resample_global
    from .frames import LAEAFrame
    from .ui_text import Text

    if not (math.isfinite(lat) and abs(lat) <= 90 and math.isfinite(lon)):
        raise ValueError(Text("Give a latitude and longitude on the map"))
    detail = choose_nodes(nodes)
    source = WorldFieldSource(world_dir)
    fields = source.fields(["elevation", "land", "lake"])
    if "elevation" not in fields or "land" not in fields:
        raise FileNotFoundError(Text("This world has no saved heights. Rebuild it first."))
    width = fields["elevation"].shape[1]
    radius = source.radius_km
    # About fourteen degrees across. Sample at the source resolution, with
    # a small minimum for a smooth coast on old, coarse saved worlds.
    span = radius / 4
    side = min(detail - 1, max(32, round(width / (4 * math.tau))))
    frame = LAEAFrame(lat, lon, span / side, side, side, radius)
    values = resample_global({k: fields[k] for k in ("elevation", "land", "lake") if k in fields}, frame)
    ground = Ground(name="", scope="planet", elevation=values["elevation"], land=values["land"],
                    water=values.get("lake"), cell_m=1000 * frame.cell_km,
                    frame={"lat0": lat, "lon0": frame.lon0, "radius_km": radius,
                           "cell_km": frame.cell_km, "width": side, "height": side,
                           "x_min_km": frame.x_min_km, "y_max_km": frame.y_max_km})
    return payload(ground, detail, axial_tilt(world_dir))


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
    screens and their turning direction, the lighting cycle).

    A doughnut planet's sheet wraps both ways (the first and last rows of
    nodes are one seam round the tube too), and the header's ``torus``
    carries the major and minor radii the viewer wraps it onto, the tube's
    section (world/torus_shape.py ``TubeShape.series``) and the day its
    sun turns in (web/flythrough-torus.js)."""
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
        lake = np.asarray(archive["lake"], dtype=bool) if "lake" in archive.files else None
        river = np.asarray(archive["is_river"], dtype=bool) if "is_river" in archive.files else None
    ring = str(getattr(cfg, "flat_edge", "")) == "ring"
    torus = str(getattr(cfg, "flat_edge", "")) == "torus"
    # A ring's floor closes east to west; a doughnut's sheet both ways.
    wrap = ring or torus
    rows, cols = elevation.shape
    nodes = choose_nodes(nodes)
    across, down = node_shape(cols, rows, nodes)
    width_m = float(cfg.flat_width_km) * 1000.0
    height_m = float(cfg.flat_height_km) * 1000.0
    lines = (river_lines(flat_rivers(world_dir, river, wrap=wrap, wrap_rows=torus), cols, rows, across, down,
                         wrap=wrap, cell_m=width_m / cols, wrap_rows=torus)
             if river is not None else None)
    water = lake
    if lines is None and river is not None:
        water = river if lake is None else lake | river
    built = grid(elevation, land, water, nodes, wrap=wrap, spread=lines is not None, wrap_rows=torus)
    heights, classes = built["heights"], built["water"]
    down, across = heights.shape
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
    if torus:
        from .torus_world import clean_radii, spin_hours, tube_of
        major, minor = clean_radii(cfg.torus_major_km, cfg.torus_minor_km)
        header["scope"] = "torus"
        header["axial_tilt_deg"] = round(float(cfg.axial_tilt_deg), 3)
        header["torus"] = {"major_m": round(major * 1000.0, 3), "minor_m": round(minor * 1000.0, 3),
                           "day_hours": round(spin_hours(cfg), 6), "tube": tube_of(cfg).series()}
    if ring:
        habitat = properties(cfg)
        header["ring"] = {
            "radius_m": round(width_m / (2.0 * math.pi), 3),
            "rim_height_m": float(habitat["rim_height_m"]),
            "air_holder": habitat["air_holder"],
            "light": habitat["light_source"],
            "daylight": float(habitat["daylight_fraction"]),
            "screens": int(habitat["screens"]) or 1,
            "direction": -1 if cfg.rotation_direction == "retrograde" else 1,
            "cycle_hours": float(habitat["cycle_hours"]),
        }
        if cfg.ring_wall_wear != "none":
            header["ring"]["wall_wear"] = cfg.ring_wall_wear
    return _pack(header, heights, classes, lines, river, lake, ~land)
