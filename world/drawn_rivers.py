"""Hand-drawn rivers, labels, realms, cities, roads and cover from the canvas.

The canvas carves a descending valley along every river the author draws, so
the hydrology solver has a lowest path to follow. It does not force the
river: water still goes where the solved surface sends it. This module keeps
the author's lines and names beside the world, and after the run says plainly
how much of each drawn river the simulation actually followed.

Labels are never read by the simulation. They return as an overlay on the
finished map, marked as author canon, so a name written on the canvas is
visible where it was written without pretending the world generated it.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np

#: Label kinds the canvas offers, with their display names.
LABEL_KINDS = {
    "place": "Place",
    "region": "Region or realm",
    "water": "Sea or lake",
    "range": "Mountains",
    "river": "River",
    "landmark": "Landmark",
}

#: Ground cover the canvas can paint; ids match `map_reading.CLASSES`, which
#: is what lets the climate steer read a painted forest as a forest.
COVER_CLASSES = ("forest", "grassland", "desert", "wetland", "tundra", "ice")
CITY_KINDS = {"capital": "Capital", "town": "Town"}
MAX_REALMS = 24
MAX_REALM_POINTS = 400
MAX_CITIES = 160
MAX_ROADS = 64
MAX_ROAD_POINTS = 500
#: A drawn realm counts as honoured when this share of its ground belongs to
#: the realm of that name in the solved world.
REALM_COVERAGE_SHARE = 0.5

MAX_RIVERS = 64
MAX_RIVER_POINTS = 500
MAX_LABELS = 200
MAX_LABEL_CHARS = 80

#: A drawn river counts as followed when this share of its cells lies on or
#: beside a simulated channel or lake.
FOLLOWED_SHARE = 0.6


def _coordinate(point: Any) -> tuple[float, float] | None:
    """`(lon, lat)` from a pair, wrapped and clamped; None when unusable."""
    try:
        lon = float(point[0])
        lat = float(point[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    lon = ((lon + 180.0) % 360.0) - 180.0
    lat = max(-90.0, min(90.0, lat))
    return round(lon, 4), round(lat, 4)


def _decimate(points: List[Any], limit: int) -> List[Any]:
    if len(points) <= limit:
        return points
    step = (len(points) - 1) / (limit - 1)
    return [points[round(index * step)] for index in range(limit)]


def normalise_rivers(raw: Any) -> List[Dict[str, Any]]:
    """Bounded, finite `{"points": [[lon, lat], ...]}` rows, source first."""
    rivers: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return rivers
    for river in raw:
        if not isinstance(river, Mapping):
            continue
        source = river.get("points")
        if not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in source) if point]
        if len(points) < 2:
            continue
        rivers.append({"points": _decimate(points, MAX_RIVER_POINTS)})
        if len(rivers) >= MAX_RIVERS:
            break
    return rivers


def normalise_labels(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"text", "kind", "lon", "lat"}` rows; empty names are dropped."""
    labels: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return labels
    for label in raw:
        if not isinstance(label, Mapping):
            continue
        text = str(label.get("text") or "").strip()[:MAX_LABEL_CHARS]
        coordinate = _coordinate((label.get("lon"), label.get("lat")))
        if not text or coordinate is None:
            continue
        kind = str(label.get("kind") or "place")
        labels.append({
            "text": text,
            "kind": kind if kind in LABEL_KINDS else "place",
            "lon": coordinate[0],
            "lat": coordinate[1],
        })
        if len(labels) >= MAX_LABELS:
            break
    return labels


