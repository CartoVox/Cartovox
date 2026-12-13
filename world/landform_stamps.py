"""Measured landforms and real island outlines, placed at true scale.

A landform is a heightfield cut from NOAA ETOPO 2022 (CC0) and an island
is an outline from Natural Earth (public domain). Both are painted strokes
(world/sculpt_stroke.py): one centre, a bearing, an opacity and, for a
landform, a blend. The browser's engine (web/sculpt-engine.js) evaluates
the same arithmetic, so the ground under the pointer is the ground a
rebuild keeps.

The relief is metres relative to the median of the stamp's own border, so
the edge sits on the ground under it. Jitter of 0 is that measurement
exactly. Nothing here reads or writes a world directory.
"""
from __future__ import annotations

import base64
import json
import math
import zlib
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

from .sculpt_stamp import _hash, footing, heights as stamp_heights
from .ui_text import Text

TOOLS = ("landform", "island_outline")
BLENDS = ("raise", "lower", "replace", "max", "min")
#: Feather the rectangle over the last 6% of the half-width, so the edge
#: meets the ground without a step and the measured interior is left whole.
FEATHER_START = 0.94
#: An island outline lifts the sea to a low coast and a low crest. Ground
#: already above that crest is left where it is.
ISLAND_COAST_M = 48.0
ISLAND_CREST_M = 280.0
LIBRARY_PATH = Path(__file__).resolve().parents[1] / "web" / "assets" / "landforms" / "library.json"

_CACHED: Optional[Dict[str, Any]] = None
_OVERRIDE: Optional[Dict[str, Any]] = None


def bind_library(library: Optional[Dict[str, Any]]):
    """Use ``library`` instead of the shipped file. ``None`` restores it.
    Tests pass grids on the entries under ``_grid``."""
    global _OVERRIDE, _CACHED
    _OVERRIDE = library
    _CACHED = None


def library() -> Dict[str, Any]:
    """The shipped catalogue, decoded once."""
    global _CACHED
    if _OVERRIDE is not None:
        return _OVERRIDE
    if _CACHED is None:
        _CACHED = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
    return _CACHED


def _by_id(kind: str) -> Dict[str, Dict[str, Any]]:
    return {item["id"]: item for item in library().get(kind) or []}


def relief_grid(entry: Mapping[str, Any]) -> np.ndarray:
    """The stamp's metres, row 0 at the north, as float64."""
    held = entry.get("_grid")
    if held is not None:
        return np.asarray(held, dtype=np.float64)
    raw = zlib.decompress(base64.b64decode(entry["relief"]))
    grid = np.frombuffer(raw, dtype="<i2").reshape(int(entry["rows"]), int(entry["cols"]))
    return np.array(grid, dtype=np.float64, copy=True)


def is_measured(operation: Any) -> bool:
    return isinstance(operation, Mapping) and operation.get("tool") in TOOLS


def derive_seed(lat: float, lon: float) -> int:
    """A seed from the centre, the same bits as the browser's Math.imul."""
    a = int(math.trunc((lat + 90.0) * 10.0))
    b = int(math.trunc((lon + 180.0) * 10.0))
    return (a * 374761393 + b * 668265263) & 0x7FFFFFFF


def _number(operation, key, default, low, high):
    raw = operation.get(key, default)
    try:
        value = float(default if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("A landform's {name} is a number", name=key)) from exc
    if not math.isfinite(value):
        raise ValueError(Text("A landform's {name} is a number", name=key))
    return min(high, max(low, value))


