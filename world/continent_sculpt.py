"""Sculpting both ways: the continent through the world, the world through
the continent (docs/continent-maps.md, phase C9).

**One edit list.** An edit painted on a continent map is kept where every
other sculpt is, in the world's own ``overrides.json``: one
``elevation_nudges`` record in latitude and longitude, with the map and the
detail it was made at (``made_on``). It is a painted stroke's record
(world/sculpt_stroke.py) with ``mode: "fold"`` and two things more:

* ``made_on``: the map (a continent's number), its level and its cell size
  in km, so a review can say where it was made and which maps it updates.
* ``fold``: what it does to the world, measured on the continent's own fine
  ground when it was made. The stroke is applied to the continent's fine
  cells; its change is averaged over each world cell's fine cells, and
  those averages, in metres, are the world's edit (the blank canvas's HD
  patch folds back the same way, ``foldRegion`` in web/world-canvas-hd.js).

**Continent to world.** The world applies a fold as the per-cell change it
holds (:func:`apply_fold`), in its place in the edit list, and is rebuilt as
after any sculpt, locally where it can be. A stroke finer than a world cell
changes the world's mean a little; its full shape lives on the continent.

**World to continent.** A continent's tiles are rebuilt from the world
(world/continent_generation.py), so every world edit reaches them as the
smooth change of the world's cells it is. A tile whose share of the world
did not change keeps its bytes. A stroke's fold keeps its footprint
(:func:`held_folds`): the tiles read the world with each fold's change
taken out of its cells, and lay the stroke again whole on their fine
ground (:func:`lay_on`), in the order the edits were made, where it was
painted. The world's cells under the stroke are kept to the world's height
less the fold plus the stroke's own mean over them, so a world cell's mean
over all its fine cells is the world's again (rule 1 of the plan, both
ways), and the ground away from the stroke is built from exactly what it
was built from before it: a tile the stroke does not reach reads the same
world. The fine shape of every continent edit stands on top of the world's
later edits. Because the strokes are kept in latitude and longitude they
survive a world rebuild and a change of the continent's detail.

A moved island, and a stroke whose fold would carry a world cell across
the sea's level (new land the world now holds, or land it drowned), is
laid as before, less its mean over every world cell, which already holds
it (docs/scientific-evidence/stroke-footprint-2026-10-30).

On a map coarser than the one a stroke was painted on (a region's first
step, under its finer steps), the stroke is measured at the detail it was
painted at and averaged over each coarser cell, and laid after the
erosion: the coarser cells hold its mean where it lies, and the finer step
erodes its shape.

A raise or lower stroke's change does not depend on the ground under it, so
its fine shape is laid on again exactly. A flatten, smooth or terrace
stroke's is measured again on the ground the tile is building, which
already holds the stroke's mean: the shape comes back the same, its depth
can differ a little where the ground did.

Nothing here writes a file.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import coast_lasso, sculpt_height, sculpt_terrace
from .sculpt_sheet import stroke_sheet
from .ui_text import Text
from .sculpt_stroke import (KEEP_COAST_MARGIN_M, MIN_PRESSURE_SIZE, MIN_RADIUS_KM,
                            SMOOTH_LENGTH_SHARE,
                            STROKE_TOOLS, WOODLAND_TOOLS, CLIFF_FACE_SHARE, PortableNoise,
                            WEATHER_FILL, cliff_face, falloff, noise_frequency, shore_share,
                            terrace, validate_stroke)

#: The mode of a record made on a continent map.
FOLD_MODE = "fold"
#: The painted tools that move the ground; forests and clearings paint the
#: world's biomes and are kept as the world's own strokes. Erode routes the
#: whole planet's water (sculpt_stroke.eroded_ground), which a continent's
#: own cells do not hold, so it is painted on the World map.
TOOLS = tuple(tool for tool in STROKE_TOOLS
              if tool not in WOODLAND_TOOLS and tool != "erode")
#: The strokes whose new land out at sea stands, as a moved island does.
LAND_MAKING_TOOLS = ("raise", "mountains", "land", "cliff", coast_lasso.TOOL)
#: The maps an edit can be made on besides the world: a continent's, and a
#: region's (world/region_sculpt.py), at one of its nested steps.
MAPS = ("continent", "region")
#: The smallest brush on a region map, in km: a few of a 50-mile region's
#: finest simulated cells (the world's own strokes stop at 5 km).
REGION_MIN_RADIUS_KM = 0.1
#: Most world cells one edit may change: a stroke across a whole continent.
MAX_FOLD_CELLS = 250_000
#: The fold's metres are kept to the millimetre; a smaller mean is none.
FOLD_DIGITS = 3
#: Most fine cells a stroke's box may hold on one map (about 1,500 square).
MAX_BOX_CELLS = 2_250_000
#: Most strokes pending before one being measured.
MAX_PENDING = 200
#: Most metres each sea cell round a moved region island gives back so the
#: cell above keeps its mean (:func:`lay_on`); the island takes the rest.
ISLAND_SEA_SHARE_M = 100.0
#: An edit laid where it was painted, on ground built without it
#: (:func:`held_folds`), rather than less its mean over each coarser cell.
FOOTPRINT = "footprint"
#: Most points a side a coarser map's cell measures a finer stroke at.
MAX_SUBSAMPLES = 8


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def is_fold(operation: Any) -> bool:
    return isinstance(operation, Mapping) and operation.get("mode") == FOLD_MODE


def _made_on(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping) or value.get("map") not in MAPS:
        raise ValueError("A continent edit says which map it was made on")
    if value.get("map") == "region":
        return _made_on_region(value)
    try:
        number = int(value.get("number"))
        detail = float(value.get("detail_km"))
    except (TypeError, ValueError) as exc:
        raise ValueError("A continent edit names its continent and its detail") from exc
    if number < 1 or not (math.isfinite(detail) and detail > 0.0):
        raise ValueError("A continent edit names its continent and its detail")
    return {"map": str(value["map"]), "number": number,
            "level": str(value.get("level") or "standard")[:20],
            "detail_km": round(detail, 4)}


def _made_on_region(value: Mapping[str, Any]) -> Dict[str, Any]:
    import re
    from .region_maps import DETAIL_LEVELS
    rid = str(value.get("region") or "")
    level = str(value.get("level") or "")
    if not re.fullmatch(r"r[0-9a-f]{10}", rid) or level not in DETAIL_LEVELS:
        raise ValueError("A region edit names its region and detail level")
    try:
        step = int(value.get("step"))
        detail = float(value.get("detail_km"))
    except (TypeError, ValueError) as exc:
        raise ValueError("A region edit names the step and detail it was painted at") from exc
    if step < 0 or not (math.isfinite(detail) and detail > 0.0):
        raise ValueError("A region edit names the step and detail it was painted at")
    return {"map": "region", "region": rid, "level": level, "step": step,
            "detail_km": round(detail, 6)}


def _min_radius(operation: Mapping[str, Any]) -> float:
    where = operation.get("made_on")
    return (REGION_MIN_RADIUS_KM if isinstance(where, Mapping) and where.get("map") == "region"
            else MIN_RADIUS_KM)


def _moves_island(operation: Mapping[str, Any]) -> bool:
    from .region_island_moves import TOOL
    return str(operation.get("tool") or "") == TOOL


def validate_fold(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """The stroke's parameters (``sculpt_stroke.validate_stroke``), or a
    moved region island's (world/region_island_moves.py), once the record's
    map and fold are checked; ``ValueError`` when it is not one."""
    if _moves_island(operation):
        from .region_island_moves import validate_move
        params = validate_move(operation)
    else:
        params = validate_stroke(operation, min_radius_km=_min_radius(operation))
        if params["tool"] not in TOOLS:
            raise ValueError("A continent edit moves the ground: forests are painted on the world")
        if params["fill"] == "whole" and params.get("area") is None:
            raise ValueError(Text("A whole-region pass needs its region outline"))
    _made_on(operation.get("made_on"))
    fold = operation.get("fold")
    if not isinstance(fold, Mapping):
        raise ValueError("A continent edit carries what it does to the world")
    shape = fold.get("grid")
    cells = fold.get("cells")
    delta = fold.get("delta_m")
    if not (isinstance(shape, Sequence) and len(shape) == 2
            and all(isinstance(v, int) and v > 0 for v in shape)):
        raise ValueError("A continent edit's fold names the world's grid")
    if not (isinstance(cells, Sequence) and isinstance(delta, Sequence)
            and len(cells) == len(delta) <= MAX_FOLD_CELLS):
        raise ValueError("A continent edit's fold is its cells and their change")
    size = int(shape[0]) * int(shape[1])
    index = np.asarray(cells, dtype=np.int64) if len(cells) else np.zeros(0, np.int64)
    change = np.asarray(delta, dtype=np.float64) if len(delta) else np.zeros(0)
    if index.size and (index.min() < 0 or index.max() >= size or np.any(np.diff(index) <= 0)):
        raise ValueError("A continent edit's fold cells are the world's, each once, in order")
    if not np.all(np.isfinite(change)) or np.any(np.abs(change) > 20000.0):
        raise ValueError("A continent edit's fold changes the ground by finite metres")
    return params


def made_on(operation: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Where an edit was made, or None for the world map. A landmass moved
    from a region map (world/region_island_moves.py) is the world's own
    ``island_move`` record and says where it was made too."""
    moved_landmass = (isinstance(operation, Mapping) and operation.get("mode") == "island_move"
                      and isinstance(operation.get("made_on"), Mapping))
    if not (is_fold(operation) or moved_landmass):
        return None
    try:
        return _made_on(operation.get("made_on"))
    except ValueError:
        return None


