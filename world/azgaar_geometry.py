"""Towns, realms, rivers and roads from an Azgaar Fantasy Map Generator export.

An FMG "Export to JSON (full)" carries the whole world, not only its heights:
every burg with its name, state and population, every state with its name,
colour and capital, every river with the cells it runs through, and every
road. Reading the heights alone kept the author's coastline and threw away
the world they had built on it.

This reads them into exactly the records a blank-canvas drawing produces
(``world.drawn_rivers``), the way a GeoJSON import does
(``world.geojson_geometry``), so generation carves the rivers, seats the towns
where they stood, seeds each realm inside its own borders and letters the
names, without knowing the geometry came from FMG.

Coordinates: FMG places everything in the pixels of its own canvas
(``info.width`` by ``info.height``). As with every imported sheet, the records
are written in whole-sheet longitude and latitude -- the canvas read as the
globe -- and the import then moves them to wherever the sheet was placed on
the world (``studio_routes.jobs._place_drawn_geometry``), the same transform
its heights go through.

The drawn-canvas records are bounded (``drawn_rivers.MAX_*``), and an FMG
world holds more than that: capitals and the most populous towns are kept,
the longest rivers, the roads before trails, and the realms that hold the
most ground. What was left out is counted, never guessed at.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .drawn_rivers import (MAX_CITIES, MAX_LABELS, MAX_REALM_POINTS, MAX_REALMS,
                           MAX_RIVERS, MAX_ROADS, normalise_cities, normalise_labels,
                           normalise_realms, normalise_rivers, normalise_roads)

#: FMG route groups that are ways over land. Sea routes are lanes, not roads.
LAND_ROUTE_GROUPS = ("roads", "trails")


def looks_like(document: Any) -> bool:
    from .terrain_interchange import looks_like_azgaar
    return looks_like_azgaar(document)


def _live(rows: Any) -> List[Mapping[str, Any]]:
    """An FMG list without its placeholder at index 0 and removed entries."""
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        return []
    return [row for row in rows if isinstance(row, Mapping)
            and int(row.get("i") or 0) > 0 and not row.get("removed")]


def _canvas(document: Mapping[str, Any]) -> Tuple[float, float]:
    """FMG's canvas size in pixels, from the export's own record of it."""
    info = document.get("info") if isinstance(document.get("info"), Mapping) else {}
    try:
        width, height = float(info.get("width") or 0), float(info.get("height") or 0)
    except (TypeError, ValueError):
        width = height = 0.0
    if width > 0 and height > 0:
        return width, height
    grid = document.get("grid") if isinstance(document.get("grid"), Mapping) else {}
    try:
        spacing = float(grid.get("spacing") or 0)
        return float(grid.get("cellsX") or 0) * spacing, float(grid.get("cellsY") or 0) * spacing
    except (TypeError, ValueError):
        return 0.0, 0.0


def _lonlat(x: Any, y: Any, width: float, height: float) -> Optional[List[float]]:
    try:
        fx, fy = float(x) / width, float(y) / height
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not (np.isfinite(fx) and np.isfinite(fy)):
        return None
    fx, fy = min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy))
    return [round(fx * 360.0 - 180.0, 6), round(90.0 - fy * 180.0, 6)]


def _cell_points(document: Mapping[str, Any]) -> Dict[int, Sequence[float]]:
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    cells = pack.get("cells")
    if isinstance(cells, Mapping):  # a "pack cells" export nests one level deeper
        cells = cells.get("cells")
    points: Dict[int, Sequence[float]] = {}
    for index, cell in enumerate(cells if isinstance(cells, list) else []):
        if isinstance(cell, Mapping) and isinstance(cell.get("p"), (list, tuple)):
            points[int(cell.get("i", index))] = cell["p"]
    return points


def _pack_cells(document: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    cells = pack.get("cells")
    if isinstance(cells, Mapping):
        cells = cells.get("cells")
    return [cell for cell in (cells if isinstance(cells, list) else []) if isinstance(cell, Mapping)]


def _state_rings(document: Mapping[str, Any], states: Sequence[Mapping[str, Any]],
                 width: float, height: float) -> Dict[int, List[List[float]]]:
    """Each state's largest territory as one ring, traced on FMG's own grid.

    FMG's states are unions of Voronoi cells. Every pack cell knows the grid
    cell it refines (``g``), so a state is painted onto the regular grid the
    heights come from and traced there with the same marching squares the
    coastline export uses: a border that follows the author's, one grid cell
    fine.
    """
    grid = document.get("grid") if isinstance(document.get("grid"), Mapping) else {}
    try:
        cells_x, cells_y = int(grid.get("cellsX") or 0), int(grid.get("cellsY") or 0)
    except (TypeError, ValueError):
        return {}
    if cells_x < 2 or cells_y < 2:
        return {}
    owner = np.zeros((cells_y, cells_x), dtype=np.int32)
    for cell in _pack_cells(document):
        try:
            g, state = int(cell.get("g", -1)), int(cell.get("state") or 0)
        except (TypeError, ValueError):
            continue
        if state > 0 and 0 <= g < cells_x * cells_y:
            owner.flat[g] = state
    if not owner.any():
        return {}
    from .coastline import _segments
    rings: Dict[int, List[List[float]]] = {}
    for state in states:
        number = int(state["i"])
        mask = np.pad(owner == number, 1).astype(float)
        if not mask.any():
            continue
        segments = [segment for segment in _segments(mask, 0.5) if len(segment) >= 4]
        if not segments:
            continue
        # The largest ring is the realm; islands and exclaves of it are left
        # to the realm flood, which reaches them from the seat it seeds.
        ring = max(segments, key=lambda s: abs(float(np.sum(
            s[:-1, 0] * s[1:, 1] - s[1:, 0] * s[:-1, 1]))))
        step = max(1, int(np.ceil(len(ring) / (MAX_REALM_POINTS - 1))))
        ring = ring[::step]
        # Back from the padded grid to FMG pixels (cell centres), then degrees.
        points = [_lonlat((col - 1 + 0.5) / cells_x * width, (row - 1 + 0.5) / cells_y * height,
                          width, height) for col, row in ring]
        rings[number] = [point for point in points if point]
    return rings


def read(document: Mapping[str, Any]) -> Dict[str, Any]:
    """Drawn-canvas geometry from a parsed FMG export, with what was left out."""
    width, height = _canvas(document)
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    skipped = {"burgs": 0, "rivers": 0, "routes": 0, "states": 0}
    if width <= 0 or height <= 0:
        return {"rivers": [], "roads": [], "cities": [], "labels": [], "realms": [],
                "skipped": skipped}

    states = _live(pack.get("states"))
    state_names = {int(state["i"]): str(state.get("name") or "").strip() for state in states}

    # Towns: capitals first, then by population, as many as a world pins.
    burgs = [burg for burg in _live(pack.get("burgs")) if str(burg.get("name") or "").strip()]
    burgs.sort(key=lambda burg: (not burg.get("capital"), -float(burg.get("population") or 0)))
    cities = []
    for burg in burgs[:MAX_CITIES]:
        point = _lonlat(burg.get("x"), burg.get("y"), width, height)
        if point is None:
            continue
        cities.append({"name": str(burg["name"]).strip(),
                       "kind": "capital" if burg.get("capital") else "town",
                       "realm": state_names.get(int(burg.get("state") or 0), ""),
                       "lon": point[0], "lat": point[1]})
    skipped["burgs"] = max(0, len(burgs) - len(cities))

    # Rivers: the longest first, along their own meander points when saved.
    points_of = _cell_points(document)
    rivers, labels = [], []
    ranked = sorted(_live(pack.get("rivers")), key=lambda river: -float(river.get("length") or 0))
    for river in ranked:
        if len(rivers) >= MAX_RIVERS:
            break
        raw = river.get("points")
        if not (isinstance(raw, list) and len(raw) >= 2):
            raw = [points_of[int(cell)] for cell in (river.get("cells") or [])
                   if isinstance(cell, (int, float)) and int(cell) in points_of]
        line = [point for point in (_lonlat(p[0], p[1], width, height) for p in raw
                                    if isinstance(p, (list, tuple)) and len(p) >= 2) if point]
        if len(line) < 2:
            continue
        rivers.append({"points": line})
        name = str(river.get("name") or "").strip()
        if name:
            middle = line[len(line) // 2]
            labels.append({"text": name if "river" in name.lower() or not river.get("type")
                           else f"{name} {river['type']}",
                           "kind": "river", "lon": middle[0], "lat": middle[1]})
    skipped["rivers"] = max(0, len(ranked) - len(rivers))

    # Roads: roads before trails, the longest first; sea routes are not roads.
    routes = [route for route in _live(pack.get("routes"))
              if str(route.get("group") or "") in LAND_ROUTE_GROUPS]
    routes.sort(key=lambda route: (LAND_ROUTE_GROUPS.index(str(route.get("group"))),
                                   -len(route.get("points") or [])))
    roads = []
    for route in routes[:MAX_ROADS]:
        line = [point for point in (_lonlat(p[0], p[1], width, height)
                                    for p in (route.get("points") or [])
                                    if isinstance(p, (list, tuple)) and len(p) >= 2) if point]
        if len(line) >= 2:
            roads.append({"points": line})
    skipped["routes"] = max(0, len(_live(pack.get("routes"))) - len(roads))

    # Realms: the states holding the most ground, inside their own borders.
    rings = _state_rings(document, states, width, height)
    ranked_states = sorted((state for state in states if state_names.get(int(state["i"]))),
                           key=lambda state: -float(state.get("area") or state.get("cells") or 0))
    realms = []
    for state in ranked_states:
        ring = rings.get(int(state["i"]))
        if len(realms) >= MAX_REALMS or not ring or len(ring) < 3:
            continue
        colour = state.get("color")
        realms.append({"name": state_names[int(state["i"])], "points": ring,
                       "colour": colour if isinstance(colour, str) else None})
    skipped["states"] = max(0, len(states) - len(realms))

    geometry = {"rivers": normalise_rivers(rivers), "roads": normalise_roads(roads),
                "cities": normalise_cities(cities),
                "labels": normalise_labels(labels[:MAX_LABELS]),
                "realms": normalise_realms(realms)}
    geometry["skipped"] = skipped
    return geometry


def read_bytes(data: bytes) -> Optional[Dict[str, Any]]:
    """The geometry of an FMG export, or None when the file is not one."""
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    if not looks_like(document):
        return None
    return read(document)