def _seed(operation, lat: float, lon: float) -> int:
    raw = operation.get("jitter_seed")
    if raw is None:
        return derive_seed(lat, lon)
    try:
        seed = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("A landform's jitter seed is a whole number")) from exc
    return seed & 0x7FFFFFFF


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """The landform's or island's own settings, or ``ValueError``.

    ``radius_km`` is half the longer side, the length the stamp frame
    divides by (world/sculpt_stamp.frame). ``reach_km`` is the cap that
    holds the whole footprint. The caller writes ``reach_km`` over the
    stroke's radius after the brush's own 1,500 km clamp, so a cordillera
    keeps its true size and every other brush stays as it was.
    """
    path = operation.get("path") or []
    if len(path) != 1:
        raise ValueError(Text("A landform is placed at one centre"))
    lat = float(path[0]["lat"])
    lon = float(path[0]["lon"])
    tool = str(operation.get("tool") or "")
    bearing = _number(operation, "bearing_deg", 0.0, -3600.0, 3600.0) % 360.0
    jitter = _number(operation, "jitter", 0.0, 0.0, 1.0)
    strength = _number(operation, "strength", 1.0, 0.0, 1.0)
    seed = _seed(operation, lat, lon)
    if tool == "landform":
        entry = _by_id("landforms").get(str(operation.get("landform") or ""))
        if entry is None:
            raise ValueError(Text("A measured landform needs a known landform"))
        blend = str(operation.get("stamp_blend") or "replace")
        if blend not in BLENDS:
            raise ValueError(Text("A landform blends by raise, lower, replace, max or min"))
        width, height = float(entry["width_km"]), float(entry["height_km"])
        grid = relief_grid(entry)
        level = operation.get("base_m")
        if level is not None:
            level = min(12000.0, max(-12000.0, _number(operation, "base_m", 0.0, -12000.0, 12000.0)))
        longer = max(width, height)
        return {
            "landform_id": entry["id"], "landform_name": entry["name"],
            "landform_kind": entry["kind"], "landform_place": entry.get("place") or "",
            "width_km": width, "height_km": height, "relief": grid,
            "stamp_blend": blend, "bearing_deg": bearing, "jitter": jitter,
            "jitter_seed": seed, "strength": strength, "base_m": level,
            "radius_km": longer / 2.0,
            "stamp_extent": (width / longer, height / longer),
            "reach_km": 0.5 * math.hypot(width, height),
        }
    if tool == "island_outline":
        entry = _by_id("islands").get(str(operation.get("island") or ""))
        if entry is None:
            raise ValueError(Text("An island outline needs a known island"))
        scale = _number(operation, "scale", 1.0, 0.1, 8.0)
        width = float(entry["width_km"]) * scale
        height = float(entry["height_km"]) * scale
        ring = np.asarray(entry["ring"], dtype=np.float64) * scale
        feather = max(1.0, 0.02 * max(width, height))
        longer = max(width, height, 1.0)
        return {
            "island_id": entry["id"], "landform_name": entry["name"],
            "landform_kind": "island", "landform_place": entry.get("place") or "",
            "width_km": width, "height_km": height, "scale": scale, "ring": ring,
            "feather_km": feather, "bearing_deg": bearing, "jitter": jitter,
            "jitter_seed": seed, "strength": strength, "base_m": None,
            "radius_km": longer / 2.0,
            "stamp_extent": (width / longer, height / longer),
            "reach_km": 0.5 * math.hypot(width, height) + feather,
        }
    raise ValueError(Text("A landform is placed at one centre"))


def signed_unit(seed: int, channel: int) -> float:
    """A number in [-1, 1) from the stamp hash, the same bits in both engines."""
    return _hash(int(seed), int(channel), 0) * 2.0 - 1.0


def jitter_uv(u, v, jitter: float, seed: int):
    """Shift, turn and scale sample coordinates. Jitter 0 leaves them."""
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    if jitter <= 0.0:
        return u, v
    du = signed_unit(seed, 1) * jitter * 0.06
    dv = signed_unit(seed, 2) * jitter * 0.06
    angle = signed_unit(seed, 3) * jitter * (6.0 * math.pi / 180.0)
    scale = 1.0 + signed_unit(seed, 4) * jitter * 0.08
    cos_t, sin_t = math.cos(angle), math.sin(angle)
    return (u * cos_t - v * sin_t) * scale + du, (u * sin_t + v * cos_t) * scale + dv


def edge_weight(u, v) -> np.ndarray:
    """1 inside the rectangle, smoothstep to 0 across the outer 6%."""
    t = np.maximum(np.abs(u), np.abs(v))
    feather = np.clip((t - FEATHER_START) / (1.0 - FEATHER_START), 0.0, 1.0)
    feather = feather * feather * (3.0 - 2.0 * feather)
    weight = np.where(t >= 1.0, 0.0, np.where(t <= FEATHER_START, 1.0, 1.0 - feather))
    return np.where(np.isfinite(u) & np.isfinite(v), weight, 0.0)