def apply_fold(grid, out: np.ndarray, operation: Mapping[str, Any],
               gravity_ms2: Optional[float] = None) -> None:
    """A continent edit on the world, in place: each world cell changed by
    the mean of the fine change over it. On another grid than the one it was
    folded on (a world rebuilt at another resolution), the stroke itself is
    painted on the world instead, on a planet of ``gravity_ms2``."""
    fold = operation.get("fold") or {}
    shape = tuple(int(v) for v in fold.get("grid") or ())
    if shape == tuple(out.shape):
        cells = np.asarray(fold.get("cells") or [], dtype=np.int64)
        if cells.size:
            flat = out.reshape(-1)
            flat[cells] += np.asarray(fold.get("delta_m"), dtype=np.float64)
        return
    if _moves_island(operation):
        # Measured on a region's own cells; on another world grid it has no
        # stroke to paint, and the region shows it when next brought up to
        # date.
        return
    from .sculpt_stroke import apply_stroke
    apply_stroke(grid, out, {**operation, "mode": "stroke"}, gravity_ms2)


def describe(operation: Mapping[str, Any], names: Mapping[Any, str] | None = None) -> str:
    """The edit in the review's words: where it was made and what it does."""
    where = made_on(operation) or {}
    fold = operation.get("fold") or {}
    count = len(fold.get("cells") or ())
    if where.get("map") == "region":
        place = (names or {}).get(where["region"]) or "region"
    else:
        name = (names or {}).get(int(where.get("number") or 0))
        place = name or f"continent {where.get('number')}"
    if _moves_island(operation):
        return (f"Island moved on the {place} map at {float(where.get('detail_km') or 0):g} km, "
                f"changing {count:,} world cell{'s' if count != 1 else ''}")
    return (f"{str(operation.get('tool') or 'stroke').capitalize()} stroke on the {place} map "
            f"at {float(where.get('detail_km') or 0):g} km, changing {count:,} world "
            f"cell{'s' if count != 1 else ''}")


# ---------------------------------------------------------------------------
# A stroke on any cells of the sphere
# ---------------------------------------------------------------------------

def _unit(lat, lon) -> np.ndarray:
    a, b = np.radians(np.asarray(lat, dtype=float)), np.radians(np.asarray(lon, dtype=float))
    return np.stack([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)], axis=-1)


def _points(params: Mapping[str, Any]) -> List[Tuple[float, float]]:
    if params.get("polygon"):
        return [(float(lat), float(lon)) for lat, lon in params["polygon"]]
    return [(float(lat), float(lon)) for lat, lon, _p in params["nodes"]]


def box_on(frame, params: Mapping[str, Any], row0: int, row1: int, col0: int, col1: int,
           pad_cells: int = 0) -> Optional[Tuple[slice, slice]]:
    """The rows and columns, of ``row0:row1`` by ``col0:col1`` of ``frame``'s
    plane, a stroke can reach: its points' box on the plane grown by twice
    its radius (an equal-area plane stretches distance up to about that) and
    ``pad_cells``; None when it reaches none of them. Slices are relative to
    ``row0`` and ``col0``."""
    if params["tool"] == "deterrace":
        pad_cells = max(pad_cells, sculpt_terrace.TREAD_CELLS + 1)
    if params.get("fill") == "whole":
        area = params["area"]
        if (area.lat0, area.lon0) != (frame.lat0, frame.lon0):
            # A plane rectangle on one map is curved on another. The
            # weights check the stored extent in its own projection.
            return slice(0, row1 - row0), slice(0, col1 - col0)
        x0, x1, y0, y1 = area.bounds_km
        cell = frame.cell_km
        top = max(row0, math.floor((frame.y_max_km - y1) / cell) - pad_cells)
        bottom = min(row1, math.ceil((frame.y_max_km - y0) / cell) + pad_cells)
        left = max(col0, math.floor((x0 - frame.x_min_km) / cell) - pad_cells)
        right = min(col1, math.ceil((x1 - frame.x_min_km) / cell) + pad_cells)
        if top >= bottom or left >= right:
            return None
        return slice(top - row0, bottom - row0), slice(left - col0, right - col0)
    points = _points(params)
    lat = np.array([p[0] for p in points])
    lon = np.array([p[1] for p in points])
    x, y = frame.forward_km(lat, lon)
    if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
        return None
    cell = float(frame.cell_km)
    reach = 2.0 * float(params["radius_km"]) / cell + 2 + int(pad_cells)
    cols = (x - frame.x_min_km) / cell
    rows = (frame.y_max_km - y) / cell
    top = max(int(math.floor(rows.min() - reach)), row0)
    bottom = min(int(math.ceil(rows.max() + reach)) + 1, row1)
    left = max(int(math.floor(cols.min() - reach)), col0)
    right = min(int(math.ceil(cols.max() + reach)) + 1, col1)
    if top >= bottom or left >= right:
        return None
    return slice(top - row0, bottom - row0), slice(left - col0, right - col0)


def _polygon_weights(params, lat, lon) -> np.ndarray:
    """A filled stroke's weight: 1 inside its corners (even-odd, straight in
    latitude and longitude, tried a turn of the world either side), feathered
    inward from its edges when asked (``sculpt_stroke.polygon_weights``)."""
    corners = params["polygon"]
    inside = np.zeros(lat.shape, dtype=bool)
    for turn in (-360.0, 0.0, 360.0):
        x = lon + turn
        hit = np.zeros(lat.shape, dtype=bool)
        j = len(corners) - 1
        for i in range(len(corners)):
            yi, xi = corners[i]
            yj, xj = corners[j]
            crosses = (yi > lat) != (yj > lat)
            with np.errstate(divide="ignore", invalid="ignore"):
                at = (xj - xi) * (lat - yi) / (yj - yi) + xi
            hit ^= crosses & (x < at)
            j = i
        inside |= hit
    weights = inside.astype(np.float64)
    if params.get("polygon_falloff") != "inward-v1" or not inside.any():
        return weights
    radius_km = float(params["radius_km"])
    planet = float(params["planet_radius_km"])
    rr = np.nonzero(inside)
    clat, clon = lat[rr], lon[rr]
    sheet = params.get("sheet")
    if sheet:
        # A flat sheet's degree is its own km across and down, the same
        # everywhere: no latitude narrows it.
        km_per_degree = sheet[1] / 180.0
        scale = np.full(clat.shape, (sheet[0] / 360.0) / km_per_degree)
    else:
        scale = np.cos(np.radians(clat))
        km_per_degree = math.pi * planet / 180.0
    distance = np.full(clat.shape, radius_km, dtype=np.float64)
    for (ay, ax), (by, bx) in zip(corners, corners[1:] + corners[:1]):
        dx, dy = (bx - ax) * scale, by - ay
        length_sq = dx * dx + dy * dy
        for turn in (-360.0, 0.0, 360.0):
            sx, sy = (ax - clon - turn) * scale, ay - clat
            along = np.clip(np.divide(-(sx * dx + sy * dy), length_sq,
                                      out=np.zeros_like(clat), where=length_sq > 0.0), 0.0, 1.0)
            distance = np.minimum(distance, np.hypot(sx + along * dx, sy + along * dy)
                                  * km_per_degree)
    weights[rr] = falloff(np.maximum(0.0, 1.0 - distance / radius_km), params["hardness"])
    return weights


def _brush_point(params, lat, lon):
    """A disc stroke lives on its face. Homogeneous (x, y, 1) lets
    segment projection and the signed side test work on either surface."""
    if not params.get("disc_face"):
        return _unit(lat, lon)
    from .crisp_coasts import disc_xy
    back = params["disc_face"] == "back"
    x, y = disc_xy(-lat if back else lat, -lon if back else lon, params["planet_radius_km"])
    return np.stack((x, y, np.ones_like(x)), axis=-1)


def _sheet_offsets(params, lat, lon):
    """(east, north) chart km from the stroke's first node on a flat sheet."""
    from .sculpt_sheet import chart_offsets
    lat0, lon0 = params["nodes"][0][:2]
    return chart_offsets(params["sheet"], lat0, lon0, lat, lon)


def _radial_distance(params, lat, lon):
    if params.get("sheet"):
        return np.hypot(*_sheet_offsets(params, lat, lon))
    point = _brush_point(params, lat, lon)
    centre = _brush_point(params, *params["nodes"][0][:2])
    if params.get("disc_face"):
        return np.hypot(point[..., 0] - centre[0], point[..., 1] - centre[1])
    return np.arccos(np.clip(point @ centre, -1.0, 1.0)) * params["planet_radius_km"]


def _stamp_frame(params, lat, lon):
    from . import sculpt_stamp
    from .landform_stamps import turn_km
    if params.get("sheet"):
        right, up = turn_km(*_sheet_offsets(params, lat, lon), params["bearing_deg"])
    elif not params.get("disc_face"):
        return sculpt_stamp.frame(params, _unit(lat, lon), params["planet_radius_km"])
    else:
        delta = _brush_point(params, lat, lon) - _brush_point(params, *params["nodes"][0][:2])
        right, up = turn_km(delta[..., 0], delta[..., 1], params["bearing_deg"])
    ex, ey = params["stamp_extent"]
    return right / (params["radius_km"] * ex), up / (params["radius_km"] * ey)


