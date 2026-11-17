"""The ground along a measured line: an elevation profile and a cross-section.

Measure distance draws a route of great-circle legs on the World map. This
module walks that route over the saved world and reports what lies under it:
the height of the ground (and of the sea floor), the water at the surface,
the rock the ground is made of, the soil over it, the biome on it and every
river the line crosses. The numbers are read straight from the saved cells
(``world_data.npz``, with the author's rock edits applied through
``world/lithology.py``); nothing is simulated.

The same reading is drawn as a chart (SVG, PNG or PDF): the terrain line over
a coloured strip of the rock below it, the sea and lakes in blue, and each
river crossing marked, with the vertical exaggeration the author picks.

``world/viewshed.py`` reads its heights through :func:`saved_fields` here.
"""

from __future__ import annotations

from collections import OrderedDict
import math
import os
import threading
from typing import Any, Dict, Iterable, List, Mapping, Sequence

import numpy as np

from .ui_text import Figure, Text, say

MAX_POINTS = 400
MAX_SAMPLES = 2000
#: How tall the chart's terrain may be drawn over its true shape.
EXAGGERATIONS = (1, 2, 5, 10, 20, 50, 100, 200, 500)
FORMATS = ("svg", "png", "pdf")

_FIELDS = ("elevation", "land", "lake", "lake_depth_m", "is_river", "channel_width_m",
           "discharge_mean_m3s", "channel_depth_m", "biome_id", "soil_depth_m", "bedrock_id",
           "ice_thickness_m", "realm")
_cache: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_lock = threading.Lock()
_CACHE_WORLDS = 4


def _stamp(world_dir: str) -> tuple:
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cells to read")
    stat = os.stat(path)
    rocks = os.path.join(world_dir, "rock_overrides.json")
    rock_stamp = os.stat(rocks).st_mtime_ns if os.path.isfile(rocks) else 0
    return (os.path.abspath(world_dir), stat.st_mtime_ns, stat.st_size, rock_stamp)


def _radius_km(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        radius = float(config.get("radius_km") or 0.0)
    except (TypeError, ValueError):
        radius = 0.0
    if not (math.isfinite(radius) and radius > 0.0):
        raise ValueError("This world saved no planet radius")
    return radius


def saved_fields(world_dir: str) -> Dict[str, Any]:
    """The saved cells a profile or a sight line reads, kept per archive."""
    key = _stamp(world_dir)
    with _lock:
        found = _cache.get(key)
        if found is not None:
            _cache.move_to_end(key)
            return found
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        names = set(data.files)
        if "elevation" not in names:
            raise ValueError("This world saved no elevation")
        fields = {name: np.asarray(data[name]) for name in _FIELDS if name in names}
        shape = fields["elevation"].shape
        try:
            from .lithology import effective
            rock, _source, _overrides = effective(world_dir, data)
            fields["lithology_id"] = np.asarray(rock["lithology_id"])
            fields["rock_family_id"] = np.asarray(rock["rock_family_id"])
        except (KeyError, ValueError, OSError):
            pass
    fields = {name: value for name, value in fields.items() if value.shape == shape}
    fields["elevation"] = fields["elevation"].astype(np.float32)
    if "land" not in fields:
        fields["land"] = fields["elevation"] > 0.0
    found = {"fields": fields, "shape": shape, "radius_km": _radius_km(world_dir)}
    with _lock:
        _cache[key] = found
        while len(_cache) > _CACHE_WORLDS:
            _cache.popitem(last=False)
    return found


def clean_points(raw: Any) -> List[tuple]:
    """``raw`` as a route of (lat, lon) pairs, or a ValueError saying why not.

    It is read from a query as ``lat,lon;lat,lon`` or given as a list of
    ``{"lat", "lon"}`` records."""
    if isinstance(raw, str):
        pairs = [part.split(",") for part in raw.split(";") if part.strip()]
    else:
        pairs = [(row.get("lat"), row.get("lon")) if isinstance(row, Mapping) else row
                 for row in (raw or [])]
    points = []
    for pair in pairs:
        try:
            lat, lon = float(pair[0]), float(pair[1])
        except (TypeError, ValueError, IndexError):
            raise ValueError(Text("Each point needs a latitude and a longitude")) from None
        if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90.0:
            raise ValueError(Text("Each point needs a latitude and a longitude"))
        points.append((lat, ((lon + 180.0) % 360.0) - 180.0))
    if len(points) < 2:
        raise ValueError(Text("A profile needs at least two points"))
    if len(points) > MAX_POINTS:
        raise ValueError(Text("A profile takes at most {count} points", count=MAX_POINTS))
    return points


def _unit(lat: float, lon: float) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def great_circle(a: tuple, b: tuple, fractions: np.ndarray) -> np.ndarray:
    """Points (lat, lon in degrees) at ``fractions`` of the way from a to b."""
    ua, ub = _unit(*a), _unit(*b)
    angle = math.acos(max(-1.0, min(1.0, float(ua @ ub))))
    if angle < 1e-12:
        xyz = np.repeat(ua[None, :], len(fractions), axis=0)
    else:
        s = math.sin(angle)
        xyz = (np.sin((1.0 - fractions) * angle)[:, None] * ua
               + np.sin(fractions * angle)[:, None] * ub) / s
    lat = np.degrees(np.arcsin(np.clip(xyz[:, 2], -1.0, 1.0)))
    lon = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0]))
    return np.stack([lat, lon], axis=1)