def river_cells(points: Sequence[Sequence[float]], width: int,
                height: int) -> List[tuple[int, int]]:
    """Grid cells under a longitude/latitude polyline, in drawing order.

    Segments take the shorter way round the longitude seam, and each is
    sampled at least twice per cell so a steep diagonal cannot skip one.
    """
    def to_cell(lon: float, lat: float) -> tuple[float, float]:
        return ((lon + 180.0) / 360.0 * width,
                (90.0 - lat) / 180.0 * height)

    cells: List[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for start, end in zip(points, points[1:]):
        ax, ay = to_cell(float(start[0]), float(start[1]))
        bx, by = to_cell(float(end[0]), float(end[1]))
        if bx - ax > width / 2:
            bx -= width
        elif ax - bx > width / 2:
            bx += width
        steps = max(1, int(math.ceil(max(abs(bx - ax), abs(by - ay)) * 2)))
        for index in range(steps + 1):
            t = index / steps
            column = int(math.floor(ax + (bx - ax) * t)) % width
            row = min(height - 1, max(0, int(math.floor(ay + (by - ay) * t))))
            cell = (row, column)
            if cell not in seen:
                seen.add(cell)
                cells.append(cell)
    return cells


def _near_channel(channel: np.ndarray) -> np.ndarray:
    """Channel cells dilated by one cell, wrapping east-west only."""
    near = channel.copy()
    for column_shift in (-1, 0, 1):
        shifted = np.roll(channel, column_shift, axis=1)
        near |= shifted
        down = np.roll(shifted, 1, axis=0)
        down[0, :] = False
        up = np.roll(shifted, -1, axis=0)
        up[-1, :] = False
        near |= down
        near |= up
    return near


def evaluate(rivers: Sequence[Mapping[str, Any]],
             channel: np.ndarray) -> Dict[str, Any]:
    """How much of each drawn river lies on or beside a simulated channel."""
    channel = np.asarray(channel, dtype=bool)
    height, width = channel.shape
    near = _near_channel(channel)
    rows = []
    total_cells = 0
    followed_cells = 0
    for index, river in enumerate(rivers, 1):
        cells = river_cells(river.get("points") or [], width, height)
        followed = sum(1 for row, column in cells if near[row, column])
        share = followed / len(cells) if cells else 0.0
        rows.append({
            "index": index,
            "cells": len(cells),
            "followed_cells": followed,
            "followed_share": round(share, 4),
            "followed": share >= FOLLOWED_SHARE,
        })
        total_cells += len(cells)
        followed_cells += followed
    return {
        "count": len(rows),
        "followed_count": sum(1 for row in rows if row["followed"]),
        "followed_share": (round(followed_cells / total_cells, 4)
                           if total_cells else 0.0),
        "threshold": FOLLOWED_SHARE,
        "rivers": rows,
        "note": ("A drawn river was carved into the imported surface as a "
                 "descending valley. The hydrology solver routed water over "
                 "the solved terrain; these shares say how much of each "
                 "drawn line it actually followed. Nothing was forced."),
    }


def evaluate_from_recipe(world_dir: str, hydrology: Any) -> Dict[str, Any] | None:
    """Evaluate the rivers recorded in the world's import recipe, if any."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return None
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    rivers = normalise_rivers(drawn.get("rivers")) if isinstance(drawn, Mapping) else []
    if not rivers:
        return None
    is_river = getattr(hydrology, "is_river", None)
    if is_river is None:
        return None
    channel = np.asarray(is_river, dtype=bool)
    lake = getattr(hydrology, "lake", None)
    if lake is not None and np.shape(lake) == channel.shape:
        channel = channel | np.asarray(lake, dtype=bool)
    return evaluate(rivers, channel)


# ---------------------------------------------------------------------------
# Realms, cities, roads
# ---------------------------------------------------------------------------

def _colour(value: Any, fallback: str = "#e4b85f") -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text[0] == "#":
        try:
            int(text[1:], 16)
            return text.lower()
        except ValueError:
            pass
    return fallback


def normalise_realms(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"name", "colour", "points": [[lon, lat], ...]}` borders."""
    realms: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return realms
    seen = set()
    for realm in raw:
        if not isinstance(realm, Mapping):
            continue
        name = str(realm.get("name") or "").strip()[:MAX_LABEL_CHARS]
        source = realm.get("points")
        if not name or not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in source) if point]
        if len(points) < 3 or name.lower() in seen:
            continue
        seen.add(name.lower())
        realms.append({"name": name, "colour": _colour(realm.get("colour")),
                       "points": _decimate(points, MAX_REALM_POINTS)})
        if len(realms) >= MAX_REALMS:
            break
    return realms