#: Strokes laid on a flat sheet's continent or region map in straight chart
#: km (:func:`_sheet_weights`, since eca734527). A build of a flat world's
#: map that laid strokes and does not carry this was laid on a sphere, its
#: brushes stretched into ellipses: it reads Out of date, and its Update
#: lays them round (world/continents.py ``status_of``,
#: world/region_generation.py ``level_status``).
SHEET_STROKES = "sheet-km-1"


def sheet_strokes_held(stored_marker, tiles) -> bool:
    """Whether a flat world's build laid strokes on a sphere: it laid some
    (a tile's ``edits`` count) and does not carry :data:`SHEET_STROKES`."""
    if stored_marker == SHEET_STROKES:
        return False
    return any(int((tile or {}).get("edits") or 0) > 0 for tile in tiles or ())


def cell_weights(params: Mapping[str, Any], lat: np.ndarray, lon: np.ndarray,
                 cell_km: float) -> np.ndarray:
    """A stroke's weight in [0, 1] on cells at ``lat``, ``lon`` (degrees, any
    shape): the capsule its path sweeps on the sphere through the brush's
    falloff, combined by maximum along the stroke, with its pressure and a
    cliff's face, as ``sculpt_stroke.stroke_weights`` weighs a world's cells."""
    if params.get("fill") == "whole":
        return sculpt_terrace.area_mask(params["area"], lat, lon, params["planet_radius_km"])
    if params.get("polygon"):
        return _polygon_weights(params, lat, lon)
    if params["tool"] == "stamp":
        from . import sculpt_stamp
        u, v = _stamp_frame(params, lat, lon)
        return sculpt_stamp.edge_weights(params, u, v)
    if params["tool"] in ("landform", "island_outline"):
        from .landform_stamps import cell_weight
        return cell_weight(params, lat, lon)
    if params.get("sheet"):
        return _sheet_weights(params, lat, lon, cell_km)
    planet = float(params["planet_radius_km"])
    radius_km = float(params["radius_km"])
    xyz = _brush_point(params, lat, lon)
    nodes = params["nodes"]
    vectors = [_brush_point(params, a, b) for a, b, _p in nodes]
    segments = [(0, 0)] if len(vectors) == 1 else [(k, k + 1) for k in range(len(vectors) - 1)]
    size_by_pressure = params["pressure"] in ("size", "both")
    strength_by_pressure = params["pressure"] in ("strength", "both")
    cliff = params["tool"] == "cliff"
    flip = -1.0 if params.get("side") == "right" else 1.0
    weights = np.zeros(lat.shape, dtype=np.float64)
    nearest = np.full(lat.shape, np.inf) if cliff else None
    for a, b in segments:
        start, end = vectors[a], vectors[b]
        pa, pb = nodes[a][2], nodes[b][2]
        chord = end - start
        chord_sq = float(np.dot(chord, chord))
        if chord_sq <= 1e-18:
            along = np.zeros(lat.shape, dtype=np.float64)
            nearest_point = start
            side = np.ones(lat.shape, dtype=np.float64)
        else:
            start_dot_chord = float(np.dot(start, chord))
            to_chord = xyz @ chord
            along = np.clip((to_chord - start_dot_chord) / chord_sq, 0.0, 1.0)
            nearest_point = start + along[..., None] * chord
            side = np.where(xyz @ np.cross(start, end) >= 0.0, flip, -flip)
        if params.get("disc_face"):
            distance = np.hypot(xyz[..., 0] - nearest_point[..., 0], xyz[..., 1] - nearest_point[..., 1])
        else:
            # The angle through atan2 of the cross and dot products, not arccos
            # of the cosine: a cosine near 1 (a cell on the brush's line) loses
            # half its digits to arccos, and the last bit NumPy's dot product
            # rounds the other way on another platform moves a cliff's face by
            # centimetres. atan2 of the cross, which is exactly zero when the
            # cell is the segment's own point, keeps the distance to noise.
            cross = np.cross(xyz, nearest_point)
            distance = np.arctan2(np.sqrt(np.einsum("...k,...k->...", cross, cross)),
                                  np.einsum("...k,...k->...", xyz, nearest_point)) * planet
        pressure = pa + (pb - pa) * along
        size = (MIN_PRESSURE_SIZE + (1.0 - MIN_PRESSURE_SIZE) * pressure
                if size_by_pressure else 1.0)
        weight = falloff(distance / (radius_km * size), params["hardness"])
        if strength_by_pressure:
            weight = weight * pressure
        np.maximum(weights, weight, out=weights)
        if cliff:
            closer = distance < np.abs(nearest)
            nearest = np.where(closer, side * distance, nearest)
    if cliff:
        weights *= cliff_face(nearest, max(float(cell_km), radius_km * CLIFF_FACE_SHARE))
    return weights


def _sheet_weights(params: Mapping[str, Any], lat: np.ndarray, lon: np.ndarray,
                   cell_km: float) -> np.ndarray:
    """:func:`cell_weights` on a flat sheet (a flat world, a ring, a
    doughnut): each segment's capsule in straight chart km, unwrapped round
    the segment's middle as world/sculpt_sheet.py ``segments`` does, so a
    brush is as round on a continent or region map as on the World map."""
    from .sculpt_sheet import chart_offsets
    sheet = params["sheet"]
    radius_km = float(params["radius_km"])
    nodes = params["nodes"]
    pairs = list(zip(nodes, nodes[1:])) or [(nodes[0], nodes[0])]
    size_by_pressure = params["pressure"] in ("size", "both")
    strength_by_pressure = params["pressure"] in ("strength", "both")
    cliff = params["tool"] == "cliff"
    flip = -1.0 if params.get("side") == "right" else 1.0
    weights = np.zeros(lat.shape, dtype=np.float64)
    nearest = np.full(lat.shape, np.inf) if cliff else None
    for a, b in pairs:
        dx, dy = (float(v) for v in chart_offsets(sheet, a[0], a[1], b[0], b[1]))
        # The cell's offset from the segment's middle, then from its start.
        mid_lat = a[0] + dy / 2.0 * 180.0 / sheet[1]
        mid_lon = a[1] + dx / 2.0 * 360.0 / sheet[0]
        east, north = chart_offsets(sheet, mid_lat, mid_lon, lat, lon)
        u, v = east + dx / 2.0, north + dy / 2.0
        length_sq = dx * dx + dy * dy
        along = (np.clip((u * dx + v * dy) / length_sq, 0.0, 1.0) if length_sq > 1e-18
                 else np.zeros(lat.shape, dtype=np.float64))
        distance = np.hypot(u - dx * along, v - dy * along)
        side = np.where(dx * v - dy * u >= 0.0, flip, -flip) if length_sq > 1e-18 else 1.0
        pressure = a[2] + (b[2] - a[2]) * along
        size = (MIN_PRESSURE_SIZE + (1.0 - MIN_PRESSURE_SIZE) * pressure
                if size_by_pressure else 1.0)
        weight = falloff(distance / (radius_km * size), params["hardness"])
        if strength_by_pressure:
            weight = weight * pressure
        np.maximum(weights, weight, out=weights)
        if cliff:
            closer = distance < np.abs(nearest)
            nearest = np.where(closer, side * distance, nearest)
    if cliff:
        weights *= cliff_face(nearest, max(float(cell_km), radius_km * CLIFF_FACE_SHARE))
    return weights


def _blurred(z: np.ndarray, cells: int) -> np.ndarray:
    from .regional_refinement_places import _box_mean
    return _box_mean(_box_mean(z, cells), cells)


