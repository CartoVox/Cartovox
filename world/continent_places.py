"""The world's places on a continent map, as labelled places
(docs/continent-maps.md, phase C6; owner decision 1).

A continent map draws no town plans and invents no villages: Settlement
Studio and Scene Studio do that. It shows the world's own places, each with
its id, name and rank:

* **Settlements** (realm capitals, the other cradles and regional centres,
  every town) are each placed on the fine ground *inside their own world
  cell*: on the gentlest land, drawn to the harbour shore for a port and to
  the river where the continent has its own water. Their card offers Plan
  this settlement and Write a scene here.
* **Everything else is where the world put it**: places of power, story
  pins (with their forts, ruins and shrines), built islands, held passes,
  named volcanoes, caves, springs and coastal landforms, the author's
  hand-written labels, placed cities, and the author's walls (as lines).

Read from the world's lore overlay (world/lore_map.py) and summary, which
are only read.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

#: Place classes, most important first; a label's size and the zoom it
#: first shows at follow this order, then the place's rank in its class.
CLASSES = ("capital", "city", "town", "power", "fort", "ruin", "landmark", "pin",
           "built_island", "pass", "label", "wall")
#: Overlay categories shown as places, and the class each takes (``None``:
#: by its icon).
CATEGORY_CLASSES = {
    "wonders": "power", "story_pins": None, "built_islands": "built_island",
    "passes": "pass", "drawn_cities": "town", "author_labels": "label",
    "active_volcanoes": "landmark", "volcanoes": "landmark", "hot_springs": "landmark",
    "caves": "landmark", "coastal_landforms": "landmark",
    "underworld_portals": "landmark",
}
ICON_CLASSES = {"fortress": "fort", "ruins": "ruin"}
SETTLEMENT_GROUPS = (("cradles", "C", "city"), ("secondary_centres", "s", "city"),
                     ("towns", "t", "town"))


def _seated_marks(world_dir: str, cells: set, grid) -> set:
    """The drawn or imported towns that now stand as a settlement in one of
    the world's ``cells``, as (name, lat, lon) of the mark.

    The World map shows those marks as a layer of their own. Here every place
    is on one map, and in one file, so a town and the mark it was seated from
    would be the same town twice.
    """
    from .drawn_rivers import PLACEMENT_FILENAME
    from .manifest import read_json
    record = read_json(os.path.join(world_dir, PLACEMENT_FILENAME), {}) or {}
    out = set()
    for row in record.get("cities") or [] if isinstance(record, Mapping) else []:
        at, drawn = (row.get(key) if isinstance(row, Mapping) else None for key in ("at", "drawn"))
        if not (isinstance(at, Mapping) and isinstance(drawn, Mapping)):
            continue
        if (int((90.0 - float(at["lat"])) * grid.h / 180.0),
                int((float(at["lon"]) + 180.0) * grid.w / 360.0)) in cells:
            out.add((str(row.get("name")), round(float(drawn["lat"]), 3), round(float(drawn["lon"]), 3)))
    return out


def _haversine_km(lat0, lon0, lat1, lon1, radius_km):
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dp, dl = p1 - p0, math.radians(lon1 - lon0)
    s = math.sin(dp / 2) ** 2 + math.cos(p0) * math.cos(p1) * math.sin(dl / 2) ** 2
    return 2.0 * radius_km * math.asin(math.sqrt(min(max(s, 0.0), 1.0)))


def bearing(lat0, lon0, lat1, lon1) -> str:
    """The compass point from the first place to the second."""
    p0, p1 = math.radians(lat0), math.radians(lat1)
    dl = math.radians(lon1 - lon0)
    x = math.sin(dl) * math.cos(p1)
    y = math.cos(p0) * math.sin(p1) - math.sin(p0) * math.cos(p1) * math.cos(dl)
    angle = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0
    points = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return points[int((angle + 22.5) // 45) % 8]


class Ground:
    """Which fine cells lie in each world cell, and how each would suit a
    settlement."""

    def __init__(self, frame, fields: Mapping[str, np.ndarray], inside: np.ndarray,
                 grid_shape, hydrology: bool):
        import cv2
        self.frame = frame
        self.shape = (frame.h, frame.w)
        self.grid_h, self.grid_w = (int(v) for v in grid_shape)
        lat = np.asarray(frame.lat_deg, dtype=float)
        lon = np.asarray(frame.lon_deg, dtype=float)
        ok = np.isfinite(lat) & np.isfinite(lon) & inside
        row = np.clip(np.floor((90.0 - np.nan_to_num(lat)) * self.grid_h / 180.0), 0, self.grid_h - 1)
        col = np.mod(np.floor((np.nan_to_num(lon) + 180.0) * self.grid_w / 360.0), self.grid_w)
        world = np.where(ok, row.astype(np.int64) * self.grid_w + col.astype(np.int64), -1).ravel()
        self.order = np.argsort(world, kind="stable")
        self.sorted = world[self.order]
        self.land = np.asarray(fields["land"], dtype=bool) & inside
        self.elevation = np.asarray(fields["elevation"], dtype=np.float64)
        slope = np.asarray(fields.get("terrain_slope_m_m", np.zeros(self.shape)), dtype=np.float64)
        self.slope = np.nan_to_num(slope)
        land_slopes = self.slope[self.land]
        self.slope_scale = max(float(np.percentile(land_slopes, 90)) if land_slopes.size else 0.0, 1e-4)
        sea = (~np.asarray(fields["land"], dtype=bool)).astype(np.uint8)
        self.shore = self.land & cv2.dilate(sea, np.ones((3, 3), np.uint8)).astype(bool)
        self.river = None
        if hydrology and "is_river" in fields:
            river = np.asarray(fields["is_river"], dtype=bool).astype(np.uint8)
            self.river = self.land & cv2.dilate(river, np.ones((3, 3), np.uint8)).astype(bool)

    def cells_of(self, world_row: int, world_col: int) -> np.ndarray:
        key = int(world_row) * self.grid_w + int(world_col) % self.grid_w
        lo = int(np.searchsorted(self.sorted, key, "left"))
        hi = int(np.searchsorted(self.sorted, key, "right"))
        return self.order[lo:hi]

    def site(self, world_row: int, world_col: int, *, port: bool,
             harbour: float) -> Optional[Dict[str, Any]]:
        """The fine cell a settlement stands on inside its world cell: the
        gentlest land, by the harbour shore for a port, by the river where
        there is one, low rather than high. None when the world cell has no
        fine land on the frame."""
        cells = self.cells_of(world_row, world_col)
        if not len(cells):
            return None
        land = self.land.ravel()[cells]
        if not land.any():
            return None
        cells = cells[land]
        elevation = self.elevation.ravel()[cells]
        relief = max(float(elevation.max() - elevation.min()), 1.0)
        score = -self.slope.ravel()[cells] / self.slope_scale
        score -= 0.2 * (elevation - elevation.min()) / relief
        shore = self.shore.ravel()[cells]
        reasons = ["gentle slope"]
        if port and shore.any():
            score += 1.5 * shore
            reasons.insert(0, "harbour")
        elif harbour > 0 and shore.any():
            score += 0.5 * shore
        if self.river is not None:
            river = self.river.ravel()[cells]
            if river.any():
                score += 1.0 * river
                reasons.insert(0, "river")
        at = int(cells[int(np.argmax(score))])
        row, col = divmod(at, self.shape[1])
        chosen = [r for r in reasons
                  if r == "gentle slope"
                  or (r == "harbour" and self.shore.ravel()[at])
                  or (r == "river" and self.river is not None and self.river.ravel()[at])]
        return {"cell": [row, col], "sited_by": chosen}


def _point_cell(frame, lat: float, lon: float):
    from .continent_features import frame_cell
    return frame_cell(frame, lat, lon)


def _fractions(frame, row: float, col: float) -> List[float]:
    return [round((col + 0.5) / frame.w, 6), round((row + 0.5) / frame.h, 6)]


def at_city(place: Mapping[str, Any], mark: Optional[Mapping[str, Any]], frame) -> Dict[str, Any]:
    """``place`` as a map draws it once the author has built its city: a river
    town's city stands on its drawn river, off the place's recorded centre
    (world/city_world.py ``map_marks``' ``centre``), so its dot, its cell and its
    name stand where the city does, as on the World map. The place itself, and
    everything saved, stays where the world recorded it; a centre off the
    ``frame`` leaves the place as it was."""
    centre = (mark or {}).get("centre")
    if not centre:
        return dict(place)
    lon, lat = float(centre[0]), float(centre[1])
    x, y = frame.forward_km(np.array([lat]), np.array([lon]))
    col = (float(x[0]) - frame.x_min_km) / frame.cell_km
    row = (frame.y_max_km - float(y[0])) / frame.cell_km
    if not (math.isfinite(col) and math.isfinite(row) and 0 <= row < frame.h and 0 <= col < frame.w):
        return dict(place)
    return {**place, "lat": round(lat, 5), "lon": round(lon, 5), "cell": [int(row), int(col)],
            "at": [round(col / frame.w, 6), round(row / frame.h, 6)]}


def places(world_dir: str, sheet: Mapping[str, Any], *, summary: Optional[Mapping] = None,
           overlay: Optional[Mapping] = None) -> List[Dict[str, Any]]:
    """The world's places that lie on the continent's frame, settlements
    sited on their fine ground, each ranked within its class (1 first).
    ``overlay`` is the world's lore overlay, when the caller has read it."""
    from .lore_map import build_lore_overlay
    from .manifest import read_json
    frame = sheet["frame"]
    inside = sheet["inside"]
    grid = sheet["analysis"]["grid"]
    radius = float(grid.radius_km)
    if summary is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    ground = Ground(frame, sheet["fields"], inside, (grid.h, grid.w), sheet["hydrology"])
    if overlay is None:
        try:
            overlay = build_lore_overlay(world_dir, prepare=False)
        except (FileNotFoundError, OSError, ValueError):
            overlay = {"features": [], "routes": []}
    shown = {str(f.get("id")): f for f in overlay.get("features") or []}
    capital_ids = {key for key, f in shown.items() if f.get("category") == "capitals"}
    names = (summary.get("names") or {}).get("cities") or {}
    realm_names = (summary.get("names") or {}).get("realms") or {}
    realm = np.asarray(sheet["fields"].get("realm", np.full((frame.h, frame.w), -1)))
    # The cities the author built (world/city_world.py): a town takes its city's
    # name and the class its people make it.
    from .city_world import map_marks
    marks = map_marks(world_dir)
    out: List[Dict[str, Any]] = []

    def realm_of(row, col):
        value = int(realm[row, col]) if realm is not None else -1
        if value < 0:
            return None
        key = f"C{value + 1}"
        return {"id": key, "name": realm_names.get(key)}

    for group, prefix, kind in SETTLEMENT_GROUPS:
        for index, row in enumerate(summary.get(group) or [], 1):
            if not isinstance(row, Mapping) or row.get("row") is None:
                continue
            place_id = f"{prefix}{index}"
            mark = marks.get(place_id)
            name = (mark or {}).get("name") or names.get(place_id) or row.get("name")
            if not name:
                continue
            site = ground.site(int(row["row"]), int(row["col"]), port=bool(row.get("port")),
                               harbour=float(row.get("harbour") or 0.0))
            if site is None:
                continue
            r, c = site["cell"]
            lat, lon = float(frame.lat_deg[r, c]), float(frame.lon_deg[r, c])
            world_lat = 90.0 - (int(row["row"]) + 0.5) * 180.0 / grid.h
            world_lon = -180.0 + (int(row["col"]) + 0.5) * 360.0 / grid.w
            place_class = "capital" if place_id in capital_ids else kind
            size = float(row.get("suitability") or 0.0)
            if mark:
                if place_class != "capital":
                    place_class = "city" if mark["size"] in ("metropolis", "city") else "town"
                # Ranked by its people, ahead of every town the world only sampled.
                size = 1.0 + mark["people"] / 1e6
            out.append({
                "id": place_id, "name": str(name), "class": place_class,
                "category": (shown.get(place_id) or {}).get("category")
                or ("ports" if row.get("port") else "settlements"),
                "port": bool(row.get("port")), "size": size,
                "lat": round(lat, 5), "lon": round(lon, 5), "cell": [r, c],
                "at": _fractions(frame, r, c), "world_cell": [int(row["row"]), int(row["col"])],
                "sited_by": site["sited_by"],
                "moved_km": round(_haversine_km(world_lat, world_lon, lat, lon, radius), 1),
                "realm": realm_of(r, c),
                "actions": ["plan_settlement", "write_scene"],
                **({"city": {"people": mark["people"], "size": mark["size"]}} if mark else {}),
            })
    settled = {p["id"] for p in out}
    seated = _seated_marks(world_dir, {tuple(p["world_cell"]) for p in out}, grid)
    try:
        from . import underworld_edits
        underworld_edited = underworld_edits.active(world_dir)
    except (ImportError, OSError, ValueError):
        underworld_edited = False
    for feature in overlay.get("features") or []:
        category = feature.get("category")
        if category not in CATEGORY_CLASSES or str(feature.get("id")) in settled:
            continue
        # The Underworld's ways down reach a map only once the author has
        # edited the Underworld; a no-edit world keeps the map it had.
        if category == "underworld_portals" and not underworld_edited:
            continue
        if category == "drawn_cities" and (
                str(feature.get("name")), round(float(feature["lat"]), 3), round(float(feature["lon"]), 3)) in seated:
            continue
        cell = _point_cell(frame, float(feature["lat"]), float(feature["lon"]))
        if cell is None or not inside[cell]:
            continue
        place_class = CATEGORY_CLASSES[category] or ICON_CLASSES.get(feature.get("icon"), "pin")
        r, c = cell
        out.append({
            "id": str(feature["id"]), "name": str(feature.get("name") or feature["id"]),
            "class": place_class, "category": category, "kind": feature.get("kind"),
            "icon": feature.get("icon"), "size": float(feature.get("area_km2") or 0.0),
            "lat": float(feature["lat"]), "lon": float(feature["lon"]), "cell": [r, c],
            "at": _fractions(frame, r, c), "realm": realm_of(r, c),
            "actions": ["write_scene"],
        })
    for route in overlay.get("routes") or []:
        if route.get("category") != "walls":
            continue
        points = []
        for segment in route.get("segments") or []:
            for lon, lat in segment:
                cell = _point_cell(frame, float(lat), float(lon))
                if cell is not None and inside[cell]:
                    x, y = frame.forward_km(np.array([lat]), np.array([lon]))
                    points.append([float((frame.y_max_km - y[0]) / frame.cell_km - 0.5),
                                   float((x[0] - frame.x_min_km) / frame.cell_km - 0.5)])
        if len(points) < 2:
            continue
        r, c = (int(round(v)) for v in points[len(points) // 2])
        out.append({
            "id": str(route["id"]), "name": str(route.get("name") or "Wall"), "class": "wall",
            "category": "walls", "kind": route.get("kind"),
            "size": float(route.get("length_km") or 0.0), "cell": [r, c],
            "at": _fractions(frame, r, c), "path": [[round(a, 2), round(b, 2)] for a, b in points],
            "lat": float(frame.lat_deg[r, c]), "lon": float(frame.lon_deg[r, c]),
            "realm": realm_of(r, c),
        })
    # Ranked within each class: by size, then id.
    by_class: Dict[str, List[Dict[str, Any]]] = {}
    for place in out:
        by_class.setdefault(place["class"], []).append(place)
    for group in by_class.values():
        group.sort(key=lambda p: (-p["size"], p["id"]))
        for index, place in enumerate(group, 1):
            place["rank"] = index
    out.sort(key=lambda p: (CLASSES.index(p["class"]), p["rank"]))
    return out


def nearest(places_list, lat: float, lon: float, radius_km: float, count: int = 3,
            classes=("capital", "city", "town")) -> List[Dict[str, Any]]:
    """The ``count`` places of ``classes`` nearest a point, with how far
    and which way they lie from it."""
    rows = []
    for place in places_list:
        if place["class"] not in classes:
            continue
        distance = _haversine_km(lat, lon, place["lat"], place["lon"], radius_km)
        rows.append((distance, place["id"], place))
    rows.sort(key=lambda row: (row[0], row[1]))
    return [{"id": p["id"], "name": p["name"], "class": p["class"],
             "distance_km": round(d, 1), "direction": bearing(lat, lon, p["lat"], p["lon"])}
            for d, _id, p in rows[:count]]