def normalise_cities(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"name", "kind", "realm", "lon", "lat"}` settlements."""
    cities: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return cities
    for city in raw:
        if not isinstance(city, Mapping):
            continue
        name = str(city.get("name") or "").strip()[:MAX_LABEL_CHARS]
        coordinate = _coordinate((city.get("lon"), city.get("lat")))
        if not name or coordinate is None:
            continue
        kind = str(city.get("kind") or "town")
        cities.append({
            "name": name,
            "kind": kind if kind in CITY_KINDS else "town",
            "realm": str(city.get("realm") or "").strip()[:MAX_LABEL_CHARS],
            "lon": coordinate[0],
            "lat": coordinate[1],
        })
        if len(cities) >= MAX_CITIES:
            break
    return cities


def normalise_roads(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"points": [[lon, lat], ...]}` roads, drawn as author canon."""
    roads: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return roads
    for road in raw:
        if not isinstance(road, Mapping):
            continue
        source = road.get("points")
        if not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in source) if point]
        if len(points) < 2:
            continue
        roads.append({"points": _decimate(points, MAX_ROAD_POINTS)})
        if len(roads) >= MAX_ROADS:
            break
    return roads


def _unwrap(points: Sequence[Sequence[float]]) -> List[List[float]]:
    """Longitudes made continuous from the first vertex, so a border that
    crosses the seam is one polygon rather than two halves."""
    out: List[List[float]] = []
    previous = None
    for lon, lat in points:
        lon = float(lon)
        if previous is not None:
            while lon - previous > 180.0:
                lon -= 360.0
            while lon - previous < -180.0:
                lon += 360.0
        out.append([lon, float(lat)])
        previous = lon
    return out


def polygon_mask(points: Sequence[Sequence[float]], width: int,
                 height: int) -> np.ndarray:
    """Grid cells inside a longitude/latitude polygon, wrapped in longitude."""
    mask = np.zeros((height, width), dtype=bool)
    ring = _unwrap(points)
    if len(ring) < 3:
        return mask
    xs = np.array([(lon + 180.0) / 360.0 * width for lon, _lat in ring])
    ys = np.array([(90.0 - lat) / 180.0 * height for _lon, lat in ring])
    rows = np.arange(height) + 0.5
    for row_index, y in enumerate(rows):
        crossings = []
        for index in range(len(ring)):
            x0, y0 = xs[index], ys[index]
            x1, y1 = xs[(index + 1) % len(ring)], ys[(index + 1) % len(ring)]
            if (y0 > y) == (y1 > y):
                continue
            crossings.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        crossings.sort()
        for start, end in zip(crossings[0::2], crossings[1::2]):
            first = int(math.floor(start + 0.5))
            last = int(math.floor(end - 0.5))
            for column in range(first, last + 1):
                mask[row_index, column % width] = True
    return mask


def polygon_centroid(points: Sequence[Sequence[float]]) -> tuple[float, float]:
    """The mean vertex, with longitude wrapped back into range."""
    ring = _unwrap(points)
    lon = sum(p[0] for p in ring) / len(ring)
    lat = sum(p[1] for p in ring) / len(ring)
    lon = ((lon + 180.0) % 360.0) - 180.0
    return lon, max(-89.5, min(89.5, lat))


def polygon_area_km2(points: Sequence[Sequence[float]],
                     radius_km: float = 6371.0) -> float:
    from .annotations import area_km2
    return area_km2(_unwrap(points), radius_km)


def evaluate_realms(realms: Sequence[Mapping[str, Any]], realm_grid: np.ndarray,
                    realm_names: Mapping[str, Any]) -> Dict[str, Any]:
    """How much of each drawn border the solved realm of that name holds."""
    owners = np.asarray(realm_grid)
    height, width = owners.shape
    by_name: Dict[str, int] = {}
    index_to_name: Dict[int, str] = {}
    for key, name in (realm_names or {}).items():
        key = str(key)
        if key.startswith("C") and key[1:].isdigit():
            by_name[str(name).strip().lower()] = int(key[1:]) - 1
            index_to_name[int(key[1:]) - 1] = str(name).strip()
    rows = []
    for position, realm in enumerate(realms, 1):
        mask = polygon_mask(realm.get("points") or [], width, height)
        cells = int(mask.sum())
        owner = by_name.get(str(realm.get("name") or "").strip().lower())
        inside = owners[mask] if cells else owners[:0]
        land_cells = int((inside >= 0).sum())
        held = int((inside == owner).sum()) if owner is not None else 0
        dominant = None
        if land_cells:
            values, counts = np.unique(inside[inside >= 0], return_counts=True)
            top = int(values[int(np.argmax(counts))])
            dominant = index_to_name.get(top, f"realm {top + 1}")
        share = held / land_cells if land_cells else 0.0
        rows.append({
            "index": position,
            "name": realm.get("name"),
            "cells": cells,
            "land_cells": land_cells,
            "held_cells": held,
            "coverage_share": round(share, 4),
            "honoured": bool(owner is not None and share >= REALM_COVERAGE_SHARE),
            "placed": owner is not None,
            "dominant": dominant,
        })
    return {
        "count": len(rows),
        "honoured_count": sum(1 for row in rows if row["honoured"]),
        "threshold": REALM_COVERAGE_SHARE,
        "realms": rows,
        "note": ("A drawn border became a homeland anchor in the nation brief: "
                 "the realm was seeded inside it and its territory then grew "
                 "by travel cost like every other realm's. These shares say "
                 "how much of the drawn ground the solved realm holds. Nothing "
                 "was forced."),
    }


def evaluate_realms_from_recipe(world_dir: str, realm_grid: Any,
                                names: Mapping[str, Any]) -> Dict[str, Any] | None:
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return None
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    realms = normalise_realms(drawn.get("realms")) if isinstance(drawn, Mapping) else []
    if not realms or realm_grid is None:
        return None
    return evaluate_realms(realms, np.asarray(realm_grid),
                           (names or {}).get("realms") or {})


def city_sites_from_recipe(world_dir: str) -> Dict[str, Tuple[float, float]]:
    """Where each drawn city was placed, by lowercase name, for name locks."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return {}
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    cities = normalise_cities(drawn.get("cities")) if isinstance(drawn, Mapping) else []
    return {city["name"].lower(): (float(city["lat"]), float(city["lon"])) for city in cities}


