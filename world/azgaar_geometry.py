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

import html
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .drawn_rivers import (MAX_CITIES, MAX_LABELS, MAX_REALM_PARTS, MAX_REALM_POINTS, MAX_REALMS,
                           MAX_RIVERS, MAX_ROADS, normalise_cities, normalise_labels,
                           normalise_realms, normalise_rivers, normalise_roads)

#: FMG route groups that are ways over land. Sea routes are lanes, not roads:
#: they come through as the author's own sea lanes (SEA_ROUTE_GROUPS).
LAND_ROUTE_GROUPS = ("roads", "trails")
SEA_ROUTE_GROUPS = ("searoutes",)
#: The rank each FMG route group is drawn at (world/settlement.ROAD_CLASSES).
LAND_ROUTE_RANKS = {"roads": "trunk", "trails": "track"}

#: FMG's name bases (a culture's naming language), read to the built-in family
#: whose sound is nearest, so a realm's places are named in a tongue that fits
#: the culture the author gave it. A base not listed keeps the World Brief's
#: and geography's own rules.
NAME_BASE_FAMILIES = {
    "vahlen": ("german", "english", "nordic", "ruthenian", "finnic", "hungarian",
               "dwarven", "giant", "inuit"),
    "aeloria": ("french", "italian", "castillian", "spanish", "portuguese", "greek",
                "roman", "celtic", "elven", "basque"),
    "qadir": ("arabic", "berber", "iranian", "persian", "mesopotamian", "levantine",
              "turkish"),
    "shen": ("chinese", "cantonese", "japanese", "korean", "vietnamese", "mongolian"),
    "motu": ("hawaiian", "nahuatl", "quechua", "swahili", "nigerian", "karnataka"),
    "khorash": ("orc", "goblin", "draconic", "dark elven", "arachnid", "serpents"),
}

#: FMG's style presets, each read to the CartoVox map look nearest in spirit.
#: A look is a colour choice the author can change in one click; no preset
#: reaches into the simulation.
STYLE_LOOKS = {
    "default": "natural", "light": "natural", "clean": "natural",
    "ancient": "paper", "ink": "parchment", "atlas": "classic",
    "watercolor": "illustrated", "pale": "fantasy", "darkseas": "dusk",
    "gloom": "night", "night": "night", "cyberpunk": "aurora",
    "monochrome": "ink_wash", "cinderwood": "ember", "frostbite": "aurora",
}


def map_look(document: Mapping[str, Any]) -> Optional[str]:
    """The map look nearest the FMG style preset the map was saved with."""
    settings = document.get("settings") if isinstance(document.get("settings"), Mapping) else {}
    preset = str(settings.get("stylePreset") or "").replace("style", "").strip().lower()
    return STYLE_LOOKS.get(preset)


#: FMG culture types that name a way of life the brief can measure.
CULTURE_IDENTITIES = {"Naval": "maritime", "Nomadic": "pastoral", "River": "mercantile",
                      "Lake": "mercantile"}


def _family(base_name: str) -> Optional[str]:
    key = base_name.strip().lower()
    for family, bases in NAME_BASE_FAMILIES.items():
        if key in bases:
            return family
    return None


def looks_like(document: Any) -> bool:
    from .terrain_interchange import looks_like_azgaar
    return looks_like_azgaar(document)


def looks_like_lore(document: Any) -> bool:
    """A full export, or FMG's Minimal one: its entities without the cells."""
    if looks_like(document):
        return True
    if not isinstance(document, Mapping) or not isinstance(document.get("info"), Mapping):
        return False
    pack = document.get("pack")
    return isinstance(pack, Mapping) and any(
        isinstance(pack.get(key), list) for key in ("states", "cultures", "religions", "provinces"))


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


