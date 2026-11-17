"""What a watchtower sees, and whether a chain of beacons can see each other.

A viewshed is read from the saved ground (``world_data.npz``) around one
point: an eye at the ground's height plus a tower's, looking out along a fan
of bearings over the planet's own curve. A cell is seen when nothing nearer
on its bearing stands above the line from the eye to it. Light bends a little
over a curved world; refraction is off unless the author asks for the usual
surveyor's coefficient (0.13), which flattens the curve by that share.

The sea and lakes count at their surface: a tower on the coast looks across
the water, not down to the sea floor.

A beacon chain is a list of towers. Each link is a single sight line between
two of them, with both towers' heights; a blocked link names where it is
blocked and suggests a relay: a site near the line, on the highest ground the
search finds, that sees both ends.

Everything is read; nothing is saved into the world.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from .terrain_profile import arc_km, bilinear, clean_points, great_circle, saved_fields
from .ui_text import Figure, Text

MAX_TOWER_M = 2000.0
MAX_REACH_KM = 1500.0
REFRACTION = 0.13
BEARINGS = 360
MAX_BEACONS = 40


def clean_height(value: Any, name: str = "tower") -> float:
    if value in (None, ""):
        return 30.0
    try:
        height = float(value)
    except (TypeError, ValueError):
        raise ValueError(Text("The tower height must be a number of metres")) from None
    if not math.isfinite(height) or height < 0.0 or height > MAX_TOWER_M:
        raise ValueError(Text("The tower height must be between 0 and {most} metres",
                              most=Figure(MAX_TOWER_M, ",.0f")))
    return height


def _surface(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """The height an eye stands on or a sight line meets: the ground, or
    the water over it."""
    ground = fields["elevation"].astype(np.float64)
    land = fields["land"].astype(bool)
    surface = np.where(land, np.maximum(ground, 0.0), 0.0)
    if "lake" in fields and "lake_depth_m" in fields:
        lake = fields["lake"].astype(bool) & land
        surface = np.where(lake, ground + np.maximum(fields["lake_depth_m"], 0.0), surface)
    return surface


def _effective_radius(radius_km: float, refraction: bool) -> float:
    return radius_km / (1.0 - REFRACTION) if refraction else radius_km


def _destination(lat: float, lon: float, bearings: np.ndarray, distances: np.ndarray,
                 radius_km: float) -> tuple:
    """Points ``distances`` km out on each of ``bearings`` (radians)."""
    la, lo = math.radians(lat), math.radians(lon)
    angle = distances[None, :] / radius_km
    theta = bearings[:, None]
    sin_lat = math.sin(la) * np.cos(angle) + math.cos(la) * np.sin(angle) * np.cos(theta)
    lat2 = np.arcsin(np.clip(sin_lat, -1.0, 1.0))
    lon2 = lo + np.arctan2(np.sin(theta) * np.sin(angle) * math.cos(la),
                           np.cos(angle) - math.sin(la) * sin_lat)
    return np.degrees(lat2), ((np.degrees(lon2) + 180.0) % 360.0) - 180.0


def horizon_km(eye_m: float, radius_km: float, target_m: float = 0.0) -> float:
    """How far apart two heights above a smooth sphere first see each other."""
    eye, target = max(eye_m, 0.0) / 1000.0, max(target_m, 0.0) / 1000.0
    return math.sqrt(2.0 * radius_km * eye + eye * eye) + math.sqrt(2.0 * radius_km * target + target * target)


def _asked_reach(reach_km: Any) -> float | None:
    if reach_km in (None, ""):
        return None
    try:
        asked = float(reach_km)
    except (TypeError, ValueError):
        raise ValueError(Text("The reach must be a number of kilometres")) from None
    if not math.isfinite(asked) or asked <= 0.0:
        raise ValueError(Text("The reach must be a number of kilometres"))
    return asked


def disc_viewshed(world_dir: str, lat: float, lon: float, tower: float,
                  reach_km: Any = None) -> Dict[str, Any] | None:
    """What a tower sees on a disc world, read on the disc's own map: a disc
    is flat, so nothing falls away below the eye with distance and only the
    ground nearer on a bearing hides what lies beyond it, out to the reach
    asked (or :data:`MAX_REACH_KM`, or across the disc). Wedges and the eye
    are in the hidden globe's degrees, as the map draws them. None for a
    world that is not a disc or a disc not yet built."""
    from .disc_worlds import disc_of, plane_km
    from .region_worlds import inverse_laea
    from .terrain_profile import disc_ground, plane_bilinear, plane_index
    disc = disc_of(world_dir)
    if disc is None:
        return None
    plane = disc_ground(world_dir)
    if plane is None:
        return None
    surface = _surface(plane["fields"])
    x0, y0 = plane_km(disc, lat, lon)
    x0, y0 = float(x0), float(y0)
    rows, cols = plane_index(plane, np.array([x0]), np.array([y0]))
    eye = float(plane_bilinear(surface, rows, cols)[0]) + tower
    furthest = min(MAX_REACH_KM, 2.0 * float(disc["rim_km"]))
    asked = _asked_reach(reach_km)
    if asked is not None:
        furthest = min(furthest, asked)
    cell_km = float(plane["cell_km"])
    step = min(max(cell_km / 2.0, furthest / 600.0), furthest / 16.0)
    distances = np.arange(step, furthest + step * 0.5, step)
    bearings = np.linspace(0.0, 2.0 * math.pi, BEARINGS, endpoint=False)
    # Bearings clockwise from the top of the map, as the disc reads them.
    px = x0 + np.sin(bearings)[:, None] * distances[None, :]
    py = y0 + np.cos(bearings)[:, None] * distances[None, :]
    rows, cols = plane_index(plane, px, py)
    heights = plane_bilinear(surface, rows, cols)
    # Past the rim is the Edge: nothing there to see.
    heights = np.where(np.hypot(px, py) > float(disc["rim_km"]), -np.inf, heights)
    slope = (heights - eye) / (distances[None, :] * 1000.0)
    before = np.maximum.accumulate(np.concatenate(
        [np.full((BEARINGS, 1), -np.inf), slope[:, :-1]], axis=1), axis=1)
    seen = (slope >= before) & np.isfinite(heights)
    radius = float(disc["globe_radius_km"])

    def corner(theta, distance):
        la, lo = inverse_laea(90.0, 0.0, x0 + math.sin(theta) * distance,
                              y0 + math.cos(theta) * distance, radius)
        return [round(float(la), 4), round(float(lo), 4)]

    half = math.pi / BEARINGS
    wedges: List[List[List[float]]] = []
    area = 0.0
    edges = np.concatenate([[0.0], (distances[:-1] + distances[1:]) / 2.0, [distances[-1]]])
    for index, theta in enumerate(bearings):
        row = seen[index]
        start = None
        for at in range(row.size + 1):
            visible = at < row.size and row[at]
            if visible and start is None:
                start = at
            elif not visible and start is not None:
                near, far = float(edges[start]), float(edges[at])
                wedges.append([corner(theta - half, near), corner(theta - half, far),
                               corner(theta + half, far), corner(theta + half, near)])
                # A wedge of a flat disc's circle: exact.
                area += (far * far - near * near) * half
                start = None
    farthest = float(np.max(np.where(seen, distances[None, :], 0.0)))
    from .disc_worlds import hub_reading
    return {
        "lat": round(lat, 5), "lon": round(lon, 5),
        "tower_m": tower, "eye_m": round(eye, 1),
        "refraction": 0.0, "flat": True,
        "reach_km": round(furthest, 1),
        "sea_horizon_km": None,
        "farthest_seen_km": round(farthest, 1),
        "area_km2": round(area, 0),
        "cell_km": round(cell_km, 2),
        "hub": hub_reading(x0, y0),
        "wedges": wedges,
    }


def viewshed(world_dir: str, lat: Any, lon: Any, *, height_m: Any = None,
             reach_km: Any = None, refraction: bool = False) -> Dict[str, Any]:
    """The ground seen from a tower at (lat, lon): as wedges of a fan of
    bearings in latitude and longitude, with its area and reach. On a disc
    world it is read on the disc's own map, flat (:func:`disc_viewshed`)."""
    # Read as a route of one leg, so a point is checked as any route is.
    lat, lon = clean_points([(lat, lon), (lat, lon)])[0]
    tower = clean_height(height_m)
    flat = disc_viewshed(world_dir, lat, lon, tower, reach_km)
    if flat is not None:
        return flat
    saved = saved_fields(world_dir)
    fields, shape, radius = saved["fields"], saved["shape"], saved["radius_km"]
    surface = _surface(fields)
    eye = float(bilinear(surface, np.array([lat]), np.array([lon]))[0]) + tower
    curve = _effective_radius(radius, refraction)
    # No ground on this world stands higher than its highest cell, so
    # nothing past the horizon of the eye and that cell can be seen.
    furthest = horizon_km(eye, curve, float(surface.max()))
    asked = _asked_reach(reach_km)
    if asked is not None:
        furthest = min(furthest, asked)
    furthest = min(furthest, MAX_REACH_KM, math.pi * radius * 0.5)
    cell_km = math.pi * radius / shape[0]
    # Two samples a cell, but never fewer than sixteen out to the reach: a
    # low tower's horizon can fall inside a coarse world's first cell.
    step = min(max(cell_km / 2.0, furthest / 600.0), furthest / 16.0)
    distances = np.arange(step, furthest + step * 0.5, step)
    bearings = np.linspace(0.0, 2.0 * math.pi, BEARINGS, endpoint=False)
    lats, lons = _destination(lat, lon, bearings, distances, radius)
    heights = bilinear(surface, lats.ravel(), lons.ravel()).reshape(lats.shape)
    # The fall of the curve below the eye's horizontal, in metres.
    drop = (distances * distances / (2.0 * curve)) * 1000.0
    slope = (heights - drop[None, :] - eye) / (distances[None, :] * 1000.0)
    before = np.maximum.accumulate(np.concatenate(
        [np.full((BEARINGS, 1), -np.inf), slope[:, :-1]], axis=1), axis=1)
    seen = slope >= before

    half = math.pi / BEARINGS
    wedges: List[List[List[float]]] = []
    area = 0.0
    edges = np.concatenate([[0.0], (distances[:-1] + distances[1:]) / 2.0, [distances[-1]]])
    for index, theta in enumerate(bearings):
        row = seen[index]
        start = None
        for at in range(row.size + 1):
            visible = at < row.size and row[at]
            if visible and start is None:
                start = at
            elif not visible and start is not None:
                near, far = float(edges[start]), float(edges[at])
                corners = np.array([theta - half, theta + half])
                inner_lat, inner_lon = _destination(lat, lon, corners, np.array([near]), radius)
                outer_lat, outer_lon = _destination(lat, lon, corners, np.array([far]), radius)
                wedges.append([[round(float(inner_lat[0, 0]), 4), round(float(inner_lon[0, 0]), 4)],
                               [round(float(outer_lat[0, 0]), 4), round(float(outer_lon[0, 0]), 4)],
                               [round(float(outer_lat[1, 0]), 4), round(float(outer_lon[1, 0]), 4)],
                               [round(float(inner_lat[1, 0]), 4), round(float(inner_lon[1, 0]), 4)]])
                # A wedge of a disc on a sphere, close enough for a report.
                area += (far * far - near * near) * half
                start = None
    farthest = float(np.max(np.where(seen, distances[None, :], 0.0)))
    return {
        "lat": round(lat, 5), "lon": round(lon, 5),
        "tower_m": tower, "eye_m": round(eye, 1),
        "refraction": REFRACTION if refraction else 0.0,
        "reach_km": round(furthest, 1),
        "sea_horizon_km": round(horizon_km(eye, curve), 1),
        "farthest_seen_km": round(farthest, 1),
        "area_km2": round(area, 0),
        "cell_km": round(cell_km, 2),
        "wedges": wedges,
    }


