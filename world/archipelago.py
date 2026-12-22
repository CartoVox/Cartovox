"""The Archipelago brush: a seeded family of islands along a painted stroke.

One record (``mode: "archipelago"``) keeps the whole family as one edit, so
Apply is one undo step.  The stroke is a path of latitude and longitude
points (or a painted polygon); the controls choose a count, size range,
spacing, how closely the islands follow the stroke, their origin look, the
shallow shelf between them and a seed.  Each generated island is an ordinary
``mode: "island"`` outline, applied through ``world.crisp_coasts`` exactly as
the single Island tool is, and the shelf pass only ever raises sea floor
towards a shallow depth -- never land.

The arithmetic is mirrored by ``web/sculpt-engine.js`` (``applyArchipelago``)
so the Sculptor's live preview and the rebuild agree cell for cell.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

MODE = "archipelago"
FOLLOWS = ("arc", "line", "cluster")
LOOKS = ("volcanic", "skerries", "atolls", "fragments")
LOOK_ALIASES = {
    "volcanic_arc": "volcanic", "volcanic-arc": "volcanic",
    "drowned": "skerries", "drowned_coast": "skerries", "skerry": "skerries",
    "atoll": "atolls", "coral": "atolls",
    "fragment": "fragments", "continental": "fragments",
}
LOOK_DEFAULTS = {
    "volcanic": {"count": 7, "min": 60.0, "max": 180.0, "shelf": 0.55},
    "skerries": {"count": 20, "min": 24.0, "max": 60.0, "shelf": 0.7},
    "atolls": {"count": 10, "min": 32.0, "max": 80.0, "shelf": 0.7},
    "fragments": {"count": 6, "min": 70.0, "max": 200.0, "shelf": 0.45},
}
MAX_COUNT = 80


def is_archipelago(operation: Any) -> bool:
    return isinstance(operation, Mapping) and str(operation.get("mode") or "") == MODE


def _number(raw: Any, name: str, low: float, high: float, default: float) -> float:
    try:
        value = float(default if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"The archipelago's {name} must be a number") from exc
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"The archipelago's {name} must be {low:g} to {high:g}")
    return value


def _points(operation: Mapping[str, Any], what: str = "path") -> List[Tuple[float, float]]:
    raw = operation.get("polygon") if operation.get("polygon") is not None else operation.get("path")
    if raw is None:
        raw = operation.get("points")
    if not isinstance(raw, list) or not raw:
        raise ValueError("An archipelago needs a stroke path or painted area")
    out = []
    for point in raw:
        try:
            lat, lon = float(point["lat"]), float(point["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("An archipelago point needs a latitude and longitude") from exc
        if not (math.isfinite(lat) and -90.0 <= lat <= 90.0
                and math.isfinite(lon) and -180.0 <= lon <= 180.0):
            raise ValueError("An archipelago point must lie at latitude -90 to 90 and longitude -180 to 180")
        out.append((lat, lon))
    return out


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """Normalise an archipelago record, or raise ValueError."""
    if not is_archipelago(operation):
        raise ValueError("Not an archipelago")
    look = str(operation.get("look") or operation.get("origin_look")
               or operation.get("origin") or "volcanic").strip().lower().replace(" ", "_")
    look = LOOK_ALIASES.get(look, look)
    if look not in LOOKS:
        raise ValueError("An archipelago's origin look is volcanic, skerries, atolls or fragments")
    defaults = LOOK_DEFAULTS[look]
    follow = str(operation.get("follow") or "arc").strip().lower()
    if follow not in FOLLOWS:
        raise ValueError("An archipelago follows the stroke as an arc, line or cluster")
    count_raw = operation.get("count")
    if count_raw is None:
        density = _number(operation.get("density"), "density", 0.0, 1.0, 0.5)
        count = max(1, int(round(4.0 + 12.0 * density)))
    else:
        try:
            count = int(round(float(count_raw)))
        except (TypeError, ValueError) as exc:
            raise ValueError("The archipelago's count must be a whole number") from exc
    if not 1 <= count <= MAX_COUNT:
        raise ValueError(f"An archipelago has 1 to {MAX_COUNT} islands")
    low = _number(operation.get("min_size_km", operation.get("size_min_km")),
                  "minimum island size", 4.0, 800.0, defaults["min"])
    high = _number(operation.get("max_size_km", operation.get("size_max_km")),
                   "maximum island size", 4.0, 800.0, defaults["max"])
    if high < low:
        raise ValueError("An archipelago's largest island cannot be smaller than its smallest")
    spacing = _number(operation.get("spacing"), "spacing", 0.1, 4.0, 1.0)
    shelf_amount = _number(operation.get("shelf_amount", operation.get("shelf")),
                           "shelf", 0.0, 1.0, defaults["shelf"])
    if operation.get("shelf_m") is not None:
        depth = _number(operation.get("shelf_m"), "shelf depth", 20.0, 1200.0, 240.0)
        shelf_depth = -depth
    else:
        shelf_depth = -(80.0 + 300.0 * (1.0 - shelf_amount)) if shelf_amount > 0 else 0.0
    seed_raw = operation.get("seed", 1)
    try:
        seed = int(seed_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("The archipelago's seed must be a whole number") from exc
    return {
        "points": _points(operation), "look": look, "follow": follow,
        "count": count, "min_size_km": low, "max_size_km": high,
        "spacing": spacing, "shelf_amount": shelf_amount, "shelf_m": shelf_depth,
        "seed": seed & 0xFFFFFFFF,
    }


def _hash(seed: int, i: int, k: int) -> float:
    """A 0..1 deterministic value; bit-identical to the JS archHash."""
    h = (int(seed) * 2246822519 + int(i) * 374761393 + int(k) * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = (h ^ (h >> 16)) & 0xFFFFFFFF
    return h / 4294967296.0


def _km(lat1: float, lon1: float, lat2: float, lon2: float, radius_km: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius_km * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def _destination(lat: float, lon: float, east: float, north: float,
                 radius_km: float) -> Tuple[float, float]:
    phi = math.radians(lat)
    distance = math.hypot(east, north) / radius_km
    azimuth = math.atan2(east, north)
    sin_lat = max(-1.0, min(1.0, math.sin(phi) * math.cos(distance)
                            + math.cos(phi) * math.sin(distance) * math.cos(azimuth)))
    out_lat = math.asin(sin_lat)
    out_lon = math.radians(lon) + math.atan2(
        math.sin(azimuth) * math.sin(distance) * math.cos(phi),
        math.cos(distance) - math.sin(phi) * sin_lat)
    return math.degrees(out_lat), ((math.degrees(out_lon) + 180.0) % 360.0) - 180.0


def _along(point_a, point_b, t: float):
    lat1, lon1 = point_a
    lat2, lon2 = point_b
    step = lon2 - lon1
    while step > 180.0:
        step -= 360.0
    while step < -180.0:
        step += 360.0
    lon = lon1 + step * t
    return lat1 + (lat2 - lat1) * t, ((lon + 180.0) % 360.0) - 180.0


def _path_sample(points: Sequence[Tuple[float, float]], t: float, radius_km: float):
    if len(points) == 1:
        return points[0]
    lengths = [_km(points[i][0], points[i][1], points[i + 1][0], points[i + 1][1], radius_km)
               for i in range(len(points) - 1)]
    total = sum(lengths)
    if total <= 1e-9:
        return _along(points[0], points[-1], t)
    aim = max(0.0, min(1.0, t)) * total
    for index, length in enumerate(lengths):
        if aim <= length or index == len(lengths) - 1:
            return _along(points[index], points[index + 1], aim / length if length > 1e-9 else 0.0)
        aim -= length
    return points[-1]


def _centroid(points: Sequence[Tuple[float, float]]) -> Tuple[float, float, float]:
    lat = sum(p[0] for p in points) / len(points)
    first = points[0][1]
    lons = []
    for _lat, lon in points:
        step = lon - first
        while step > 180.0:
            step -= 360.0
        while step < -180.0:
            step += 360.0
        lons.append(first + step)
    lon = sum(lons) / len(lons)
    lon = ((lon + 180.0) % 360.0) - 180.0
    reach = max((_km(p[0], p[1], lat, lon, 6371.0) for p in points), default=0.0)
    return lat, lon, reach


def group_of(operation: Mapping[str, Any]) -> Optional[str]:
    """The chain an archipelago's islands belong to: its ``group_id``, or for
    one drawn before chains were kept (15 December 2026) its own id. None
    when it has neither."""
    if operation.get("group_id"):
        return operation["group_id"]
    own = operation.get("id")
    return own if isinstance(own, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", own) else None


def generate(operation: Mapping[str, Any], radius_km: float = 6371.0,
             cell_km: float = 0.0) -> List[Dict[str, Any]]:
    """The deterministic island records an archipelago record produces.
    ``cell_km`` keeps an atoll's lagoon at least one world cell across on a
    coarse grid, so its ring is visible instead of vanishing between cells."""
    params = validate(operation)
    points = params["points"]
    look, follow = params["look"], params["follow"]
    count, spacing = params["count"], params["spacing"]
    low, high = params["min_size_km"], params["max_size_km"]
    seed = params["seed"]
    # The centroid radius uses the map's own planet radius for consistency
    # with the shelf and destination arithmetic.
    lat_c, lon_c, _ = _centroid(points)
    cluster_reach = max((_km(p[0], p[1], lat_c, lon_c, radius_km) for p in points), default=0.0)
    if len(points) == 1:
        cluster_reach = max(low, high) * 2.0
    islands = []
    for index in range(count):
        r1, r2, r3, r4, r5 = (_hash(seed, index, k) for k in range(1, 6))
        size = low + (high - low) * r1
        radius = max(4.0, size / 2.0)
        if cell_km > 0.0:
            # Keep even the small islands wide enough to meet a coarse world's
            # cells; otherwise a family could vanish between them. Atolls use
            # a wider ring below so their lagoon stays visible too.
            radius = max(radius, 0.8 * min(cell_km, radius_km / 8.0))
        if follow == "cluster":
            angle = 2.0 * math.pi * (index + r2) / count
            reach = min(1.0, 0.35 + 0.65 * r3) * cluster_reach * spacing
            lat, lon = _destination(lat_c, lon_c, math.cos(angle) * reach, math.sin(angle) * reach, radius_km)
        else:
            t = (index + 0.5 + (r2 - 0.5) * min(0.35, 0.18 * spacing)) / count
            if follow == "line" and len(points) > 1:
                lat, lon = _along(points[0], points[-1], t)
            else:
                lat, lon = _path_sample(points, t, radius_km)
        record: Dict[str, Any] = {
            "mode": "island", "crisp": True, "lat": lat, "lon": lon,
            "radius_km": radius, "detail_seed": int(seed + index * 17),
        }
        if look == "volcanic":
            record.update(shape="round", delta_m=1200.0 + 1800.0 * r3,
                          aspect=1.15 + 0.9 * r4, bearing_deg=360.0 * r5,
                          irregularity=0.35 + 0.35 * r4)
        elif look == "skerries":
            record.update(shape="round", delta_m=80.0 + 200.0 * r3,
                          aspect=1.0 + 0.8 * r4, bearing_deg=360.0 * r5,
                          irregularity=0.5 + 0.35 * r4)
        elif look == "atolls":
            # On a coarse world, scale the ring up until its lagoon spans at
            # least a cell and the ring itself is a visible band of land.
            ring_radius = radius
            if cell_km > 0.0:
                ring_radius = max(ring_radius, 2.5 * min(cell_km, radius_km / 8.0))
            record["radius_km"] = ring_radius
            record.update(shape="ring", delta_m=40.0 + 80.0 * r3,
                          aspect=1.0 + 0.5 * r4, bearing_deg=360.0 * r5,
                          irregularity=0.2 + 0.25 * r4,
                          inner_share=0.45 + 0.2 * r5)
        else:  # continental fragments: fewer, larger, blocky outlines
            corners = []
            sides = 6 + (index % 3)
            for side in range(sides):
                angle = 2.0 * math.pi * (side + 0.15 * (r2 - 0.5)) / sides
                reach = radius * (0.72 + 0.48 * _hash(seed, index * 13 + side, 9))
                east, north = math.cos(angle) * reach, math.sin(angle) * reach
                corners.append(_destination(lat, lon, east, north, radius_km))
            record.update(shape="polygon", delta_m=280.0 + 420.0 * r3,
                          polygon=[{"lat": a, "lon": b} for a, b in corners])
        if operation.get("group_id"):
            record["detail_seed"] &= 0xFFFFFFFF
            record.update(group_id=operation["group_id"], member_id=f"{operation['group_id']}:{index+1}")
        islands.append(record)
    return islands


def footprint(grid, operation: Mapping[str, Any], elevation: Optional[np.ndarray] = None) -> np.ndarray:
    """Exactly the cells ``apply`` touches: island interiors plus the sea
    floor its shelf pass raises. ``elevation`` is the saved ground, when
    known; without it every shelf-reachable cell is included."""
    from .crisp_coasts import island_mask
    params = validate(operation)
    cell_km = math.pi * grid.radius_km / grid.h
    islands = generate(operation, grid.radius_km, cell_km=cell_km)
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    for island in islands:
        mask |= island_mask(grid, island)
    # The outlined Island path shelves every sea cell touching an island
    # (crisp_coasts._grown); include those before the geometric shelf pass.
    from .crisp_coasts import _grown
    mask |= _grown(mask)
    if params["shelf_m"] < 0.0:
        lat = np.asarray(grid.lat_deg, dtype=np.float64)[:, None]
        lon = np.asarray(grid.lon_deg, dtype=np.float64)[None, :]
        for island in islands:
            reach = (float(island["radius_km"]) * (1.25 + params["shelf_amount"])
                     * (1.0 + 0.18 * params["spacing"]))
            clat, clon = float(island["lat"]), float(island["lon"])
            p1, p2 = np.radians(lat), math.radians(clat)
            dp = p2 - p1
            dl = np.radians(lon - clon)
            a = np.sin(dp / 2.0) ** 2 + np.cos(p1) * math.cos(p2) * np.sin(dl / 2.0) ** 2
            distance = 2.0 * grid.radius_km * np.arcsin(np.sqrt(np.minimum(1.0, np.maximum(0.0, a))))
            touches = distance <= reach
            if elevation is not None:
                touches &= np.asarray(elevation) <= 0.0
            mask |= touches
    return mask


def apply(grid, out: np.ndarray, operation: Mapping[str, Any], *, family=None) -> None:
    """Apply one archipelago record in place through the ordinary Island path."""
    from .crisp_coasts import apply as apply_island
    params = validate(operation)
    cell_km = math.pi * grid.radius_km / grid.h
    islands = generate(operation, grid.radius_km, cell_km=cell_km)
    if family is not None:
        group = group_of(operation)
        if group is None or (not operation.get("group_id") and f"{group}:1" in family.names):
            family = None
        else:
            first = family.register(group, len(islands))
    for index, island in enumerate(islands):
        water = out <= 0 if family is not None else None
        inside = apply_island(grid, out, island)
        if water is not None:
            family.tags[inside & water & (out > 0)] = first + index
    shelf_m = params["shelf_m"]
    if shelf_m >= 0.0:
        return
    amount = params["shelf_amount"]
    lat = np.asarray(grid.lat_deg, dtype=np.float64)[:, None]
    lon = np.asarray(grid.lon_deg, dtype=np.float64)[None, :]
    for island in islands:
        reach = float(island["radius_km"]) * (1.25 + 1.0 * amount) * (
            1.0 + 0.18 * params["spacing"])
        clat, clon = float(island["lat"]), float(island["lon"])
        p1, p2 = np.radians(lat), math.radians(clat)
        dp = p2 - p1
        dl = np.radians(lon - clon)
        a = np.sin(dp / 2.0) ** 2 + np.cos(p1) * math.cos(p2) * np.sin(dl / 2.0) ** 2
        distance = 2.0 * grid.radius_km * np.arcsin(np.sqrt(np.minimum(1.0, np.maximum(0.0, a))))
        mask = (distance <= reach) & (out <= 0.0)
        out[mask] = np.maximum(out[mask], shelf_m)