def sample_relief(grid: np.ndarray, u, v) -> np.ndarray:
    """Bilinear metres. The same index arithmetic as an image stamp, and
    the top row is north, so v = 1 reads row 0."""
    rows, cols = grid.shape
    px = np.clip((np.asarray(u, dtype=np.float64) + 1.0) * 0.5 * cols - 0.5, 0.0, cols - 1.0)
    py = np.clip((1.0 - np.asarray(v, dtype=np.float64)) * 0.5 * rows - 0.5, 0.0, rows - 1.0)
    x0 = np.minimum(np.floor(px).astype(np.int64), cols - 2)
    y0 = np.minimum(np.floor(py).astype(np.int64), rows - 2)
    fx = px - x0
    fy = py - y0
    top = grid[y0, x0] * (1.0 - fx) + grid[y0, x0 + 1] * fx
    bottom = grid[y0 + 1, x0] * (1.0 - fx) + grid[y0 + 1, x0 + 1] * fx
    return top * (1.0 - fy) + bottom * fy


def local_km(lat: float, lon: float, xyz, planet_km: float, bearing_deg: float):
    """Kilometres (right, up) on the plane touching the planet at the
    centre, turned by the bearing. The far side of the planet is NaN.
    Bearing 0 leaves right to the east and up to the north."""
    a, b = math.radians(lat), math.radians(lon)
    centre = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
    east = np.array([-math.sin(b), math.cos(b), 0.0])
    north = np.array([-math.sin(a) * math.cos(b), -math.sin(a) * math.sin(b), math.cos(a)])
    xyz = np.asarray(xyz, dtype=np.float64)
    x = (xyz @ east) * planet_km
    y = (xyz @ north) * planet_km
    turn = math.radians(bearing_deg)
    cos_t, sin_t = math.cos(turn), math.sin(turn)
    up = y * cos_t + x * sin_t
    right = x * cos_t - y * sin_t
    behind = (xyz @ centre) <= 0.0
    return (np.where(behind, np.nan, right), np.where(behind, np.nan, up))


def turn_km(east, north, bearing_deg: float):
    """The same turn on a flat sheet, where east and north are already km."""
    turn = math.radians(bearing_deg)
    cos_t, sin_t = math.cos(turn), math.sin(turn)
    east = np.asarray(east, dtype=np.float64)
    north = np.asarray(north, dtype=np.float64)
    return east * cos_t - north * sin_t, north * cos_t + east * sin_t


def _frame(params, xyz, planet_km):
    right, up = local_km(params["nodes"][0][0], params["nodes"][0][1], xyz, planet_km,
                         params["bearing_deg"])
    return right / (params["width_km"] / 2.0), up / (params["height_km"] / 2.0)


def landform_metres(params, u, v) -> np.ndarray:
    su, sv = jitter_uv(u, v, float(params["jitter"]), int(params["jitter_seed"]))
    return sample_relief(params["relief"], su, sv)


def blend_heights(params, ground, weight, metres) -> np.ndarray:
    """The stamp blends (world/sculpt_stamp.heights) with the relief in metres."""
    return stamp_heights({
        "delta_m": 1.0, "strength": params["strength"],
        "stamp_blend": params["stamp_blend"], "base_m": params.get("base_m"),
    }, ground, weight, metres)


def inside_ring(x, y, ring: np.ndarray) -> np.ndarray:
    """Even-odd, the same comparisons the browser uses."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    inside = np.zeros(x.shape, dtype=bool)
    count = len(ring)
    for index in range(count):
        previous = index - 1
        xi, yi = float(ring[index, 0]), float(ring[index, 1])
        xj, yj = float(ring[previous, 0]), float(ring[previous, 1])
        cross = (yi > y) != (yj > y)
        den = yj - yi
        xcross = (xj - xi) * (y - yi) / (den if den != 0.0 else 1.0) + xi
        inside ^= cross & (x < xcross)
    return inside


def ring_distance(x, y, ring: np.ndarray) -> np.ndarray:
    """Distance in km to the nearest edge of the ring."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    best = np.full(x.shape, np.inf, dtype=np.float64)
    count = len(ring)
    for index in range(count):
        x0, y0 = float(ring[index, 0]), float(ring[index, 1])
        x1, y1 = float(ring[(index + 1) % count, 0]), float(ring[(index + 1) % count, 1])
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq <= 0.0:
            dist = np.hypot(x - x0, y - y0)
        else:
            along = np.clip(((x - x0) * dx + (y - y0) * dy) / length_sq, 0.0, 1.0)
            dist = np.hypot(x - (x0 + along * dx), y - (y0 + along * dy))
        best = np.minimum(best, dist)
    return best