def _sight(surface: np.ndarray, a: tuple, b: tuple, eye_a: float, eye_b: float,
           radius_km: float, curve_km: float, cell_km: float) -> Dict[str, Any]:
    """The clearance of the straight sight line between two eyes."""
    length = arc_km(a, b, radius_km)
    count = int(min(4000, max(3, math.ceil(length / max(cell_km / 2.0, 1e-6)) + 1)))
    fractions = np.linspace(0.0, 1.0, count)
    points = great_circle(a, b, fractions)
    ground = bilinear(surface, points[:, 0], points[:, 1])
    along = fractions * length
    # The earth's bulge above the chord between the ends.
    bulge = along * (length - along) / (2.0 * curve_km) * 1000.0
    line = eye_a + (eye_b - eye_a) * fractions
    clearance = line - (ground + bulge)
    inner = clearance[1:-1] if clearance.size > 2 else clearance
    worst = int(np.argmin(inner)) + (1 if clearance.size > 2 else 0)
    return {"length_km": length, "clearance_m": float(clearance[worst]),
            "worst": {"km": round(float(along[worst]), 2), "lat": round(float(points[worst, 0]), 4),
                      "lon": round(float(points[worst, 1]), 4),
                      "ground_m": round(float(ground[worst]), 1)}}


def _relay(surface, a, b, eye_a, eye_b, tower, radius, curve, cell_km) -> Dict[str, Any] | None:
    """A site near the line that sees both ends from a tower of the same
    height, on the highest ground among those that do."""
    length = arc_km(a, b, radius)
    along = great_circle(a, b, np.linspace(0.15, 0.85, 9))
    best = None
    for lat, lon in along:
        # Bearing of the line here, for offsets across it.
        ahead = great_circle((lat, lon), b, np.array([0.01]))[0]
        heading = math.atan2(math.radians(ahead[1] - lon) * math.cos(math.radians(lat)),
                             math.radians(ahead[0] - lat))
        offsets = np.linspace(-length / 3.0, length / 3.0, 13)
        side = np.array([heading + math.pi / 2.0])
        for offset in offsets:
            if abs(offset) < 1e-9:
                site_lat, site_lon = lat, lon
            else:
                bearing = side if offset > 0 else side + math.pi
                dl, dn = _destination(lat, lon, bearing, np.array([abs(offset)]), radius)
                site_lat, site_lon = float(dl[0, 0]), float(dn[0, 0])
            ground = float(bilinear(surface, np.array([site_lat]), np.array([site_lon]))[0])
            eye = ground + tower
            first = _sight(surface, a, (site_lat, site_lon), eye_a, eye, radius, curve, cell_km)
            second = _sight(surface, (site_lat, site_lon), b, eye, eye_b, radius, curve, cell_km)
            margin = min(first["clearance_m"], second["clearance_m"])
            if margin < 0.0:
                continue
            score = (ground, margin)
            if best is None or score > best[0]:
                best = (score, {"lat": round(site_lat, 4), "lon": round(site_lon, 4),
                                "ground_m": round(ground, 1), "clearance_m": round(margin, 1)})
    return best[1] if best else None


