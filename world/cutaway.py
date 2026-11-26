"""Cutaway block: a textbook block diagram of the ground under a measured line.

Measure distance's Profile draws the ground along a line as a flat chart.
This module draws the same ground as a block cut out of the world: the top
face is the surface over a strip either side of the line (or over a measured
box), shaded relief in the biome colours, with the sea, lakes, rivers and ice
on it; the front and right-hand faces are cross-sections through the rock.

What the faces show is read from the saved cells (``world_data.npz``, with
the author's rock edits applied through ``world/lithology.py``):

* the surface, the sea floor, lakes, ice sheets and soil depth;
* the surface rock (lithology), the bedrock class and the crust under it,
  continental or oceanic, and the crust's age;
* plate boundaries with their kind: a subducting slab dips toward the
  continental (or younger) plate, collisions carry thrusts, rifts and
  ridges open with normal faults, transforms slide, and the plates' own
  motion is drawn as arrows;
* magma chambers under the active and dormant volcanoes of the geosites
  (world/geosites.py), with a plume under hotspot volcanoes and the melt
  above a slab;
* aquifers and the water table (world/aquifers.py);
* the prevailing wind over the top, and over the highest range on the
  front face the wet windward and dry lee side read from the annual rain.

The surface and the materials at it are measured; how thick each layer is
and everything below a few kilometres are drawn schematically, and the
key says so. Below that line the depth scale is compressed so a slab or a
plume fits under exaggerated relief; the tick marks give true depths.

The block is drawn with matplotlib as SVG, PNG or PDF.
"""

from __future__ import annotations

from collections import OrderedDict
import math
import os
import threading
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

from .terrain_profile import (EXAGGERATIONS, FORMATS, _radius_km, _stamp, _unit, arc_km, bilinear,
                              cell_of, clean_points, great_circle)
from .ui_text import Figure, Text, say

#: How far below the lowest ground the faces reach, km.
DEPTHS_KM = (2, 5, 10, 20, 50, 100, 200)
#: The layers the author can turn off.
LAYERS = ("geology", "faults", "magma", "groundwater", "ice", "ocean", "soil", "wind", "labels")
#: Above this depth below sea level (or the deepest sea floor) the block is
#: drawn to the chosen exaggeration; below it, schematic and compressed.
MEASURED_KM = 5.0
#: The top face's grid, and the samples along each cut face.
GRID_U, GRID_V = 96, 40
FRONT_SAMPLES, SIDE_SAMPLES = 320, 140
#: The receding axis: its angle and how much it is foreshortened.
RECEDE_DEG = 32.0
RECEDE = 0.62

_FIELDS = ("elevation", "land", "lake", "lake_depth_m", "ice_thickness_m", "soil_depth_m",
           "biome_id", "bedrock_id", "continental_crust", "surface_crust_age_myr", "plate_id",
           "boundary_type", "plate_velocity_east", "plate_velocity_north", "aquifer_id",
           "aquifer_thickness_m", "depth_to_water_m", "wind_u", "wind_v", "precip_annual",
           "is_river", "physiographic_region")

# Plate boundary codes (world/tectonics.py).
COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, TRANSFORM = 1, 2, 3, 4, 5, 6
BOUNDARY_TEXT = {
    COLLIDE: "Continental collision", SUBDUCT: "Subduction zone", ARC: "Island-arc subduction",
    RIFT: "Continental rift", RIDGE: "Spreading ridge", TRANSFORM: "Transform fault",
}
#: Which kind names a boundary where cells of several kinds meet.
PRIORITY = (SUBDUCT, ARC, COLLIDE, RIDGE, RIFT, TRANSFORM)
VOLCANO_KINDS = ("stratovolcano", "shield", "caldera", "cinder", "fissure", "seamount")
EXTRUSIVE = ("basalt", "andesite", "rhyolite", "dacite", "obsidian")

INK = "#2a2a2a"
PALETTE = {
    "sea_shelf": "#9cc7e4", "sea_deep": "#2f6aa3", "lake": "#8fc0e0", "river": "#3f7fc0",
    "ice": "#eef5fb", "ice_edge": "#9fb8cc", "soil": "#7a5a3a",
    "upper_crust": "#dcbcb2", "lower_crust": "#b89e9b", "basalt": "#5f5c72", "gabbro": "#7f7290",
    "mantle": "#a7b98f", "asthenosphere": "#e3bd80", "magma": "#d9452b", "melt": "#f08a3c",
    "pluton": "#c99590", "aquifer": "#4a90c8", "table": "#2a6fb0", "fault": "#b3261e",
    "wind": "#3a6f9e", "cloud": "#c9cfd6", "rain": "#4a7fb8", "sediment": "#d8c9a0",
}

_cache: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_readings: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# The saved cells
# ---------------------------------------------------------------------------

def saved_fields(world_dir: str) -> Dict[str, Any]:
    """The saved cells a cutaway reads, kept for the last few archives."""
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
        try:
            from .lithology import effective
            rock, _source, _overrides = effective(world_dir, data)
            fields["lithology_id"] = np.asarray(rock["lithology_id"])
        except (KeyError, ValueError, OSError):
            pass
    shape = fields["elevation"].shape
    fields = {name: value for name, value in fields.items() if value.shape == shape}
    found = {"fields": fields, "shape": shape, "radius_km": _radius_km(world_dir)}
    with _lock:
        _cache[key] = found
        while len(_cache) > 3:
            _cache.popitem(last=False)
    return found


# ---------------------------------------------------------------------------
# The block's frame on the sphere
# ---------------------------------------------------------------------------