def stroke_ground(params: Mapping[str, Any], z: np.ndarray, lat: np.ndarray, lon: np.ndarray,
                  cell_km: float, reached: Optional[np.ndarray] = None) -> np.ndarray:
    """``z`` (fine cells at ``lat``, ``lon``) with one stroke applied: the
    world's tools (``sculpt_stroke.apply_stroke``) on cells of ``cell_km``."""
    z = np.asarray(z, dtype=np.float64)
    weights = cell_weights(params, lat, lon, cell_km)
    if reached is not None:
        weights = np.where(reached, weights, 0.0)
    selected = weights > 0.0
    if params["affect"] == "land":
        selected &= z > 0.0
    elif params["affect"] == "sea":
        selected &= z <= 0.0
    out = z.copy()
    if not selected.any():
        return out
    tool = params["tool"]
    w = weights[selected]
    h = z[selected]
    strength = params["strength"]
    delta = params["delta_m"]
    if tool == "crater":
        from .craters import crater_heights
        distance = _radial_distance(params, lat[selected], lon[selected])
        out[selected] = crater_heights(params, h, distance, cell_km)
        return out
    if tool == "stamp":
        from . import sculpt_stamp
        u, v = _stamp_frame(params, lat[selected], lon[selected])
        new = sculpt_stamp.heights(params, h, w, sculpt_stamp.value(params, u, v))
    elif tool in ("landform", "island_outline"):
        from .landform_stamps import paint_cells
        painted = paint_cells(params, z, lat, lon)
        if reached is not None:
            painted = np.where(reached, painted, z)
        return painted
    elif tool == coast_lasso.TOOL:
        new = coast_lasso.heights(params, h, w, _unit(lat[selected], lon[selected]),
                                  params["planet_radius_km"])
    elif params.get("height_mode"):
        new = h + sculpt_height.height_gap(h, params["height_mode"], params["target_m"]) * w * strength
    elif tool in ("raise", "cliff"):
        new = h + w * abs(delta)
    elif tool == "lower":
        new = h - w * abs(delta)
    elif tool in ("smooth", "weather", "shore"):
        length = float(params["radius_km"]) * SMOOTH_LENGTH_SHARE
        soft = _blurred(z, max(1, int(round(length / max(float(cell_km), 1e-6)))))[selected]
        share = (1.0 if tool == "smooth" else shore_share(h) if tool == "shore"
                 else np.where(soft < h, 1.0, WEATHER_FILL))
        new = h + (soft - h) * w * strength * share
    elif tool == "flatten":
        new = h + (params["target_m"] - h) * w * strength
    elif tool == "coast":
        new = h + (0.0 - h) * w * strength
    elif tool in ("land", "sea") and params.get("overwrite"):
        # Overwrite sets the ground to the target both ways
        # (world/sculpt_stroke.OVERWRITE_TOOLS).
        new = h + (params["target_m"] - h) * w * strength
    elif tool == "land":
        target = params["target_m"]
        new = np.where(h < target, h + (target - h) * w * strength, h)
    elif tool == "sea":
        target = params["target_m"]
        new = np.where(h > target, h + (target - h) * w * strength, h)
    elif tool == "terrace":
        new = h + (terrace(h, params["step_m"]) - h) * w * strength
    elif tool == "reterrace":
        target = sculpt_terrace.quantise(h, params["step_m"], params["softness"])
        new = h + (target - h) * w * strength
    elif tool == "deterrace":
        ramps = sculpt_terrace.deterraced_ground(z if reached is None else np.where(reached, z, 0.0))
        new = h + (ramps[selected] - h) * w * strength
    elif tool in ("canyon", "mesa"):
        face = w ** 4
        target = h - abs(delta) if tool == "canyon" else params["target_m"]
        new = np.where(h > 0.0, np.maximum(KEEP_COAST_MARGIN_M,
                                           h + (target - h) * face * strength), h)
    else:  # noise, mountains
        xyz = _unit(lat[selected], lon[selected])
        noise = PortableNoise(params["seed"])
        freq = noise_frequency(params["radius_km"], params["scale_km"] or None,
                               params["planet_radius_km"])
        offset = (params["seed"] % 997) * 0.013
        if tool == "noise":
            texture = noise.fbm(xyz[:, 0], xyz[:, 1], xyz[:, 2], octaves=4, freq=freq,
                                offset=offset)
            new = h + texture * abs(delta) * w * strength
        else:
            texture = noise.ridged(xyz[:, 0], xyz[:, 1], xyz[:, 2], octaves=5, freq=freq,
                                   offset=offset)
            new = h + (0.25 + 0.75 * texture) * abs(delta) * w * strength
    if params["keep_coast"]:
        new = np.where(h > 0.0, np.maximum(new, KEEP_COAST_MARGIN_M),
                       np.minimum(new, -KEEP_COAST_MARGIN_M))
    out[selected] = new
    return out


