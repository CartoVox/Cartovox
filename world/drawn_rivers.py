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
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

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
#: What one map may bring. An imported map holds far more than a hand draws,
#: and what is over these limits is counted and named in the import review
#: (``left_out``), never dropped in silence. A realm roster holds 40 realms
#: (world/nation_brief.MAX_REALMS).
MAX_REALMS = 40
MAX_REALM_POINTS = 400
#: The further pieces a realm's border may have: islands and exclaves.
MAX_REALM_PARTS = 24
MAX_CITIES = 600
MAX_ROADS = 400
MAX_ROAD_POINTS = 500
MAX_ROAD_NAME_CHARS = 120
#: A road's rank, as the maps draw it (world/settlement.ROAD_CLASSES): a
#: trunk road, a spur off one, a track; and every kind a drawn road or
#: railway may be (world/route_kinds.py).
from .route_kinds import RAIL_KINDS, ROAD_KINDS, ROAD_RANKS  # noqa: E402
#: A drawn realm counts as honoured when this share of the *ruled* ground
#: inside its border belongs to the realm of that name — that is, when it holds
#: its border against its neighbours.
#:
#: Ruled ground, not all ground. Every world leaves `wilderness_share` of its
#: land outside anyone's writ, and a border drawn across a continent gets its
#: portion of that like everywhere else. Counting it as the author's failure
#: measured a setting they did not touch and told them nothing they could act
#: on: one border came out at 48% of its ground with only 17% lost to a
#: neighbour and the rest simply unruled, which is a realm holding its border
#: comfortably and scored as a realm that had not.
REALM_COVERAGE_SHARE = 0.5

#: One limit for every river an author brings, whichever way: drawn on the
#: canvas, in a GeoJSON, Azgaar or Merak file, or read off a picture or a
#: river guide. A detailed map has thousands; only a scan far noisier than any
#: drawing reaches this.
MAX_RIVERS = 20000
#: Springs and inflows placed on the canvas, each solved on its own.
MAX_SOURCES = 240
MAX_RIVER_POINTS = 500
MAX_LABELS = 600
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