def jitter_km(x, y, jitter: float, seed: int, width_km: float):
    """The island's jitter in kilometres: 6% of its width, a few degrees
    and 8% of scale, at most. Jitter 0 leaves the outline where it was."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if jitter <= 0.0:
        return x, y
    du = signed_unit(seed, 1) * jitter * 0.06 * width_km
    dv = signed_unit(seed, 2) * jitter * 0.06 * width_km
    angle = signed_unit(seed, 3) * jitter * (6.0 * math.pi / 180.0)
    scale = 1.0 + signed_unit(seed, 4) * jitter * 0.08
    cos_t, sin_t = math.cos(angle), math.sin(angle)
    return (x * cos_t - y * sin_t) * scale + du, (x * sin_t + y * cos_t) * scale + dv


def island_heights(params, ground, x, y) -> Tuple[np.ndarray, np.ndarray]:
    """Weights and new heights. Sea inside the outline is lifted toward a
    low coast at the edge and a low crest inward. Land above the crest stays."""
    sx, sy = jitter_km(x, y, float(params["jitter"]), int(params["jitter_seed"]),
                       float(params["width_km"]))
    ring = params["ring"]
    inside = inside_ring(sx, sy, ring)
    distance = ring_distance(sx, sy, ring)
    feather = float(params["feather_km"])
    weight = np.where(inside, np.clip(distance / feather, 0.0, 1.0), 0.0)
    span = 0.35 * max(float(params["width_km"]), float(params["height_km"]))
    t = np.clip(distance / span, 0.0, 1.0)
    dome = ISLAND_COAST_M + (ISLAND_CREST_M - ISLAND_COAST_M) * t * t * (3.0 - 2.0 * t)
    share = weight * float(params["strength"])
    updated = np.asarray(ground, dtype=np.float64) + share * np.maximum(dome - ground, 0.0)
    return weight, updated


def _row_band(grid, lat, lon, reach_km):
    from .sculpt_stroke import _row_band as band
    from .sculpt_stroke import _unit
    ratio = float(reach_km) / float(grid.radius_km)
    reach = math.pi / 2.0 if ratio >= 1.0 else math.asin(min(1.0, ratio))
    return band(grid, [_unit(lat, lon)], reach)


def _footprint(grid, params):
    """Weights and the xyz of the rows the footprint can reach."""
    lat, lon, _pressure = params["nodes"][0]
    if getattr(grid, "plane", False):
        from .sculpt_sheet import turned
        x, y = turned(grid, params)
        if params["tool"] == "landform":
            x, y = x / (params["width_km"] / 2), y / (params["height_km"] / 2)
            weights = edge_weight(x, y)
        else:
            weights, _ = island_heights(params, np.zeros_like(x), x, y)
        return weights * grid.inside, 0, grid.h - 1, (x, y)
    first, last = _row_band(grid, lat, lon, float(params["reach_km"]))
    xyz = grid.xyz[first:last + 1]
    if params["tool"] == "landform":
        u, v = _frame(params, xyz, grid.radius_km)
        weights = edge_weight(u, v)
    else:
        right, up = local_km(lat, lon, xyz, grid.radius_km, params["bearing_deg"])
        weights, _updated = island_heights(params, np.zeros(xyz.shape[:-1]), right, up)
    return weights, first, last, xyz


def band_weights(grid, params):
    """Edge weights over the rows the footprint can reach, as a stroke's."""
    weights, first, last, _xyz = _footprint(grid, params)
    return weights, first, last


def _affect(params, band):
    chosen = np.ones(band.shape, dtype=bool)
    if params.get("affect") == "land":
        chosen &= band > 0.0
    elif params.get("affect") == "sea":
        chosen &= band <= 0.0
    return chosen