def beacon_chain(world_dir: str, raw_points: Any, *, height_m: Any = None,
                 refraction: bool = False) -> Dict[str, Any]:
    """Whether each tower in a chain sees the next one, and where not."""
    points = clean_points(raw_points)
    if len(points) > MAX_BEACONS:
        raise ValueError(Text("A beacon chain takes at most {count} towers", count=MAX_BEACONS))
    tower = clean_height(height_m)
    saved = saved_fields(world_dir)
    fields, shape, radius = saved["fields"], saved["shape"], saved["radius_km"]
    surface = _surface(fields)
    curve = _effective_radius(radius, refraction)
    cell_km = math.pi * radius / shape[0]
    lat = np.array([point[0] for point in points])
    lon = np.array([point[1] for point in points])
    eyes = bilinear(surface, lat, lon) + tower
    links = []
    for index, (a, b) in enumerate(zip(points, points[1:])):
        sight = _sight(surface, a, b, float(eyes[index]), float(eyes[index + 1]), radius, curve, cell_km)
        link = {"from": index, "to": index + 1,
                "length_km": round(sight["length_km"], 1),
                "clearance_m": round(sight["clearance_m"], 1),
                "seen": sight["clearance_m"] >= 0.0}
        if not link["seen"]:
            link["blocked_at"] = sight["worst"]
            link["relay"] = _relay(surface, a, b, float(eyes[index]), float(eyes[index + 1]),
                                   tower, radius, curve, cell_km)
        links.append(link)
    return {
        "tower_m": tower,
        "refraction": REFRACTION if refraction else 0.0,
        "towers": [{"lat": round(a, 5), "lon": round(b, 5), "eye_m": round(float(eyes[i]), 1)}
                   for i, (a, b) in enumerate(points)],
        "links": links,
        "seen": sum(1 for link in links if link["seen"]),
        "blocked": sum(1 for link in links if not link["seen"]),
    }