def normalise_rivers(raw: Any, limit: int = MAX_RIVERS) -> List[Dict[str, Any]]:
    """Bounded, finite `{"points": [[lon, lat], ...]}` rows, source first;
    at most ``limit`` of them."""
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
        if len(rivers) >= limit:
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
                height: int, *, wrap_x: bool = True, wrap_y: bool = False,
                walk: bool = False) -> List[tuple[int, int]]:
    """Grid cells under a longitude/latitude polyline, in drawing order.

    Segments take the shorter way round the longitude seam, and each is
    sampled at least twice per cell so a steep diagonal cannot skip one.

    Each cell is listed once, where the line first reaches it. A line that
    comes back to a cell (a loop, a crossing, a doubled-back trail) then
    jumps from the cell before the return to the cell after it, so the list
    is a set of cells in order, not a path. ``walk`` lists the cells as the
    line walks them instead: every step to a touching cell, a cell met again
    listed again (world/route_repair.py mends such a walk into a route).
    """
    def to_cell(lon: float, lat: float) -> tuple[float, float]:
        return ((lon + 180.0) / 360.0 * width,
                (90.0 - lat) / 180.0 * height)

    cells: List[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for start, end in zip(points, points[1:]):
        ax, ay = to_cell(float(start[0]), float(start[1]))
        bx, by = to_cell(float(end[0]), float(end[1]))
        if wrap_x and bx - ax > width / 2:
            bx -= width
        elif wrap_x and ax - bx > width / 2:
            bx += width
        if wrap_y and by - ay > height / 2:
            by -= height
        elif wrap_y and ay - by > height / 2:
            by += height
        steps = max(1, int(math.ceil(max(abs(bx - ax), abs(by - ay)) * 2)))
        for index in range(steps + 1):
            t = index / steps
            column = int(math.floor(ax + (bx - ax) * t))
            row = int(math.floor(ay + (by - ay) * t))
            column = column % width if wrap_x else max(0, min(width - 1, column))
            row = row % height if wrap_y else max(0, min(height - 1, row))
            cell = (row, column)
            if walk:
                if not cells or cells[-1] != cell:
                    cells.append(cell)
            elif cell not in seen:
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
    any_forced = False
    any_simulated = False
    for index, river in enumerate(rivers, 1):
        cells = river_cells(river.get("points") or [], width, height)
        followed = sum(1 for row, column in cells if near[row, column])
        share = followed / len(cells) if cells else 0.0
        forced = bool(river.get("forced", True))
        any_forced = any_forced or forced
        any_simulated = any_simulated or not forced
        rows.append({
            "index": index,
            "cells": len(cells),
            "followed_cells": followed,
            "followed_share": round(share, 4),
            "followed": share >= FOLLOWED_SHARE,
            "forced": forced,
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
        "note": (_KEPT_NOTE if rivers and all(river.get("ground_kept") for river in rivers)
                 else _follow_note(any_forced, any_simulated)),
    }


#: What the follow-through shares mean depends on what the author asked for,
#: and saying the wrong one is a lie either way: a world that simulated its
#: own rivers must not report a forced line it never cut, and a world that
#: was cut must not present the agreement as a happy accident.
_FORCED_NOTE = (
    "Every author river here -- drawn on the canvas or read off an imported "
    "map -- is held as a river line, like one drawn with the Sculptor's River "
    "line tool: the erosion passes cut its valley along it, and the water "
    "solve carries the river's water along the line wherever the ground lets "
    "it run downhill. The solver was not overruled: water never climbs. "
    "These shares are the check on that, not a hope; a line that comes back "
    "short crosses ground the river could not cut through, and the River "
    "line tool marks where.")
_SIMULATED_NOTE = (
    "The author asked CartoVox to decide where the water runs, so nothing "
    "was cut to carry these lines. They were lifted out of the coastline so "
    "the continent is whole, and kept only as a record: these shares say how "
    "near the simulated rivers came to the ones on the author's map, which "
    "is a measurement rather than a promise.")
_KEPT_NOTE = (
    "The author asked for their land and heights as they are, so nothing was "
    "cut to carry these lines: cutting a valley would have reshaped the "
    "ground they kept. Water runs where their heights send it, and these "
    "shares say how near it came to the rivers on their map.")
_MIXED_NOTE = (
    "This world carries author rivers of both kinds. The ones marked forced "
    "are held as river lines, their valleys cut by the erosion passes; the "
    "rest were left to the simulation (or their river line was deleted) and "
    "are measured against what it decided on its own. Each row says which "
    "it was.")


def _follow_note(any_forced: bool, any_simulated: bool) -> str:
    if any_forced and any_simulated:
        return _MIXED_NOTE
    return _FORCED_NOTE if any_forced else _SIMULATED_NOTE


def evaluate_from_recipe(world_dir: str, hydrology: Any, *,
                         ground_kept: bool = False,
                         edits: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any] | None:
    """Evaluate every author river this world was given, drawn or read.

    A river counts as forced while the river line it was handed over as
    (world/recipe_rivers.py) is among the build's ``edits`` and switched on;
    one the author deleted is measured as a record only."""
    from .edit_schema import enabled_operations
    from .recipe_rivers import recorded
    from .river_inclusion import is_line
    rivers = recorded(world_dir, ground_kept=ground_kept)
    if not rivers:
        return None
    held = {str(operation.get("id")) for operation in enabled_operations(edits)
            if is_line(operation)}
    rivers = [{**river, "forced": river["forced"] and river["id"] in held}
              for river in rivers]
    is_river = getattr(hydrology, "is_river", None)
    if is_river is None:
        return None
    channel = np.asarray(is_river, dtype=bool)
    lake = getattr(hydrology, "lake", None)
    if lake is not None and np.shape(lake) == channel.shape:
        channel = channel | np.asarray(lake, dtype=bool)
    return evaluate(rivers, channel)


def normalise_sources(raw: Any, limit: int = MAX_SOURCES) -> List[Dict[str, Any]]:
    """Normalise river sources placed on the Draw canvas (RV3)."""
    from .river_sources import KINDS, REGIMES
    if not isinstance(raw, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    for item in raw:
        if len(cleaned) >= limit or not isinstance(item, Mapping):
            continue
        lon, lat = item.get("lon"), item.get("lat")
        pts = []
        raw_pts = item.get("points")
        if isinstance(raw_pts, list):
            for pt in raw_pts[:120]:
                pair = _coordinate(pt)
                if pair is not None:
                    pts.append([round(pair[0], 4), round(pair[1], 4)])
        if (lon is None or lat is None) and pts:
            lon, lat = pts[0][0], pts[0][1]
        coord = _coordinate([lon, lat]) if lon is not None and lat is not None else None
        if coord is None:
            continue
        traced = []
        raw_traced = item.get("traced_points")
        if isinstance(raw_traced, list):
            for pt in _decimate(raw_traced, 200):
                pair = _coordinate(pt)
                if pair is not None:
                    traced.append([round(pair[0], 4), round(pair[1], 4)])
        kind = str(item.get("kind") or "spring")
        if kind not in KINDS:
            kind = "spring"
        regime = str(item.get("regime") or "perennial")
        if regime not in REGIMES:
            regime = "perennial"
        try:
            strength = max(5.0, min(50000.0, float(item.get("strength_m3s") or 250.0)))
        except (TypeError, ValueError):
            strength = 250.0
        try:
            radius_km = max(0.0, min(2000.0, float(item.get("radius_km") or 0.0)))
        except (TypeError, ValueError):
            radius_km = 0.0
        entry: Dict[str, Any] = {
            "id": str(item.get("id") or f"canvas_source_{len(cleaned) + 1}"),
            "domain": "hydrology",
            "feature_type": "river_source",
            "action": "source",
            "kind": kind,
            "regime": regime,
            "strength_m3s": round(strength, 1),
            "radius_km": round(radius_km, 1),
            "lon": round(coord[0], 4),
            "lat": round(coord[1], 4),
            "points": pts or [[round(coord[0], 4), round(coord[1], 4)]],
        }
        name = str(item.get("name") or item.get("feature_name") or "").strip()[:80]
        if name:
            entry["name"] = name
            entry["feature_name"] = name
        if traced:
            entry["traced_points"] = traced
        cleaned.append(entry)
    return cleaned


def drawn_sources_from_recipe(world_dir: str) -> List[Dict[str, Any]]:
    """Read Draw-canvas river sources saved in this world's terrain recipe."""
    from .manifest import read_json
    for fname in ("terrain_recipe.json", "terrain_import_report.json", "world_config.json"):
        data = read_json(os.path.join(world_dir, fname), None)
        if not isinstance(data, Mapping):
            continue
        drawn = (data.get("drawn_canvas")
                 or (data.get("report") or {}).get("drawn_canvas")
                 or (data.get("terrain") or {}).get("drawn"))
        if isinstance(drawn, Mapping) and drawn.get("river_sources"):
            return normalise_sources(drawn.get("river_sources"))
    return []


def evaluate_sources_from_recipe(world_dir: str, grid: Any, hydrology: Any) -> Dict[str, Any] | None:
    """Evaluate how much of each Draw-canvas river source's traced course held."""
    sources = drawn_sources_from_recipe(world_dir)
    if not sources:
        return None
    from .river_sources import evaluate_source_outcome
    rows = [evaluate_source_outcome(grid, hydrology, src) for src in sources]
    mean_share = round(sum(r["kept_share"] for r in rows) / max(len(rows), 1), 3)
    return {
        "count": len(rows),
        "kept_count": sum(1 for r in rows if r["status"] == "applied"),
        "kept_share": mean_share,
        "sources": rows,
    }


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


def left_out(raw: Mapping[str, Any], kept: Mapping[str, Any]) -> Dict[str, int]:
    """How many of a map's rivers, roads, towns, names and realms were over
    the limits above. Rows that could not be read at all (a line of one point,
    a town without a name) are not counted here."""
    limits = {"rivers": MAX_RIVERS, "roads": MAX_ROADS, "sea_lanes": MAX_ROADS,
              "cities": MAX_CITIES, "labels": MAX_LABELS, "realms": MAX_REALMS}
    out = {}
    for key, limit in limits.items():
        rows = raw.get(key) or []
        found = (len({str(row.get("name") or "").strip().lower() for row in rows})
                 if key == "realms" else len(rows))
        if len(kept.get(key) or []) >= limit and found > limit:
            out[key] = found - limit
    return out


def normalise_realms(raw: Any) -> List[Dict[str, Any]]:
    """Bounded `{"name", "colour", "points": [[lon, lat], ...]}` borders.

    A realm in several pieces keeps the rest of them as ``parts``, further
    rings like ``points``. Borders that share a name are one realm's pieces.
    """
    realms: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return realms
    seen: Dict[str, Dict[str, Any]] = {}
    for realm in raw:
        if not isinstance(realm, Mapping):
            continue
        name = str(realm.get("name") or "").strip()[:MAX_LABEL_CHARS]
        source = realm.get("points")
        if not name or not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in source) if point]
        pieces = [points] if len(points) >= 3 else []
        extra = realm.get("parts")
        for part in extra if isinstance(extra, (list, tuple)) else ():
            if isinstance(part, (list, tuple)):
                ring = [list(point) for point in
                        (_coordinate(entry) for entry in part) if point]
                if len(ring) >= 3:
                    pieces.append(ring)
        row = seen.get(name.lower())
        if row is None:
            if not pieces or len(realms) >= MAX_REALMS:
                continue
            row = seen[name.lower()] = {
                "name": name, "colour": _colour(realm.get("colour")),
                "points": _decimate(pieces.pop(0), MAX_REALM_POINTS)}
            realms.append(row)
        room = MAX_REALM_PARTS - len(row.get("parts") or [])
        if pieces and room > 0:
            row.setdefault("parts", []).extend(
                _decimate(piece, MAX_REALM_POINTS) for piece in pieces[:room])
    return realms


def realm_rings(realm: Mapping[str, Any]) -> List[Any]:
    """Every ring of a realm's border: the main one, then its other parts."""
    return [ring for ring in (realm.get("points") or [], *(realm.get("parts") or [])) if ring]


def realm_mask(realm: Mapping[str, Any], width: int, height: int) -> np.ndarray:
    """Grid cells inside any part of a realm's border."""
    mask = np.zeros((height, width), dtype=bool)
    for ring in realm_rings(realm):
        mask |= polygon_mask(ring, width, height)
    return mask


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
    """Bounded `{"points": [[lon, lat], ...]}` roads, drawn as author canon.

    A road may carry the ``name`` it goes by and its ``road_class`` (a road
    kind, or a railway's, world/route_kinds.py), as an imported map's roads
    do; a road drawn on the blank canvas has neither, and none is invented.
    """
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
        row: Dict[str, Any] = {"points": _decimate(points, MAX_ROAD_POINTS)}
        name = str(road.get("name") or "").strip()[:MAX_ROAD_NAME_CHARS]
        if name:
            row["name"] = name
        if road.get("road_class") in ROAD_KINDS + RAIL_KINDS:
            row["road_class"] = road["road_class"]
        roads.append(row)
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
    mask = np.zeros(height * width, dtype=bool)
    mask[polygon_cells(points, width, height)] = True
    return mask.reshape(height, width)


def polygon_cells(points: Sequence[Sequence[float]], width: int, height: int) -> np.ndarray:
    """:func:`polygon_mask`'s cells as flat indices, without a grid of them:
    what a map of thousands of small lakes asks for once a lake."""
    ring = _unwrap(points)
    if len(ring) < 3:
        return np.empty(0, dtype=np.int64)
    xs = np.array([(lon + 180.0) / 360.0 * width for lon, _lat in ring])
    ys = np.array([(90.0 - lat) / 180.0 * height for _lon, lat in ring])
    x_next, y_next = np.roll(xs, -1), np.roll(ys, -1)
    cells = []
    for row_index in range(max(0, math.floor(ys.min()) - 1), min(height, math.ceil(ys.max()) + 1)):
        y = row_index + 0.5
        sides = np.flatnonzero((ys > y) != (y_next > y))
        x0, y0 = xs[sides], ys[sides]
        crossings = np.sort(x0 + (y - y0) * (x_next[sides] - x0) / (y_next[sides] - y0)).tolist()
        for start, end in zip(crossings[0::2], crossings[1::2]):
            first = int(math.floor(start + 0.5))
            last = min(int(math.floor(end - 0.5)), first + width - 1)
            if last >= first:
                cells.append(row_index * width + np.arange(first, last + 1) % width)
    return np.concatenate(cells) if cells else np.empty(0, dtype=np.int64)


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
                    realm_names: Mapping[str, Any],
                    land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """How much of each drawn border the solved realm of that name holds.

    With `land`, the denominator is every land cell inside the border, so the
    share answers the author's actual question: of the ground I drew, how much
    is mine? Without it the denominator is the ground somebody rules, which
    quietly excuses the wilderness inside a border and reads several points
    higher for it.
    """
    owners = np.asarray(realm_grid)
    land = None if land is None else np.asarray(land, dtype=bool)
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
        mask = realm_mask(realm, width, height)
        cells = int(mask.sum())
        owner = by_name.get(str(realm.get("name") or "").strip().lower())
        if land is not None:
            mask = mask & land
            cells = int(mask.sum())
        inside = owners[mask] if cells else owners[:0]
        land_cells = int(inside.size) if land is not None else int((inside >= 0).sum())
        held = int((inside == owner).sum()) if owner is not None else 0
        dominant = None
        ruled_inside = inside[inside >= 0]
        if ruled_inside.size:
            values, counts = np.unique(ruled_inside, return_counts=True)
            top = int(values[int(np.argmax(counts))])
            dominant = index_to_name.get(top, f"realm {top + 1}")
        share = held / land_cells if land_cells else 0.0
        # Ground the realm did not take went one of two ways, and they call for
        # opposite remedies: to nobody, because the wilderness share leaves a
        # set fraction of every world outside anyone's writ, or to a neighbour
        # the settlement model founded inside the border. Reporting one number
        # for both left an author with a low share and no idea whether to draw
        # a smaller country or to expect fewer of them.
        wilderness = int((inside < 0).sum()) if land_cells else 0
        rival = max(0, land_cells - held - wilderness)
        ruled = held + rival
        ruled_share = held / ruled if ruled else 0.0
        rows.append({
            "index": position,
            "name": realm.get("name"),
            "cells": cells,
            "land_cells": land_cells,
            "held_cells": held,
            "coverage_share": round(share, 4),
            "wilderness_cells": wilderness,
            "wilderness_share": (round(wilderness / land_cells, 4)
                                 if land_cells else 0.0),
            "rival_cells": rival,
            "rival_share": round(rival / land_cells, 4) if land_cells else 0.0,
            "ruled_share": round(ruled_share, 4),
            "honoured": bool(owner is not None
                             and ruled_share >= REALM_COVERAGE_SHARE),
            "placed": owner is not None,
            "dominant": dominant,
            # Why a border holds nothing, when the ground is the reason. A
            # border over the sea cannot be held however strongly it is
            # drawn, and saying so is the difference between an author
            # redrawing it and an author filing a bug.
            "reason": ("drawn over open water" if land is not None and not land_cells else
                       "no realm carried this name" if owner is None else None),
        })
    return {
        "count": len(rows),
        "honoured_count": sum(1 for row in rows if row["honoured"]),
        "open_water_count": sum(1 for row in rows
                                if row["reason"] == "drawn over open water"),
        "threshold": REALM_COVERAGE_SHARE,
        "realms": rows,
        "note": ("At full drawn-border strength, every land cell inside an "
                 "authored border belongs to that realm; enclosed water is "
                 "ignored. At a lower strength the border is an influence "
                 "rather than a fixed line: its own ground is cheaper to hold "
                 "and a neighbour's is dearer. `coverage_share` is how much "
                 "of the land you drew is yours, `rival_share` how much a "
                 "neighbour holds, and `wilderness_share` how much nobody "
                 "rules. `ruled_share` measures the share of ruled ground "
                 "held by the named realm."),
    }


def evaluate_realms_from_recipe(world_dir: str, realm_grid: Any,
                                names: Mapping[str, Any],
                                land: Any = None) -> Dict[str, Any] | None:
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
                           (names or {}).get("realms") or {}, land=land)