def apply_band(grid, elevation, params) -> None:
    """Apply one measured stamp to ``elevation`` in place."""
    weights, first, last, xyz = _footprint(grid, params)
    band = elevation[first:last + 1]
    lat, lon, _pressure = params["nodes"][0]
    chosen = (weights > 0.0) & _affect(params, band)
    if not chosen.any():
        return
    if params["tool"] == "landform":
        u, v = xyz if getattr(grid, "plane", False) else _frame(params, xyz, grid.radius_km)
        metres = landform_metres(params, u[chosen], v[chosen])
        band[chosen] = blend_heights(params, band[chosen], weights[chosen], metres)
    else:
        right, up = xyz if getattr(grid, "plane", False) else local_km(lat, lon, xyz, grid.radius_km, params["bearing_deg"])
        _weight, updated = island_heights(params, band, right, up)
        band[chosen] = updated[chosen]
    elevation[first:last + 1] = band


def cell_weight(params, lat, lon) -> np.ndarray:
    """Weight at arbitrary cells, for a continent or region tile."""
    right, up = _cell_km(params, lat, lon)
    if params["tool"] == "landform":
        return edge_weight(*_scaled(params, right, up))
    weight, _updated = island_heights(params, np.zeros(np.shape(lat)), right, up)
    return weight


def _cell_km(params, lat, lon):
    """Cells' (right, up) km from a closer map's stamp, turned by its
    bearing: on the plane touching the planet, or straight chart km on a
    flat sheet (``params["sheet"]``, world/continent_sculpt.py)."""
    lat0, lon0 = params["nodes"][0][0], params["nodes"][0][1]
    if params.get("sheet"):
        from .sculpt_sheet import chart_offsets
        return turn_km(*chart_offsets(params["sheet"], lat0, lon0, lat, lon), params["bearing_deg"])
    return local_km(lat0, lon0, _units(lat, lon), float(params["planet_radius_km"]),
                    params["bearing_deg"])


def _scaled(params, right, up):
    return right / (params["width_km"] / 2.0), up / (params["height_km"] / 2.0)


def _units(lat, lon):
    a = np.radians(np.asarray(lat, dtype=np.float64))
    b = np.radians(np.asarray(lon, dtype=np.float64))
    return np.stack([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)], axis=-1)


def paint_cells(params, ground, lat, lon) -> np.ndarray:
    """``ground`` with one stamp applied at the cells ``lat``, ``lon``."""
    out = np.asarray(ground, dtype=np.float64).copy()
    right, up = _cell_km(params, lat, lon)
    if params["tool"] == "landform":
        u, v = _scaled(params, right, up)
        weight = edge_weight(u, v)
        chosen = (weight > 0.0) & _affect(params, out)
        if not chosen.any():
            return out
        metres = landform_metres(params, u[chosen], v[chosen])
        out[chosen] = blend_heights(params, out[chosen], weight[chosen], metres)
        return out
    weight, updated = island_heights(params, out, right, up)
    chosen = (weight > 0.0) & _affect(params, out)
    out[chosen] = updated[chosen]
    return out


def world_level(grid, params, elevation: np.ndarray) -> float:
    """The level a landform's surface stood on, read back off the world."""
    weights, first, last = band_weights(grid, params)
    band = np.asarray(elevation, dtype=np.float64)[first:last + 1]
    chosen = weights > 0.0
    if not chosen.any():
        return 0.0
    xyz = grid.xyz[first:last + 1]
    u, v = _frame(params, xyz, grid.radius_km)
    relief = np.zeros(weights.shape, dtype=np.float64)
    relief[chosen] = landform_metres(params, u[chosen], v[chosen])
    share = weights * float(params["strength"])
    return footing(band[chosen] - share[chosen] * relief[chosen], weights[chosen])


def describe(params: Mapping[str, Any]) -> str:
    """The stamp in a review's words."""
    kind = str(params.get("landform_kind") or "landform").replace("_", " ")
    name = params.get("landform_name") or ""
    across = max(float(params["width_km"]), float(params["height_km"]))
    if params["tool"] == "island_outline":
        return f"island outline · {name} · {round(across):,} km across"
    return (f"{kind} · {name} · {round(across):,} km across · {params['stamp_blend']}")