def brief_from_drawing(realms: Sequence[Mapping[str, Any]],
                       cities: Sequence[Mapping[str, Any]],
                       radius_km: float = 6371.0) -> List[Dict[str, Any]]:
    """Nation-brief realms from drawn borders and placed cities.

    Each border becomes a realm whose homeland is its capital if one was
    placed inside it, else the border's centre, with a radius that covers
    the drawn ground. Towns inside the border become the realm's cities, so
    their names are locked the same way the naming studio locks them.
    """
    from .nation_brief import DEFAULT_HOMELAND_KM, MAX_HOMELAND_KM, MIN_HOMELAND_KM

    rows = []
    for realm in realms:
        points = realm.get("points") or []
        name = str(realm.get("name") or "").strip()
        if not name or len(points) < 3:
            continue
        mask_width, mask_height = 720, 360
        mask = polygon_mask(points, mask_width, mask_height)

        def inside(city: Mapping[str, Any]) -> bool:
            column = int((float(city["lon"]) + 180.0) / 360.0 * mask_width) % mask_width
            row = min(mask_height - 1, max(0, int((90.0 - float(city["lat"])) / 180.0 * mask_height)))
            return bool(mask[row, column])

        mine = [city for city in cities
                if str(city.get("realm") or "").strip().lower() == name.lower()
                or (not city.get("realm") and inside(city))]
        capital = next((city for city in mine if city.get("kind") == "capital"), None)
        towns = [city for city in mine if city is not capital]
        centre_lon, centre_lat = polygon_centroid(points)
        area = polygon_area_km2(points, radius_km)
        radius = math.sqrt(max(area, 1.0) / math.pi) * 0.75
        radius = max(MIN_HOMELAND_KM, min(MAX_HOMELAND_KM, radius))
        rows.append({
            "name": name,
            "capital": str(capital["name"]) if capital else "",
            "cities": [str(town["name"]) for town in towns][:12],
            "homeland": {
                "lat": float(capital["lat"]) if capital else centre_lat,
                "lon": float(capital["lon"]) if capital else centre_lon,
                "radius_km": round(radius, 1),
            },
            "drawn": True,
        })
        if len(rows) >= MAX_REALMS:
            break
    return rows