def town_anchors(cities: Sequence[Mapping[str, Any]], ground,
                 primary_capitals: Optional[Sequence[str]] = None,
                 taken: Sequence[int] = (),
                 ) -> List[Dict[str, Any]]:
    """Settlement anchors for drawn places not used as a realm's main seat.

    A realm's first drawn capital already reaches the settlement model as its
    pinned homeland. Drawn towns and any additional capitals reached it as
    nothing at all: their names travelled, but the places the author actually
    chose were never built. So a world came back with the right words in the
    wrong places, or no place at all.

    Each one becomes a second-tier anchor on the land cell nearest where it
    was drawn. Second tier, not founding: the author marked a town, and a
    town that quietly outranked every hearth the model chose would be a
    different request from the one they made.

    One cell holds one settlement, so a town drawn on a cell another drawn
    town or a homeland (``taken``, flat cell indexes) already stands on goes
    to the nearest free land beside it. Two towns of a dense map share a cell
    on every coarse grid, and the second was lost.
    """
    held = [int(index) for index in taken]
    primary = (None if primary_capitals is None else
               {str(name).strip().lower() for name in primary_capitals
                if str(name).strip()})
    out: List[Dict[str, Any]] = []
    for city in cities:
        kind = str(city.get("kind") or "town")
        key = str(city.get("name") or "").strip().lower()
        # With no primary list, preserve the compatibility behaviour for
        # callers that do not have the realm roster in hand. Generation and
        # re-simulation pass the list and therefore retain co-capitals.
        if kind == "capital" and (primary is None or key in primary):
            continue
        site = ground.nearest_land_site(city["lat"], city["lon"], taken=held)
        if site is None:
            continue
        row, column = site
        held.append(int(row) * int(ground.grid.w) + int(column))
        out.append({
            "realm": str(city.get("realm") or ""),
            "id": None,
            "row": int(row),
            "column": int(column),
            "index": int(row) * int(ground.grid.w) + int(column),
            "tier": "secondary",
            "name": str(city.get("name") or ""),
            "pinned": True,
            "moved_km": round(_grid_km(
                ground.grid, float(city["lat"]), float(city["lon"]),
                float(ground.grid.lat2d_deg[row, column]),
                float(ground.grid.lon2d_deg[row, column])), 1),
        })
    return out