def clean_flat_mark(raw: Mapping[str, Any]) -> Dict[str, Any]:
    """One flat-sheet mark. The height is applied with the other marks on
    rebuild; the radius only draws the reach."""
    from .flat_world import SCULPT_RADIUS_KM
    mode = str(raw.get("mode") or "")
    try:
        x_km = float(raw["x_km"])
        y_km = float(raw["y_km"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(Text("A sculpt mark needs a place and a size")) from exc
    if not (math.isfinite(x_km) and math.isfinite(y_km)):
        raise ValueError(Text("A sculpt mark needs a place and a size"))
    fake = {"tool": "landform" if mode == "landform" else "island_outline",
            "path": [{"lat": 0.0, "lon": 0.0}], **raw}
    params = validate(fake)
    return {
        "mode": mode, "x_km": round(x_km, 3), "y_km": round(y_km, 3),
        "radius_km": round(float(np.clip(params["reach_km"], *SCULPT_RADIUS_KM)), 3),
        "amount_m": 0.0,
        "landform": params.get("landform_id"), "island": params.get("island_id"),
        "width_km": round(float(params["width_km"]), 3),
        "height_km": round(float(params["height_km"]), 3),
        "bearing_deg": round(float(params["bearing_deg"]), 3),
        "strength": round(float(params["strength"]), 4),
        "jitter": round(float(params["jitter"]), 4),
        "jitter_seed": int(params["jitter_seed"]),
        "stamp_blend": params.get("stamp_blend") or "replace",
        "scale": round(float(params.get("scale") or 1.0), 4),
    }


def apply_flat(grid, elevation: np.ndarray, mark: Mapping[str, Any]) -> None:
    """Press one flat mark into ``elevation`` in place. Distances are the
    sheet's own kilometres (a ring's surface kilometres, not a texture
    wrapped around the tube)."""
    if mark["mode"] == "landform":
        entry = _by_id("landforms").get(mark.get("landform") or "")
        if entry is None:
            return
        width, height = float(entry["width_km"]), float(entry["height_km"])
        relief = relief_grid(entry)
        east, north = grid.offsets_km(mark["x_km"], mark["y_km"])
        right, up = turn_km(east, north, float(mark.get("bearing_deg") or 0.0))
        u, v = right / (width / 2.0), up / (height / 2.0)
        weight = edge_weight(u, v)
        inside = getattr(grid, "inside", None)
        if inside is not None:
            weight = np.where(inside, weight, 0.0)
        chosen = weight > 0.0
        if not chosen.any():
            return
        metres = sample_relief(relief, *jitter_uv(
            u[chosen], v[chosen], float(mark.get("jitter") or 0.0), int(mark.get("jitter_seed") or 0)))
        elevation[chosen] = blend_heights({
            "strength": float(mark.get("strength") if mark.get("strength") is not None else 1.0),
            "stamp_blend": mark.get("stamp_blend") or "replace", "base_m": None,
        }, elevation[chosen], weight[chosen], metres)
        return
    entry = _by_id("islands").get(mark.get("island") or "")
    if entry is None:
        return
    scale = float(mark.get("scale") or 1.0)
    params = {
        "width_km": float(entry["width_km"]) * scale,
        "height_km": float(entry["height_km"]) * scale,
        "ring": np.asarray(entry["ring"], dtype=np.float64) * scale,
        "feather_km": max(1.0, 0.02 * max(float(entry["width_km"]), float(entry["height_km"])) * scale),
        "jitter": float(mark.get("jitter") or 0.0),
        "jitter_seed": int(mark.get("jitter_seed") or 0),
        "strength": float(mark.get("strength") if mark.get("strength") is not None else 1.0),
    }
    east, north = grid.offsets_km(mark["x_km"], mark["y_km"])
    right, up = turn_km(east, north, float(mark.get("bearing_deg") or 0.0))
    weight, updated = island_heights(params, elevation, right, up)
    inside = getattr(grid, "inside", None)
    if inside is not None:
        weight = np.where(inside, weight, 0.0)
    chosen = weight > 0.0
    elevation[chosen] = updated[chosen]