def _owner_grid(document: Mapping[str, Any], field: str) -> Optional[np.ndarray]:
    """Which state, religion or culture holds each of FMG's grid cells.

    FMG's states, religions and cultures are unions of Voronoi cells. Every
    pack cell knows the grid cell it refines (``g``) and what holds it, so
    the holder is painted onto the regular grid the heights come from, where
    it can be traced with the same marching squares the coastline export
    uses: a border that follows the author's, one grid cell fine.
    """
    grid = document.get("grid") if isinstance(document.get("grid"), Mapping) else {}
    try:
        cells_x, cells_y = int(grid.get("cellsX") or 0), int(grid.get("cellsY") or 0)
    except (TypeError, ValueError):
        return None
    if cells_x < 2 or cells_y < 2:
        return None
    owner = np.zeros((cells_y, cells_x), dtype=np.int32)
    for cell in _pack_cells(document):
        try:
            g, value = int(cell.get("g", -1)), int(cell.get(field) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0 and 0 <= g < cells_x * cells_y:
            owner.flat[g] = value
    return owner if owner.any() else None


def _ring_area(ring: np.ndarray) -> float:
    return abs(float(np.sum(ring[:-1, 0] * ring[1:, 1] - ring[1:, 0] * ring[:-1, 1]))) / 2.0


def _traced(owner: np.ndarray, number: int, width: float, height: float,
            *, most: int, points: int, min_cells: float = 0.0) -> List[List[List[float]]]:
    """The rings round one holder's cells, largest first, in degrees."""
    from .coastline import _segments
    cells_y, cells_x = owner.shape
    mask = np.pad(owner == number, 1).astype(float)
    if not mask.any():
        return []
    segments = [segment for segment in _segments(mask, 0.5)
                if len(segment) >= 4 and _ring_area(segment) >= min_cells]
    segments.sort(key=lambda segment: -_ring_area(segment))
    rings = []
    for ring in segments[:most]:
        step = max(1, int(np.ceil(len(ring) / (points - 1))))
        ring = ring[::step]
        # Back from the padded grid to FMG pixels (cell centres), then degrees.
        traced = [_lonlat((col - 1 + 0.5) / cells_x * width, (row - 1 + 0.5) / cells_y * height,
                          width, height) for col, row in ring]
        traced = [point for point in traced if point]
        if len(traced) >= 3:
            rings.append(traced)
    return rings


def _state_rings(document: Mapping[str, Any], states: Sequence[Mapping[str, Any]],
                 width: float, height: float) -> Dict[int, List[List[List[float]]]]:
    """Each state's territory as rings traced on FMG's own grid: its largest
    piece, then its islands and exclaves."""
    owner = _owner_grid(document, "state")
    if owner is None:
        return {}
    rings: Dict[int, List[List[List[float]]]] = {}
    for state in states:
        traced = _traced(owner, int(state["i"]), width, height,
                         most=1 + MAX_REALM_PARTS, points=MAX_REALM_POINTS)
        if traced:
            rings[int(state["i"])] = traced
    return rings


#: A religion's or a culture's ground is drawn as its rings on FMG's grid:
#: at most this many (its largest), none smaller than this many grid cells,
#: each simplified to this many points, and drawn coarser again past about the
#: last number of points across one kind, so a busy FMG world stays a small
#: recipe.
MAX_AREA_RINGS = 12
MIN_AREA_CELLS = 2.0
MAX_AREA_RING_POINTS = 240
MAX_AREA_POINTS = 12000


def _areas(document: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], field: str,
           width: float, height: float) -> List[Dict[str, Any]]:
    """Where each religion (or culture) is held, as ``{"name", "colour",
    "points"}`` rings -- one row per ring, the shape every placed drawing
    row has, so the import moves them with the sheet like a border."""
    owner = _owner_grid(document, field)
    if owner is None:
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        for ring in _traced(owner, int(row["number"]), width, height, most=MAX_AREA_RINGS,
                            points=MAX_AREA_RING_POINTS, min_cells=MIN_AREA_CELLS):
            out.append({"name": name[:120], "colour": row.get("colour"),
                        "points": [[round(lon, 4), round(lat, 4)] for lon, lat in ring]})
    # Over the total, every ring is drawn a little coarser; none is left out.
    step = -(-sum(len(row["points"]) for row in out) // MAX_AREA_POINTS)
    if step > 1:
        for row in out:
            if len(row["points"]) >= 4 * step:
                row["points"] = row["points"][::step]
    return out


def read(document: Mapping[str, Any]) -> Dict[str, Any]:
    """Drawn-canvas geometry from a parsed FMG export, with what was left out."""
    width, height = _canvas(document)
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    skipped = {"burgs": 0, "rivers": 0, "routes": 0, "states": 0}
    if width <= 0 or height <= 0:
        return {"rivers": [], "roads": [], "sea_lanes": [], "cities": [], "labels": [], "realms": [],
                "skipped": skipped, "world_name": world_name(document),
                "check": check(document)}

    states = _live(pack.get("states"))
    state_names = {int(state["i"]): str(state.get("name") or "").strip() for state in states}

    # Towns: capitals first, then the seats of provinces (a province can only
    # come through on a town that did), then by population, as many as a
    # world pins.
    seats = {int(province.get("burg") or 0) for province in _live(pack.get("provinces"))}
    burgs = [burg for burg in _live(pack.get("burgs")) if str(burg.get("name") or "").strip()]
    burgs.sort(key=lambda burg: (not burg.get("capital"), int(burg["i"]) not in seats,
                                 -float(burg.get("population") or 0)))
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
            # FMG's roads join its burgs and its trails are the lesser ways:
            # a trunk road and a track, under the name FMG gave the route.
            road = {"points": line, "road_class": LAND_ROUTE_RANKS[str(route.get("group"))]}
            name = route.get("name")
            if isinstance(name, str) and name.strip():
                road["name"] = name.strip()
            roads.append(road)
    # Sea routes: the author's own sea lanes, the longest first, under the
    # name FMG gave them (world/recipe_roads.py lays them as drawn).
    sea_routes = [route for route in _live(pack.get("routes"))
                  if str(route.get("group") or "") in SEA_ROUTE_GROUPS]
    sea_routes.sort(key=lambda route: -len(route.get("points") or []))
    sea_lanes = []
    for route in sea_routes[:MAX_ROADS]:
        line = [point for point in (_lonlat(p[0], p[1], width, height)
                                    for p in (route.get("points") or [])
                                    if isinstance(p, (list, tuple)) and len(p) >= 2) if point]
        if len(line) >= 2:
            lane = {"points": line}
            name = route.get("name")
            if isinstance(name, str) and name.strip():
                lane["name"] = name.strip()
            sea_lanes.append(lane)
    skipped["routes"] = max(0, len(_live(pack.get("routes"))) - len(roads) - len(sea_lanes))

    # Realms: the states holding the most ground, inside their own borders.
    rings = _state_rings(document, states, width, height)
    ranked_states = sorted((state for state in states if state_names.get(int(state["i"]))),
                           key=lambda state: -float(state.get("area") or state.get("cells") or 0))
    realms = []
    for state in ranked_states:
        pieces = rings.get(int(state["i"]))
        if len(realms) >= MAX_REALMS or not pieces:
            continue
        colour = state.get("color")
        realms.append({"name": state_names[int(state["i"])], "points": pieces[0],
                       "parts": pieces[1:],
                       "colour": colour if isinstance(colour, str) else None})
    skipped["states"] = max(0, len(states) - len(realms))

    geometry_details = _realm_details(document, pack, [realm["name"] for realm in realms],
                                      states, state_names)
    geometry = {"rivers": normalise_rivers(rivers), "roads": normalise_roads(roads),
                "sea_lanes": normalise_roads(sea_lanes),
                "cities": normalise_cities(cities),
                "labels": normalise_labels(labels[:MAX_LABELS]),
                "realms": normalise_realms(realms)}
    geometry["skipped"] = skipped
    geometry["realm_details"] = geometry_details
    geometry["map_look"] = map_look(document)
    kept_towns = {row["name"].casefold() for row in geometry["cities"]}
    kept_realms = [realm["name"] for realm in geometry["realms"]]
    geometry["provinces"] = _provinces(pack, state_names, kept_towns, width, height)
    geometry["religions"] = _religions(document, pack, state_names, kept_realms, width, height)
    skipped["provinces"] = max(0, sum(1 for row in _live(pack.get("provinces"))
                                      if str(row.get("name") or "").strip())
                               - len(geometry["provinces"]))
    geometry["cultures"] = _cultures(document, pack, states, state_names, kept_realms,
                                     width, height)
    for key in ("religions", "cultures"):
        named = sum(1 for row in _live(pack.get(key)) if str(row.get("name") or "").strip())
        skipped[key] = max(0, named - len(geometry[key]))
    # Where each faith and each people is held, as rings a map can fill.
    geometry["religion_areas"] = _areas(document, geometry["religions"], "religion", width, height)
    geometry["culture_areas"] = _areas(document, geometry["cultures"], "culture", width, height)
    markers = _markers(document, pack, width, height)
    geometry["markers"] = markers[:MAX_MARKERS]
    skipped["markers"] = max(0, len(markers) - MAX_MARKERS)
    geometry["world_name"] = world_name(document)
    geometry["check"] = check(document)
    return geometry


#: Provinces and religions a world takes from one export.
MAX_PROVINCES = 600
MAX_RELIGIONS = 80
#: A religion is listed as held in a realm where this share of the realm's
#: cells follow it; the realm's own faith is the one most of them follow.
RELIGION_HELD_SHARE = 0.1


def _provinces(pack: Mapping[str, Any], state_names: Mapping[int, str],
               kept_towns: set, width: float, height: float) -> List[Dict[str, Any]]:
    """FMG's provinces whose seat town came through, for the world's division.

    A CartoVox province is seated at a town and grown from it by travel cost
    (``world.provinces``); an FMG province names its seat (``burg``). So the
    provinces come through as seats and names: the realm is divided among the
    author's seats and each part keeps the author's name. Only a province
    whose seat is one of the towns the world keeps can be seated.
    """
    burgs = {int(row["i"]): row for row in _live(pack.get("burgs"))}
    rows: List[Dict[str, Any]] = []
    for province in _live(pack.get("provinces")):
        name = str(province.get("fullName") or province.get("name") or "").strip()
        burg = burgs.get(int(province.get("burg") or 0))
        seat = str((burg or {}).get("name") or "").strip()
        if not name or not seat or seat.casefold() not in kept_towns:
            continue
        point = _lonlat(burg.get("x"), burg.get("y"), width, height)
        if point is None:
            continue
        rows.append({"name": name[:120], "seat": seat,
                     "realm": state_names.get(int(province.get("state") or 0), ""),
                     "form": str(province.get("formName") or "")[:40],
                     "lon": point[0], "lat": point[1]})
        if len(rows) >= MAX_PROVINCES:
            break
    return rows


def _tallies(document: Mapping[str, Any], field: str, state_names: Mapping[int, str],
             kept_realms: Sequence[str]) -> Tuple[Dict[int, List[str]], Dict[int, Dict[str, float]]]:
    """Which realms follow each religion (or culture), counted from FMG's cells.

    Every pack cell names its state and its religion and culture, so which
    one holds a realm is counted, not guessed: a realm's own is the one most
    of its cells have, and one is also listed wherever it holds a tenth.
    """
    kept = {name.casefold(): name for name in kept_realms}
    counts: Dict[int, Dict[int, int]] = {}
    for cell in _pack_cells(document):
        try:
            state, value = int(cell.get("state") or 0), int(cell.get(field) or 0)
        except (TypeError, ValueError):
            continue
        if state > 0:
            by_state = counts.setdefault(state, {})
            by_state[value] = by_state.get(value, 0) + 1
    followers: Dict[int, List[str]] = {}
    held: Dict[int, Dict[str, float]] = {}
    for state, tally in counts.items():
        realm = kept.get(state_names.get(state, "").casefold())
        total = sum(tally.values())
        if not realm or not total:
            continue
        present = {value: count for value, count in tally.items() if value > 0}
        if present:
            main = max(sorted(present), key=lambda value: present[value])
            followers.setdefault(main, []).append(realm)
        for value, count in present.items():
            if count / total >= RELIGION_HELD_SHARE:
                held.setdefault(value, {})[realm] = round(count / total, 3)
    return followers, held


def _centre_point(document: Mapping[str, Any], row: Mapping[str, Any], width: float,
                  height: float) -> Optional[List[float]]:
    points = _cell_points(document)
    centre = row.get("center")
    return (_lonlat(*points[int(centre)][:2], width, height)
            if isinstance(centre, (int, float)) and int(centre) in points else None)


def _colour(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    return text[:32] if text.startswith("#") or text.startswith("rgb") else None


def _religions(document: Mapping[str, Any], pack: Mapping[str, Any],
               state_names: Mapping[int, str], kept_realms: Sequence[str],
               width: float, height: float) -> List[Dict[str, Any]]:
    """FMG's religions with the realms that follow them (see `_tallies`)."""
    cultures = {int(row["i"]): row for row in _live(pack.get("cultures"))}
    followers, held = _tallies(document, "religion", state_names, kept_realms)
    notes = _notes(document)
    rows: List[Dict[str, Any]] = []
    for religion in _live(pack.get("religions")):
        name = str(religion.get("name") or "").strip()
        if not name:
            continue
        number = int(religion["i"])
        point = _centre_point(document, religion, width, height)
        culture = cultures.get(int(religion.get("culture") or 0))
        rows.append({
            "name": name[:120], "type": str(religion.get("type") or "")[:40],
            "form": str(religion.get("form") or "")[:60],
            "deity": str(religion.get("deity") or "")[:120] or None,
            "culture": str((culture or {}).get("name") or "")[:80] or None,
            "colour": _colour(religion.get("color")),
            "note": _note_for(notes, "religion", religion) or None,
            "number": number,
            "origins": [int(origin) for origin in religion.get("origins") or []
                        if isinstance(origin, (int, float)) and int(origin) > 0],
            "realms": sorted(followers.get(number, [])),
            "held": dict(sorted((held.get(number) or {}).items())),
            **({"lon": point[0], "lat": point[1]} if point else {}),
        })
    # The faiths that hold the most realms first; a religion no kept realm
    # follows is still the author's and still listed, after them.
    rows.sort(key=lambda row: (-len(row["realms"]), -len(row["held"]), row["name"]))
    return rows[:MAX_RELIGIONS]


MAX_CULTURES = 80


def _cultures(document: Mapping[str, Any], pack: Mapping[str, Any],
              states: Sequence[Mapping[str, Any]], state_names: Mapping[int, str],
              kept_realms: Sequence[str], width: float, height: float) -> List[Dict[str, Any]]:
    """FMG's cultures as peoples, with the realms whose people they are.

    A state names its own culture (``state.culture``), which is FMG's answer
    and the one kept; a state that does not falls back to the culture most of
    its cells have. Where else a culture lives is counted like a faith.
    """
    followers, held = _tallies(document, "culture", state_names, kept_realms)
    kept = {name.casefold() for name in kept_realms}
    own: Dict[int, List[str]] = {}
    for state in states:
        name = state_names.get(int(state["i"]), "")
        culture = int(state.get("culture") or 0) if isinstance(state.get("culture"), (int, float)) else 0
        if name and name.casefold() in kept and culture > 0:
            own.setdefault(culture, []).append(name)
    stated = {name for names in own.values() for name in names}
    for number, names in followers.items():
        own.setdefault(number, []).extend(name for name in names if name not in stated)
    bases = document.get("nameBases") if isinstance(document.get("nameBases"), list) else []
    notes = _notes(document)
    rows: List[Dict[str, Any]] = []
    for culture in _live(pack.get("cultures")):
        name = str(culture.get("name") or "").strip()
        if not name:
            continue
        number = int(culture["i"])
        base = culture.get("base")
        language = (str(bases[base].get("name") or "") if isinstance(base, int)
                    and 0 <= base < len(bases) and isinstance(bases[base], Mapping) else "")
        point = _centre_point(document, culture, width, height)
        rows.append({
            "name": name[:120], "type": str(culture.get("type") or "")[:40],
            "language": language[:60] or None,
            "family": _family(language) if language else None,
            "colour": _colour(culture.get("color")),
            "note": _note_for(notes, "culture", culture) or None,
            "number": number,
            "realms": sorted(set(own.get(number, []))),
            "held": dict(sorted((held.get(number) or {}).items())),
            **({"lon": point[0], "lat": point[1]} if point else {}),
        })
    rows.sort(key=lambda row: (-len(row["realms"]), -len(row["held"]), row["name"]))
    return rows[:MAX_CULTURES]


#: How many markers a world keeps from one export; a generated FMG world has
#: a few dozen, a hand-annotated one can have hundreds.
MAX_MARKERS = 600


def _notes(document: Mapping[str, Any]) -> Dict[str, Dict[str, str]]:
    """FMG's notes, by the id of what they are about ("marker3", "burg12").

    FMG keeps what the author wrote about a marker, a town or a state in one
    top-level ``notes`` list, ``{id, name, legend}``, the legend in HTML.
    """
    rows = document.get("notes") if isinstance(document.get("notes"), list) else []
    out: Dict[str, Dict[str, str]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or not row.get("id"):
            continue
        legend = re.sub(r"</p>", "\n\n", str(row.get("legend") or ""), flags=re.I)
        legend = re.sub(r"<br\s*/?>", "\n", legend, flags=re.I)
        legend = html.unescape(re.sub(r"<[^>]+>", "", legend))
        legend = "\n".join(line.strip() for line in legend.splitlines()).strip()
        out[str(row["id"])] = {"name": str(row.get("name") or "").strip()[:120],
                               "text": re.sub(r"\n{3,}", "\n\n", legend)[:4000]}
    return out


def _note_for(notes: Mapping[str, Mapping[str, str]], prefix: str, row: Mapping[str, Any]) -> str:
    """What the author wrote about one FMG entity: on it, or in ``notes``."""
    own = str(row.get("note") or "").strip()
    if own:
        return own
    return str((notes.get(f"{prefix}{row.get('i')}") or {}).get("text") or "")


def _markers(document: Mapping[str, Any], pack: Mapping[str, Any], width: float,
             height: float) -> List[Dict[str, Any]]:
    """FMG's map markers: a type, an icon, a point, and the author's name and
    note for it (``notes``, under ``marker<i>``). A marker with no name is
    named by its type ("hot-springs" -> "Hot springs"), as FMG itself does."""
    rows = []
    notes = _notes(document)
    # Markers have no placeholder at index 0, unlike burgs and states.
    markers = pack.get("markers") if isinstance(pack.get("markers"), list) else []
    for marker in (row for row in markers if isinstance(row, Mapping) and not row.get("removed")):
        point = _lonlat(marker.get("x"), marker.get("y"), width, height)
        if point is None:
            continue
        kind = str(marker.get("type") or "").strip()
        noted = notes.get(f"marker{marker.get('i')}") or {}
        name = (str(marker.get("name") or "").strip() or noted.get("name")
                or (kind.replace("-", " ").capitalize() if kind else "Marker"))
        rows.append({"name": name[:120], "type": kind[:40], "icon": str(marker.get("icon") or "")[:8],
                     "note": _note_for(notes, "marker", marker), "lon": point[0], "lat": point[1]})
    return rows


def world_name(document: Mapping[str, Any]) -> Optional[str]:
    """The name the author gave the map in FMG, which names the world."""
    for block in ("info", "settings"):
        value = document.get(block) if isinstance(document.get(block), Mapping) else {}
        name = " ".join(str(value.get("mapName") or "").split())
        if name:
            return name[:80]
    return None


#: What FMG's full export writes (``getFullDataJson``), so a file from a
#: newer FMG shows what this reader does not know instead of hiding it.
KNOWN_FIELDS = ("info", "settings", "mapCoordinates", "coords", "pack", "grid",
                "biomesData", "notes", "nameBases")
KNOWN_PACK = ("cells", "vertices", "features", "cultures", "burgs", "states", "provinces",
              "religions", "rivers", "markers", "routes", "zones", "labels", "ice")
#: A pack list, what it brings, and what is lost without it.
PACK_LISTS = (("burgs", "towns"), ("states", "realms and their borders"),
              ("rivers", "rivers"), ("routes", "roads"), ("cultures", "cultures"),
              ("religions", "religions"), ("provinces", "provinces"),
              ("markers", "markers"))
#: A pack cell field, and what cannot be drawn without it.
CELL_FIELDS = (("g", "no realm, religion or culture area can be traced"),
               ("p", "rivers saved without their own points cannot be followed"),
               ("state", "realm borders cannot be drawn"),
               ("religion", "religions come through without their areas or followers"),
               ("culture", "cultures come through without their areas or peoples"))


def check(document: Any) -> Dict[str, Any]:
    """What this file lacks that a full FMG export has, and what it has that
    this reader does not know, in plain words.

    No real FMG export ships with CartoVox, so the reader's shape comes from
    FMG's source. A file from another FMG version, or a hand-edited one, is
    checked here field by field, and every gap is said with what it costs,
    so a problem surfaces in the import report instead of as a quietly
    thinner world.
    """
    missing: List[str] = []
    unknown: List[str] = []
    if not isinstance(document, Mapping):
        return {"version": None, "missing": ["The file is not an FMG export."], "unknown": []}
    info = document.get("info") if isinstance(document.get("info"), Mapping) else {}
    width, height = _canvas(document)
    if width <= 0 or height <= 0:
        missing.append("info.width and info.height (the FMG canvas size): nothing can be "
                       "placed on the sheet.")
    if not world_name(document):
        missing.append("info.mapName: the world is named by CartoVox.")
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else None
    if pack is None:
        missing.append("pack: only the heights can be read; towns, realms, rivers, roads, "
                       "cultures, religions and markers are all left out (FMG's Minimal "
                       "export has no cells either).")
    else:
        cells = _pack_cells(document)
        if not cells:
            missing.append("pack.cells: realm borders and religion and culture areas cannot "
                           "be traced.")
        else:
            sample = cells[: min(len(cells), 200)]
            for field, cost in CELL_FIELDS:
                if not any(field in cell for cell in sample):
                    missing.append(f"pack.cells[].{field}: {cost}.")
        for key, what in PACK_LISTS:
            if not isinstance(pack.get(key), list):
                missing.append(f"pack.{key}: no {what} come through.")
        unknown += [f"pack.{key}" for key in sorted(pack) if key not in KNOWN_PACK]
    grid = document.get("grid") if isinstance(document.get("grid"), Mapping) else {}
    if not (grid.get("cellsX") and grid.get("cellsY")):
        missing.append("grid.cellsX and grid.cellsY: borders and areas cannot be traced on "
                       "FMG's grid.")
    markers = (pack or {}).get("markers") if isinstance((pack or {}).get("markers"), list) else []
    if markers and not isinstance(document.get("notes"), list) \
            and not any(isinstance(row, Mapping) and row.get("note") for row in markers):
        missing.append("notes: markers come through with their type and icon but without "
                       "the notes written for them.")
    if (pack or {}).get("cultures") and not isinstance(document.get("nameBases"), list):
        missing.append("nameBases: cultures come through without their naming language.")
    unknown = [key for key in sorted(document) if key not in KNOWN_FIELDS] + unknown
    return {"version": str(info.get("version") or "")[:24] or None,
            "missing": missing, "unknown": unknown[:24]}


def _realm_details(document: Mapping[str, Any], pack: Mapping[str, Any], kept: Sequence[str],
                   states: Sequence[Mapping[str, Any]],
                   state_names: Mapping[int, str]) -> Dict[str, Dict[str, Any]]:
    """What the brief can carry for each kept realm besides its border.

    Its culture as the theme, its culture's naming language as a preferred
    family, a way of life the brief can measure, and its neighbours, allies
    and rivals among the realms that came through.
    """
    cultures = {int(row.get("i") or 0): row for row in (pack.get("cultures") or [])
                if isinstance(row, Mapping)}
    bases = document.get("nameBases") if isinstance(document.get("nameBases"), list) else []
    kept_lower = {name.lower() for name in kept}
    details: Dict[str, Dict[str, Any]] = {}
    for state in states:
        name = state_names.get(int(state["i"]), "")
        if not name or name.lower() not in kept_lower:
            continue
        row: Dict[str, Any] = {}
        culture = cultures.get(int(state.get("culture") or 0))
        if culture and int(culture.get("i") or 0) > 0 and culture.get("name"):
            kind = str(culture.get("type") or "")
            row["culture_theme"] = (f"{culture['name']} culture"
                                    + (f" ({kind.lower()})" if kind and kind != "Generic" else "")
                                    + " in the Azgaar map")
            base = culture.get("base")
            if isinstance(base, int) and 0 <= base < len(bases) and isinstance(bases[base], Mapping):
                base_name = str(bases[base].get("name") or "")
                if base_name:
                    row["language_theme"] = f"{base_name} names in the Azgaar map"
                    family = _family(base_name)
                    if family:
                        row["language_family"] = family
            if kind in CULTURE_IDENTITIES:
                row["identity"] = CULTURE_IDENTITIES[kind]
        relations = state.get("diplomacy") if isinstance(state.get("diplomacy"), list) else []
        allies, rivals = [], []
        for other, relation in enumerate(relations):
            other_name = state_names.get(other, "")
            if not other_name or other_name.lower() not in kept_lower or other_name == name:
                continue
            if relation == "Ally":
                allies.append(other_name)
            elif relation in ("Enemy", "Rival"):
                rivals.append(other_name)
        neighbours = [state_names.get(int(other), "") for other in (state.get("neighbors") or [])
                      if isinstance(other, (int, float))]
        neighbours = [other for other in neighbours
                      if other and other.lower() in kept_lower and other != name]
        for key, value in (("neighbours", neighbours), ("allies", allies), ("rivals", rivals)):
            if value:
                row[key] = value[:12]
        details[name] = row
    return details


def read_bytes(data: bytes) -> Optional[Dict[str, Any]]:
    """The geometry of an FMG export, or None when the file is not one."""
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    if not looks_like(document):
        return None
    return read(document)


#: Lore pages an FMG export can seed, in the order a batch fills them.
LORE_KINDS = ("states", "cultures", "religions", "provinces", "markers")


def lore_records(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The export's states, cultures, religions, markers and provinces as lore records.

    Each record is ``{"title", "kind", "body", "point"}`` with the point in
    whole-sheet longitude and latitude (or None), for the lore importer
    (``world.lore_import.azgaar_pages``) to review and pin. A state is a
    faction, and so is a religion; a culture is a note about a people; a
    marker and a province are places, pinned where they stand (a province at
    its seat). What FMG says about each is
    written as the page's text, so nothing the author set there is lost.
    """
    width, height = _canvas(document)
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    points = _cell_points(document)
    bases = document.get("nameBases") if isinstance(document.get("nameBases"), list) else []
    cultures = {int(row["i"]): row for row in _live(pack.get("cultures"))}
    states = {int(row["i"]): row for row in _live(pack.get("states"))}
    burgs = {int(row["i"]): row for row in _live(pack.get("burgs"))}
    notes = _notes(document)

    def at(cell: Any) -> Optional[List[float]]:
        if not isinstance(cell, (int, float)) or int(cell) not in points or width <= 0:
            return None
        x, y = points[int(cell)][:2]
        return _lonlat(x, y, width, height)

    def line(label: str, value: Any) -> str:
        return f"- **{label}**: {value}" if value not in (None, "", [], {}) else ""

    def body(parts: Sequence[str], note: Any) -> str:
        text = "\n".join(part for part in parts if part)
        if isinstance(note, str) and note.strip():
            text = note.strip() + ("\n\n" + text if text else "")
        return text + "\n\nFrom the Azgaar Fantasy Map Generator export."

    def name_of(rows: Mapping[int, Mapping[str, Any]], number: Any) -> str:
        row = rows.get(int(number)) if isinstance(number, (int, float)) else None
        return str(row.get("name") or "") if row else ""

    records: List[Dict[str, Any]] = []
    for state in states.values():
        name = str(state.get("name") or "").strip()
        if not name:
            continue
        relations = state.get("diplomacy") if isinstance(state.get("diplomacy"), list) else []
        rows = {}
        for other, relation in enumerate(relations):
            if isinstance(relation, str) and relation not in ("x", "Unknown", "Neutral") and other in states:
                rows.setdefault(relation, []).append(str(states[other].get("name") or ""))
        capital = burgs.get(int(state.get("capital") or 0))
        point = at(state.get("center")) or (
            _lonlat(capital.get("x"), capital.get("y"), width, height) if capital else None)
        records.append({"title": name, "kind": "faction", "point": point,
                        "body": body([
                            line("Full name", state.get("fullName")),
                            line("Form", state.get("formName") or state.get("form")),
                            line("Capital", name_of(burgs, state.get("capital"))),
                            line("Culture", name_of(cultures, state.get("culture"))),
                            line("Towns", state.get("burgs")),
                            *[line(relation, ", ".join(sorted(names)))
                              for relation, names in sorted(rows.items())],
                        ], _note_for(notes, "state", state))})
    for culture in cultures.values():
        name = str(culture.get("name") or "").strip()
        if not name:
            continue
        base = culture.get("base")
        language = (str(bases[base].get("name") or "") if isinstance(base, int)
                    and 0 <= base < len(bases) and isinstance(bases[base], Mapping) else "")
        records.append({"title": f"{name} culture" if "culture" not in name.lower() else name,
                        "kind": "note", "point": None,
                        "body": body([line("Way of life", culture.get("type")),
                                      line("Naming language", language)],
                                     _note_for(notes, "culture", culture))})
    for religion in _live(pack.get("religions")):
        name = str(religion.get("name") or "").strip()
        if not name:
            continue
        records.append({"title": name, "kind": "faction", "point": at(religion.get("center")),
                        "body": body([line("Kind", religion.get("type")),
                                      line("Form", religion.get("form")),
                                      line("Deity", religion.get("deity")),
                                      line("Culture", name_of(cultures, religion.get("culture")))],
                                     _note_for(notes, "religion", religion))})
    for province in _live(pack.get("provinces")):
        name = str(province.get("fullName") or province.get("name") or "").strip()
        if not name:
            continue
        burg = burgs.get(int(province.get("burg") or 0))
        point = (_lonlat(burg.get("x"), burg.get("y"), width, height) if burg
                 else at(province.get("center")))
        records.append({"title": name, "kind": "place", "point": point,
                        "body": body([line("State", name_of(states, province.get("state"))),
                                      line("Form", province.get("formName")),
                                      line("Seat", str(burg.get("name") or "") if burg else "")],
                                     _note_for(notes, "province", province))})
    for marker in _markers(document, pack, width, height) if width > 0 else []:
        records.append({"title": marker["name"], "kind": "place", "point": [marker["lon"], marker["lat"]],
                        "body": body([line("Marker", " ".join(
                                          part for part in (marker["icon"], marker["type"].replace("-", " "))
                                          if part))], marker["note"])})
    return records
