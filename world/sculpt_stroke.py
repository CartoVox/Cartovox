"""Painted sculpt strokes: one record for one movement of the hand.

The first painting tool laid a row of ordinary round brushes along the
pointer's path -- up to 160 records a stroke, each one a separate edit in the
list, each one re-applied over the whole planet on every rebuild. It worked,
and it was the wrong shape: a stroke is a line with a width, not a string of
beads, and the author thinks of it as one thing they did.

A stroke record therefore carries the path itself. The terrain engine turns it
into a *capsule*: every cell's distance to the nearest point of the drawn
polyline, measured on the sphere, through a brush falloff. That makes the
result independent of how fast the hand moved or how often the pointer
reported -- a slow stroke and a quick one over the same line raise the same
ground -- and the browser's live engine (``web/sculpt-engine.js``) evaluates
the very same arithmetic, so what the author watches appear under the brush is
what the rebuild applies.

Within one stroke the weights combine by *maximum*, not by sum. Going back over
the same line inside one movement does not dig twice; lifting the pen and
drawing again does, exactly as a second pass of a real brush would.

A stroke may instead *fill* the shape its points outline (``fill:
"polygon"``): the path is then a polygon's corners, joined by edges straight
in latitude and longitude, and every cell whose centre lies inside takes the
full weight -- a hard edge, the way a drawn wall or a floating city's rim is
hard. Which cells are inside is the rule a drawn kept area already uses
(``terrain_protection.polygon_mask``), which the browser mirrors cell for cell.

Nothing here reads or writes a world directory.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import coast_lasso, sculpt_height, sculpt_terrace
from .ui_text import Text


#: Every painted tool. Their meanings are spelled out in :func:`apply_stroke`.
STROKE_TOOLS = (
    "raise", "lower", "smooth", "flatten", "noise", "mountains", "coast",
    "land", "sea", "terrace", "cliff", "forest", "clearing", "biome", "canyon", "mesa",
    "crater", "weather", "erode", "shore", "stamp", "landform", "island_outline",
    coast_lasso.TOOL, *sculpt_terrace.TOOLS,
)
#: Weather wears crests down to the smoothed ground at full strength and
#: fills hollows toward it at this share: material comes off the heights
#: faster than it settles in the low ground, as a slope's weathering takes it.
WEATHER_FILL = 0.35
#: Smooth coast (``shore``) smooths the ground only near sea level: at full
#: share on the shoreline, fading to nothing this far above or below it, so a
#: ragged coast is drawn smooth while the hills behind it and the sea floor
#: keep their shape.
SHORE_BAND_M = 400.0
#: Erode runs the world's own erosion (world/hydrology.erosion_increment,
#: routed by world/erosion_flow.erosion_routing) this many passes over the
#: whole planet, so the rivers that reach the brush bring their catchment
#: with them, and keeps the change only under the brush.
ERODE_PASSES = 4
#: The tools that paint where trees grow rather than where the ground is.
#: They ride the stroke machinery (validation, the pending list, undo, the
#: rebuild) but never move a cell; their weights become a multiplier on
#: ``forest_cover`` that ``biomes.classify`` reads (see woodland_from_strokes).
WOODLAND_TOOLS = ("forest", "clearing")
#: What a full-strength forest stroke and clearing do to ``forest_cover``,
#: the same numbers a drawn region asks for (region_briefs.WOODLAND_MULTIPLIER).
FOREST_GAIN = 2.0
CLEARING_FLOOR = 0.35
#: The tools that only ever move the ground one way toward their target --
#: Paint land raises, Paint sea sinks -- unless they overwrite
#: (``overwrite: true``), when they set it to the target both ways.
OVERWRITE_TOOLS = ("land", "sea")
#: Which cells a stroke may change, judged on the ground before the stroke.
AFFECT = ("all", "land", "sea")
#: How the pen's pressure is spent.
PRESSURE = ("none", "strength", "size", "both")
#: Which side of a cliff's line rises, relative to the drawing direction.
CLIFF_SIDES = ("left", "right")
#: How a stroke's points are read: a line swept by the brush, or the corners
#: of a shape it fills. A whole-area pass has no stroke points.
FILLS = ("line", "polygon", "whole")
POLYGON_FALLOFFS = ("hard", "inward-v1")
#: A cliff's face is one grid cell wide, or this share of the brush when
#: that is wider, so a big brush still reads as a scarp and not a slope.
CLIFF_FACE_SHARE = 0.05

MAX_STROKE_NODES = 1500
MIN_RADIUS_KM = 5.0
MAX_RADIUS_KM = 1500.0
#: With "keep the coastline" on, land never drops below this and sea never
#: rises above its negative, so no cell changes side of sea level.
KEEP_COAST_MARGIN_M = 1.0
#: The smoothing length a smooth stroke uses, as a share of its radius.
SMOOTH_LENGTH_SHARE = 0.35
#: Pressure never shrinks a dab below this share of the brush, or a light
#: touch would leave a line one cell wide that reads as a scratch.
MIN_PRESSURE_SIZE = 0.2
MIN_PRESSURE = 0.05


# ---------------------------------------------------------------------------
# Falloff
# ---------------------------------------------------------------------------

def falloff(t, hardness: float):
    """Weight at normalised distance ``t`` (0 centre, 1 rim).

    ``hardness`` 0 is a cosine bell from the centre out; 1 is a flat disc with
    a thin soft rim (5 %). In between, the inner share of the radius is flat
    and the rest falls away on a cosine, which is the brush model every
    painting program has taught authors to expect.
    """
    inner = min(0.95, max(0.0, float(hardness)) * 0.95)
    t = np.asarray(t, dtype=np.float64)
    u = np.clip((t - inner) / (1.0 - inner), 0.0, 1.0)
    weight = 0.5 * (1.0 + np.cos(np.pi * u))
    return np.where(t >= 1.0, 0.0, np.where(t <= inner, 1.0, weight))


# ---------------------------------------------------------------------------
# Portable noise
#
# The pipeline's Noise3D shuffles its lattice with NumPy's PCG64, which the
# browser cannot reproduce. Sculpt noise is shared with the browser, so its
# lattice is shuffled by a 32-bit LCG both languages compute identically; the
# gradient arithmetic is the same Perlin scheme as Noise3D.
# ---------------------------------------------------------------------------

_GRAD3 = np.array(
    [[1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0],
     [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
     [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1]], dtype=np.float64)


def portable_permutation(seed: int) -> np.ndarray:
    """A 512-entry lattice permutation from a 32-bit LCG (mirrored in JS)."""
    state = int(seed) & 0xFFFFFFFF
    table = list(range(256))
    for index in range(255, 0, -1):
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        other = state % (index + 1)
        table[index], table[other] = table[other], table[index]
    return np.array(table + table, dtype=np.int64)


class PortableNoise:
    """Perlin gradient noise on unit vectors with a browser-portable lattice."""

    def __init__(self, seed: int):
        self.perm = portable_permutation(seed)

    def sample(self, x, y, z):
        p = self.perm
        xi = np.floor(x).astype(np.int64)
        yi = np.floor(y).astype(np.int64)
        zi = np.floor(z).astype(np.int64)
        xf, yf, zf = x - xi, y - yi, z - zi

        def fade(t):
            return t * t * t * (t * (t * 6 - 15) + 10)

        u, v, w = fade(xf), fade(yf), fade(zf)
        xf1, yf1, zf1 = xf - 1, yf - 1, zf - 1

        def grad(dx, dy, dz):
            h = p[(p[(p[(xi + dx) & 255] + ((yi + dy) & 255)) & 511]
                   + ((zi + dz) & 255)) & 511] % 12
            g = _GRAD3[h]
            return (g[..., 0] * (xf1 if dx else xf)
                    + g[..., 1] * (yf1 if dy else yf)
                    + g[..., 2] * (zf1 if dz else zf))

        n000, n100 = grad(0, 0, 0), grad(1, 0, 0)
        n010, n110 = grad(0, 1, 0), grad(1, 1, 0)
        n001, n101 = grad(0, 0, 1), grad(1, 0, 1)
        n011, n111 = grad(0, 1, 1), grad(1, 1, 1)
        x00 = n000 + u * (n100 - n000)
        x10 = n010 + u * (n110 - n010)
        x01 = n001 + u * (n101 - n001)
        x11 = n011 + u * (n111 - n011)
        y0 = x00 + v * (x10 - x00)
        y1 = x01 + v * (x11 - x01)
        return (y0 + w * (y1 - y0)) * 1.4

    def fbm(self, x, y, z, octaves=4, freq=8.0, lacunarity=2.0, gain=0.5,
            offset=0.0):
        total = np.zeros(np.shape(x), dtype=np.float64)
        amp, f, norm = 1.0, float(freq), 0.0
        for octave in range(int(octaves)):
            shift = offset + octave * 17.31
            total = total + amp * self.sample(x * f + shift, y * f + shift,
                                              z * f + shift)
            norm += amp
            amp *= gain
            f *= lacunarity
        return total / max(norm, 1e-9)

    def ridged(self, x, y, z, octaves=4, freq=8.0, lacunarity=2.0, gain=0.5,
               offset=0.0):
        """0..1 ridged multifractal: sharp crests along the zero lines."""
        total = np.zeros(np.shape(x), dtype=np.float64)
        amp, f, norm = 1.0, float(freq), 0.0
        for octave in range(int(octaves)):
            shift = offset + octave * 23.77
            n = 1.0 - np.abs(self.sample(x * f + shift, y * f + shift,
                                         z * f + shift))
            total = total + amp * (n * n)
            norm += amp
            amp *= gain
            f *= lacunarity
        return total / max(norm, 1e-9)


def noise_frequency(radius_km: float, scale_km: float | None,
                    planet_radius_km: float) -> float:
    """Unit-sphere frequency whose wavelength is ``scale_km`` on the ground."""
    wavelength = float(scale_km) if scale_km else max(10.0, radius_km * 0.45)
    return float(np.clip(planet_radius_km / max(1.0, wavelength), 2.0, 400.0))


def detail_seed(operation: Mapping[str, Any]) -> int:
    """Stable seed shared with the browser (first node, then node count)."""
    supplied = operation.get("detail_seed")
    if supplied is not None:
        return int(supplied) & 0x7FFFFFFF
    nodes = operation.get("path") or []
    first = nodes[0] if nodes else {}
    lat = round((float(first.get("lat", 0.0)) + 90.0) * 1000)
    lon = round((float(first.get("lon", 0.0)) + 180.0) * 1000)
    return int(lat * 1_000_003 + lon * 97 + len(nodes) * 131) & 0x7FFFFFFF


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _number(operation, key, default, low, high, name):
    raw = operation.get(key, default)
    try:
        value = float(default if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"A painted stroke has an unusable {name}") from exc
    if not math.isfinite(value):
        raise ValueError(f"A painted stroke has a non-finite {name}")
    return min(high, max(low, value))


def validate_stroke(operation: Mapping[str, Any], *,
                    min_radius_km: float = MIN_RADIUS_KM) -> Dict[str, Any]:
    """Return the normalised stroke parameters, or raise ``ValueError``.
    ``min_radius_km``: the smallest brush, finer for a stroke painted on a
    region map (world/continent_sculpt.py)."""
    tool = str(operation.get("tool") or "")
    if tool not in STROKE_TOOLS:
        raise ValueError(
            f"A painted stroke needs a tool ({', '.join(STROKE_TOOLS)})")
    fill = str(operation.get("fill") or "line")
    if fill not in FILLS or (fill == "whole" and tool not in sculpt_terrace.TOOLS):
        raise ValueError("A painted stroke is a line or a filled polygon")
    raw = operation.get("path", [])
    if (not isinstance(raw, Sequence) or isinstance(raw, (str, bytes))
            or (not raw and fill != "whole")):
        raise ValueError("A painted stroke needs at least one point")
    if len(raw) > MAX_STROKE_NODES:
        raise ValueError(
            f"A painted stroke is limited to {MAX_STROKE_NODES} points")
    nodes: List[Tuple[float, float, float]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ValueError(f"Stroke point {index + 1} must be an object")
        try:
            lat = float(item["lat"])
            lon = float(item["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"Stroke point {index + 1} needs a latitude and longitude") from exc
        if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
                and math.isfinite(lon) and -180.0 <= lon <= 180.0):
            raise ValueError(f"Stroke point {index + 1} is not on the planet")
        pressure = item.get("p", 1.0)
        try:
            pressure = float(1.0 if pressure is None else pressure)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Stroke point {index + 1} has an unusable pressure") from exc
        if not math.isfinite(pressure):
            raise ValueError(f"Stroke point {index + 1} has a non-finite pressure")
        nodes.append((lat, lon, min(1.0, max(MIN_PRESSURE, pressure))))
    affect = str(operation.get("affect") or "all")
    if affect not in AFFECT:
        raise ValueError("A painted stroke affects all, land or sea")
    pressure_mode = str(operation.get("pressure") or "none")
    if pressure_mode not in PRESSURE:
        raise ValueError("Stroke pressure is none, strength, size or both")
    side = str(operation.get("side") or "left")
    if side not in CLIFF_SIDES:
        raise ValueError("A cliff rises on the left or the right of its line")
    polygon_falloff = str(operation.get("polygon_falloff") or "hard")
    if polygon_falloff not in POLYGON_FALLOFFS:
        raise ValueError("Polygon falloff must be hard or inward-v1")
    polygon = None
    if fill == "polygon":
        if tool == "cliff":
            raise ValueError("A cliff rises along a line; draw it as a stroke, not a polygon")
        from .terrain_protection import protection_polygon
        polygon = protection_polygon(
            {"polygon": [{"lat": lat, "lon": lon} for lat, lon, _ in nodes]},
            what="A filled polygon")
    params = {
        "tool": tool,
        "nodes": nodes,
        "radius_km": _number(operation, "radius_km", 100.0, min_radius_km,
                             MAX_RADIUS_KM, "radius"),
        "hardness": _number(operation, "hardness", 0.35, 0.0, 1.0, "hardness"),
        "strength": _number(operation, "strength", 1.0, 0.0, 1.0, "strength"),
        "delta_m": _number(operation, "delta_m", 400.0, -12000.0, 12000.0,
                           "height change"),
        "target_m": _number(operation, "target_m", 0.0, -12000.0, 12000.0,
                            "target height"),
        "step_m": _number(operation, "step_m", 250.0, 10.0, 5000.0,
                          "terrace step"),
        "scale_km": _number(operation, "scale_km", 0.0, 0.0, 5000.0,
                            "noise scale"),
        "affect": affect,
        "keep_coast": bool(operation.get("keep_coast", False)),
        # Overwrite: Paint land and Paint sea set the ground to their
        # target, lowering higher land and raising deeper sea too.
        "overwrite": operation.get("overwrite") is True and tool in OVERWRITE_TOOLS,
        "pressure": pressure_mode,
        "side": side,
        "fill": fill,
        "polygon": polygon,
        "polygon_falloff": polygon_falloff,
        "seed": detail_seed(operation),
    }
    params.update(sculpt_height.target_fields(operation, tool))
    if tool == "biome":
        # A biome the author paints outright. Climate still classifies the
        # cell; this choice replaces it afterwards (world/biome_author.py).
        from .biome_author import paintable_key
        biome = str(operation.get("biome") or "")
        if not paintable_key(biome):
            raise ValueError(Text("A painted biome needs a biome kind."))
        params["biome"] = biome
    if tool == "crater":
        # One centre and its own settings (world/craters.py); it moves the
        # ground wherever it lies, land or sea.
        from .craters import validate as validate_crater
        params.update(validate_crater(operation))
        params["affect"] = "all"
        params["keep_coast"] = False
    if tool == "stamp":
        # One centre and a shape laid on a square round it
        # (world/sculpt_stamp.py).
        from .sculpt_stamp import validate as validate_stamp
        params.update(validate_stamp(operation))
        params["pressure"] = "none"
    if tool in ("landform", "island_outline"):
        # A measured landform or a real island outline, at its true size.
        # The brush's 1,500 km clamp has already run; the footprint's own
        # reach replaces it, and only for these two tools.
        from .landform_stamps import validate as validate_landform
        params.update(validate_landform(operation))
        params["radius_km"] = params["reach_km"]
        params["affect"] = "all"
        params["keep_coast"] = False
        params["pressure"] = "none"
        params["hardness"] = 1.0
    if tool == "reterrace":
        params["softness"] = _number(operation, "softness", 0.2, 0.0, 1.0,
                                     "terrace softness")
    if tool == "deterrace":
        # Its reconstruction anchors the coast and only reads land treads.
        params["affect"] = "land"
        params["keep_coast"] = False
    if fill == "whole" and "terrace_area" in operation:
        params["area"] = sculpt_terrace.validate_area(operation["terrace_area"])
    if tool == coast_lasso.TOOL:
        if polygon is None:
            raise ValueError(Text("Coast lasso needs a closed loop"))
        params.update({key: _number(operation, key, default, 0.0, limit, name)
                       for key, (default, limit, name) in coast_lasso.CONTROLS.items()})
        params.update(affect="all", keep_coast=False, polygon_falloff="inward-v1",
                      radius_km=max(0.01, max(params["roughness_km"], params["bays_km"],
                                              params["islands_km"]) / 4.0),
                      hardness=0.35)
    return params


# ---------------------------------------------------------------------------
# Geometry: the capsule a path sweeps on the sphere
# ---------------------------------------------------------------------------

def _unit(lat: float, lon: float) -> np.ndarray:
    a, b = math.radians(lat), math.radians(lon)
    return np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b),
                     math.sin(a)], dtype=np.float64)


def _slerp_points(start: np.ndarray, end: np.ndarray, step_angle: float
                  ) -> Tuple[List[np.ndarray], float]:
    """Points along the arc, no further apart than ``step_angle`` radians.

    Returns the points and the half-spacing actually used, which pads every
    sampled cap so the union of caps is a superset of the swept capsule.
    """
    angle = math.acos(min(1.0, max(-1.0, float(np.dot(start, end)))))
    if angle < 1e-12:
        return [start], 0.0
    count = max(1, int(math.ceil(angle / max(step_angle, 1e-9))))
    sine = math.sin(angle)
    points = []
    for index in range(count + 1):
        s = index / count
        a = math.sin((1.0 - s) * angle) / sine
        b = math.sin(s * angle) / sine
        points.append(a * start + b * end)
    return points, angle / count * 0.5


def _row_band(grid, points: Sequence[np.ndarray], reach: float
              ) -> Tuple[int, int]:
    """Inclusive row range covering every cap of angular radius ``reach``."""
    lats = [math.asin(min(1.0, max(-1.0, float(p[2])))) for p in points]
    north = min(math.pi / 2, max(lats) + reach)
    south = max(-math.pi / 2, min(lats) - reach)
    cell = math.pi / grid.h
    # Row r's centre latitude is pi/2 - (r + 0.5) * cell.
    first = int(math.floor((math.pi / 2 - north) / cell - 0.5)) - 1
    last = int(math.ceil((math.pi / 2 - south) / cell - 0.5)) + 1
    if north >= math.pi / 2 - cell:
        first = 0
    if south <= -math.pi / 2 + cell:
        last = grid.h - 1
    return max(0, first), min(grid.h - 1, last)


def _segment_columns(grid, points: Sequence[np.ndarray], reach: float):
    """Columns (full-width indices, west to east, wrapping) that every cap of
    angular radius ``reach`` round ``points`` stays inside, or None for all.

    A cap centred at latitude phi spans asin(sin reach / cos phi) of longitude
    at its widest; one cell of margin each side keeps the window a superset
    of the capsule, so the cells it leaves out would have weighed exactly 0.
    """
    step = 2.0 * math.pi / grid.w
    lons: List[float] = []
    halves: List[float] = []
    for point in points:
        lat = math.asin(min(1.0, max(-1.0, float(point[2]))))
        lon = math.atan2(float(point[1]), float(point[0]))
        if abs(lat) + reach >= math.pi / 2 - step:
            return None
        ratio = math.sin(reach) / math.cos(lat)
        if ratio >= 1.0:
            return None
        if lons:
            # Unwrap next to the first point: a segment's points are close.
            lon += 2.0 * math.pi * round((lons[0] - lon) / (2.0 * math.pi))
        lons.append(lon)
        halves.append(math.asin(ratio) + step)
    west = min(lon - half for lon, half in zip(lons, halves))
    east = max(lon + half for lon, half in zip(lons, halves))
    # Column c's centre is -pi + (c + 0.5) * step.
    first = int(math.floor((west + math.pi) / step - 0.5)) - 1
    last = int(math.ceil((east + math.pi) / step - 0.5)) + 1
    if last - first + 1 >= grid.w:
        return None
    return np.arange(first, last + 1) % grid.w


def cliff_face_km(grid, radius_km: float) -> float:
    """Width of the scarp: one cell, or a small share of a big brush."""
    return max(math.pi * grid.radius_km / grid.h, radius_km * CLIFF_FACE_SHARE)


def cliff_face(signed_km, face_km: float):
    """0 on the low side, 1 on the raised side, a smoothstep across the line.

    ``signed_km`` is the distance to the nearest point of the line, positive
    on the side that rises. The step is centred on the line so the top and
    the foot meet at half height exactly where the author drew.
    """
    t = np.clip(np.asarray(signed_km, dtype=np.float64) / face_km + 0.5,
                0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def stroke_weights(grid, params: Mapping[str, Any]
                   ) -> Tuple[np.ndarray, int, int]:
    """Weights in [0, 1] for rows ``first..last`` (inclusive), full width.

    Returns ``(weights, first, last)`` with ``weights.shape == (rows, w)``.

    A cliff's weights already carry its face: the capsule weight (combined by
    maximum like every other tool) times the step across the line, judged on
    whichever segment is nearest to the cell. Nearest, not any: a segment's
    end reaches half a disc past its end, and at a corner that half-disc
    lies on the other segment's low side, so "any segment says left" would
    spill the cliff round every corner.
    """
    if params.get("polygon"):
        return polygon_weights(grid, params["polygon"],
            radius_km=params["radius_km"], hardness=params["hardness"],
            feather=params.get("polygon_falloff") == "inward-v1")
    if params["fill"] == "whole":
        area = params.get("area")
        weights = (sculpt_terrace.area_mask(area, grid.lat2d_deg, grid.lon2d_deg, grid.radius_km)
                   if area is not None else np.broadcast_to(1.0, (grid.h, grid.w)))
        return weights, 0, grid.h - 1
    if params["tool"] == "stamp":
        return stamp_weights(grid, params)
    if params["tool"] in ("landform", "island_outline"):
        from .landform_stamps import band_weights
        return band_weights(grid, params)
    if getattr(grid, "plane", False):
        from .sculpt_sheet import stroke_weights as sheet_weights
        return sheet_weights(grid, params)
    nodes = params["nodes"]
    radius_km = float(params["radius_km"])
    hardness = float(params["hardness"])
    mode = params["pressure"]
    size_by_pressure = mode in ("size", "both")
    strength_by_pressure = mode in ("strength", "both")
    planet = float(grid.radius_km)
    reach = radius_km / planet
    cliff = params["tool"] == "cliff"
    flip = -1.0 if params.get("side") == "right" else 1.0

    vectors = [_unit(lat, lon) for lat, lon, _ in nodes]
    segments = []
    if len(vectors) == 1:
        segments.append((0, 0))
    else:
        segments.extend((index, index + 1) for index in range(len(vectors) - 1))

    band_points: List[np.ndarray] = []
    band_pad = 0.0
    windows = []
    for a, b in segments:
        points, pad = _slerp_points(vectors[a], vectors[b], reach * 0.5)
        band_points.extend(points)
        band_pad = max(band_pad, pad)
        windows.append((_row_band(grid, points, reach + pad),
                        _segment_columns(grid, points, reach + pad)))
    first, last = _row_band(grid, band_points, reach + band_pad)
    weights = np.zeros((last - first + 1, grid.w), dtype=np.float64)
    # Signed distance to the nearest segment, positive on the rising side.
    nearest = np.full(weights.shape, np.inf, dtype=np.float64) if cliff else None

    # Each segment is evaluated only over the cells its capsule can reach, as
    # the browser's engine does: a cell outside weighs exactly 0 and is never
    # any cell-with-weight's nearest segment, so the field is unchanged and a
    # long stroke no longer costs its segment count times the whole band.
    for (a, b), ((top, bottom), columns) in zip(segments, windows):
        rows = slice(top - first, bottom - first + 1)
        cells = (rows, slice(None)) if columns is None else (rows, columns)
        xyz = grid.xyz[top:bottom + 1]
        if columns is not None:
            xyz = xyz[:, columns]
        start, end = vectors[a], vectors[b]
        pa, pb = nodes[a][2], nodes[b][2]
        chord = end - start
        chord_sq = float(np.dot(chord, chord))
        to_start = np.einsum("ijk,k->ij", xyz, start)
        if chord_sq <= 1e-18:
            along = np.zeros_like(to_start)
            cosine = np.clip(to_start, -1.0, 1.0)
            # A dab has no direction, so it has no low side: a small mesa.
            side = np.ones_like(to_start)
        else:
            start_dot_chord = float(np.dot(start, chord))
            to_chord = np.einsum("ijk,k->ij", xyz, chord)
            along = np.clip((to_chord - start_dot_chord) / chord_sq, 0.0, 1.0)
            length = np.sqrt(np.maximum(
                1e-18,
                1.0 + 2.0 * along * start_dot_chord + along * along * chord_sq))
            cosine = np.clip((to_start + along * to_chord) / length, -1.0, 1.0)
            # Left of the drawing direction is the side the segment's plane
            # normal (start x end) points to; the cell's offset from the
            # line has that sign.
            normal = np.cross(start, end)
            side = np.where(np.einsum("ijk,k->ij", xyz, normal) >= 0.0,
                            flip, -flip)
        distance = np.arccos(cosine) * planet
        pressure = pa + (pb - pa) * along
        size = (MIN_PRESSURE_SIZE + (1.0 - MIN_PRESSURE_SIZE) * pressure
                if size_by_pressure else 1.0)
        weight = falloff(distance / (radius_km * size), hardness)
        if strength_by_pressure:
            weight = weight * pressure
        weights[cells] = np.maximum(weights[cells], weight)
        if cliff:
            held = nearest[cells]
            closer = distance < np.abs(held)
            nearest[cells] = np.where(closer, side * distance, held)
    if cliff:
        weights *= cliff_face(nearest, cliff_face_km(grid, radius_km))
    return weights, first, last


def stamp_weights(grid, params: Mapping[str, Any]) -> Tuple[np.ndarray, int, int]:
    """A stamp's edge weights over the rows its square can reach, as
    :func:`stroke_weights` returns a stroke's (world/sculpt_stamp.py)."""
    from . import sculpt_stamp
    lat, lon, _p = params["nodes"][0]
    if getattr(grid, "plane", False):
        from .sculpt_sheet import stamp_frame
        u, v = stamp_frame(grid, params)
        return sculpt_stamp.edge_weights(params, u, v) * grid.inside, 0, grid.h - 1
    centre = _unit(lat, lon)
    reach = sculpt_stamp.reach(params, grid.radius_km)
    first, last = _row_band(grid, [centre], reach)
    columns = _segment_columns(grid, [centre], reach)
    weights = np.zeros((last - first + 1, grid.w), dtype=np.float64)
    xyz = grid.xyz[first:last + 1]
    if columns is not None:
        xyz = xyz[:, columns]
    u, v = sculpt_stamp.frame(params, xyz, grid.radius_km)
    if columns is None:
        weights[:] = sculpt_stamp.edge_weights(params, u, v)
    else:
        weights[:, columns] = sculpt_stamp.edge_weights(params, u, v)
    return weights, first, last