def snap_caldera(raw: Mapping[str, Any], params: Dict[str, Any], z: np.ndarray,
                 lat: np.ndarray, lon: np.ndarray, reached: np.ndarray
                 ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """A caldera set on the highest ground within its rim of where it was
    placed, on the map's own cells (the World map's Sculptor snaps on the
    world's): the record and its parameters with the centre moved there.
    Any other edit is returned as it is."""
    if params.get("tool") != "crater" or params.get("crater_kind") != "caldera":
        return dict(raw), params
    from .craters import rim_radius_km, summit_near
    distance = _radial_distance(params, lat, lon)
    peak = summit_near(np.where(reached, z, -np.inf), np.where(reached, distance, np.inf),
                       rim_radius_km(params))
    if peak is None:
        return dict(raw), params
    point = {"lat": round(float(lat.ravel()[peak]), 6), "lon": round(float(lon.ravel()[peak]), 6)}
    record = {**dict(raw), "path": [point], "lat": point["lat"], "lon": point["lon"]}
    return record, {**params, "nodes": [(point["lat"], point["lon"], 1.0)]}


def pin_stamp_level(raw: Mapping[str, Any], params: Dict[str, Any], z: np.ndarray,
                    lat: np.ndarray, lon: np.ndarray, reached: np.ndarray
                    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """A stamp whose surface stands on the ground's level, with that level
    measured here, on the map's own cells as they stand, and kept in the
    record: each tile then lays the same surface, where measuring it again
    on the tile's own share of the stamp would leave a step at the tile's
    edge (world/sculpt_stamp.py). Any other edit is returned as it is."""
    from . import sculpt_stamp
    if params.get("tool") == "landform" and params.get("base_m") is None \
            and params.get("stamp_blend") in sculpt_stamp.LEVELLED:
        from .landform_stamps import cell_weight
        weights = np.where(reached, cell_weight(params, lat, lon), 0.0)
        selected = weights > 0.0
        level = round(sculpt_stamp.footing(z[selected], weights[selected]), 3) if selected.any() else 0.0
        return {**dict(raw), "base_m": level}, {**params, "base_m": level}
    if (params.get("tool") != "stamp" or params.get("base_m") is not None
            or params.get("stamp_blend") not in sculpt_stamp.LEVELLED):
        return dict(raw), params
    weights = np.where(reached, cell_weights(params, lat, lon, 0.0), 0.0)
    selected = weights > 0.0
    if params["affect"] == "land":
        selected &= z > 0.0
    elif params["affect"] == "sea":
        selected &= z <= 0.0
    level = round(sculpt_stamp.footing(z[selected], weights[selected]), 3)
    return {**dict(raw), "base_m": level}, {**params, "base_m": level}


def edit_params(operation: Mapping[str, Any], planet_radius_km: float,
                gravity_ms2: Optional[float] = None) -> Dict[str, Any]:
    """A continent or region edit's parameters as :func:`lay_record` lays
    them: a stroke's (:func:`stroke_params`) or a moved region island's."""
    if _moves_island(operation):
        from .region_island_moves import validate_move
        return validate_move(operation)
    return stroke_params({**operation, "mode": "stroke"}, planet_radius_km, gravity_ms2)


def lay_record(params: Mapping[str, Any], z: np.ndarray, lat: np.ndarray, lon: np.ndarray,
               cell_km: float, reached: Optional[np.ndarray] = None,
               lifted: Optional[np.ndarray] = None
               ) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """``z`` with one edit applied (:func:`stroke_ground`, or a moved
    island's ``lay``), and the cells a moved island set down as its land
    (None for a stroke). ``lifted``, when given, is marked where a moved
    island's land stood at its old site."""
    from .region_island_moves import TOOL, lay
    if params.get("tool") == TOOL:
        return lay(params, z, lat, lon, cell_km, reached=reached, lifted=lifted)
    return stroke_ground(params, z, lat, lon, cell_km, reached=reached), None


def stroke_params(operation: Mapping[str, Any], planet_radius_km: float,
                  gravity_ms2: Optional[float] = None) -> Dict[str, Any]:
    """A continent edit's stroke, read as ``validate_stroke`` reads one, with
    the planet's radius its distances are measured on and its surface
    gravity (an impact crater's shape reads it; Earth's when None). On a
    flat world (read inside ``planar_grid.measuring``, as every closer-map
    route and tile build is) its ``sheet`` is the chart its distances are
    straight km on, so a brush keeps its shape at any latitude and near
    the sheet's ends (world/sculpt_sheet.py ``stroke_sheet``)."""
    params = validate_stroke(operation, min_radius_km=_min_radius(operation))
    if params["tool"] not in TOOLS:
        raise ValueError("A continent edit moves the ground: forests are painted on the world")
    if params["fill"] == "whole" and params.get("area") is None:
        raise ValueError(Text("A whole-region pass needs its region outline"))
    if operation.get("disc_face") in ("front", "back"):
        params["disc_face"] = operation["disc_face"]
    sheet = None if params.get("disc_face") else stroke_sheet()
    if sheet is not None:
        params["sheet"] = sheet
    params["planet_radius_km"] = float(planet_radius_km)
    params["gravity_ms2"] = gravity_ms2
    return params


# ---------------------------------------------------------------------------
# Continent to world: the fold
# ---------------------------------------------------------------------------

def world_cells(world_grid, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """The world cell (flat index) holding each fine cell's centre."""
    row = np.clip(np.floor((90.0 - lat) / (180.0 / world_grid.h)).astype(np.int64),
                  0, world_grid.h - 1)
    col = np.mod(np.floor((lon + 180.0) / (360.0 / world_grid.w)).astype(np.int64),
                 world_grid.w)
    return row * world_grid.w + col


def held_counts(world_grid, frame, counts: np.ndarray) -> np.ndarray:
    """How many of a map's cells each world cell's mean is taken over: its
    cells (``counts``, by flat world cell) when the map's frame holds the
    whole world cell, else as many as the world cell's area holds. A map
    holding only part of a world cell (a region's) changes it by the
    stroke's volume over all of it, so the world and the map hold the same
    volume."""
    out = np.asarray(counts, dtype=np.float64).copy()
    cells = np.flatnonzero(out)
    if not cells.size:
        return out
    h, w = int(world_grid.h), int(world_grid.w)
    row, col = np.divmod(cells, w)
    top = 90.0 - row * 180.0 / h
    left = -180.0 + col * 360.0 / w
    # The cell's corners and the middles of its edges, on the map's plane.
    lat = top[None, :] - np.array([0.0, 0.0, 0.0, 0.5, 0.5, 1.0, 1.0, 1.0])[:, None] * 180.0 / h
    lon = left[None, :] + np.array([0.0, 0.5, 1.0, 0.0, 1.0, 0.0, 0.5, 1.0])[:, None] * 360.0 / w
    x, y = frame.forward_km(lat, lon)
    with np.errstate(invalid="ignore"):
        inside = np.all(np.isfinite(x) & np.isfinite(y)
                        & (x >= frame.x_min_km) & (x <= frame.x_min_km + frame.w * frame.cell_km)
                        & (y <= frame.y_max_km) & (y >= frame.y_max_km - frame.h * frame.cell_km),
                        axis=0)
    radius = float(world_grid.radius_km)
    area = (radius * radius * math.radians(360.0 / w)
            * (np.sin(np.radians(top)) - np.sin(np.radians(top - 180.0 / h))))
    out[cells] = np.where(inside, out[cells], area / float(frame.cell_km) ** 2)
    return out


def fold_change(change: np.ndarray, cells: np.ndarray, counts: np.ndarray
                ) -> Tuple[np.ndarray, np.ndarray]:
    """Each world cell's mean of the fine ``change`` (fine cells in
    ``cells``, each world cell's fine cell count in ``counts``): the world
    cells the change reaches and their means, kept to the millimetre."""
    total = np.bincount(cells.ravel(), weights=np.asarray(change, float).ravel(),
                        minlength=counts.size)
    mean = np.round(total / np.maximum(counts, 1), FOLD_DIGITS)
    reached = np.flatnonzero(np.abs(mean) > 0.5 * 10.0 ** -FOLD_DIGITS)
    return reached, mean[reached]


def _edit_id(record: Mapping[str, Any]) -> str:
    body = json.dumps({k: v for k, v in record.items() if k != "id"}, sort_keys=True)
    return "edit_continent_" + hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def fold(world_dir: str, number: int, raw: Mapping[str, Any],
         pending: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """A stroke painted on continent ``number``, made into the world's edit.

    The stroke is applied to the continent's fine ground as it stands, with
    the strokes still pending before it (``pending``, earlier records this
    returned) laid on first, in their order; its
    change, averaged over each world cell, is the record's ``fold``. Returns
    the record (to stage and apply as any other edit), the fine change over
    the box it reaches (for the pending preview, at the continent's own
    resolution) and what it comes to on both maps. Reads only."""
    from . import continent_generation as gen
    from . import continents as cn
    from .continent_views import arrays
    if not isinstance(raw, Mapping):
        raise ValueError("A continent edit is an object")
    record = cn.continent_record(world_dir, number)
    if record.get("status") != "generated":
        raise LookupError("Update this continent map before sculpting on it"
                          if record.get("status") == "out_of_date"
                          else "Generate this continent map before sculpting on it")
    analysis = cn.analyse(world_dir)
    world_grid = analysis["grid"]
    cf = cn._find(analysis, number)["frames"][gen.LEVEL]
    frame = cf.frame
    from .craters import world_gravity_ms2
    gravity = world_gravity_ms2(world_dir)
    params = stroke_params({**raw, "mode": "stroke"}, world_grid.radius_km, gravity)
    box = box_on(frame, params, 0, frame.h, 0, frame.w)
    if box is None:
        raise ValueError("The stroke does not reach this continent map")
    rows, cols = box
    if (rows.stop - rows.start) * (cols.stop - cols.start) > MAX_BOX_CELLS:
        raise ValueError("The stroke reaches too far: paint it in parts")
    z = np.asarray(arrays(world_dir, number, ["elevation"])["elevation"], dtype=np.float64)
    lat_all = frame.lat_deg
    lon_all = frame.lon_deg
    reached_all = np.isfinite(lat_all) & np.isfinite(lon_all)
    if pending:
        z = z.copy()
        for earlier in list(pending)[:MAX_PENDING]:
            if not is_fold(earlier):
                continue
            before = edit_params(earlier, world_grid.radius_km, gravity)
            reach = box_on(frame, before, 0, frame.h, 0, frame.w)
            if reach is None:
                continue
            z[reach], _set_down = lay_record(before, z[reach], np.nan_to_num(lat_all[reach]),
                                             np.nan_to_num(lon_all[reach]), frame.cell_km,
                                             reached=reached_all[reach])
    lat = np.nan_to_num(lat_all[box])
    lon = np.nan_to_num(lon_all[box])
    reached = reached_all[box]
    raw, params = snap_caldera(raw, params, z[box], lat, lon, reached)
    raw, params = pin_stamp_level(raw, params, z[box], lat, lon, reached)
    after = stroke_ground(params, z[box], lat, lon, frame.cell_km, reached=reached)
    change = np.where(reached, after - z[box], 0.0)
    every = world_cells(world_grid, np.nan_to_num(lat_all), np.nan_to_num(lon_all))
    counts = held_counts(world_grid, frame,
                         np.bincount(every[reached_all], minlength=world_grid.w * world_grid.h))
    cells, means = fold_change(np.where(reached, change, 0.0),
                               np.where(reached, every[box], 0), counts)
    cells, means = coast_lasso.clip_fold(world_grid, raw, cells, means)
    if cells.size > MAX_FOLD_CELLS:
        raise ValueError("The stroke changes too much of the world: paint it in parts")
    edit = {key: value for key, value in dict(raw).items()
            if key not in {"fold", "made_on", "mode", "id", "schema_version"}}
    edit.update({
        "mode": FOLD_MODE, "domain": "terrain", "action": "reshape",
        "made_on": {"map": "continent", "number": int(number), "level": gen.LEVEL,
                    "detail_km": round(float(frame.cell_km), 4)},
        "fold": {"grid": [int(world_grid.h), int(world_grid.w)],
                 "cells": cells.astype(int).tolist(),
                 "delta_m": [float(v) for v in means]},
    })
    edit["id"] = str(raw.get("id") or "") if str(raw.get("id") or "").startswith("edit_") \
        else _edit_id(edit)
    moved = np.abs(change) > 0.5
    return {
        "record": edit,
        "preview": {"row0": rows.start, "col0": cols.start,
                    "rows": rows.stop - rows.start, "cols": cols.stop - cols.start,
                    "delta_f32": base64.b64encode(
                        change.astype("<f4").tobytes()).decode("ascii")},
        "summary": {
            "fine_cells": int(moved.sum()),
            "fine_raised_m": round(float(change.max()), 1) if change.size else 0.0,
            "fine_lowered_m": round(float(-change.min()), 1) if change.size else 0.0,
            "world_cells": int(cells.size),
            "world_raised_m": round(float(means.max()), 2) if means.size else 0.0,
            "world_lowered_m": round(float(-means.min()), 2) if means.size else 0.0,
            "detail_km": round(float(frame.cell_km), 3),
            "world_cell_km": round(math.pi * float(world_grid.radius_km) / world_grid.h, 1),
        },
    }


# ---------------------------------------------------------------------------
# The ground under the brush, for the browser's provisional repaint
# ---------------------------------------------------------------------------

#: Most cells one ground window holds (1,024 square): the part of the map on
#: screen and a margin, never a whole Finest continent.
MAX_GROUND_CELLS = 1_048_576


def window_bounds(bounds: Sequence[Any], h: int, w: int,
                  limit: int = MAX_GROUND_CELLS) -> Tuple[int, int, int, int]:
    """``bounds`` (row0, row1, col0, col1) clipped to an ``h`` x ``w`` grid
    and shrunk about their middle to at most ``limit`` cells."""
    try:
        r0, r1, c0, c1 = (int(math.floor(float(v))) for v in bounds)
    except (TypeError, ValueError) as exc:
        raise ValueError("Ask for the ground as row0, row1, col0 and col1") from exc
    r0, r1 = max(0, min(r0, r1)), min(int(h), max(r0, r1))
    c0, c1 = max(0, min(c0, c1)), min(int(w), max(c0, c1))
    if r0 >= r1 or c0 >= c1:
        raise ValueError("The ground asked for is off this map")
    rows, cols = r1 - r0, c1 - c0
    if rows * cols > limit:
        shrink = math.sqrt(limit / float(rows * cols))
        keep_rows, keep_cols = max(1, int(rows * shrink)), max(1, int(cols * shrink))
        r0 += (rows - keep_rows) // 2
        c0 += (cols - keep_cols) // 2
        r1, c1 = r0 + keep_rows, c0 + keep_cols
    return r0, r1, c0, c1


def packed_ground(z: np.ndarray, lat: np.ndarray, lon: np.ndarray,
                  reached: np.ndarray) -> Dict[str, str]:
    """A window's heights (NaN where the map holds no ground), latitudes and
    longitudes, little-endian float32 in base64."""
    def pack(values):
        return base64.b64encode(np.ascontiguousarray(values, dtype="<f4").tobytes()).decode("ascii")
    return {"elevation_f32": pack(np.where(reached, z, np.nan)),
            "lat_f32": pack(np.nan_to_num(lat)), "lon_f32": pack(np.nan_to_num(lon))}


def ground_window(world_dir: str, number: int, bounds: Sequence[Any]) -> Dict[str, Any]:
    """The continent's saved fine ground over ``bounds`` (its cells), with
    each cell's place: what the browser paints a stroke on under the pointer
    (web/sculpt-ground-live.js, the arithmetic of :func:`stroke_ground`)
    before :func:`fold` measures it. Pending strokes are not laid on; the
    browser holds them. Reads only."""
    from . import continent_generation as gen
    from . import continents as cn
    from .continent_views import arrays
    from .craters import world_gravity_ms2
    record = cn.continent_record(world_dir, number)
    if record.get("status") != "generated":
        raise LookupError("Update this continent map before sculpting on it"
                          if record.get("status") == "out_of_date"
                          else "Generate this continent map before sculpting on it")
    analysis = cn.analyse(world_dir)
    frame = cn._find(analysis, number)["frames"][gen.LEVEL].frame
    r0, r1, c0, c1 = window_bounds(bounds, frame.h, frame.w)
    z = np.asarray(arrays(world_dir, number, ["elevation"])["elevation"][r0:r1, c0:c1],
                   dtype=np.float64)
    lat = frame.lat_deg[r0:r1, c0:c1]
    lon = frame.lon_deg[r0:r1, c0:c1]
    reached = np.isfinite(lat) & np.isfinite(lon)
    return {"row0": r0, "col0": c0, "rows": r1 - r0, "cols": c1 - c0, "cells": 1,
            "cell_km": float(frame.cell_km),
            "planet_radius_km": float(analysis["grid"].radius_km),
            "gravity_ms2": world_gravity_ms2(world_dir),
            # A flat sheet's chart, so the live brush measures as the fold
            # will (world/sculpt_sheet.py stroke_sheet).
            **({"sheet": list(sheet)} if (sheet := stroke_sheet()) else {}),
            **packed_ground(z, lat, lon, reached)}


# ---------------------------------------------------------------------------
# World to continent: the folds laid on a tile's fine ground
# ---------------------------------------------------------------------------

def fold_records(world_dir: str) -> List[Dict[str, Any]]:
    """Every continent edit the world applies, in the order they were made."""
    import os
    from .edit_schema import enabled_operations, normalise_overrides
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    try:
        nudges = normalise_overrides(data)["elevation_nudges"]
    except TypeError:
        return []
    out = []
    for op in enabled_operations(nudges):
        if not is_fold(op):
            continue
        try:
            validate_fold(op)
        except ValueError:
            continue
        out.append(op)
    return out


#: The key marking a stamp made on the World map, laid on a finer map's
#: cells at their own detail (:func:`world_stamps`).
WORLD_DETAIL = "world_detail"


def world_detail(operation: Mapping[str, Any]) -> bool:
    """Whether an edit is a World map stamp laid at a finer map's detail."""
    return bool(operation.get(WORLD_DETAIL))


def _world_level(grid, params: Mapping[str, Any], elevation: np.ndarray) -> float:
    """The level a World map stamp's surface stood on, read back off the
    world's cells, which hold it laid: the ground under it less the share of
    the stamp's own shape each cell took (world/sculpt_stamp.py ``heights``),
    weighted by its edge weights. Exact where the stamp replaced the ground
    on ground as high at its edge as under it; one level for every tile, so
    no tile's edge shows a step."""
    from . import sculpt_stamp
    from .sculpt_stroke import stamp_weights
    weights, first, last = stamp_weights(grid, params)
    band = np.asarray(elevation, dtype=np.float64)[first:last + 1]
    selected = weights > 0.0
    if params["affect"] == "land":
        selected &= band > 0.0
    elif params["affect"] == "sea":
        selected &= band <= 0.0
    if not selected.any():
        return 0.0
    w = weights[selected]
    u, v = sculpt_stamp.frame(params, grid.xyz[first:last + 1][selected], grid.radius_km)
    lift = float(params["delta_m"]) * sculpt_stamp.value(params, u, v)
    return sculpt_stamp.footing(band[selected] - w * float(params["strength"]) * lift, w)


def world_stamps(world_dir: str, grid, elevation: np.ndarray) -> List[Dict[str, Any]]:
    """The stamps made on the World map (world/sculpt_stamp.py), marked to
    be laid on a continent's or region's cells at their own detail.

    The world lays a stamp on its own cells, so a finer map read it as the
    smooth change of those cells: a tepui or a cenote was a smudge on a
    region map. Each tile its square reaches now lays the stamp's own shape
    again on its fine cells, by the stamp's own blend
    (:func:`held_world_stamps` takes what it changed the world's cells by
    out of the heights the tiles read first, as a fold's is). A stamp whose
    surface stands on a level the world measured under it carries that
    level (:func:`_world_level`), so every tile lays the same surface. The
    survey of the ground's stream power leaves them out
    (world/continent_terrain.py ``tile_ground``): the erosion's yardsticks
    stay the world's, and a tile the stamp does not reach keeps its task
    and bytes."""
    import os
    from . import sculpt_stamp
    from .edit_schema import enabled_operations, normalise_overrides
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, "overrides.json"), {}) or {}
    try:
        nudges = normalise_overrides(data)["elevation_nudges"]
    except TypeError:
        return []
    out = []
    from .landform_stamps import is_measured, world_level
    for op in enabled_operations(nudges):
        measured = is_measured(op)
        if not (sculpt_stamp.is_stamp(op) or measured) or is_fold(op) or op.get("made_on"):
            continue
        try:
            params = edit_params(op, grid.radius_km)
        except ValueError:
            continue
        record = {**dict(op), WORLD_DETAIL: True}
        if (params["tool"] == "stamp" and params["stamp_blend"] in sculpt_stamp.LEVELLED
                and params.get("base_m") is None):
            record["base_m"] = round(_world_level(grid, params, elevation), 3)
        elif (params["tool"] == "landform" and params["stamp_blend"] in sculpt_stamp.LEVELLED
              and params.get("base_m") is None):
            record["base_m"] = round(world_level(grid, params, elevation), 3)
        out.append(record)
    return out


def held_world_stamps(records: Sequence[Mapping[str, Any]], grid, elevation: np.ndarray,
                      sea_level: float = 0.0, gravity_ms2: Optional[float] = None
                      ) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """What the World map's stamps (:func:`world_stamps`) change the world's
    cells by, laid by the world's own arithmetic on its saved heights
    (``elevation``, which hold them), and the records marked to keep their
    footprint, as :func:`held_folds` marks a fold: the finer maps read the
    world's heights less that change and lay each stamp whole on their fine
    cells, each world cell kept to its height less the change plus the
    stamp's own mean over it. Measured with the level the record carries,
    a stamp that set the ground to its surface changes the world's cells by
    little: the tile then lays the surface at its own detail. A stamp whose
    change would carry a world cell across the sea's level keeps its mean
    on the world and is laid less its mean over every world cell."""
    from .sculpt_stroke import apply_stroke
    world = np.asarray(elevation, dtype=np.float64)
    held = np.zeros(world.shape, dtype=np.float64)
    out = []
    for op in records:
        record = dict(op)
        painted = world.copy()
        apply_stroke(grid, painted, op, gravity_ms2)
        change = painted - world
        moved = change != 0.0
        # A stamp narrower than a world cell can miss every cell's centre:
        # the world holds none of it, and the finer maps lay it whole all
        # the same, its mean added to the cells it stands in.
        if not np.any((world[moved] > sea_level) != (world[moved] - change[moved] > sea_level)):
            held += change
            record["lay"] = FOOTPRINT
        out.append(record)
    return held, out


def held_folds(records: Sequence[Mapping[str, Any]], grid, elevation: np.ndarray,
               sea_level: float = 0.0, *, for_fine_ground: bool = False
               ) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """What the strokes' folds changed the world's cells by, and the records
    with those strokes marked to be laid where they were painted
    (``lay: "footprint"``, :func:`lay_on`).

    ``elevation`` is the world's, folds included. Each stroke's fold is the
    change it holds (on another grid, the stroke painted on the world, as
    :func:`apply_fold` paints it); the finer maps read the world's heights
    less their sum. A moved island keeps its mean on the world, as does a
    stroke whose fold carries one of its world cells across the sea's level,
    whose coast the world's cells already draw."""
    world = np.asarray(elevation, dtype=np.float64)
    held = np.zeros(world.shape, dtype=np.float64)
    out = []
    for op in records:
        record = dict(op)
        lasso = coast_lasso.is_lasso(op)
        if not _moves_island(op):
            if _fold_shape(op) == world.shape:
                change = np.zeros(world.shape, dtype=np.float64)
                apply_fold(grid, change, op)
            else:
                painted = world.copy()
                apply_fold(grid, painted, op)
                change = painted - world
            moved = change != 0.0
            crosses = np.any((world[moved] > sea_level)
                             != (world[moved] - change[moved] > sea_level))
            if (lasso and for_fine_ground) or (moved.any() and not crosses):
                held += change
                record["lay"] = FOOTPRINT
        out.append(record)
    return held, out


def world_layer(grid, nudges: Sequence[Mapping[str, Any]], elevation: np.ndarray,
                sea_level: float = 0.0, protected: Optional[np.ndarray] = None
                ) -> Optional[np.ndarray]:
    """What the strokes painted on continent and region maps that keep their
    footprint (:func:`held_folds`) change the world's cells by, on its ground
    with every edit laid (``elevation``); None when nothing.

    The world's own wear (its ice, rivers, drainage repair, lake outlets,
    deltas and drowned coasts) runs on its ground without them and they are
    put back on the finished ground, before its last climate and routing:
    their erosion is the finer map's, which holds their shape. So the world
    keeps each stroke's mean exactly where it was painted, and a region or
    continent reads the rest of the world as it was. Cells an author keeps
    (``protected``, and every keep-area edit) are left out: the edit does
    not move them."""
    from .edit_schema import enabled_operations
    from .terrain_snapshot import baked
    records = []
    kept = None if protected is None else np.asarray(protected, dtype=bool).copy()
    for op in enabled_operations(nudges):
        if op.get("mode") == "protect":
            from .terrain_protection import sculpt_protection_mask
            mask = sculpt_protection_mask(grid, op)
            kept = mask if kept is None else kept | mask
            continue
        if not is_fold(op) or baked(op):
            continue
        try:
            validate_fold(op)
        except ValueError:
            continue
        records.append(op)
    if not records:
        return None
    held, _marked = held_folds(records, grid, elevation, sea_level)
    if kept is not None:
        held = np.where(kept, 0.0, held)
    return held if np.any(held) else None


def _fold_shape(operation: Mapping[str, Any]) -> tuple:
    return tuple(int(v) for v in (operation.get("fold") or {}).get("grid") or ())


def reaching(records: Sequence[Mapping[str, Any]], frame, row0: int, row1: int,
             col0: int, col1: int, planet_radius_km: float) -> List[Dict[str, Any]]:
    """The edits whose stroke reaches rows ``row0:row1`` and columns
    ``col0:col1`` of ``frame``'s plane, each kept whole (the record minus
    its fold, which only the world reads)."""
    out = []
    for op in records:
        params = edit_params(op, planet_radius_km)
        if box_on(frame, params, row0, row1, col0, col1) is not None:
            out.append({k: v for k, v in op.items() if k != "fold"})
    return out


#: Passes of the smooth spread of a stroke's mean over each coarser cell.
SPREAD_PASSES = 4


def _spread_means(crop, lat, lon, means: np.ndarray, block: np.ndarray,
                  counts: np.ndarray) -> np.ndarray:
    """A smooth field over the fine cells whose mean over each coarser cell
    (``block``, flat; ``counts`` its fine cells, the last entry the cells
    outside) is exactly ``means``: the cells' means drawn between their
    centres, then the shortfall drawn again (Tobler's pycnophylactic
    interpolation), and the last of it laid on evenly.

    Taking a stroke's mean back as one flat step per coarser cell (as this
    did) left the ground jumping where those cells meet: a raise was a grid
    of blocks on the map. The coarser map's own cells are drawn between
    their centres too, so this is the shape of the mean it already holds."""
    blocks = means.size
    if not hasattr(crop, "bilinear") or blocks < 2:
        return np.append(means.ravel(), 0.0)[block]
    fy, fx = crop.local(lat, lon)
    want = means.ravel()
    inside = counts[:blocks]

    def shortfall(field):
        got = np.bincount(block, weights=field, minlength=blocks + 1)[:blocks]
        return want - got / np.maximum(inside, 1.0)

    field = np.asarray(crop.bilinear(means, fy, fx), dtype=np.float64).ravel()
    for _ in range(SPREAD_PASSES):
        field = field + np.asarray(crop.bilinear(shortfall(field).reshape(means.shape), fy, fx),
                                   dtype=np.float64).ravel()
    return field + np.append(shortfall(field), 0.0)[block]


def less_cell_means(change: np.ndarray, window, crop) -> np.ndarray:
    """``change`` on a tile's window less its mean over each of ``crop``'s
    cells, taken back as a smooth field (:func:`_spread_means`), as
    :func:`lay_on` takes back the change of the edits that do not keep
    their footprint: the coarser cells already hold that mean, so a finer
    map adds only the detail its own cells resolve."""
    reached = window.reached
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    block = np.where(reached, row * crop.shape[1] + col, blocks).ravel()
    counts = np.bincount(block, minlength=blocks + 1).astype(float)
    total = np.bincount(block, weights=np.asarray(change, dtype=np.float64).ravel(),
                        minlength=blocks + 1)
    mean = total / np.maximum(counts, 1.0)
    mean[blocks] = 0.0
    taken = _spread_means(crop, window.lat, window.lon, mean[:blocks].reshape(crop.shape),
                          block, counts)
    return np.where(reached, change - taken.reshape(np.shape(change)), 0.0)


def keeps_footprint(operation: Mapping[str, Any]) -> bool:
    """Whether an edit is laid where it was painted (:func:`held_folds`)."""
    return operation.get("lay") == FOOTPRINT and not _moves_island(operation)


def laid_late(operation: Mapping[str, Any], cell_km: float) -> bool:
    """Whether a map of ``cell_km`` cells is coarser than the one the stroke
    was painted on (by half a cell or more): it holds the stroke's mean
    where it lies, after its erosion, and leaves its shape to the finer map."""
    if not keeps_footprint(operation):
        return False
    try:
        detail = float((operation.get("made_on") or {}).get("detail_km"))
    except (TypeError, ValueError):
        return False
    return math.isfinite(detail) and detail > 0.0 and float(cell_km) >= 1.5 * detail


def _subsamples(operation: Mapping[str, Any], cell_km: float, cells: int) -> int:
    """Points a side each cell measures a stroke at: as fine as the map it
    was painted on, within :data:`MAX_SUBSAMPLES` and :data:`MAX_BOX_CELLS`."""
    if not laid_late(operation, cell_km):
        return 1
    detail = float(operation["made_on"]["detail_km"])
    sub = max(1, min(int(round(float(cell_km) / detail)), MAX_SUBSAMPLES))
    while sub > 1 and cells * sub * sub > MAX_BOX_CELLS:
        sub -= 1
    return sub


def _measured_finer(params: Mapping[str, Any], z: np.ndarray, window, box, reached,
                    sub: int) -> np.ndarray:
    """``z`` (the window's cells in ``box``) with one stroke applied as its
    mean over ``sub`` by ``sub`` points of every cell, on the window's plane."""
    rows, cols = box
    nr, nc = rows.stop - rows.start, cols.stop - cols.start
    frame = window.frame
    cell = float(window.cell_km)
    r = window.row0 + rows.start + (np.arange(nr * sub) + 0.5) / sub
    c = window.col0 + cols.start + (np.arange(nc * sub) + 0.5) / sub
    lat, lon = frame.inverse_km(*np.meshgrid(frame.x_min_km + c * cell,
                                             frame.y_max_km - r * cell))
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    fine_z = np.repeat(np.repeat(z, sub, axis=0), sub, axis=1)
    fine_reached = (np.repeat(np.repeat(reached, sub, axis=0), sub, axis=1)
                    & np.isfinite(lat) & np.isfinite(lon))
    after = stroke_ground(params, fine_z, np.nan_to_num(lat), np.nan_to_num(lon), cell / sub,
                          reached=fine_reached)
    return z + (after - fine_z).reshape(nr, sub, nc, sub).mean(axis=(1, 3))


def crop_means(change: np.ndarray, window, crop) -> np.ndarray:
    """``change`` (a window's fine cells) averaged over each of ``crop``'s
    cells, over the window's cells in it (crop-shaped; 0 where none)."""
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    block = np.where(window.reached, row * crop.shape[1] + col, blocks).ravel()
    counts = np.bincount(block, minlength=blocks + 1).astype(float)
    total = np.bincount(block, weights=np.asarray(change, dtype=float).ravel(),
                        minlength=blocks + 1)
    return (total / np.maximum(counts, 1.0))[:blocks].reshape(crop.shape)


def footprint_change(z: np.ndarray, window, edits: Sequence[Mapping[str, Any]],
                     planet_radius_km: float, gravity_ms2: Optional[float] = None
                     ) -> np.ndarray:
    """What the edits that keep their footprint change ``z`` (a window's fine
    cells) by, laid in turn as :func:`lay_on` lays them: what a finer map
    takes out of the step above before it lays them whole."""
    laid: Dict[str, Any] = {}
    kept = [op for op in edits if keeps_footprint(op)]
    if not kept:
        return np.zeros(np.shape(z), dtype=np.float64)
    lay_on(z, window, None, kept, planet_radius_km, laid=laid, gravity_ms2=gravity_ms2)
    return laid.get("change", np.zeros(np.shape(z), dtype=np.float64))


def lay_on(z: np.ndarray, window, crop, edits: Sequence[Mapping[str, Any]],
           planet_radius_km: float, set_down: Optional[np.ndarray] = None,
           sea_level: float = 0.0, laid: Optional[Dict[str, Any]] = None,
           gravity_ms2: Optional[float] = None) -> np.ndarray:
    """A tile's fine ground with the continent edits ``edits`` laid on it,
    on a planet of surface gravity ``gravity_ms2``.

    Each stroke is applied in turn on the ground as the ones before it left
    it. Those that keep their footprint (:func:`keeps_footprint`) are added
    to ``z`` whole: it was built from the coarser map with their mean taken
    out (:func:`held_folds`). The change the others make together, less its
    mean over every world cell (the world's cells already hold that mean),
    is added too. On a map coarser than the one a stroke was painted on,
    the stroke is its mean over each cell measured at the detail it was
    painted at. Cells past the antipode's circle are not touched.
    ``set_down``, when given, is marked where a moved island set its land
    down, and where a raise stroke left land above ``sea_level`` over the
    coarser map's sea (``crop``'s): new islets the coarser map is too coarse
    to hold. ``laid``, when given, takes the whole change of the strokes
    that keep their footprint (``"change"``), what the coarser cells' means
    are then kept to, and the cells a moved island's land was lifted off at
    its old site (``"lifted"``, when any were)."""
    if not edits:
        return z
    base = np.asarray(z, dtype=np.float64)
    current = base.copy()
    reached = window.reached
    lat, lon = window.lat, window.lon
    lifted = np.zeros(base.shape, dtype=bool) if laid is not None else None
    moved = None
    raised = None
    whole = None
    shared = False
    for op in edits:
        params = edit_params(op, planet_radius_km, gravity_ms2)
        pad = 0
        if params["tool"] in ("smooth", "weather", "shore"):
            pad = int(math.ceil(params["radius_km"] * SMOOTH_LENGTH_SHARE * 2.0
                                / window.cell_km)) + 1
        box = box_on(window.frame, params, window.row0, window.row1, window.col0,
                     window.col1, pad_cells=pad)
        if box is None:
            continue
        cells = (box[0].stop - box[0].start) * (box[1].stop - box[1].start)
        # A coarse cell spaced across the loop still uses its centre to
        # decide if the lasso reaches it, exactly as the World map does.
        sub = 1 if coast_lasso.is_lasso(op) else _subsamples(op, window.cell_km, cells)
        if sub > 1:
            laid_z, land = _measured_finer(params, current[box], window, box, reached[box],
                                           sub), None
        else:
            laid_z, land = lay_record(params, current[box], lat[box], lon[box],
                                      window.cell_km, reached=reached[box],
                                      lifted=None if lifted is None else lifted[box])
        if set_down is not None and params["tool"] in LAND_MAKING_TOOLS:
            grew = reached[box] & (laid_z > current[box])
            if grew.any():
                if raised is None:
                    raised = np.zeros(base.shape, dtype=bool)
                raised[box] |= grew
        if keeps_footprint(op):
            if whole is None:
                whole = np.zeros(base.shape, dtype=np.float64)
            whole[box] += np.where(reached[box], laid_z - current[box], 0.0)
        else:
            shared = True
        current[box] = np.where(reached[box], laid_z, current[box])
        if set_down is not None and land is not None:
            if moved is None:
                moved = np.zeros(base.shape, dtype=bool)
            moved[box] |= land & reached[box]
    if whole is not None and laid is not None:
        laid["change"] = whole
    if lifted is not None and lifted.any():
        laid["lifted"] = lifted & reached
    if not shared:
        if whole is None or not np.any(whole):
            return z
        if any(coast_lasso.is_lasso(op) for op in edits):
            out = base.copy()
            np.add(base, whole, out=out, where=whole != 0.0)
        else:
            out = base + whole
        if raised is not None:
            _set_down_raised(set_down, raised, out, crop, window, sea_level)
        return out
    change = current - base
    if whole is not None:
        change = change - whole
    if not np.any(change):
        return z if whole is None else base + whole
    row, col = crop.cell_of(lat, lon)
    blocks = crop.shape[0] * crop.shape[1]
    block = np.where(reached, row * crop.shape[1] + col, blocks).ravel()
    counts = np.bincount(block, minlength=blocks + 1).astype(float)
    total = np.bincount(block, weights=change.ravel(), minlength=blocks + 1)
    if moved is not None and moved.any():
        set_down |= moved
        # A moved island's land keeps its whole height: the rest of each
        # cell above takes the mean back, at most ISLAND_SEA_SHARE_M a
        # cell, so the sea round it is not dug into pits; what is left
        # (all of it, where the island covers the cell) the island takes.
        # Each cell's mean is still exactly its own.
        land = moved.ravel() & reached.ravel()
        others = np.bincount(block, weights=(~land).astype(float), minlength=blocks + 1)
        sea_share = np.clip(total / np.maximum(others, 1.0), -ISLAND_SEA_SHARE_M,
                            ISLAND_SEA_SHARE_M)
        sea_share[blocks] = 0.0
        # The sea's share spread smoothly over each cell's sea, as any
        # stroke's mean is: as flat steps, the island's old place showed as
        # a square shoal.
        sea_block = np.where(land, blocks, block)
        sea = _spread_means(crop, lat, lon, sea_share[:blocks].reshape(crop.shape), sea_block,
                            others)
        sea_taken = np.bincount(sea_block, weights=sea, minlength=blocks + 1)
        island_share = (total - sea_taken) / np.maximum(counts - others, 1.0)
        island_share[blocks] = 0.0
        taken = np.where(land, island_share[block], sea)
    else:
        mean = total / np.maximum(counts, 1.0)
        mean[blocks] = 0.0
        taken = _spread_means(crop, lat, lon, mean[:blocks].reshape(crop.shape), block, counts)
    out = base + np.where(reached, change - taken.reshape(change.shape), 0.0)
    if whole is not None:
        out = out + whole
    if raised is not None:
        _set_down_raised(set_down, raised, out, crop, window, sea_level)
    return out


def _set_down_raised(set_down: np.ndarray, raised: np.ndarray, out: np.ndarray, crop, window,
                     sea_level: float) -> None:
    # A raise, mountains, land or cliff stroke painted out at sea stands as
    # a moved island does: the land it leaves over the coarser map's sea is
    # set down. It keeps its shape (its mean taken back smoothly, or none
    # of it where it keeps its footprint).
    row, col = crop.cell_of(window.lat, window.lon)
    coarse_sea = ~np.asarray(crop.fields["land"], dtype=bool)[row, col]
    set_down |= raised & (out > sea_level) & coarse_sea & window.reached


def maps_updated(world_dir: str, changed: Sequence[Mapping[str, Any]],
                 reached: Optional[np.ndarray]) -> Dict[str, Any]:
    """Which maps a reviewed batch updates, and where its edits were made.

    The world, always; and every generated continent map whose frame holds a
    world cell the batch changes (``reached``, the measured change; None
    when it could not be measured, and then every generated continent). An
    edit made on a continent updates that continent's map whatever it
    measures."""
    import os
    from . import continents as cn
    from .manifest import read_json
    made = []
    numbers = set()
    regions_made = set()
    for row in changed:
        operation = row.get("after") or row.get("before") or {}
        where = made_on(operation)
        if where:
            made.append({"id": operation.get("id"), "change": row.get("change"), **where})
            if where["map"] == "region":
                regions_made.add((where["region"], where["level"]))
            else:
                numbers.add(where["number"])
    maps = [{"map": "world", "name": "The world"}]
    regions = _regions_updated(world_dir, regions_made, reached)
    for row in made:
        if row["map"] == "region":
            row["name"] = regions["names"].get(row["region"])
    try:
        analysis = cn.analyse(world_dir)
    except (cn.ContinentsUnavailable, OSError, ValueError, KeyError):
        return {"maps": maps + regions["maps"], "made_on": made}
    grid = analysis["grid"]
    names = {}
    for continent in analysis["continents"]:
        number = continent["number"]
        names[number] = continent.get("name") or f"Continent {number}"
        stored = read_json(cn.record_path(world_dir, number), None)
        if not isinstance(stored, Mapping) or stored.get("status") not in ("generated", "partial"):
            if number not in numbers:
                continue
        if number in numbers or reached is None:
            hit = True
        else:
            frame = continent["frames"]["standard"].frame
            rows, cols = np.nonzero(reached)
            lat = 90.0 - (rows + 0.5) * 180.0 / grid.h
            lon = -180.0 + (cols + 0.5) * 360.0 / grid.w
            x, y = frame.forward_km(lat, lon)
            with np.errstate(invalid="ignore"):
                hit = bool(np.any((x >= frame.x_min_km)
                                  & (x <= frame.x_min_km + frame.w * frame.cell_km)
                                  & (y <= frame.y_max_km)
                                  & (y >= frame.y_max_km - frame.h * frame.cell_km)))
        if hit and os.path.isdir(os.path.join(world_dir, cn.CACHE_DIR, str(number))):
            maps.append({"map": "continent", "number": number, "name": names[number]})
    for row in made:
        if row["map"] == "continent":
            row["name"] = names.get(row["number"])
    return {"maps": maps + regions["maps"], "made_on": made}


def _regions_updated(world_dir: str, made: set, reached: Optional[np.ndarray]
                     ) -> Dict[str, Any]:
    """The region maps a batch updates: every built level whose first
    step's frame a world cell the batch changes lies on (every built level
    when the change is not measured), and every one an edit was made on."""
    import os
    from . import region_maps as rm
    from .manifest import read_json
    from .region_generation import build_path
    out: Dict[str, Any] = {"maps": [], "names": {}}
    root = rm.regions_dir(world_dir)
    for rid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        try:
            spec = rm.read_spec(world_dir, rid)
        except (KeyError, OSError, ValueError):
            continue
        name = spec.get("name") or "Region"
        out["names"][rid] = name
        for level in rm.LEVEL_ORDER:
            stored = read_json(build_path(world_dir, rid, level), None)
            if not isinstance(stored, Mapping) or stored.get("status") not in ("generated",
                                                                               "partial"):
                continue
            hit = (rid, level) in made or reached is None
            if not hit:
                try:
                    first = rm.plan_level(world_dir, spec, level)["steps"][0].frame
                except (OSError, ValueError, KeyError):
                    continue
                h, w = reached.shape
                rows, cols = np.nonzero(reached)
                lat = 90.0 - (rows + 0.5) * 180.0 / h
                lon = -180.0 + (cols + 0.5) * 360.0 / w
                # A world cell reaches the region when its centre lies within
                # half a world cell of the first step's frame.
                half = 0.5 * math.pi * float(first.radius_km) / h
                x, y = first.forward_km(lat, lon)
                with np.errstate(invalid="ignore"):
                    hit = bool(np.any((x >= first.x_min_km - half)
                                      & (x <= first.x_min_km + first.w * first.cell_km + half)
                                      & (y <= first.y_max_km + half)
                                      & (y >= first.y_max_km - first.h * first.cell_km - half)))
            if hit:
                out["maps"].append({"map": "region", "region": rid, "level": level,
                                    "name": name})
    return out


def digest(edits: Sequence[Mapping[str, Any]]) -> str:
    """What a tile's ground was sculpted with, as a short stamp ('' none)."""
    if not edits:
        return ""
    return hashlib.sha256(json.dumps(list(edits), sort_keys=True).encode()).hexdigest()[:16]