def arc_km(a: tuple, b: tuple, radius_km: float) -> float:
    return radius_km * math.acos(max(-1.0, min(1.0, float(_unit(*a) @ _unit(*b)))))


def cell_of(shape: Sequence[int], lat: np.ndarray, lon: np.ndarray) -> tuple:
    """The saved cell under each point, as (rows, cols)."""
    height, width = int(shape[0]), int(shape[1])
    rows = np.clip(np.floor((90.0 - np.asarray(lat)) / 180.0 * height), 0, height - 1).astype(np.int64)
    cols = (np.floor((np.asarray(lon) + 180.0) / 360.0 * width).astype(np.int64)) % width
    return rows, cols


def bilinear(field: np.ndarray, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """``field`` between cell centres, wrapping east-west."""
    height, width = field.shape
    y = np.clip((90.0 - np.asarray(lat)) / 180.0 * height - 0.5, 0.0, height - 1.0)
    x = (np.asarray(lon) + 180.0) / 360.0 * width - 0.5
    y0 = np.clip(np.floor(y).astype(np.int64), 0, height - 1)
    y1 = np.clip(y0 + 1, 0, height - 1)
    x0 = np.floor(x).astype(np.int64)
    fy, fx = y - y0, x - x0
    x0 %= width
    x1 = (x0 + 1) % width
    top = field[y0, x0] * (1.0 - fx) + field[y0, x1] * fx
    bottom = field[y1, x0] * (1.0 - fx) + field[y1, x1] * fx
    return top * (1.0 - fy) + bottom * fy


def _route_samples(points: Sequence[tuple], radius_km: float, cell_km: float) -> tuple:
    legs = [arc_km(a, b, radius_km) for a, b in zip(points, points[1:])]
    total = sum(legs)
    # Two samples a cell, but no more than the chart can show.
    step = max(cell_km / 2.0, total / MAX_SAMPLES, 1e-6)
    lats, lons, kms = [], [], []
    done = 0.0
    for index, (a, b) in enumerate(zip(points, points[1:])):
        count = max(2, int(math.ceil(legs[index] / step)) + 1)
        fractions = np.linspace(0.0, 1.0, count)
        if index:
            fractions = fractions[1:]
        at = great_circle(a, b, fractions)
        lats.append(at[:, 0])
        lons.append(at[:, 1])
        kms.append(done + fractions * legs[index])
        done += legs[index]
    return np.concatenate(lats), np.concatenate(lons), np.concatenate(kms), legs


def _runs(values: Iterable[Any], kms: np.ndarray) -> List[Dict[str, Any]]:
    """Consecutive samples with the same value, as from/to distances."""
    runs: List[Dict[str, Any]] = []
    for index, value in enumerate(values):
        if runs and runs[-1]["value"] == value:
            runs[-1]["to_km"] = float(kms[index])
            continue
        start = float(kms[index - 1] + kms[index]) / 2.0 if index else 0.0
        if runs:
            runs[-1]["to_km"] = start
        runs.append({"value": value, "from_km": start, "to_km": float(kms[index])})
    return runs


# ---------------------------------------------------------------------------
# A disc world: its own map, flat
# ---------------------------------------------------------------------------

#: The fields a disc's profile and sight lines read on its own map (a disc
#: world's region's first step whole, world/disc_worlds.py ``disc_map``),
#: finer than its hidden globe's cells.
DISC_FIELDS = ("elevation", "land", "lake", "lake_depth_m", "is_river", "discharge_mean_m3s",
               "biome_id", "soil_depth_m", "bedrock_id", "lithology_id", "rock_family_id")


def disc_ground(world_dir: str):
    """A disc world's own map as its profile and sight lines read it: its
    fields on the disc's flat plane, or None for a world that is not a disc
    or a disc not yet built (its hidden globe's cells are read then)."""
    from .disc_worlds import disc_map
    plane = disc_map(world_dir, DISC_FIELDS)
    if plane is None:
        return None
    fields = {name: np.asarray(value) for name, value in plane["fields"].items()}
    fields["elevation"] = fields["elevation"].astype(np.float32)
    fields["land"] = fields["land"].astype(bool) & plane["inside"]
    return dict(plane, fields=fields)


def plane_index(plane: Mapping[str, Any], x: np.ndarray, y: np.ndarray) -> tuple:
    """Fractional (rows, cols) of plane points on a disc's own map, its
    cells' centres at whole numbers."""
    cell = float(plane["cell_km"])
    cols = (np.asarray(x, dtype=float) - float(plane["x_km"][0])) / cell
    rows = (float(plane["y_km"][0]) - np.asarray(y, dtype=float)) / cell
    return rows, cols


def plane_bilinear(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """``field`` between a flat map's cell centres, held at its edges."""
    height, width = field.shape
    y = np.clip(rows, 0.0, height - 1.0)
    x = np.clip(cols, 0.0, width - 1.0)
    y0 = np.floor(y).astype(np.int64)
    x0 = np.floor(x).astype(np.int64)
    y1 = np.minimum(y0 + 1, height - 1)
    x1 = np.minimum(x0 + 1, width - 1)
    fy, fx = y - y0, x - x0
    top = field[y0, x0] * (1.0 - fx) + field[y0, x1] * fx
    bottom = field[y1, x0] * (1.0 - fx) + field[y1, x1] * fx
    return top * (1.0 - fy) + bottom * fy


def plane_cells(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> tuple:
    """The flat map's cell under each point, as (rows, cols)."""
    height, width = field.shape
    return (np.clip(np.rint(rows), 0, height - 1).astype(np.int64),
            np.clip(np.rint(cols), 0, width - 1).astype(np.int64))


def _disc_route(world_dir: str, points: Sequence[tuple]):
    """A route over a disc's own map: straight legs across its plane (a
    disc is flat), sampled twice a cell, with each sample's place in its
    hidden globe's degrees. None where the disc's map is not there."""
    from .disc_worlds import disc_of, plane_km
    from .region_worlds import inverse_laea
    disc = disc_of(world_dir)
    if disc is None:
        return None
    plane = disc_ground(world_dir)
    if plane is None:
        return None
    xs, ys = plane_km(disc, [p[0] for p in points], [p[1] for p in points])
    xs, ys = np.atleast_1d(xs), np.atleast_1d(ys)
    legs = [float(math.hypot(xs[i + 1] - xs[i], ys[i + 1] - ys[i])) for i in range(len(points) - 1)]
    total = sum(legs)
    cell_km = float(plane["cell_km"])
    step = max(cell_km / 2.0, total / MAX_SAMPLES, 1e-6)
    px, py, kms = [], [], []
    done = 0.0
    for index, leg in enumerate(legs):
        count = max(2, int(math.ceil(leg / step)) + 1)
        fractions = np.linspace(0.0, 1.0, count)
        if index:
            fractions = fractions[1:]
        px.append(xs[index] + (xs[index + 1] - xs[index]) * fractions)
        py.append(ys[index] + (ys[index + 1] - ys[index]) * fractions)
        kms.append(done + fractions * leg)
        done += leg
    x, y = np.concatenate(px), np.concatenate(py)
    lat, lon = inverse_laea(90.0, 0.0, x, y, float(disc["globe_radius_km"]))
    rows_f, cols_f = plane_index(plane, x, y)
    rows, cols = plane_cells(plane["fields"]["elevation"], rows_f, cols_f)
    ground = plane_bilinear(plane["fields"]["elevation"].astype(np.float64), rows_f, cols_f)
    return {"fields": plane["fields"], "lat": np.asarray(lat), "lon": np.asarray(lon),
            "kms": np.concatenate(kms), "legs": legs, "rows": rows, "cols": cols,
            "ground": ground, "cell_km": cell_km}


def profile(world_dir: str, raw_points: Any) -> Dict[str, Any]:
    """What lies under a measured route, sample by sample, with its totals.
    On a disc world the route runs straight across the disc's own map."""
    points = clean_points(raw_points)
    route = _disc_route(world_dir, points)
    if route is not None:
        fields, cell_km = route["fields"], route["cell_km"]
        lat, lon, kms, legs = route["lat"], route["lon"], route["kms"], route["legs"]
        rows, cols, ground = route["rows"], route["cols"], route["ground"]
    else:
        saved = saved_fields(world_dir)
        fields, shape, radius = saved["fields"], saved["shape"], saved["radius_km"]
        cell_km = math.pi * radius / shape[0]
        lat, lon, kms, legs = _route_samples(points, radius, cell_km)
        rows, cols = cell_of(shape, lat, lon)
        ground = bilinear(fields["elevation"].astype(np.float64), lat, lon)
    land = fields["land"][rows, cols].astype(bool)
    lake = (fields["lake"][rows, cols].astype(bool) if "lake" in fields
            else np.zeros(land.shape, bool)) & land
    lake_depth = (fields["lake_depth_m"][rows, cols].astype(np.float64)
                  if "lake_depth_m" in fields else np.zeros(land.shape))
    # The line's own surface: the ground, a lake's water or the sea's.
    surface = np.where(land, ground, 0.0)
    surface = np.where(lake, ground + np.maximum(lake_depth, 0.0), surface)
    # Bilinear ground at a coast can dip under the sea on a land cell, or rise
    # on a sea cell; the cell's own kind decides which side the line is on.
    surface = np.where(land & ~lake, np.maximum(surface, 0.0), surface)
    kind = np.where(~land, "sea", np.where(lake, "lake", "land"))
    ice = fields.get("ice_thickness_m")
    if ice is not None:
        kind = np.where((kind == "land") & (ice[rows, cols] > 20.0), "ice", kind)

    climb = np.diff(surface)
    ascent = float(climb[climb > 0].sum()) if climb.size else 0.0
    descent = float(-climb[climb < 0].sum()) if climb.size else 0.0
    on_land = land & ~lake
    highest = int(np.argmax(np.where(on_land, surface, -np.inf))) if on_land.any() else None
    lowest_sea = int(np.argmin(ground)) if (~land).any() else None
    steepest = 0.0
    if kms.size > 1:
        run = np.maximum(np.diff(kms) * 1000.0, 1.0)
        both = on_land[1:] & on_land[:-1]
        if both.any():
            steepest = float(np.max(np.abs(climb[both]) / run[both]) * 100.0)

    # The rivers it crosses: a step from dry ground onto a river cell.
    crossings = []
    if "is_river" in fields:
        river = fields["is_river"][rows, cols].astype(bool) & on_land
        width = fields.get("channel_width_m")
        discharge = fields.get("discharge_mean_m3s")
        for index in np.flatnonzero(river):
            if index and river[index - 1]:
                continue  # Still on the same river.
            cell = (int(rows[index]), int(cols[index]))
            crossings.append({
                "km": round(float(kms[index]), 2),
                "lat": round(float(lat[index]), 4), "lon": round(float(lon[index]), 4),
                "width_m": round(float(width[cell]), 1) if width is not None else None,
                "discharge_m3s": round(float(discharge[cell]), 1) if discharge is not None else None,
            })

    from .lithology import FAMILIES, ROCKS
    from .biomes import BIOMES
    from .surface import BEDROCKS
    geology = []
    if "lithology_id" in fields:
        rock_ids = np.where(land, fields["lithology_id"][rows, cols], -1)
        for run in _runs((int(value) for value in rock_ids), kms):
            if run["value"] < 0 or run["value"] >= len(ROCKS):
                continue
            row = ROCKS[run["value"]]
            geology.append({"rock": row[0], "name": row[1], "family": FAMILIES[row[2]][1],
                            "code": row[3], "colour": row[4],
                            "from_km": round(run["from_km"], 2), "to_km": round(run["to_km"], 2)})
    bedrock = []
    if "bedrock_id" in fields:
        for run in _runs((int(value) for value in fields["bedrock_id"][rows, cols]), kms):
            if 0 < run["value"] < len(BEDROCKS):
                key, name, colour, _note = BEDROCKS[run["value"]]
                bedrock.append({"bedrock": key, "name": name, "colour": "#%02x%02x%02x" % tuple(colour),
                                "from_km": round(run["from_km"], 2), "to_km": round(run["to_km"], 2)})
    biomes = []
    if "biome_id" in fields:
        for run in _runs((int(value) for value in fields["biome_id"][rows, cols]), kms):
            if 0 <= run["value"] < len(BIOMES):
                key, name, colour = BIOMES[run["value"]]
                biomes.append({"biome": key, "name": name, "colour": "#%02x%02x%02x" % tuple(colour),
                               "from_km": round(run["from_km"], 2), "to_km": round(run["to_km"], 2)})
    soil = (fields["soil_depth_m"][rows, cols].astype(np.float64)
            if "soil_depth_m" in fields else np.zeros(land.shape))

    def where(index):
        if index is None:
            return None
        return {"km": round(float(kms[index]), 2), "m": round(float(surface[index] if land[index]
                                                                         else ground[index]), 1),
                "lat": round(float(lat[index]), 4), "lon": round(float(lon[index]), 4)}

    return {
        "length_km": round(float(sum(legs)), 2),
        "legs_km": [round(float(value), 2) for value in legs],
        "points": [{"lat": a, "lon": b} for a, b in points],
        "cell_km": round(cell_km, 2),
        "plane": route is not None,
        "samples": [
            {"km": round(float(kms[i]), 3), "ground_m": round(float(ground[i]), 1),
             "surface_m": round(float(surface[i]), 1), "kind": str(kind[i]),
             "soil_m": round(float(soil[i]), 2)}
            for i in range(kms.size)],
        "summary": {
            "ascent_m": round(ascent, 1), "descent_m": round(descent, 1),
            "highest": where(highest), "deepest": where(lowest_sea),
            "steepest_percent": round(steepest, 1),
            "land_km": round(float(np.sum(np.gradient(kms)[on_land])), 1) if kms.size > 1 else 0.0,
            "water_km": round(float(np.sum(np.gradient(kms)[~on_land])), 1) if kms.size > 1 else 0.0,
            "rivers_crossed": len(crossings),
        },
        "rivers": crossings,
        "geology": geology,
        "bedrock": bedrock,
        "biomes": biomes,
        "exaggerations": list(EXAGGERATIONS),
        "suggested_exaggeration": suggested_exaggeration(float(sum(legs)), surface, ground),
    }


def suggested_exaggeration(length_km: float, surface: np.ndarray, ground: np.ndarray) -> int:
    """The smallest listed exaggeration that makes the relief a fifth of
    the chart's width tall, on a chart three times as wide as it is high."""
    relief_km = max(float(np.max(surface) - min(float(np.min(ground)), 0.0)) / 1000.0, 0.001)
    wanted = length_km / 3.0 * 0.6 / relief_km
    for value in EXAGGERATIONS:
        if value >= wanted:
            return value
    return EXAGGERATIONS[-1]


def clean_exaggeration(value: Any, fallback: int) -> int:
    if value in (None, ""):
        return fallback
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        raise ValueError(Text("Choose a vertical exaggeration from the list")) from None
    if number not in EXAGGERATIONS:
        raise ValueError(Text("Choose a vertical exaggeration from the list"))
    return number


def chart(reading: Mapping[str, Any], *, fmt: str = "svg", exaggeration: Any = None,
          title: str = "", language: str = "en") -> bytes:
    """The profile drawn as a cross-section: terrain over its rock, to scale
    times the chosen vertical exaggeration."""
    from matplotlib.patches import Polygon, Rectangle

    from .climograph import INK, figure_bytes, new_figure, plain

    if fmt not in FORMATS:
        raise ValueError(Text("A profile downloads as SVG, PNG or PDF"))
    scale = clean_exaggeration(exaggeration, int(reading.get("suggested_exaggeration") or 10))
    samples = reading["samples"]
    km = np.array([row["km"] for row in samples])
    ground = np.array([row["ground_m"] for row in samples]) / 1000.0
    surface = np.array([row["surface_m"] for row in samples]) / 1000.0
    kinds = [row["kind"] for row in samples]
    length = max(float(reading["length_km"]), 1e-3)

    figure = new_figure(12.0, 5.2)
    box = (0.07, 0.3, 0.9, 0.58)
    axes = figure.add_axes(box)
    top = max(float(surface.max()), 0.0)
    floor = min(float(ground.min()), 0.0)
    # Kilometres up drawn ``scale`` times their kilometres across: the
    # height the axes can show follows from their shape on the page. Relief
    # too tall for it is drawn whole at the largest exaggeration that fits,
    # and the subtitle says which.
    width_in, height_in = 12.0 * box[2], 5.2 * box[3]
    span = height_in * length / (width_in * scale)
    needed = (top - floor) * 1.35 + 0.02
    if needed > span:
        span = needed
        scale = height_in * length / (width_in * span)
    bottom = floor - (span - (top - floor)) * 0.45
    axes.set_xlim(0.0, length)
    axes.set_ylim(bottom, bottom + span)
    # The rock under the line: the surface rock as a stratum following the
    # ground, and the bedrock class below it.
    band = max((top - floor) * 0.12, span * 0.08)

    def layer(runs, upper, lower, fallback):
        for run in runs or [{"from_km": 0.0, "to_km": length, "colour": fallback}]:
            inside = (km > run["from_km"]) & (km < run["to_km"])
            xs = np.concatenate([[run["from_km"]], km[inside], [run["to_km"]]])
            tops = np.interp(xs, km, upper)
            lows = np.interp(xs, km, lower) if isinstance(lower, np.ndarray) else np.full(xs.size, lower)
            outline = np.concatenate([np.stack([xs, tops], 1), np.stack([xs[::-1], lows[::-1]], 1)])
            axes.add_patch(Polygon(outline, closed=True, facecolor=run["colour"],
                                   edgecolor=run["colour"], linewidth=0.3, zorder=2))

    layer(reading.get("bedrock"), ground - band, bottom, "#b7aa92")
    layer(reading.get("geology"), ground, ground - band, "#c9bba0")
    # The sea and the lakes over the ground.
    water = np.where(np.isin(kinds, ["sea", "lake"]), surface, np.nan)
    if np.isfinite(water).any():
        axes.fill_between(km, ground, water, where=np.isfinite(water), color="#8fb8d8",
                          linewidth=0, zorder=3)
    axes.plot(km, ground, color=INK, linewidth=1.1, zorder=4)
    for crossing in reading.get("rivers") or []:
        at = float(np.interp(crossing["km"], km, surface))
        axes.plot([crossing["km"]], [at], marker="v", color="#2f6fb0", markersize=6, zorder=5)
    highest = (reading.get("summary") or {}).get("highest")
    if highest:
        axes.annotate(f"{highest['m']:z,.0f} m", (highest["km"], highest["m"] / 1000.0),
                      xytext=(0, 6), textcoords="offset points", ha="center", fontsize=7, color=INK)
    axes.axhline(0.0, color="#4c7fa8", linewidth=0.6, linestyle=(0, (3, 2)), zorder=3)
    axes.set_xlabel(plain(say(Text("Distance along the line (km)"), language)), fontsize=8, color=INK)
    axes.set_ylabel(plain(say(Text("Height (km)"), language)), fontsize=8, color=INK)
    axes.tick_params(labelsize=7, colors=INK)
    for spine in ("top", "right"):
        axes.spines[spine].set_visible(False)

    summary = reading.get("summary") or {}
    heading = title or say(Text("Elevation profile"), language)
    figure.text(0.07, 0.94, plain(heading), fontsize=13, color=INK, weight="bold")
    line = say(Text("{length} km · up {ascent} m · down {descent} m · {rivers} rivers crossed · "
                    "vertical exaggeration ×{scale}",
                    length=Figure(length, ",.0f"), ascent=Figure(summary.get('ascent_m', 0), ",.0f"),
                    descent=Figure(summary.get('descent_m', 0), ",.0f"),
                    rivers=summary.get("rivers_crossed", 0), scale=f"{scale:,.3g}"), language)
    figure.text(0.07, 0.905, plain(line), fontsize=8, color="#555555")

    # The key: the rocks along the line, longest first.
    lengths: Dict[str, list] = {}
    for run in (reading.get("geology") or [])[:] + (reading.get("bedrock") or []):
        entry = lengths.setdefault(run["name"], [0.0, run["colour"]])
        entry[0] += run["to_km"] - run["from_km"]
    key = sorted(lengths.items(), key=lambda item: -item[1][0])[:12]
    if key:
        figure.text(0.07, 0.16, plain(say(Text("Rock along the line, and the bedrock below"), language)), fontsize=8,
                    color=INK, weight="bold")
    for index, (name, (_km, colour)) in enumerate(key):
        x = 0.07 + (index % 4) * 0.225
        y = 0.11 - (index // 4) * 0.045
        figure.add_artist(Rectangle((x, y), 0.014, 0.028, transform=figure.transFigure,
                                    facecolor=colour, edgecolor=INK, linewidth=0.4))
        figure.text(x + 0.02, y + 0.005, plain(name), fontsize=7.5, color=INK)
    return figure_bytes(figure, fmt)