def polygon_weights(grid, corners, *, radius_km=100.0, hardness=0.35,
                    feather=False) -> Tuple[np.ndarray, int, int]:
    """Legacy hard fill, or opt-in cosine falloff inward from straight edges.

    Edge distance uses a cell-local equirectangular metric: longitude scales
    by cos(cell latitude), latitude by one, both by planet km per degree.
    This is an explicit local-distance approximation for the polygon's
    lat/lon-straight edges, not the great-circle line brush. All three world
    turns used by polygon_mask are considered; no outside cell gains weight.
    """
    from .terrain_protection import polygon_mask
    mask = polygon_mask(grid, corners)
    rows = np.nonzero(mask.any(axis=1))[0]
    if not rows.size:
        return np.zeros((1, grid.w), dtype=np.float64), 0, 0
    first, last = int(rows[0]), int(rows[-1])
    weights = mask[first:last + 1].astype(np.float64)
    if not feather:
        return weights, first, last
    rr, cc = np.nonzero(weights)
    lat = np.asarray(grid.lat_deg)[rr + first]
    lon = np.asarray(grid.lon_deg)[cc]
    scale = (grid.width_km / (2 * grid.height_km) if getattr(grid, "plane", False)
             else np.cos(np.radians(lat)))
    km_per_degree = math.pi * float(grid.radius_km) / 180.0
    distance = np.full(lat.shape, float(radius_km), dtype=np.float64)
    for (ay, ax), (by, bx) in zip(corners, corners[1:] + corners[:1]):
        dx, dy = (bx - ax) * scale, by - ay
        length_sq = dx * dx + dy * dy
        for turn in (-360.0, 0.0, 360.0):
            sx, sy = (ax - lon - turn) * scale, ay - lat
            along = np.clip(np.divide(-(sx * dx + sy * dy), length_sq,
                out=np.zeros_like(lat), where=length_sq > 0.0), 0.0, 1.0)
            edge_km = np.hypot(sx + along * dx, sy + along * dy) * km_per_degree
            distance = np.minimum(distance, edge_km)
    weights[rr, cc] = falloff(np.maximum(0.0, 1.0 - distance / radius_km), hardness)
    return weights, first, last


