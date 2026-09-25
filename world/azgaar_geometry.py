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
    "gloom": "dusk", "night": "dusk", "cyberpunk": "aurora",
    "monochrome": "blueprint", "cinderwood": "ember", "frostbite": "aurora",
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

    geometry_details = _realm_details(document, pack, [realm["name"] for realm in realms],
                                      states, state_names)
    geometry = {"rivers": normalise_rivers(rivers), "roads": normalise_roads(roads),
                "cities": normalise_cities(cities),
                "labels": normalise_labels(labels[:MAX_LABELS]),
                "realms": normalise_realms(realms)}
    geometry["skipped"] = skipped
    geometry["realm_details"] = geometry_details
    geometry["map_look"] = map_look(document)
    return geometry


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
LORE_KINDS = ("states", "cultures", "religions", "provinces")


def lore_records(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The export's states, cultures, religions and provinces as lore records.

    Each record is ``{"title", "kind", "body", "point"}`` with the point in
    whole-sheet longitude and latitude (or None), for the lore importer
    (``world.lore_import.azgaar_pages``) to review and pin. A state is a
    faction, and so is a religion; a culture is a note about a people; a
    province is a place, pinned at its centre. What FMG says about each is
    written as the page's text, so nothing the author set there is lost.
    """
    width, height = _canvas(document)
    pack = document.get("pack") if isinstance(document.get("pack"), Mapping) else {}
    points = _cell_points(document)
    bases = document.get("nameBases") if isinstance(document.get("nameBases"), list) else []
    cultures = {int(row["i"]): row for row in _live(pack.get("cultures"))}
    states = {int(row["i"]): row for row in _live(pack.get("states"))}
    burgs = {int(row["i"]): row for row in _live(pack.get("burgs"))}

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
                        ], state.get("note"))})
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
                                      line("Naming language", language)], culture.get("note"))})
    for religion in _live(pack.get("religions")):
        name = str(religion.get("name") or "").strip()
        if not name:
            continue
        records.append({"title": name, "kind": "faction", "point": at(religion.get("center")),
                        "body": body([line("Kind", religion.get("type")),
                                      line("Form", religion.get("form")),
                                      line("Deity", religion.get("deity")),
                                      line("Culture", name_of(cultures, religion.get("culture")))],
                                     religion.get("note"))})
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
                                     province.get("note"))})
    return records