def _grid_km(grid, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Ground km between two points of ``grid``'s world: a great circle on a
    globe, straight across a flat world's sheet (world/planar_grid.py)."""
    if getattr(grid, "plane", False):
        from .planar_grid import sheet_of
        return sheet_of(grid).km(lat1, lon1, lat2, lon2)
    return _haversine_km(lat1, lon1, lat2, lon2, float(grid.radius_km))


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float,
                  radius_km: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    d = math.radians(lon2 - lon1)
    cos = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(d)
    return float(math.acos(max(-1.0, min(1.0, cos))) * radius_km)


def realm_claims(realms: Sequence[Mapping[str, Any]], seats: Sequence[Any],
                 shape: Tuple[int, int]) -> Optional[np.ndarray]:
    """Which drawn realm claims each cell, as an index into `seats`.

    `seats` is the realm-growth seed list in its own order; a drawn border
    claims ground for whichever seat carries its name. A border whose realm
    found no seat claims nothing: the author drew a country the settlement
    model never founded, and pretending otherwise would hand its ground to a
    stranger.

    -1 means unclaimed, which is most of a world and is exactly how the realm
    flood behaved everywhere before there were drawn borders at all.
    """
    height, width = int(shape[0]), int(shape[1])
    index_by_name: Dict[str, int] = {}
    for index, seat in enumerate(seats):
        name = str((seat or {}).get("nation_realm_name") or "").strip().lower()
        if name and name not in index_by_name:
            index_by_name[name] = index
    claims = np.full((height, width), -1, dtype=np.int16)
    marked = False
    for realm in realms:
        index = index_by_name.get(str(realm.get("name") or "").strip().lower())
        if index is None:
            continue
        mask = realm_mask(realm, width, height)
        if not mask.any():
            continue
        # First border wins an overlap. Two drawn realms claiming one cell is
        # an author contradiction, and resolving it by draw order is at least
        # a rule they can see, where "whichever the raster wrote last" is not.
        claims = np.where((claims < 0) & mask, np.int16(index), claims)
        marked = True
    return claims if marked else None


def drawn_realms_from_recipe(world_dir: str) -> List[Dict[str, Any]]:
    """Every border drawn on the canvas, as `normalise_realms` rows."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return []
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return normalise_realms(drawn.get("realms")) if isinstance(drawn, Mapping) else []


def _recipe_cities(recipe: Any) -> List[Dict[str, Any]]:
    """Towns the author placed: drawn on the canvas, or read off their map
    picture and accepted (`world.map_text`), drawn ones first; a name read
    off the picture that the drawing already has is the drawing's."""
    if not isinstance(recipe, Mapping):
        return []
    drawn = recipe.get("drawn_canvas")
    cities = normalise_cities(drawn.get("cities")) if isinstance(drawn, Mapping) else []
    read = recipe.get("map_labels")
    if isinstance(read, Mapping) and read.get("cities"):
        known = {city["name"].lower() for city in cities}
        cities += [city for city in normalise_cities(read.get("cities"))
                   if city["name"].lower() not in known][:max(0, MAX_CITIES - len(cities))]
    return cities


def drawn_cities_from_recipe(world_dir: str) -> List[Dict[str, Any]]:
    """Every city the author placed, as `normalise_cities` rows."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return []
    return _recipe_cities(recipe)


PLACEMENT_FILENAME = "drawn_placement.json"

#: A drawn city counts as standing where it was drawn when the settlement it
#: became is no further than this from the dot. A pin lands on a *cell*, so the
#: real question is whether that is the cell the author pointed at, and the
#: tolerance is a cell and a half with this as a floor for grids fine enough
#: that a cell and a half is less than it.
PLACED_TOLERANCE_KM = 60.0
PLACED_TOLERANCE_CELLS = 1.5


def write_placement_report(world_dir: str, cities: Sequence[Mapping[str, Any]],
                           civilization: Any, ground: Any,
                           roster: Optional[Mapping[str, Any]] = None,
                           anchors: Sequence[Mapping[str, Any]] = (),
                           ) -> Dict[str, Any]:
    """Say, city by city, whether the world kept the author's placement.

    Pinning without reporting would be the worse half of the bargain. A city
    drawn on an ice cap is still built there — it is the author's world — but
    the ground has an opinion about it, and burying that opinion is how a
    generator ends up quietly lying. Each row says where the dot was, where
    the settlement stands, how far that is, and what the settlement model
    thought of the site it was handed.
    """
    from .manifest import atomic_write_json

    settlements = (list(getattr(civilization, "cradles", []))
                   + list(getattr(civilization, "secondary", []))
                   + list(getattr(civilization, "towns", [])))
    by_name = {str(row.get("pinned_name") or "").strip().lower(): row
               for row in settlements if row.get("pinned_name")}
    # A pinned capital carries its realm rather than its own name, because the
    # roster owns the capital's name; find it through the realm the anchor
    # named instead.
    by_realm = {str(row.get("nation_realm_name") or "").strip().lower(): row
                for row in settlements if row.get("nation_realm_name")}
    capitals = {}
    for realm in (roster or {}).get("realms") or []:
        capital = str(realm.get("capital") or "").strip().lower()
        seat = by_realm.get(str(realm.get("name") or "").strip().lower())
        if capital and seat is not None:
            capitals[capital] = seat

    suitability = getattr(ground, "suitability", None)
    cell_km = math.pi * float(ground.grid.radius_km) / max(ground.grid.h, 1)
    tolerance_km = max(PLACED_TOLERANCE_KM, PLACED_TOLERANCE_CELLS * cell_km)
    rows: List[Dict[str, Any]] = []
    for city in cities:
        key = str(city.get("name") or "").strip().lower()
        seat = by_name.get(key) or capitals.get(key)
        row: Dict[str, Any] = {
            "name": city.get("name"),
            "kind": city.get("kind"),
            "realm": city.get("realm") or None,
            "drawn": {"lat": city["lat"], "lon": city["lon"]},
        }
        if seat is None:
            nearest = (ground.snap_distance_km(city["lat"], city["lon"])
                       if hasattr(ground, "snap_distance_km") else None)
            row.update({
                "placed": False,
                "reason": ("drawn too far from any land"
                           if nearest is None or nearest > ground.snap_reach_km()
                           else "no settlement carried this name"),
                "nearest_land_km": (round(float(nearest), 1)
                                    if nearest is not None else None),
            })
            rows.append(row)
            continue
        moved = _grid_km(ground.grid, float(city["lat"]), float(city["lon"]),
                         float(seat["lat"]), float(seat["lon"]))
        row.update({
            "placed": True,
            "at": {"lat": round(float(seat["lat"]), 4),
                   "lon": round(float(seat["lon"]), 4)},
            "moved_km": round(moved, 1),
            "on_the_spot": moved <= tolerance_km,
            "tier": "cradle" if seat.get("primary") else "secondary",
        })
        if suitability is not None:
            row["site_suitability"] = round(float(
                np.asarray(suitability)[int(seat["row"]), int(seat["col"])]), 4)
        rows.append(row)

    report = {
        "schema_version": 1,
        "count": len(rows),
        "placed_count": sum(1 for row in rows if row["placed"]),
        "moved_count": sum(1 for row in rows
                           if row["placed"] and not row["on_the_spot"]),
        "unplaced_count": sum(1 for row in rows if not row["placed"]),
        "open_water_count": sum(
            1 for row in rows if not row["placed"]
            and row.get("reason") == "drawn too far from any land"),
        "tolerance_km": round(tolerance_km, 1),
        "snap_km": _pinned_snap_km(ground),
        "cities": rows,
        "model_scope": (
            "A drawn city is author canon: it is built where it was drawn, "
            "snapped onto land if the solved coastline moved under it. The "
            "settlement model did not choose these sites and its suitability "
            "score for them is reported, not applied."
        ),
    }
    atomic_write_json(os.path.join(world_dir, PLACEMENT_FILENAME), report)
    return report


def _pinned_snap_km(ground: Any) -> float:
    return round(float(ground.snap_reach_km()), 1)


def city_sites_from_recipe(world_dir: str) -> Dict[str, Tuple[float, float]]:
    """Where each drawn city was placed, by lowercase name, for name locks."""
    path = os.path.join(world_dir, "terrain_import_recipe.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, ValueError):
        return {}
    cities = _recipe_cities(recipe)
    return {city["name"].lower(): (float(city["lat"]), float(city["lon"])) for city in cities}


def place_point(lon: float, lat: float, placement: Mapping[str, Any]) -> List[float]:
    """Where a point on an imported sheet lands on the world.

    ``placement`` is the import's ``world_completion``: a sheet placed as a
    region sits inside ``placed_bounds_pixels`` of the world canvas, after its
    ocean margin was trimmed to ``source_trim_box``. A point given in
    whole-sheet longitude and latitude (the sheet read as the globe) moves
    with it. Unplaced, the sheet is the globe and the point stays.
    """
    if not placement or not placement.get("enabled"):
        return [float(lon), float(lat)]
    top, left, bottom, right = placement["placed_bounds_pixels"]
    height, width = placement["canvas_shape"]
    # Trimming the sheet's ocean margin moves everything drawn on it. Without
    # this, a river read at the middle of a trimmed sheet lands where the
    # middle of the *whole* sheet went, which is somewhere out at sea.
    trim = placement.get("source_trim_box")
    box = ([float(v) for v in trim] if isinstance(trim, (list, tuple))
           and len(trim) == 4 else (0.0, 0.0, 1.0, 1.0))
    span_y = max(box[2] - box[0], 1e-9)
    span_x = max(box[3] - box[1], 1e-9)
    fx = ((float(lon) + 180) / 360 - box[1]) / span_x
    fy = ((90 - float(lat)) / 180 - box[0]) / span_y
    return [round((left + fx * (right - left)) / width * 360 - 180, 6),
            round(90 - (top + fy * (bottom - top)) / height * 180, 6)]


def place_geometry(geometry: Mapping[str, Any], placement: Mapping[str, Any], *,
                   project=None) -> Dict[str, Any]:
    """Every point and line of drawn-canvas geometry moved with its sheet."""
    if project is None:
        if not placement or not placement.get("enabled"):
            return dict(geometry)
        project = lambda lon, lat: place_point(lon, lat, placement)
    output: Dict[str, Any] = {}
    for key, rows in geometry.items():
        output[key] = []
        for row in rows:
            placed = dict(row)
            if "points" in row:
                placed["points"] = [project(*p) for p in row["points"]]
            if row.get("parts"):
                placed["parts"] = [[project(*p) for p in part] for part in row["parts"]]
            if "lon" in row and "lat" in row:
                placed["lon"], placed["lat"] = project(row["lon"], row["lat"])
            output[key].append(placed)
    return output


def homeland_radius_km(points: Sequence[Sequence[float]], radius_km: float, sheet=None) -> float:
    """How far a realm's homeland reaches when its border says so: three
    quarters of the circle its drawn ground covers on a globe of
    ``radius_km``, or on a flat world's ``sheet``, within the roster's own
    limits."""
    from .nation_brief import MAX_HOMELAND_KM, MIN_HOMELAND_KM
    area = polygon_area_km2(points, radius_km) if sheet is None else sheet.area_km2(points)
    radius = math.sqrt(max(area, 1.0) / math.pi) * 0.75
    return round(max(MIN_HOMELAND_KM, min(MAX_HOMELAND_KM, radius)), 1)


def roster_realms_from_drawing(drawn: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Realm roster rows for a drawing or an imported file's borders.

    A file that says more about a realm than its border -- an Azgaar state's
    culture, naming language, way of life and relations
    (``world.azgaar_geometry``) -- adds it to the realm's roster entry.
    """
    details = drawn.get("realm_details") if isinstance(drawn.get("realm_details"), Mapping) else {}
    return [{**row, **(details.get(row["name"]) or {})}
            for row in roster_from_drawing(drawn.get("realms") or [], drawn.get("cities") or [])]


def roster_from_drawing(realms: Sequence[Mapping[str, Any]],
                        cities: Sequence[Mapping[str, Any]],
                        radius_km: float = 6371.0, sheet=None) -> List[Dict[str, Any]]:
    """Realm roster rows from drawn borders and placed cities.

    Each border becomes a realm whose homeland is its capital if one was
    placed inside it, else the border's centre, with a radius that covers
    the drawn ground. Towns inside the border become the realm's cities, so
    their names are locked the same way the naming studio locks them.

    A drawn capital is a *pinned* homeland. The distinction matters: a
    homeland described on the roster is a region, and the settlement model is
    asked to found somewhere good inside it, but a capital put on the canvas
    with a mouse is not a region — it is the author saying "the city is
    here". Without the pin the radius covers the whole realm, so the model
    was free to found the capital several hundred kilometres from the dot and
    routinely did.
    """
    rows = []
    for realm in realms:
        points = realm.get("points") or []
        name = str(realm.get("name") or "").strip()
        if not name or len(points) < 3:
            continue
        mask_width, mask_height = 720, 360
        mask = realm_mask(realm, mask_width, mask_height)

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
        rows.append({
            "name": name,
            "capital": str(capital["name"]) if capital else "",
            "cities": [str(town["name"]) for town in towns][:12],
            "homeland": {
                "lat": float(capital["lat"]) if capital else centre_lat,
                "lon": float(capital["lon"]) if capital else centre_lon,
                "radius_km": homeland_radius_km(points, radius_km, sheet),
                "pinned": capital is not None,
            },
            # Where the hearth is founded when no capital was placed: inside
            # the border, not anywhere in a circle around its middle.
            "border": [list(point) for point in points],
            "drawn": True,
        })
        if len(rows) >= MAX_REALMS:
            break
    return rows