def stroke_mask(grid, operation: Mapping[str, Any]) -> np.ndarray:
    """Cells a stroke can touch, as a full-grid boolean mask."""
    params = validate_stroke(operation)
    weights, first, last = stroke_weights(grid, params)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    mask[first:last + 1] = weights > 0.0
    return mask


def smooth_length_km(grid, radius_km: float) -> float:
    """Smoothing length, capped so the offsets never wrap the whole grid."""
    cell_km = math.pi * grid.radius_km / grid.h
    return min(radius_km * SMOOTH_LENGTH_SHARE, cell_km * max(1, grid.h // 4))


def shore_share(height):
    """How much of Smooth a Smooth coast stroke applies at ``height``: all of
    it at sea level, none ``SHORE_BAND_M`` above or below, a cosine between."""
    t = np.clip(np.abs(np.asarray(height, dtype=np.float64)) / SHORE_BAND_M, 0.0, 1.0)
    return 0.5 * (1.0 + np.cos(np.pi * t))


def eroded_ground(grid, elevation: np.ndarray) -> np.ndarray:
    """``elevation`` after ``ERODE_PASSES`` passes of the world's erosion.

    The same kernel a build wears its ground with: stream-power incision
    down the drainage the ground routes, hillslope diffusion and the
    floodplains' build-up, at the default rates, routed down the steepest
    descent (a brush has no seed to wander by). Land is the sea basins'
    land, as a rebuild reads the sculpted ground; the sea is left alone.
    """
    from .config import CONFIG
    from .erosion_flow import erosion_routing
    from .hydrology import erosion_increment
    from .sea_basins import land_mask
    from .terrain_metrics import maximum_descent
    worn = np.asarray(elevation, dtype=np.float64).copy()
    land = land_mask(grid, worn)
    for _ in range(ERODE_PASSES):
        drainage, _receiver = erosion_routing(grid, worn, land)
        step = erosion_increment(grid, worn, land, drainage,
                                 maximum_descent(grid, worn), CONFIG)
        # The channels' cut and the slopes' wear, without the floodplains'
        # flat build-up: that adds rock from nowhere (world/erosion_lab.py
        # says so), and on a coarse grid every cell drains enough to take
        # it, so the brush raised whole uplands instead of wearing them.
        # The land floor is the kernel's own.
        cut = worn - step["incision"] + step["diffusion"]
        worn = np.maximum(cut, np.where(land & (worn > 0.0), 1.0, cut))
    return worn


def terrace(height: np.ndarray, step_m: float) -> np.ndarray:
    """Flat treads with short risers: the classic terrace curve."""
    level = height / step_m
    floor = np.floor(level)
    fraction = level - floor
    riser = np.clip((fraction - 0.8) / 0.2, 0.0, 1.0)
    riser = riser * riser * (3.0 - 2.0 * riser)
    return (floor + riser) * step_m


def apply_stroke(grid, out: np.ndarray, operation: Mapping[str, Any],
                 gravity_ms2: Optional[float] = None) -> None:
    """Apply one painted stroke to ``out`` in place, on a planet of surface
    gravity ``gravity_ms2`` (an impact crater's shape reads it; Earth's
    when None)."""
    params = validate_stroke(operation)
    tool = params["tool"]
    if tool in WOODLAND_TOOLS or tool == "biome":
        # Forest, clearing and a painted biome do not move the ground.
        return
    if tool in ("landform", "island_outline"):
        from .landform_stamps import apply_band
        apply_band(grid, out, params)
        return
    weights, first, last = stroke_weights(grid, params)
    band = out[first:last + 1]
    base = band.copy()
    selected = weights > 0.0
    if params["affect"] == "land":
        selected &= base > 0.0
    elif params["affect"] == "sea":
        selected &= base <= 0.0
    if not selected.any():
        return
    w = weights[selected]
    h = base[selected]
    strength = params["strength"]
    delta = params["delta_m"]

    if tool == "crater":
        from .craters import crater_heights
        lat, lon, _p = params["nodes"][0]
        if getattr(grid, "plane", False):
            from .sculpt_sheet import offsets
            distance = np.hypot(*offsets(grid, lat, lon))[selected]
        else:
            xyz = grid.xyz[first:last + 1][selected]
            distance = np.arccos(np.clip(xyz @ _unit(lat, lon), -1.0, 1.0)) * grid.radius_km
        band[selected] = crater_heights({**params, "gravity_ms2": gravity_ms2}, h, distance,
                                        math.pi * grid.radius_km / grid.h)
        out[first:last + 1] = band
        return
    if tool == "stamp":
        from . import sculpt_stamp
        if getattr(grid, "plane", False):
            from .sculpt_sheet import stamp_frame
            u, v = (a[selected] for a in stamp_frame(grid, params))
        else:
            xyz = grid.xyz[first:last + 1][selected]
            u, v = sculpt_stamp.frame(params, xyz, grid.radius_km)
        new = sculpt_stamp.heights(params, h, w, sculpt_stamp.value(params, u, v))
    elif tool == coast_lasso.TOOL:
        new = coast_lasso.heights(params, h, w, grid.xyz[first:last + 1][selected],
                                  grid.radius_km)
    elif params.get("height_mode"):
        new = h + sculpt_height.height_gap(h, params["height_mode"], params["target_m"]) * w * strength
    elif tool == "raise":
        new = h + w * abs(delta)
    elif tool == "lower":
        new = h - w * abs(delta)
    elif tool in ("smooth", "weather", "shore"):
        # Smoothed from the whole grid so the band's edges read their true
        # neighbours; the same cascade the browser runs.
        soft = grid.smooth_km(out, smooth_length_km(grid, params["radius_km"]),
                              isotropic=False)
        soft = soft[first:last + 1][selected]
        if tool == "smooth":
            share = 1.0
        elif tool == "weather":
            share = np.where(soft < h, 1.0, WEATHER_FILL)
        else:
            share = shore_share(h)
        new = h + (soft - h) * w * strength * share
    elif tool == "erode":
        # Water's work on the whole planet, kept under the brush only.
        worn = eroded_ground(grid, out)[first:last + 1][selected]
        new = h + (worn - h) * w * strength
    elif tool == "flatten":
        new = h + (params["target_m"] - h) * w * strength
    elif tool == "coast":
        new = h + (0.0 - h) * w * strength
    elif tool in OVERWRITE_TOOLS and params["overwrite"]:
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
        ramps = sculpt_terrace.deterraced_ground(
            out, wrap_x=getattr(grid, "wraps", True), wrap_y=getattr(grid, "wraps_y", False),
            limit=max(out.shape))
        new = h + (ramps[first:last + 1][selected] - h) * w * strength
    elif tool == "cliff":
        # The weights already hold the face and the tableland behind it
        # (stroke_weights); the height is the cliff's, the low side has w 0.
        new = h + w * abs(delta)
    elif tool in {"canyon", "mesa"}:
        # A flat inner footprint with a short scarp. Both are terrestrial
        # landforms: saved sea cells and the coastline are preserved.
        # Steepen the falloff without a weight threshold: light pen pressure
        # must still make a smaller landform rather than silently do nothing.
        face = w ** 4
        target = h - abs(delta) if tool == "canyon" else params["target_m"]
        new = np.where(h > 0.0,
                       np.maximum(KEEP_COAST_MARGIN_M,
                                  h + (target - h) * face * strength), h)
    else:  # noise, mountains
        xyz = grid.xyz[first:last + 1][selected]
        noise = PortableNoise(params["seed"])
        freq = noise_frequency(params["radius_km"], params["scale_km"] or None,
                               grid.radius_km)
        offset = (params["seed"] % 997) * 0.013
        if tool == "noise":
            texture = noise.fbm(xyz[:, 0], xyz[:, 1], xyz[:, 2], octaves=4,
                                freq=freq, offset=offset)
            new = h + texture * abs(delta) * w * strength
        else:
            texture = noise.ridged(xyz[:, 0], xyz[:, 1], xyz[:, 2], octaves=5,
                                   freq=freq, offset=offset)
            new = h + (0.25 + 0.75 * texture) * abs(delta) * w * strength

    if params["keep_coast"]:
        new = np.where(h > 0.0, np.maximum(new, KEEP_COAST_MARGIN_M),
                       np.minimum(new, -KEEP_COAST_MARGIN_M))
    band[selected] = new
    out[first:last + 1] = band


def woodland_from_strokes(grid, operations: Sequence[Mapping[str, Any]]
                          ) -> np.ndarray | None:
    """A per-cell multiplier on ``forest_cover`` from the painted forest and
    clearing strokes in ``operations``, or None when there are none.

    Each stroke's capsule weight (maximum within the stroke, as every brush)
    scales the change at full strength -- up to ``FOREST_GAIN`` under a
    forest, down to ``CLEARING_FLOOR`` under a clearing -- and strokes compose
    multiplicatively in record order, so a clearing painted through a forest
    thins it rather than replacing it. Only land matters: ``classify`` reads
    the field on land alone, so a stroke told to affect the sea does nothing.
    """
    from .edit_schema import enabled_operations
    field = None
    for operation in enabled_operations(operations):
        if str(operation.get("mode") or "") != "stroke":
            continue
        tool = str(operation.get("tool") or "")
        if tool not in WOODLAND_TOOLS:
            continue
        params = validate_stroke(operation)
        if params["affect"] == "sea":
            continue
        weights, first, last = stroke_weights(grid, params)
        reach = weights * params["strength"]
        if tool == "forest":
            factor = 1.0 + (FOREST_GAIN - 1.0) * reach
        else:
            factor = 1.0 - (1.0 - CLEARING_FLOOR) * reach
        if field is None:
            field = np.ones((grid.h, grid.w), dtype=np.float64)
        field[first:last + 1] *= factor
    return field


def combine_woodland(*fields):
    """The product of the woodland fields that exist, or None if none do."""
    present = [np.asarray(field, dtype=np.float64) for field in fields
               if field is not None]
    if not present:
        return None
    total = present[0].copy()
    for field in present[1:]:
        total *= field
    return total


def describe_stroke(operation: Mapping[str, Any], planet_radius_km: float) -> str:
    """A plain-language line for lists and reviews."""
    params = validate_stroke(operation)
    nodes = params["nodes"]
    if params["tool"] == "crater":
        from .craters import rim_radius_km
        kind = {"impact": "impact crater", "maar": "maar"}.get(params["crater_kind"], "caldera")
        line = f"{kind} · {round(2.0 * rim_radius_km(params)):,} km across"
        return line + (" · keeps a lake when rain allows" if params["keep_lake"] else "")
    if params["tool"] == "stamp":
        from .sculpt_stamp import describe
        return describe(params)
    if params["tool"] in ("landform", "island_outline"):
        from .landform_stamps import describe as describe_landform
        return describe_landform(params)
    if params["fill"] == "whole":
        return f"{params['tool']} · whole {'region' if params.get('area') else 'map'}"
    if params["tool"] == "biome":
        from .biomes import BIOME_INDEX, BIOME_NAMES
        name = BIOME_NAMES[BIOME_INDEX[params["biome"]]]
        return f"biome · {name} · {round(params['radius_km']):,} km brush"
    if params["tool"] == coast_lasso.TOOL:
        return Text("Coast lasso")
    if params["fill"] == "polygon":
        line = (f"{params['tool']} · polygon, {len(nodes)} corners"
                f" · {round(params['radius_km']):,} km brush")
        if params["polygon_falloff"] == "inward-v1":
            line += f" · inward feather, {round(params['hardness'] * 100)}% hardness"
        return line
    length = 0.0
    for index in range(1, len(nodes)):
        a = _unit(nodes[index - 1][0], nodes[index - 1][1])
        b = _unit(nodes[index][0], nodes[index][1])
        length += math.acos(min(1.0, max(-1.0, float(np.dot(a, b))))) \
            * planet_radius_km
    shape = (f"{round(length):,} km stroke" if length >= 1
             else "single dab")
    line = f"{params['tool']} · {shape} · {round(params['radius_km']):,} km brush"
    if params["tool"] == "cliff":
        line += f" · {round(abs(params['delta_m'])):,} m, {params['side']} side rises"
    return line