def _latlon(xyz: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    lat = np.degrees(np.arcsin(np.clip(xyz[..., 2], -1.0, 1.0)))
    lon = np.degrees(np.arctan2(xyz[..., 1], xyz[..., 0]))
    return lat, lon


def block_frame(points: Sequence[tuple], closed: bool, radius_km: float) -> Dict[str, Any]:
    """Where the block stands: its front edge, its depth into the map and a
    ``place(fu, fv)`` giving the (lat, lon) at fractions of each.

    A line is the front edge from its first point to its last; the block
    runs back from it, to the line's left, two fifths as far as the line is
    long. A closed shape (a box) is cut on its bounds: the front edge along
    its south side, west to east, and the block runs north."""
    if closed and len(points) >= 3:
        lats = np.array([p[0] for p in points])
        first = points[0][1]
        lons = np.array([((p[1] - first + 180.0) % 360.0) - 180.0 + first for p in points])
        south, north = float(lats.min()), float(lats.max())
        west, east = float(lons.min()), float(lons.max())
        if north - south < 1e-3 or east - west < 1e-3:
            raise ValueError(Text("A cutaway box needs some width and height"))
        middle = math.radians((south + north) / 2.0)
        length = radius_km * math.radians(east - west) * math.cos(middle)
        width = radius_km * math.radians(north - south)

        def place(fu, fv):
            fu, fv = np.broadcast_arrays(np.asarray(fu, float), np.asarray(fv, float))
            lat = south + (north - south) * fv
            lon = ((west + (east - west) * fu + 180.0) % 360.0) - 180.0
            return lat, lon
        kind = "box"
    else:
        a, b = points[0], points[-1]
        length = arc_km(a, b, radius_km)
        if length < 1.0:
            raise ValueError(Text("A cutaway needs a line whose ends are apart"))
        width = 0.4 * length
        ua, ub = _unit(*a), _unit(*b)
        pole = np.cross(ua, ub)
        pole /= np.linalg.norm(pole)

        def place(fu, fv):
            fu, fv = np.broadcast_arrays(np.asarray(fu, float), np.asarray(fv, float))
            flat = great_circle(a, b, fu.ravel())
            on = np.stack([_unit(lat, lon) for lat, lon in flat]) if flat.size else np.zeros((0, 3))
            theta = (fv.ravel() * width / radius_km)[:, None]
            xyz = on * np.cos(theta) + pole[None, :] * np.sin(theta)
            lat, lon = _latlon(xyz)
            return lat.reshape(fu.shape), lon.reshape(fu.shape)
        kind = "line"
    if length > math.pi * radius_km / 2.0:
        raise ValueError(Text("A cutaway reaches at most a quarter of the way round the world"))
    return {"kind": kind, "length_km": float(length), "width_km": float(width), "place": place}


def _axes_on_map(lat: np.ndarray, lon: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The block's own axes at each grid point, as (east, north) vectors:
    the first along the front edge, the second into the block."""
    def step(a, b):
        dlon = ((b[1] - a[1] + 180.0) % 360.0) - 180.0
        return np.stack([dlon * np.cos(np.radians((a[0] + b[0]) / 2.0)), b[0] - a[0]], -1)
    along = step((lat[:, :-1], lon[:, :-1]), (lat[:, 1:], lon[:, 1:]))
    along = np.concatenate([along, along[:, -1:]], axis=1)
    into = step((lat[:-1], lon[:-1]), (lat[1:], lon[1:]))
    into = np.concatenate([into, into[-1:]], axis=0)
    norm = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)
    return norm(along), norm(into)


# ---------------------------------------------------------------------------
# Sampling the saved fields
# ---------------------------------------------------------------------------

def sample(fields: Mapping[str, np.ndarray], shape: Sequence[int], lat: np.ndarray,
           lon: np.ndarray) -> Dict[str, np.ndarray]:
    """The saved cells under each point: heights and amounts between cell
    centres, kinds from the cell itself."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    rows, cols = cell_of(shape, lat, lon)

    def cell(name, default):
        if name in fields:
            return np.asarray(fields[name])[rows, cols]
        return np.full(lat.shape, default)

    def smooth(name, default=0.0):
        if name in fields:
            return bilinear(np.asarray(fields[name], dtype=np.float64), lat, lon)
        return np.full(lat.shape, default, dtype=float)

    elevation = smooth("elevation")
    land = cell("land", False).astype(bool) if "land" in fields else elevation > 0.0
    lake = cell("lake", False).astype(bool) & land
    # Bilinear ground at a coast can dip under the sea on a land cell or rise
    # on a sea cell; the cell's own kind decides.
    ground = np.where(land & ~lake, np.maximum(elevation, 1.0), elevation)
    ground = np.where(~land, np.minimum(ground, -1.0), ground)
    lake_depth = np.maximum(cell("lake_depth_m", 0.0).astype(float), 0.0)
    ice = np.where(land & ~lake, np.maximum(smooth("ice_thickness_m"), 0.0), 0.0)
    top = np.where(~land, 0.0, np.where(lake, ground + np.maximum(lake_depth, 5.0), ground + ice))
    aquifer = cell("aquifer_id", -1).astype(int) >= 0
    age = smooth("surface_crust_age_myr", np.nan) if "surface_crust_age_myr" in fields else np.full(lat.shape, np.nan)
    return {
        "lat": lat, "lon": lon, "ground_m": ground, "top_m": top, "land": land, "lake": lake,
        "ice_m": ice, "soil_m": np.where(land & ~lake, np.maximum(smooth("soil_depth_m"), 0.0), 0.0),
        "lithology": cell("lithology_id", -1).astype(int),
        "bedrock": cell("bedrock_id", -1).astype(int),
        "continental": (cell("continental_crust", False).astype(bool)
                        if "continental_crust" in fields else land),
        "age_myr": np.where(age > 0.0, age, np.nan),
        "plate": cell("plate_id", -1).astype(int),
        "boundary": cell("boundary_type", 0).astype(int),
        "velocity_east": cell("plate_velocity_east", 0.0).astype(float),
        "velocity_north": cell("plate_velocity_north", 0.0).astype(float),
        "aquifer": aquifer & land & ~lake,
        "aquifer_m": np.where(aquifer, np.maximum(smooth("aquifer_thickness_m"), 0.0), 0.0),
        "water_table_m": ground - np.maximum(smooth("depth_to_water_m"), 0.0),
        "wind_u": smooth("wind_u"), "wind_v": smooth("wind_v"),
        "precip_mm": smooth("precip_annual"),
        "river": cell("is_river", False).astype(bool) & land & ~lake,
        "biome": cell("biome_id", -1).astype(int),
        "region": cell("physiographic_region", -1).astype(int),
    }


def _smooth1d(values: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or values.size < 3:
        return values
    window = min(window, values.size)
    pad = window // 2
    padded = np.concatenate([np.repeat(values[:1], pad), values, np.repeat(values[-1:], pad)])
    return np.convolve(padded, np.ones(window) / window, mode="same")[pad:pad + values.size]


def crust(section: Mapping[str, np.ndarray]) -> Dict[str, np.ndarray]:
    """The schematic layers under one cut face, km (negative down): the
    base of the surface rock unit, of the upper crust, the Moho and the base
    of the lithosphere, each from what is saved at the surface.

    Continental crust is about 35 km thick, with a root under high ground
    (Airy isostasy, 5.5 km of root a km of height) and thinning under the
    shelf; oceanic crust is 7 km under the sea floor, and its lithosphere
    thickens with the square root of its age."""
    ground = section["ground_m"] / 1000.0
    rock = ground  # the rock surface: the ground, or the sea floor
    continental = section["continental"]
    age = section["age_myr"]
    count = ground.size
    window = max(3, count // 12)
    moho = np.where(continental, -(35.0 + 5.5 * np.maximum(ground, 0.0) + 3.0 * np.minimum(ground, 0.0)),
                    rock - 7.0)
    moho = np.where(continental, np.clip(moho, -75.0, -22.0), moho)
    moho = np.minimum(_smooth1d(moho, window), rock - 5.0)
    oceanic_lab = rock - np.clip(12.0 + 9.0 * np.sqrt(np.nan_to_num(age, nan=40.0)), 20.0, 100.0)
    lab = np.where(continental, -120.0, oceanic_lab)
    lab = np.minimum(_smooth1d(lab, window), moho - 10.0)
    # The rock unit at the surface: layered sediment thickest in a basin,
    # a pile of lava, or the crystalline basement itself.
    from .lithology import ROCKS
    from .surface import BEDROCKS
    names = [row[0] for row in ROCKS]
    families = np.array([row[2] for row in ROCKS])
    lith = section["lithology"]
    known = (lith >= 0) & (lith < len(ROCKS))
    family = np.where(known, families[np.clip(lith, 0, len(ROCKS) - 1)], 0)
    extrusive = np.isin(lith, [names.index(name) for name in EXTRUSIVE if name in names]) & known
    bedrocks = [row[0] for row in BEDROCKS]
    basin = section["bedrock"] == (bedrocks.index("sedimentary_basin") if "sedimentary_basin" in bedrocks else -9)
    flood = section["bedrock"] == (bedrocks.index("flood_basalt") if "flood_basalt" in bedrocks else -9)
    land = section["land"]
    cover = np.where(family == 2, np.where(basin, 3.0, 1.6), np.where(extrusive, 0.9, 1.2))
    cover = np.where(flood, 1.8, cover)
    marine = np.where(continental, 1.0, np.clip(0.08 + 0.006 * np.nan_to_num(age, nan=30.0), 0.08, 0.9))
    cover = np.where(land, cover, marine)
    cover_base = rock - cover
    upper = np.where(continental, rock - (rock - moho) * 0.5, rock - 2.0)
    upper = np.minimum(upper, cover_base)
    return {"rock_km": rock, "cover_km": cover_base, "upper_km": upper, "moho_km": moho,
            "lab_km": lab, "family": family}


def _runs(values: Sequence[Any]) -> List[Tuple[Any, int, int]]:
    """Consecutive equal values as (value, first index, last index)."""
    runs: List[Tuple[Any, int, int]] = []
    for index, value in enumerate(values):
        if runs and runs[-1][0] == value:
            runs[-1] = (value, runs[-1][1], index)
        else:
            runs.append((value, index, index))
    return runs


def boundaries(section: Mapping[str, np.ndarray], s_km: np.ndarray, radius_km: float) -> List[Dict[str, Any]]:
    """The plate boundaries a cut face crosses: where, what kind, which way
    a slab dips and how fast each side moves along the face (cm a year).

    A slab dips toward the continental side; between two oceanic plates the
    older one goes down."""
    found = []
    total = float(s_km[-1]) if s_km.size else 0.0
    window = max(150.0, total * 0.06)
    east, north = section.get("dir_east"), section.get("dir_north")
    for value, first, last in _runs(section["boundary"].tolist()):
        if not value or value not in BOUNDARY_TEXT:
            continue
        at = float((s_km[first] + s_km[last]) / 2.0)
        # Boundary cells of two kinds side by side are one boundary: the
        # kind that shapes the section most names it.
        if found and at - found[-1]["to_km"] < window * 0.5:
            held = found[-1]
            held["to_km"] = float(s_km[last])
            held["km"] = (held["from_km"] + held["to_km"]) / 2.0
            if PRIORITY.index(value) < PRIORITY.index(held["kind"]):
                held["kind"] = value
            continue
        found.append({"kind": value, "from_km": float(s_km[first]), "to_km": float(s_km[last]), "km": at})
    for row in found:
        before = (s_km < row["from_km"]) & (s_km > row["from_km"] - window)
        after = (s_km > row["to_km"]) & (s_km < row["to_km"] + window)
        sides = []
        for side in (before, after):
            if not side.any():
                sides.append({"continental": 0.0, "age": np.nan, "speed": 0.0})
                continue
            ages = section["age_myr"][side]
            along = (section["velocity_east"][side] * east[side] + section["velocity_north"][side] * north[side]
                     if east is not None else np.zeros(int(side.sum())))
            sides.append({"continental": float(section["continental"][side].mean()),
                          "age": float(np.nanmean(ages)) if np.isfinite(ages).any() else np.nan,
                          # radians a million years times km: mm a year; a tenth, cm.
                          "speed": float(np.mean(along)) * radius_km / 10.0})
        left, right = sides
        dip = 0
        if row["kind"] in (SUBDUCT, ARC, COLLIDE):
            if abs(left["continental"] - right["continental"]) > 0.2:
                dip = 1 if right["continental"] > left["continental"] else -1
            elif np.isfinite(left["age"]) and np.isfinite(right["age"]) and left["age"] != right["age"]:
                dip = 1 if left["age"] > right["age"] else -1
            else:
                # The faster plate toward the boundary goes under.
                dip = 1 if left["speed"] >= -right["speed"] else -1
        row.update({"dip": dip, "speed_cm_yr": [round(left["speed"], 2), round(right["speed"], 2)]})
    return found


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------

def _named(world_dir: str, frame: Mapping[str, Any], top: Mapping[str, np.ndarray],
           faces: Mapping[str, Mapping[str, Any]], radius_km: float, shape) -> Dict[str, Any]:
    """The named things the block shows: volcanoes, rivers, ranges and
    natural regions, each with where it stands on the block."""
    from .manifest import read_json
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") or {}
    lat, lon = top["lat"], top["lon"]
    cell_km = math.pi * radius_km / float(shape[0])
    grid_reach = max(frame["length_km"] / (GRID_U - 1), frame["width_km"] / (GRID_V - 1), cell_km)

    def on_block(plat, plon, reach):
        d = _distance_km(lat, lon, plat, plon, radius_km)
        index = np.unravel_index(int(np.argmin(d)), d.shape)
        return (index, float(d[index])) if d[index] <= reach else (None, float(d[index]))

    volcanoes = []
    try:
        from .geosites import world_geosites
        sites = world_geosites(world_dir).get("sites") or []
    except Exception:  # noqa: BLE001 - a world without geosites still cuts
        sites = []
    for site in sites:
        if site.get("kind") not in VOLCANO_KINDS or site.get("lat") is None:
            continue
        index, _d = on_block(float(site["lat"]), float(site["lon"]), grid_reach * 1.5)
        if index is None:
            continue
        near = {}
        for key, face in faces.items():
            d = _distance_km(face["section"]["lat"], face["section"]["lon"], float(site["lat"]),
                             float(site["lon"]), radius_km)
            k = int(np.argmin(d))
            if d[k] <= max(90.0, 3.0 * cell_km, frame["width_km"] * 0.12):
                near[key] = float(face["s_km"][k])
        volcanoes.append({"name": site.get("name") or None, "label": site.get("label") or site.get("kind"),
                          "kind": site["kind"], "status": site.get("status"), "setting": site.get("setting"),
                          "grid": [int(index[0]), int(index[1])], "faces": near})

    rivers = []
    front = faces["front"]["section"]
    try:
        from .cell_inspector import _named_river
        width = int(shape[1])
        rows, cols = cell_of(shape, front["lat"], front["lon"])
        seen = set()
        river = front["river"]
        for k in np.flatnonzero(river):
            if k and river[k - 1]:
                continue
            found = _named_river(world_dir, summary, int(rows[k]), int(cols[k]), width)
            if found and found["name"] not in seen:
                seen.add(found["name"])
                rivers.append({"name": found["name"], "km": float(faces["front"]["s_km"][k])})
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        rivers = []

    ranges = []
    for index, row in enumerate(summary.get("mountain_ranges") or [], 1):
        summit = (row or {}).get("summit") or {}
        name = (names.get("ranges") or {}).get(f"M{row.get('rank', index)}")
        if not name or summit.get("row") is None:
            continue
        slat = 90.0 - (float(summit["row"]) + 0.5) * 180.0 / float(shape[0])
        slon = -180.0 + (float(summit["col"]) + 0.5) * 360.0 / float(shape[1])
        at, _d = on_block(slat, slon, grid_reach * 1.5)
        if at is not None:
            ranges.append({"name": str(name), "grid": [int(at[0]), int(at[1])]})

    regions = []
    physiography = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    listed = physiography.get("regions") or []
    for value, first, last in _runs(front["region"].tolist()):
        if 0 <= value < len(listed) and isinstance(listed[value], dict) and listed[value].get("name"):
            span = float(faces["front"]["s_km"][last] - faces["front"]["s_km"][first])
            if span >= frame["length_km"] * 0.12:
                regions.append({"name": str(listed[value]["name"]),
                                "km": float((faces["front"]["s_km"][first] + faces["front"]["s_km"][last]) / 2.0),
                                "span_km": span})
    regions.sort(key=lambda row: -row["span_km"])
    return {"volcanoes": volcanoes, "rivers": rivers, "ranges": ranges, "regions": regions[:3]}


def _distance_km(lat, lon, plat, plon, radius_km):
    la, pa = np.radians(lat), math.radians(plat)
    dlon = np.radians(np.asarray(lon) - plon)
    h = np.sin((pa - la) / 2.0) ** 2 + np.cos(la) * math.cos(pa) * np.sin(dlon / 2.0) ** 2
    return 2.0 * radius_km * np.arcsin(np.minimum(1.0, np.sqrt(h)))


def _face(frame: Mapping[str, Any], fields, shape, which: str, radius_km: float) -> Dict[str, Any]:
    """One cut face: the front edge (fv = 0) or the right side (fu = 1)."""
    count = FRONT_SAMPLES if which == "front" else SIDE_SAMPLES
    t = np.linspace(0.0, 1.0, count)
    if which == "front":
        lat, lon = frame["place"](t, 0.0)
        ahead = frame["place"](np.minimum(t + 1e-3, 1.0), 0.0)
        behind = frame["place"](np.maximum(t - 1e-3, 0.0), 0.0)
        s_km = t * frame["length_km"]
    else:
        lat, lon = frame["place"](1.0, t)
        ahead = frame["place"](1.0, np.minimum(t + 1e-3, 1.0))
        behind = frame["place"](1.0, np.maximum(t - 1e-3, 0.0))
        s_km = t * frame["width_km"]
    section = sample(fields, shape, lat, lon)
    dlon = ((ahead[1] - behind[1] + 180.0) % 360.0) - 180.0
    east = dlon * np.cos(np.radians(lat))
    north = ahead[0] - behind[0]
    norm = np.maximum(np.hypot(east, north), 1e-12)
    section["dir_east"], section["dir_north"] = east / norm, north / norm
    return {"section": section, "s_km": s_km, "crust": crust(section),
            "boundaries": boundaries(section, s_km, radius_km)}


def read_block(world_dir: str, raw_points: Any, closed: bool = False) -> Dict[str, Any]:
    """Everything the block shows, sampled once and kept for the last few
    lines, so each change of an option only draws it again."""
    points = clean_points(raw_points)
    key = (_stamp(world_dir), tuple(points), bool(closed))
    with _lock:
        held = _readings.get(key)
        if held is not None:
            _readings.move_to_end(key)
            return held
    saved = saved_fields(world_dir)
    fields, shape, radius = saved["fields"], saved["shape"], saved["radius_km"]
    frame = block_frame(points, bool(closed), radius)
    fu, fv = np.meshgrid(np.linspace(0.0, 1.0, GRID_U), np.linspace(0.0, 1.0, GRID_V))
    lat, lon = frame["place"](fu, fv)
    top = sample(fields, shape, lat, lon)
    top["along"], top["into"] = _axes_on_map(lat, lon)
    faces = {which: _face(frame, fields, shape, which, radius) for which in ("front", "side")}
    reading = {"frame": {k: v for k, v in frame.items() if k != "place"}, "points": points,
               "closed": bool(closed), "top": top, "faces": faces, "radius_km": radius,
               "cell_km": math.pi * radius / float(shape[0]),
               "named": _named(world_dir, frame, top, faces, radius, shape)}
    with _lock:
        _readings[key] = reading
        while len(_readings) > 6:
            _readings.popitem(last=False)
    return reading


def suggested(reading: Mapping[str, Any]) -> Tuple[int, int]:
    """The exaggeration that makes the relief about an eighth of the block's
    width tall, and the depth that shows the crust under it (a slab's
    depth where the front face crosses a subduction zone)."""
    frame = reading["frame"]
    top = reading["top"]
    relief = max(float(top["top_m"].max()) - min(float(top["ground_m"].min()), 0.0), 50.0) / 1000.0
    wide = frame["length_km"] + frame["width_km"] * RECEDE * math.cos(math.radians(RECEDE_DEG))
    wanted = wide * 0.13 / relief
    exaggeration = next((value for value in EXAGGERATIONS if value >= wanted), EXAGGERATIONS[-1])
    kinds = {row["kind"] for face in reading["faces"].values() for row in face["boundaries"]}
    if kinds & {SUBDUCT, ARC, COLLIDE}:
        depth = 200 if frame["length_km"] > 900 else 100
    elif kinds or frame["length_km"] > 600:
        depth = 50
    elif frame["length_km"] > 250:
        depth = 20
    else:
        depth = 10
    return int(exaggeration), int(depth)


def clean_options(reading: Mapping[str, Any], *, depth_km: Any = None, exaggeration: Any = None,
                  layers: Any = None) -> Dict[str, Any]:
    exaggerate, deep = suggested(reading)
    if exaggeration not in (None, ""):
        try:
            exaggerate = int(float(exaggeration))
        except (TypeError, ValueError):
            raise ValueError(Text("Choose a vertical exaggeration from the list")) from None
        if exaggerate not in EXAGGERATIONS:
            raise ValueError(Text("Choose a vertical exaggeration from the list"))
    if depth_km not in (None, ""):
        try:
            deep = int(float(depth_km))
        except (TypeError, ValueError):
            raise ValueError(Text("Choose a depth from the list")) from None
        if deep not in DEPTHS_KM:
            raise ValueError(Text("Choose a depth from the list"))
    if layers in (None, ""):
        shown = set(LAYERS)
    else:
        given = layers.split(",") if isinstance(layers, str) else list(layers)
        shown = {str(name).strip() for name in given if str(name).strip()}
        unknown = shown - set(LAYERS) - {"none"}
        if unknown:
            raise ValueError(Text("Unknown cutaway layer: {name}", name=sorted(unknown)[0]))
        shown.discard("none")
    return {"exaggeration": exaggerate, "depth_km": deep, "layers": shown}


def describe(reading: Mapping[str, Any]) -> Dict[str, Any]:
    """The reading as the dialog shows it, without the sampled arrays."""
    frame = reading["frame"]
    top = reading["top"]
    exaggerate, deep = suggested(reading)
    crossed = []
    for face in reading["faces"].values():
        for row in face["boundaries"]:
            if BOUNDARY_TEXT[row["kind"]] not in crossed:
                crossed.append(BOUNDARY_TEXT[row["kind"]])
    named = reading["named"]
    land = top["land"] & ~top["lake"]
    return {
        "shape": frame["kind"],
        "length_km": round(frame["length_km"], 1),
        "width_km": round(frame["width_km"], 1),
        "cell_km": round(reading["cell_km"], 2),
        "highest_m": round(float(top["top_m"][land].max()), 0) if land.any() else None,
        "deepest_m": round(float(top["ground_m"][~top["land"]].min()), 0) if (~top["land"]).any() else None,
        "boundaries": [Text(name) for name in crossed],
        "volcanoes": [row["label"] for row in named["volcanoes"]][:12],
        "rivers": [row["name"] for row in named["rivers"]][:12],
        "ranges": [row["name"] for row in named["ranges"]][:8],
        "regions": [row["name"] for row in named["regions"]],
        "ice": bool((top["ice_m"] > 20.0).any()),
        "aquifers": bool(top["aquifer"].any()),
        "sea": bool((~top["land"]).any()),
        "depths_km": list(DEPTHS_KM),
        "exaggerations": list(EXAGGERATIONS),
        "layers": list(LAYERS),
        "suggested_depth_km": deep,
        "suggested_exaggeration": exaggerate,
        "measured_km": MEASURED_KM,
    }


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

class Scale:
    """Heights to drawn units: true km times the exaggeration down to the
    measured depth, compressed below it. Horizontal units are km."""

    def __init__(self, exaggeration: float, brink_km: float, deep: float):
        self.exaggeration = float(exaggeration)
        self.brink = float(brink_km)
        self.deep = float(deep)

    def __call__(self, z_km):
        z = np.asarray(z_km, dtype=float)
        upper = z * self.exaggeration
        lower = -self.brink * self.exaggeration + (z + self.brink) * self.deep
        return np.where(z >= -self.brink, upper, lower)


class Projection:
    """The block's oblique view: the front face true to the scale, the depth
    axis receding up and to the right, so the right-hand face shows."""

    def __init__(self, length_km: float, width_km: float, scale: Scale):
        self.length = length_km
        self.width = width_km
        self.z = scale
        self.dx = RECEDE * math.cos(math.radians(RECEDE_DEG))
        self.dy = RECEDE * math.sin(math.radians(RECEDE_DEG))

    def point(self, x, y, drawn_z):
        x, y, drawn_z = (np.asarray(v, dtype=float) for v in (x, y, drawn_z))
        return x + y * self.dx, drawn_z + y * self.dy

    def face(self, which: str, s, drawn_z):
        """A point on a cut face, from its distance along it and its drawn height."""
        if which == "front":
            return self.point(s, np.zeros_like(np.asarray(s, float)), drawn_z)
        return self.point(np.full_like(np.asarray(s, float), self.length), s, drawn_z)


def _rgb(value) -> np.ndarray:
    if isinstance(value, str):
        value = value.lstrip("#")
        return np.array([int(value[i:i + 2], 16) for i in (0, 2, 4)], float) / 255.0
    return np.asarray(value, float) / 255.0


def _nice(value: float) -> float:
    if value <= 0:
        return 1.0
    power = 10.0 ** math.floor(math.log10(value))
    for step in (1.0, 2.0, 5.0, 10.0):
        if step * power >= value * 0.999:
            return step * power
    return 10.0 * power


class _Drawing:
    """One block drawn into matplotlib axes, with the key it needs."""

    def __init__(self, axes, reading, options, language):
        self.axes = axes
        self.reading = reading
        self.layers = options["layers"]
        self.language = language
        self.key: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self.callouts: List[Dict[str, Any]] = []
        frame = reading["frame"]
        top = reading["top"]
        ground_low = min(float(min(face["section"]["ground_m"].min() for face in reading["faces"].values())),
                         float(top["ground_m"].min()), 0.0) / 1000.0
        self.base = ground_low - float(options["depth_km"])
        self.brink = max(MEASURED_KM, -ground_low + 0.5)
        self.top_km = max(float(top["top_m"].max()), 0.0) / 1000.0
        wide = frame["length_km"] + frame["width_km"] * RECEDE * math.cos(math.radians(RECEDE_DEG))
        exaggeration = float(options["exaggeration"])
        upper_span = self.top_km + min(self.brink, -self.base)
        # Relief too tall for the block is drawn at the largest exaggeration that fits.
        if upper_span * exaggeration > wide * 0.6:
            exaggeration = wide * 0.6 / upper_span
        deep_span = max(-self.base - self.brink, 0.0)
        # The schematic depths get at most about half again the measured
        # part's height, so the relief the author asked for still reads.
        upper_drawn = upper_span * exaggeration
        room = min(wide * 0.42, max(upper_drawn * 1.5, wide * 0.16))
        deep = min(exaggeration, room / deep_span) if deep_span > 0 else exaggeration
        self.scale = Scale(exaggeration, self.brink, deep)
        self.view = Projection(frame["length_km"], frame["width_km"], self.scale)
        self.wide = wide
        self.drawn_base = float(self.scale(self.base))
        # The drawn height of the measured part, which lifts and hair-thin
        # layers are sized from.
        self.upper = float(self.scale(self.top_km) - self.scale(max(-self.brink, self.base)))

    def say(self, text):
        return say(text, self.language).replace("$", r"\$")

    def note(self, key: str, label: Any, **style):
        if key not in self.key:
            self.key[key] = dict(style, label=self.say(label) if isinstance(label, Text) else str(label))

    # --- polygons on a face ----------------------------------------------

    def band(self, which, s, upper_km, lower_km, colour, zorder, mask=None, key=None, label=None,
             hatch=None, alpha=1.0, edge=None):
        """A layer between two depths along a face, where ``mask`` holds."""
        from matplotlib.patches import Polygon
        upper = np.maximum(np.asarray(upper_km, float), self.base)
        lower = np.maximum(np.asarray(lower_km, float), self.base)
        if mask is None:
            spans = [(0, s.size - 1)]
        else:
            spans = [(a, b) for value, a, b in _runs(np.asarray(mask, bool).tolist()) if value]
        drawn = False
        for first, last in spans:
            a = max(first - 1, 0) if first else 0
            b = min(last + 1, s.size - 1)
            xs = np.concatenate([[(s[a] + s[first]) / 2.0], s[first:last + 1], [(s[b] + s[last]) / 2.0]])
            tops = np.interp(xs, s, upper)
            lows = np.interp(xs, s, lower)
            if np.all(tops - lows <= 1e-9):
                continue
            x1, y1 = self.view.face(which, xs, self.scale(tops))
            x2, y2 = self.view.face(which, xs[::-1], self.scale(lows[::-1]))
            outline = np.stack([np.concatenate([x1, x2]), np.concatenate([y1, y2])], 1)
            self.axes.add_patch(Polygon(outline, closed=True, facecolor=colour, alpha=alpha,
                                        edgecolor=edge or "none", linewidth=0.3 if edge else 0.0,
                                        hatch=hatch, zorder=zorder))
            drawn = True
        if drawn and key:
            self.note(key, label, kind="patch", colour=colour, hatch=hatch, alpha=alpha)
        return drawn

    def line(self, which, s, z_km, colour, zorder, width=0.6, style="-", key=None, label=None, drawn=False):
        z = np.asarray(z_km, float)
        x, y = self.view.face(which, s, z if drawn else self.scale(np.maximum(z, self.base)))
        self.axes.plot(x, y, color=colour, linewidth=width, linestyle=style, zorder=zorder,
                       solid_capstyle="round")
        if key:
            self.note(key, label, kind="line", colour=colour, style=style)

    # --- the top face ----------------------------------------------------

    def top_face(self):
        from matplotlib.collections import PolyCollection
        from .biomes import BIOMES
        top = self.reading["top"]
        frame = self.reading["frame"]
        nv, nu = top["top_m"].shape
        x = np.linspace(0.0, frame["length_km"], nu)[None, :].repeat(nv, 0)
        y = np.linspace(0.0, frame["width_km"], nv)[:, None].repeat(nu, 1)
        surface = top["top_m"] / 1000.0
        if "ice" not in self.layers:
            surface = np.where(top["land"] & ~top["lake"], top["ground_m"] / 1000.0, surface)
        z = self.scale(surface)
        X, Y = self.view.point(x, y, z)
        # Light from the upper left and behind, over the drawn (exaggerated) relief.
        dzdx = np.gradient(z, axis=1) / np.maximum(np.gradient(x, axis=1), 1e-9)
        dzdy = np.gradient(z, axis=0) / np.maximum(np.gradient(y, axis=0), 1e-9)
        normal = np.stack([-dzdx, -dzdy, np.ones_like(z)], -1)
        normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
        light = np.array([-0.55, 0.45, 0.70])
        light /= np.linalg.norm(light)
        shade = np.clip(0.62 + 0.55 * (normal @ light), 0.55, 1.12)
        colours = np.zeros((nv, nu, 3))
        biome = top["biome"]
        table = np.array([row[2] for row in BIOMES], float) / 255.0 if BIOMES else np.zeros((1, 3))
        known = (biome >= 0) & (biome < len(table))
        land_colour = np.where(known[..., None], table[np.clip(biome, 0, len(table) - 1)], _rgb("#b8ad8f"))
        land_colour = land_colour * 0.85 + 0.15
        colours[:] = land_colour * shade[..., None]
        sea = ~top["land"]
        depth = np.clip(-top["ground_m"] / 4500.0, 0.0, 1.0)
        sea_colour = _rgb(PALETTE["sea_shelf"])[None, None, :] * (1 - depth[..., None]) \
            + _rgb(PALETTE["sea_deep"])[None, None, :] * depth[..., None]
        colours = np.where(sea[..., None], sea_colour, colours)
        colours = np.where(top["lake"][..., None], _rgb(PALETTE["lake"]), colours)
        colours = np.where(top["river"][..., None], _rgb(PALETTE["river"]), colours)
        if "ice" in self.layers:
            iced = top["ice_m"] > 20.0
            colours = np.where(iced[..., None], _rgb(PALETTE["ice"]) * np.clip(shade, 0.8, 1.0)[..., None], colours)
            if iced.any():
                self.note("ice", Text("Ice sheet"), kind="patch", colour=PALETTE["ice"], edge=PALETTE["ice_edge"])
        if sea.any():
            self.note("sea", Text("Sea"), kind="patch", colour=PALETTE["sea_shelf"])
        if top["river"].any() or top["lake"].any():
            self.note("rivers", Text("Rivers and lakes"), kind="patch", colour=PALETTE["river"])
        corners = np.stack([
            np.stack([X[:-1, :-1], Y[:-1, :-1]], -1), np.stack([X[:-1, 1:], Y[:-1, 1:]], -1),
            np.stack([X[1:, 1:], Y[1:, 1:]], -1), np.stack([X[1:, :-1], Y[1:, :-1]], -1)], axis=2)
        quads = corners.reshape(-1, 4, 2)
        tints = np.clip(colours[:-1, :-1].reshape(-1, 3), 0.0, 1.0)
        # Farthest first: deep into the block, then from the left.
        order = np.argsort(-(y[:-1, :-1] - x[:-1, :-1] * self.view.dx * 0.2).ravel(), kind="stable")
        collection = PolyCollection(quads[order], facecolors=tints[order], edgecolors=tints[order],
                                    linewidths=0.15, zorder=1)
        self.axes.add_collection(collection)
        self.surface_screen = (X, Y)
        # The top face's back and left edges finish the block's outline.
        self.axes.plot(X[-1, :], Y[-1, :], color=INK, linewidth=0.8, zorder=2.5)
        self.axes.plot(X[:, 0], Y[:, 0], color=INK, linewidth=0.8, zorder=2.5)
        if "faults" in self.layers:
            boundary = (top["boundary"] > 0).astype(float)
            if boundary.any() and boundary.min() == 0:
                self.axes.contour(X, Y, boundary, levels=[0.5], colors=[PALETTE["fault"]],
                                  linewidths=1.1, linestyles="--", zorder=2.2)
        if "wind" in self.layers:
            self.top_wind(X, Y)
        if "magma" in self.layers or "labels" in self.layers:
            for volcano in self.reading["named"]["volcanoes"]:
                v, u = volcano["grid"]
                colour = PALETTE["magma"] if volcano["status"] in ("active", "dormant") else "#6b5b55"
                self.axes.plot([X[v, u]], [Y[v, u]], marker="^", markersize=6.5, color=colour,
                               markeredgecolor=INK, markeredgewidth=0.5, zorder=2.4)
                self.note("volcano", Text("Volcano (red: active or dormant)"), kind="marker", colour=PALETTE["magma"])

    def top_wind(self, X, Y):
        top = self.reading["top"]
        nv, nu = X.shape
        along, into = top["along"], top["into"]
        length = self.wide * 0.055
        lift = self.upper * 0.06
        for fv in (0.3, 0.75):
            for fu in (0.12, 0.37, 0.62, 0.87):
                v, u = int(round(fv * (nv - 1))), int(round(fu * (nu - 1)))
                wind = np.array([top["wind_u"][v, u], top["wind_v"][v, u]])
                speed = float(np.linalg.norm(wind))
                if speed < 0.3:
                    continue
                # The wind in the block's own axes.
                basis = np.array([along[v, u], into[v, u]]).T
                try:
                    a, b = np.linalg.solve(basis, wind / speed)
                except np.linalg.LinAlgError:
                    continue
                dx, dy = a + b * self.view.dx, b * self.view.dy
                norm = math.hypot(dx, dy) or 1.0
                x0, y0 = X[v, u], Y[v, u] + lift
                self.axes.annotate("", xy=(x0 + dx / norm * length, y0 + dy / norm * length), xytext=(x0, y0),
                                   arrowprops={"arrowstyle": "-|>", "color": PALETTE["wind"], "lw": 1.1,
                                               "shrinkA": 0, "shrinkB": 0}, zorder=6)
                self.note("wind", Text("Prevailing wind"), kind="arrow", colour=PALETTE["wind"])

    # --- a cut face ------------------------------------------------------

    def cut_face(self, which: str):
        from .lithology import ROCKS
        from .surface import BEDROCKS
        face = self.reading["faces"][which]
        section, s, layers = face["section"], face["s_km"], face["crust"]
        # The front face stands before the side face.
        z0 = 4.0 if which == "front" else 3.0
        ground = section["ground_m"] / 1000.0
        rock = layers["rock_km"]
        continental = section["continental"]
        base = np.full(s.size, self.base)
        band = self.band
        # The mantle, from the bottom up.
        band(which, s, layers["lab_km"], base, PALETTE["asthenosphere"], z0, key="asthenosphere",
             label=Text("Asthenosphere (hot, slowly flowing mantle)"))
        band(which, s, layers["moho_km"], layers["lab_km"], PALETTE["mantle"], z0 + 0.01, key="mantle",
             label=Text("Lithospheric mantle"))
        geology = "geology" in self.layers
        band(which, s, layers["upper_km"], layers["moho_km"], PALETTE["lower_crust"], z0 + 0.02,
             mask=continental, key="lower_crust", label=Text("Lower continental crust"))
        band(which, s, layers["cover_km"], layers["upper_km"], PALETTE["upper_crust"], z0 + 0.03,
             mask=continental, key="upper_crust", label=Text("Upper continental crust (granite and gneiss)"))
        band(which, s, layers["upper_km"], layers["moho_km"], PALETTE["gabbro"], z0 + 0.02,
             mask=~continental, key="oceanic", label=Text("Oceanic crust (basalt over gabbro)"))
        band(which, s, layers["cover_km"], layers["upper_km"], PALETTE["basalt"], z0 + 0.03, mask=~continental)
        # The rock at the surface, as the saved geology names it.
        lith = section["lithology"]
        sea = ~section["land"]
        if geology:
            for value, first, last in _runs(np.where(sea, -2, lith).tolist()):
                mask = np.zeros(s.size, bool)
                mask[first:last + 1] = True
                if value == -2:
                    band(which, s, rock, layers["cover_km"], PALETTE["sediment"], z0 + 0.04, mask=mask,
                         key="marine", label=Text("Sea-floor sediment"))
                    continue
                if 0 <= value < len(ROCKS):
                    name, colour, family = ROCKS[value][1], ROCKS[value][4], ROCKS[value][2]
                else:
                    bedrock = int(section["bedrock"][first])
                    if not 0 <= bedrock < len(BEDROCKS):
                        continue
                    name, colour, family = BEDROCKS[bedrock][1], "#%02x%02x%02x" % tuple(BEDROCKS[bedrock][2]), 0
                band(which, s, rock, layers["cover_km"], colour, z0 + 0.04, mask=mask,
                     key=f"rock:{name}", label=Text(name))
                if family == 2 and s[last] - s[first] > float(s[-1]) * 0.03:
                    # Bedding in layered rock.
                    for share in (0.3, 0.55, 0.8):
                        level = rock + (layers["cover_km"] - rock) * share
                        part = slice(max(first - 1, 0), last + 2)
                        self.line(which, s[part], level[part], "#5b4a32", z0 + 0.05, width=0.35)
        else:
            band(which, s, rock, layers["cover_km"], PALETTE["upper_crust"], z0 + 0.04, mask=continental)
            band(which, s, rock, layers["cover_km"], PALETTE["basalt"], z0 + 0.04, mask=~continental)
        if "groundwater" in self.layers:
            self.groundwater(which, s, section, rock, z0 + 0.06)
        if "soil" in self.layers:
            # Soil is a metre or two; drawn at least a hair thick to be seen.
            thick = np.maximum(section["soil_m"] / 1000.0, (self.top_km + self.brink) * 0.012)
            band(which, s, ground, ground - thick, PALETTE["soil"], z0 + 0.07,
                 mask=section["land"] & ~section["lake"], key="soil", label=Text("Soil (drawn thicker than true)"))
        if "ocean" in self.layers:
            self.water(which, s, section, ground, z0 + 0.08)
        if "ice" in self.layers:
            iced = section["ice_m"] > 20.0
            band(which, s, ground + section["ice_m"] / 1000.0, ground, PALETTE["ice"], z0 + 0.09, mask=iced,
                 edge=PALETTE["ice_edge"], key="ice", label=Text("Ice sheet"))
        if "faults" in self.layers or "magma" in self.layers:
            for row in face["boundaries"]:
                self.boundary(which, s, section, layers, row, z0 + 0.2)
        if "magma" in self.layers:
            self.volcanoes(which, s, section, layers, z0 + 0.3)
        # The surface line and the face's outline.
        surface = np.where(sea, 0.0, section["top_m"] / 1000.0)
        if "ice" not in self.layers or "ocean" not in self.layers:
            surface = np.where(sea & ("ocean" not in self.layers), ground, surface)
            surface = np.where(~sea & ("ice" not in self.layers), ground, surface)
        self.line(which, s, ground, INK, z0 + 0.5, width=0.7)
        outline_s = np.concatenate([s, [s[-1], s[0], s[0]]])
        outline_z = np.concatenate([self.scale(surface), [self.drawn_base, self.drawn_base, self.scale(surface[0])]])
        x, y = self.view.face(which, outline_s, outline_z)
        self.axes.plot(x, y, color=INK, linewidth=0.9, zorder=z0 + 0.6)
        if which == "front":
            self.front_surface = surface

    def groundwater(self, which, s, section, rock, zorder):
        land = section["land"] & ~section["lake"]
        aquifer = section["aquifer"]
        table = np.minimum(section["water_table_m"] / 1000.0, rock)
        if aquifer.any():
            thick = np.maximum(section["aquifer_m"] / 1000.0, (self.top_km + self.brink) * 0.03)
            self.band(which, s, table, table - thick, PALETTE["aquifer"], zorder, mask=aquifer, alpha=0.55,
                      hatch="....", key="aquifer", label=Text("Aquifer (groundwater, drawn thicker than true)"))
        if land.any():
            water = np.where(land, table, np.nan)
            x, y = self.view.face(which, s, self.scale(np.where(np.isfinite(water), water, 0.0)))
            y = np.where(np.isfinite(water), y, np.nan)
            self.axes.plot(x, y, color=PALETTE["table"], linewidth=0.8, linestyle=(0, (3, 2)), zorder=zorder + 0.01)
            self.note("table", Text("Water table"), kind="line", colour=PALETTE["table"], style="--")

    def water(self, which, s, section, ground, zorder):
        sea = ~section["land"]
        depth = -section["ground_m"]
        # Shelf, slope and abyss in shades of blue, lighter where shallow.
        steps = ((sea & (depth <= 200.0), "#a9d0ea", Text("Continental shelf")),
                 (sea & (depth > 200.0) & (depth <= 3000.0), "#6fa3d0", None),
                 (sea & (depth > 3000.0), "#3c74ab", Text("Abyssal plain")))
        for mask, colour, label in steps:
            if not mask.any():
                continue
            self.band(which, s, np.zeros(s.size), ground, colour, zorder, mask=mask, alpha=0.9)
            if label is not None and which == "front":
                runs = [(first, last) for value, first, last in _runs(mask.tolist()) if value]
                widest = max(runs, key=lambda run: s[run[1]] - s[run[0]])
                first, last = widest
                if s[last] - s[first] > self.reading["frame"]["length_km"] * 0.14:
                    middle = (first + last) // 2
                    x, y = self.view.face(which, s[middle], float(self.scale(ground[middle] / 2.0)))
                    self.axes.text(float(x), float(y), self.say(label), fontsize=6.5, color="#123c63",
                                   ha="center", va="center", style="italic", zorder=zorder + 0.4)
        if sea.any():
            self.note("sea", Text("Sea"), kind="patch", colour=PALETTE["sea_shelf"])
        trench = sea & (depth > 6000.0)
        if trench.any() and which == "front":
            k = int(np.argmax(np.where(trench, depth, 0)))
            x, y = self.view.face(which, s[k], float(self.scale(ground[k])))
            self.axes.annotate(self.say(Text("Trench")), (float(x), float(y)), xytext=(0, -14),
                               textcoords="offset points", ha="center", fontsize=6.5, color="#123c63",
                               style="italic", zorder=zorder + 0.4)
        lake = section["lake"]
        if lake.any():
            self.band(which, s, section["top_m"] / 1000.0, ground, PALETTE["lake"], zorder, mask=lake)

    def _surface_at(self, section, s, at):
        return float(np.interp(at, s, section["ground_m"])) / 1000.0

    def boundary(self, which, s, section, layers, row, zorder):
        from matplotlib.patches import Polygon
        kind, at = row["kind"], row["km"]
        span = float(s[-1])
        seabed = self._surface_at(section, s, at)
        faults = "faults" in self.layers
        ax = self.axes

        def screen(ss, zz, drawn=False):
            return self.view.face(which, np.asarray(ss, float), np.asarray(zz, float) if drawn else self.scale(zz))

        if kind in (SUBDUCT, ARC) and row["dip"]:
            dip = row["dip"]
            d = np.linspace(0.0, span, 400)
            shallow = math.tan(math.radians(18.0))
            steep = math.tan(math.radians(48.0))
            z_top = seabed - np.where(d < 110.0, d * shallow, 110.0 * shallow + (d - 110.0) * steep)
            ss = at + dip * d
            keep = (ss >= 0.0) & (ss <= span) & (z_top >= self.base - 1.0)
            if keep.sum() >= 2:
                ss, z_top = ss[keep], z_top[keep]
                age = section["age_myr"]
                thick = 70.0 if not np.isfinite(age).any() else float(np.clip(
                    12.0 + 9.0 * math.sqrt(max(float(np.nanmean(age)), 1.0)), 40.0, 95.0))
                for upper, lower, colour, key, label in (
                        (z_top - 7.0, z_top - thick, PALETTE["mantle"], None, None),
                        (z_top, z_top - 7.0, PALETTE["basalt"], "slab", Text("Subducting slab (oceanic crust)"))):
                    up, low = np.maximum(upper, self.base), np.maximum(lower, self.base)
                    x1, y1 = screen(ss, up)
                    x2, y2 = screen(ss[::-1], low[::-1])
                    ax.add_patch(Polygon(np.stack([np.concatenate([x1, x2]), np.concatenate([y1, y2])], 1),
                                         closed=True, facecolor=colour, edgecolor=INK if key else "none",
                                         linewidth=0.4, zorder=zorder))
                    if key:
                        self.note(key, label, kind="patch", colour=colour)
                if faults:
                    x, y = screen(ss, np.maximum(z_top, self.base))
                    ax.plot(x, y, color=PALETTE["fault"], linewidth=1.2, zorder=zorder + 0.05)
                    if len(ss) >= 3:
                        # The slab's way down, a third of the way along it.
                        k = min(max(1, len(ss) // 3), len(ss) - 2)
                        ax.annotate("", xy=(x[k + 1], y[k + 1]), xytext=(x[k - 1], y[k - 1]),
                                    arrowprops={"arrowstyle": "-|>", "color": PALETTE["fault"], "lw": 1.0},
                                    zorder=zorder + 0.06)
                    self.note("fault", Text("Fault or plate boundary"), kind="line", colour=PALETTE["fault"])
                if "magma" in self.layers:
                    # Water driven off the slab melts the mantle above it near 100 km.
                    melt = np.flatnonzero(z_top <= -95.0)
                    if melt.size:
                        k = int(melt[0])
                        arc_s = float(ss[k])
                        if self.base < -80.0:
                            self.blob(which, arc_s - dip * 10.0, -85.0, 35.0, 0.06, PALETTE["melt"], zorder + 0.1)
                        surface = self._surface_at(section, s, arc_s)
                        self.chamber(which, arc_s, surface, -8.0, 26.0, zorder + 0.12, conduit_from=-85.0)
                        self.note("melt", Text("Melting above the slab"), kind="patch", colour=PALETTE["melt"])
        elif kind == COLLIDE and faults:
            # Thrusts fanning out under the range.
            for offset, lean in ((-0.035, -1), (0.0, 1), (0.035, 1), (-0.07, -1)):
                start = at + offset * span
                if not 0.0 <= start <= span:
                    continue
                surface = float(self.scale(self._surface_at(section, s, start)))
                depth = float(self.scale(-30.0)) if self.base < -30.0 else self.drawn_base
                run = (surface - depth) / math.tan(math.radians(40.0))
                x, y = screen([start, start + lean * run * 0.7, start + lean * run], [surface, (surface + depth) / 2 - (surface - depth) * 0.05, depth], drawn=True)
                ax.plot(x, y, color=PALETTE["fault"], linewidth=1.0, zorder=zorder)
            self.note("fault", Text("Fault or plate boundary"), kind="line", colour=PALETTE["fault"])
        elif kind in (RIFT, RIDGE) and faults:
            half = max((row["to_km"] - row["from_km"]) / 2.0, span * 0.02)
            for side in (-1, 1):
                start = at + side * half
                if not 0.0 <= start <= span:
                    continue
                surface = float(self.scale(self._surface_at(section, s, start)))
                depth = float(self.scale(max(-15.0, self.base)))
                # The two faults lean in and meet under the floor, a graben.
                run = min((surface - depth) / math.tan(math.radians(62.0)), half)
                x, y = screen([start, start - side * run], [surface, depth], drawn=True)
                ax.plot(x, y, color=PALETTE["fault"], linewidth=1.0, zorder=zorder)
            self.note("fault", Text("Fault or plate boundary"), kind="line", colour=PALETTE["fault"])
            if "magma" in self.layers:
                if kind == RIDGE:
                    self.chamber(which, at, seabed, seabed - 3.0, half * 1.6, zorder + 0.1, conduit_from=self.base)
                elif self.base < -20.0:
                    self.chamber(which, at, seabed, -25.0, half * 1.4, zorder + 0.1, conduit_from=self.base)
        elif kind == TRANSFORM and faults:
            x, y = screen([at, at], [seabed, max(-25.0, self.base)])
            ax.plot(x, y, color=PALETTE["fault"], linewidth=1.2, zorder=zorder)
            for side, mark in ((-1, "o"), (1, "x")):
                px, py = screen([at + side * span * 0.018], [seabed])
                ax.plot(px, py, marker="o", markersize=6, markerfacecolor="white", markeredgecolor=INK,
                        markeredgewidth=0.6, zorder=zorder + 0.1)
                ax.plot(px, py, marker="." if mark == "o" else "x", markersize=4 if mark == "o" else 3.5,
                        color=INK, markeredgewidth=0.7, zorder=zorder + 0.11)
            self.note("fault", Text("Fault or plate boundary"), kind="line", colour=PALETTE["fault"])
        # The plates' motion along the face, over each side of the boundary.
        if faults and which == "front":
            for side, speed in zip((-1, 1), row["speed_cm_yr"]):
                if abs(speed) < 0.05:
                    continue
                centre = at + side * span * 0.06
                if not 0.0 <= centre <= span:
                    continue
                height = float(self.scale(max(float(np.interp(centre, s, section["top_m"])) / 1000.0, 0.0)))
                lift = self.upper * 0.08
                length = span * 0.035 * (1 if speed > 0 else -1)
                x0, y0 = self.view.face(which, centre - length / 2, height + lift)
                x1, y1 = self.view.face(which, centre + length / 2, height + lift)
                ax.annotate("", xy=(float(x1), float(y1)), xytext=(float(x0), float(y0)),
                            arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.3}, zorder=6.2)
                ax.text(float((x0 + x1) / 2), float(y0) + lift * 0.35,
                        self.say(Text("{speed} cm/yr", speed=Figure(abs(speed), ",.1f"))),
                        fontsize=6, ha="center", va="bottom", color=INK, zorder=6.2,
                        bbox={"boxstyle": "round,pad=0.1", "facecolor": "white", "edgecolor": "none", "alpha": 0.7})
                self.note("motion", Text("Plate motion"), kind="arrow", colour=INK)
        if "labels" in self.layers and which == "front":
            x, y = self.view.face(which, at, float(self.scale(max(float(np.interp(at, s, section["top_m"])) / 1000.0, 0.0))))
            self.callouts.append({"x": float(x), "y": float(y), "text": self.say(Text(BOUNDARY_TEXT[kind])),
                                  "colour": PALETTE["fault"]})

    def blob(self, which, at, z_km, width_km, drawn_height_share, colour, zorder):
        from matplotlib.patches import Polygon
        phi = np.linspace(0.0, 2 * math.pi, 60)
        centre = float(self.scale(z_km))
        tall = (float(self.scale(self.top_km)) - self.drawn_base) * drawn_height_share
        ss = at + width_km / 2.0 * np.cos(phi) * (1 + 0.15 * np.sin(3 * phi))
        zz = centre + tall / 2.0 * np.sin(phi)
        zz = np.maximum(zz, self.drawn_base)
        x, y = self.view.face(which, ss, zz)
        self.axes.add_patch(Polygon(np.stack([x, y], 1), closed=True, facecolor=colour, edgecolor="#8a2a17",
                                    linewidth=0.5, alpha=0.95, zorder=zorder))

    def chamber(self, which, at, surface_km, z_km, width_km, zorder, conduit_from=None, colour=None):
        """A magma chamber at ``z_km`` under ``at``, its conduit to the
        surface, and (``conduit_from``) the melt feeding it from below."""
        span = float(self.reading["faces"][which]["s_km"][-1])
        if not 0.0 <= at <= span or z_km < self.base:
            return
        colour = colour or PALETTE["magma"]
        top = float(self.scale(surface_km))
        centre = float(self.scale(z_km))
        if conduit_from is not None:
            lowest = float(self.scale(max(conduit_from, self.base)))
            x, y = self.view.face(which, np.array([at, at]), np.array([lowest, centre]))
            self.axes.plot(x, y, color=PALETTE["melt"], linewidth=2.2, alpha=0.85, zorder=zorder - 0.01,
                           solid_capstyle="round")
        x, y = self.view.face(which, np.array([at, at]), np.array([centre, top]))
        self.axes.plot(x, y, color=colour, linewidth=1.4, zorder=zorder + 0.01)
        self.blob(which, at, z_km, width_km, 0.035, colour, zorder)
        self.note("magma", Text("Magma chamber and conduit"), kind="patch", colour=colour)

    def volcanoes(self, which, s, section, layers, zorder):
        for volcano in self.reading["named"]["volcanoes"]:
            if which not in volcano["faces"]:
                continue
            at = volcano["faces"][which]
            surface = self._surface_at(section, s, at)
            live = volcano["status"] in ("active", "dormant")
            width = float(s[-1]) * 0.03
            if not live:
                self.blob(which, at, -7.0, width, 0.03, PALETTE["pluton"], zorder)
                self.note("pluton", Text("Cooled magma chamber (pluton)"), kind="patch", colour=PALETTE["pluton"])
                continue
            kind = volcano["kind"]
            if kind == "caldera":
                self.chamber(which, at, surface, -4.5, width * 1.6, zorder)
            elif kind == "fissure":
                self.chamber(which, at, surface, -10.0, width * 0.7, zorder)
            elif kind == "seamount":
                self.chamber(which, at, surface, surface - 3.0, width, zorder)
            else:
                self.chamber(which, at, surface, -6.0, width, zorder)
            if volcano.get("setting") in ("hotspot", "continental_plume") or kind == "shield":
                # A plume rises from deep in the mantle.
                if self.base < -20.0:
                    self.band(which, s, np.full(s.size, -12.0), np.full(s.size, self.base), PALETTE["melt"],
                              zorder - 0.05, mask=np.abs(s - at) < width * 0.35, alpha=0.75,
                              key="plume", label=Text("Mantle plume"))

    # --- labels, wind over the range, scale --------------------------------

    def rain_shadow(self):
        face = self.reading["faces"]["front"]
        section, s = face["section"], face["s_km"]
        top = section["top_m"]
        land = section["land"]
        if not land.any() or float(top.max()) < 900.0:
            return
        k = int(np.argmax(top))
        span = float(s[-1])
        window = np.abs(s - s[k]) < max(span * 0.12, 80.0)
        along = float(np.mean(section["wind_u"][window] * section["dir_east"][window]
                              + section["wind_v"][window] * section["dir_north"][window]))
        if abs(along) < 0.5:
            return
        upwind = -1 if along > 0 else 1
        reach = max(span * 0.12, 60.0)
        windward = land & (np.sign(s - s[k]) == upwind) & (np.abs(s - s[k]) < reach * 1.6)
        leeward = land & (np.sign(s - s[k]) == -upwind) & (np.abs(s - s[k]) < reach * 1.6)
        if not windward.any() or not leeward.any():
            return
        wet = float(section["precip_mm"][windward].mean())
        dry = float(section["precip_mm"][leeward].mean())
        if wet < 100.0:
            return  # Nothing falls to leave a shadow.
        crest = float(self.scale(top[k] / 1000.0))
        lift = self.upper * 0.16
        start_s = float(s[k] + upwind * reach)
        end_s = float(s[k] - upwind * reach)
        if not (0.0 <= start_s <= span and 0.0 <= end_s <= span):
            return  # A range at the block's edge has no room for both sides.
        low_start = float(self.scale(max(float(np.interp(start_s, s, top)) / 1000.0, 0.0)))
        low_end = float(self.scale(max(float(np.interp(end_s, s, top)) / 1000.0, 0.0)))
        from matplotlib.patches import Ellipse, FancyArrowPatch
        arrow = FancyArrowPatch((start_s, low_start + lift * 0.3), (end_s, low_end + lift * 0.3),
                                connectionstyle=f"arc3,rad={0.35 * upwind}", arrowstyle="-|>",
                                mutation_scale=12, color=PALETTE["wind"], linewidth=1.5, zorder=6.4)
        self.axes.add_patch(arrow)
        # A cloud raining on the windward slope.
        cloud_s = float(s[k] + upwind * reach * 0.45)
        cloud_y = crest + lift * 0.9
        for dx, dy, w in ((-0.5, 0, 1.0), (0.4, 0.1, 0.9), (0, 0.35, 0.8)):
            self.axes.add_patch(Ellipse((cloud_s + dx * span * 0.02, cloud_y + dy * lift), span * 0.035 * w,
                                        lift * 0.55 * w, facecolor=PALETTE["cloud"], edgecolor="#9aa3ad",
                                        linewidth=0.4, zorder=6.3))
        for i in range(5):
            x = cloud_s + (i - 2) * span * 0.009
            self.axes.plot([x, x - span * 0.004], [cloud_y - lift * 0.3, cloud_y - lift * 0.9],
                           color=PALETTE["rain"], linewidth=0.7, zorder=6.2)
        tag = {"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.8}
        self.axes.text(start_s, max(low_start, crest) + lift * 1.35, self.say(Text("Moist air rises: {mm} mm a year",
                       mm=Figure(wet, ",.0f"))), fontsize=6.5, ha="center", va="bottom", color=PALETTE["wind"],
                       zorder=6.5, bbox=tag)
        label = (Text("Rain shadow: {mm} mm a year", mm=Figure(dry, ",.0f")) if dry < wet * 0.8
                 else Text("Lee side: {mm} mm a year", mm=Figure(dry, ",.0f")))
        self.axes.text(end_s, max(low_end, crest) + lift * 1.35, self.say(label), fontsize=6.5, ha="center",
                       va="bottom", color="#8a5a1a", zorder=6.5, bbox=tag)
        self.note("wind", Text("Prevailing wind"), kind="arrow", colour=PALETTE["wind"])

    def named_callouts(self):
        X, Y = self.surface_screen
        named = self.reading["named"]
        for row in named["ranges"]:
            v, u = row["grid"]
            self.callouts.append({"x": float(X[v, u]), "y": float(Y[v, u]), "text": row["name"], "colour": INK})
        for row in named["volcanoes"]:
            if row["name"]:
                v, u = row["grid"]
                self.callouts.append({"x": float(X[v, u]), "y": float(Y[v, u]), "text": row["name"],
                                      "colour": PALETTE["magma"]})
        front = self.reading["faces"]["front"]
        s = front["s_km"]
        surface = getattr(self, "front_surface", front["section"]["top_m"] / 1000.0)
        for row in named["rivers"]:
            x, y = self.view.face("front", row["km"], float(self.scale(np.interp(row["km"], s, surface))))
            self.callouts.append({"x": float(x), "y": float(y), "text": row["name"], "colour": PALETTE["river"]})
        for row in named["regions"]:
            x, y = self.view.face("front", row["km"], float(self.scale(np.interp(row["km"], s, surface))))
            self.callouts.append({"x": float(x), "y": float(y), "text": row["name"], "colour": "#5a5a5a",
                                  "italic": True})

    def place_callouts(self, ceiling: float, char_km: float):
        """Labels in rows over the block, each with a leader to its place."""
        rows_end: List[float] = []
        seen = set()
        placed = []
        for item in sorted(self.callouts, key=lambda row: row["x"]):
            if item["text"] in seen:
                continue
            seen.add(item["text"])
            width = len(item["text"]) * char_km
            left = item["x"] - width / 2.0
            level = next((i for i, end in enumerate(rows_end) if end < left), None)
            if level is None:
                if len(rows_end) >= 4:
                    continue
                rows_end.append(-1e18)
                level = len(rows_end) - 1
            rows_end[level] = item["x"] + width / 2.0 + char_km * 2
            placed.append((item, level))
        step = char_km * 3.2
        for item, level in placed:
            y = ceiling + step * (level + 0.6)
            self.axes.plot([item["x"], item["x"]], [item["y"], y - step * 0.25], color=item["colour"],
                           linewidth=0.5, zorder=7)
            self.axes.text(item["x"], y, item["text"], fontsize=7, ha="center", va="bottom", color=item["colour"],
                           style="italic" if item.get("italic") else "normal", zorder=7,
                           bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none",
                                 "alpha": 0.8})
        return ceiling + step * (len(rows_end) + 0.8)

    def layer_labels(self):
        face = self.reading["faces"]["front"]
        layers = face["crust"]
        s = face["s_km"]
        k = int(s.size * 0.04)
        total = float(self.scale(self.top_km)) - self.drawn_base
        bands = ((layers["moho_km"][k], layers["lab_km"][k], Text("Lithospheric mantle")),
                 (layers["lab_km"][k], self.base, Text("Asthenosphere")),
                 (layers["cover_km"][k], layers["moho_km"][k], Text("Crust")))
        for upper, lower, label in bands:
            upper, lower = max(float(upper), self.base), max(float(lower), self.base)
            a, b = float(self.scale(upper)), float(self.scale(lower))
            if a - b < total * 0.07:
                continue
            x, y = self.view.face("front", s[k], (a + b) / 2.0)
            self.axes.text(float(x), float(y), self.say(label), fontsize=6.5, color="#3a3a3a", ha="left",
                           va="center", zorder=5.5, style="italic")
        # The line under which the block is schematic.
        brink = float(self.scale(-self.brink))
        if brink > self.drawn_base + total * 0.02:
            for which in ("front", "side"):
                span = float(self.reading["faces"][which]["s_km"][-1])
                x, y = self.view.face(which, np.array([0.0, span]), np.array([brink, brink]))
                self.axes.plot(x, y, color="#ffffff", linewidth=0.9, linestyle=(0, (4, 3)), alpha=0.9, zorder=5.4)
            x, y = self.view.face("front", float(s[-1]) * 0.995, brink)
            self.axes.text(float(x), float(y), self.say(Text("schematic below {depth} km",
                                                             depth=Figure(self.brink, ",.0f"))),
                           fontsize=6, color="#ffffff", ha="right", va="bottom", zorder=5.5,
                           bbox={"boxstyle": "round,pad=0.12", "facecolor": "#00000055", "edgecolor": "none"})

    def depth_axis(self):
        """True heights and depths up the front face's left edge."""
        ticks = [round(self.top_km, 1)] if self.top_km >= 0.5 else []
        ticks += [0.0, -self.brink]
        for depth in (10, 20, 50, 100, 200, 300, 400):
            if self.base < -depth < -self.brink - 1:
                ticks.append(-float(depth))
        ticks.append(round(self.base, 1))
        tick = self.wide * 0.008
        last = None
        for value in sorted(set(ticks), reverse=True):
            y = float(self.scale(value))
            if last is not None and last - y < (float(self.scale(self.top_km)) - self.drawn_base) * 0.035:
                continue
            last = y
            self.axes.plot([-tick, 0.0], [y, y], color=INK, linewidth=0.6, zorder=6)
            label = (self.say(Text("sea level")) if value == 0 else
                     self.say(Text("{depth} km", depth=Figure(value, ",.0f" if abs(value) >= 10 else ",.1f"))))
            self.axes.text(-tick * 1.6, y, label, fontsize=6.5, ha="right", va="center", color=INK, zorder=6)

    def scale_bar(self, y: float):
        length = self.reading["frame"]["length_km"]
        bar = _nice(length / 5.0)
        if bar > length * 0.45:
            bar /= 2.0
        x0 = 0.0
        height = self.wide * 0.006
        from matplotlib.patches import Rectangle
        for i in range(4):
            self.axes.add_patch(Rectangle((x0 + i * bar / 4.0, y), bar / 4.0, height,
                                          facecolor=INK if i % 2 == 0 else "white", edgecolor=INK,
                                          linewidth=0.5, zorder=6))
        self.axes.text(x0, y - height * 0.8, "0", fontsize=6.5, ha="center", va="top", color=INK)
        self.axes.text(x0 + bar, y - height * 0.8, self.say(Text("{distance} km", distance=Figure(bar, ",.0f"))),
                       fontsize=6.5, ha="center", va="top", color=INK)

    def north_arrow(self, x: float, y: float):
        top = self.reading["top"]
        nv, nu = top["top_m"].shape
        basis = np.array([top["along"][nv // 2, nu // 2], top["into"][nv // 2, nu // 2]]).T
        try:
            a, b = np.linalg.solve(basis, np.array([0.0, 1.0]))
        except np.linalg.LinAlgError:
            return
        dx, dy = a + b * self.view.dx, b * self.view.dy
        norm = math.hypot(dx, dy) or 1.0
        length = self.wide * 0.05
        self.axes.annotate("", xy=(x + dx / norm * length, y + dy / norm * length), xytext=(x, y),
                           arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.2}, zorder=7)
        self.axes.text(x + dx / norm * length * 1.25, y + dy / norm * length * 1.25, "N", fontsize=8,
                       ha="center", va="center", color=INK, weight="bold", zorder=7)


def draw(reading: Mapping[str, Any], *, fmt: str = "svg", depth_km: Any = None, exaggeration: Any = None,
         layers: Any = None, title: str = "", language: str = "en") -> bytes:
    """The block diagram as SVG, PNG or PDF."""
    from matplotlib.patches import Rectangle
    from matplotlib.lines import Line2D

    from .climograph import figure_bytes, new_figure, plain

    if fmt not in FORMATS:
        raise ValueError(Text("A cutaway downloads as SVG, PNG or PDF"))
    options = clean_options(reading, depth_km=depth_km, exaggeration=exaggeration, layers=layers)
    width_in, height_in = 13.0, 9.0
    figure = new_figure(width_in, height_in)
    box = (0.06, 0.25, 0.9, 0.62)
    axes = figure.add_axes(box)
    axes.set_axis_off()
    picture = _Drawing(axes, reading, options, language)
    picture.top_face()
    picture.cut_face("side")
    picture.cut_face("front")
    if "geology" in options["layers"]:
        picture.layer_labels()
    if "wind" in options["layers"]:
        picture.rain_shadow()
    picture.depth_axis()
    frame = reading["frame"]
    view = picture.view
    right = frame["length_km"] + frame["width_km"] * view.dx
    _X, Y = picture.surface_screen
    ceiling = float(np.nanmax(Y)) + (float(picture.scale(picture.top_km)) - picture.drawn_base) * 0.04
    left = -picture.wide * 0.1
    data_w = right * 1.04 - left
    char_km = data_w / (width_in * box[2]) * 0.068  # about a 7 pt character
    if "labels" in options["layers"]:
        picture.named_callouts()
        roof = picture.place_callouts(ceiling, char_km)
    else:
        roof = ceiling
    floor = picture.drawn_base - picture.wide * 0.06
    picture.scale_bar(floor + picture.wide * 0.02)
    picture.north_arrow(left + picture.wide * 0.04, roof - picture.wide * 0.06)
    # The axes keep the drawing's true shape: the box's own aspect sets the
    # span that is not filled.
    data_h = roof - floor
    aspect = (height_in * box[3]) / (width_in * box[2])
    if data_h / data_w > aspect:
        grow = data_h / aspect - data_w
        axes.set_xlim(left - grow / 2.0, right * 1.04 + grow / 2.0)
        axes.set_ylim(floor, roof)
    else:
        grow = data_w * aspect - data_h
        axes.set_xlim(left, right * 1.04)
        axes.set_ylim(floor - grow / 2.0, roof + grow / 2.0)

    heading = title or say(Text("Cutaway block"), language)
    figure.text(0.06, 0.95, plain(heading), fontsize=14, color=INK, weight="bold")
    scale = picture.scale
    upper = f"{scale.exaggeration:,.3g}"
    if scale.deep < scale.exaggeration * 0.999 and picture.base < -picture.brink:
        exaggerated = Text("vertical exaggeration ×{upper} to {depth} km down, ×{lower} below",
                           upper=upper, depth=Figure(picture.brink, ",.0f"), lower=f"{scale.deep:,.3g}")
    else:
        exaggerated = Text("vertical exaggeration ×{upper}", upper=upper)
    line = Text("{length} km by {width} km · {exaggerated}", length=Figure(frame["length_km"], ",.0f"),
                width=Figure(frame["width_km"], ",.0f"), exaggerated=exaggerated)
    figure.text(0.06, 0.915, plain(say(line, language)), fontsize=8.5, color="#555555")

    # The key.
    entries = list(picture.key.values())
    figure.text(0.06, 0.205, plain(say(Text("Key"), language)), fontsize=8.5, color=INK, weight="bold")
    columns = 4
    for index, entry in enumerate(entries[:28]):
        x = 0.06 + (index % columns) * 0.225
        y = 0.175 - (index // columns) * 0.026
        if entry["kind"] == "patch":
            figure.add_artist(Rectangle((x, y), 0.016, 0.017, transform=figure.transFigure,
                                        facecolor=entry["colour"], alpha=entry.get("alpha", 1.0),
                                        hatch=entry.get("hatch"), edgecolor=entry.get("edge") or INK,
                                        linewidth=0.4))
        elif entry["kind"] == "marker":
            figure.add_artist(Line2D([x + 0.008], [y + 0.008], transform=figure.transFigure, marker="^",
                                     markersize=6, color=entry["colour"], markeredgecolor=INK,
                                     markeredgewidth=0.5, linestyle="none"))
        else:
            style = "--" if entry.get("style") in ("--",) else "-"
            figure.add_artist(Line2D([x, x + 0.016], [y + 0.008, y + 0.008], transform=figure.transFigure,
                                     color=entry["colour"], linewidth=1.3, linestyle=style))
            if entry["kind"] == "arrow":
                figure.add_artist(Line2D([x + 0.016], [y + 0.008], transform=figure.transFigure, marker=">",
                                         markersize=4, color=entry["colour"], linestyle="none"))
        figure.text(x + 0.021, y + 0.003, plain(entry["label"]), fontsize=7, color=INK)
    caveat = Text("The surface, water, ice, soil and surface rock are read from the saved world. How thick "
                  "each layer is, and everything below {depth} km, is schematic: a reading of the saved "
                  "plates, crust and volcanoes, not a survey.", depth=Figure(picture.brink, ",.0f"))
    figure.text(0.06, 0.02, plain(say(caveat, language)), fontsize=6.8, color="#555555", wrap=True)
    return figure_bytes(figure, fmt, dpi=160.0)
