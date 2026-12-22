"""Map-ready lore features for committed worlds.

The Compendium, simulation summary, author overrides and GIS export all describe
the same places from different angles.  This module joins those durable files
into one small, migration-safe overlay contract for the dashboard.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any, Dict, Iterable, Mapping

from . import annotations as anno
from .manifest import load_json
from .pin_icons import clean_colour, clean_icon


LORE_OVERLAY_SCHEMA_VERSION = 2

CATEGORIES = (
    {"id": "imported_notes", "label": "Imported lore notes", "colour": "#77caba",
     "default": True, "geometry": "point"},
    # The author's own navigation: always drawn on a world map, with or
    # without the Landmarks overlay, so it is not a filter.
    {"id": "hotspots", "label": "Hotspots", "colour": "#f2c14e",
     "default": True, "geometry": "point", "always": True},
    {"id": "roads", "label": "Roads", "colour": "#c0956d",
     "default": True, "geometry": "line"},
    {"id": "sea_lanes", "label": "Sea lanes", "colour": "#58aeca",
     "default": True, "geometry": "line"},
    # The author's railways (world/route_kinds.py); never generated.
    {"id": "railways", "label": "Railways", "colour": "#ece4d2",
     "default": True, "geometry": "line"},
    # Navigable river services (world/river_service.py); never generated.
    {"id": "river_services", "label": "River services", "colour": "#1f8ea3",
     "default": True, "geometry": "line"},
    # The author's walls (world/walls.py): not routes, over sea and land.
    {"id": "walls", "label": "Walls", "colour": "#d8c7ad",
     "default": True, "geometry": "line"},
    # The author's canals (world/canals.py) and dams (world/dams.py).
    {"id": "canals", "label": "Canals", "colour": "#4fb3d9",
     "default": True, "geometry": "line"},
    {"id": "dams", "label": "Dams", "colour": "#e8e2d4",
     "default": True, "geometry": "line"},
    # Where one realm ends and the next begins (world/divisions.py), and
    # each realm's name on its land.
    {"id": "realm_borders", "label": "Realm borders", "colour": "#f2d488",
     "default": False, "geometry": "line"},
    # Each realm's provinces: the borders between them and their names.
    # A world divided deeper adds a category for each level below them.
    {"id": "provinces", "label": "Provinces", "colour": "#e6d3a3",
     "default": False, "geometry": "line"},
    # The world's markets and what they sell.
    {"id": "markets", "label": "Markets", "colour": "#c9b458",
     "default": False, "geometry": "point"},
    # Each realm's regiments and fleets, where they are stationed.
    {"id": "regiments", "label": "Armies and fleets", "colour": "#d7826b",
     "default": False, "geometry": "point"},
    {"id": "capitals", "label": "Capitals", "colour": "#e4b85f",
     "default": True, "geometry": "point"},
    {"id": "settlements", "label": "Settlements", "colour": "#d8d1bf",
     "default": False, "geometry": "point"},
    {"id": "ports", "label": "Ports", "colour": "#65b8c7",
     "default": True, "geometry": "point"},
    {"id": "wonders", "label": "Places of power", "colour": "#c678d8",
     "default": True, "geometry": "point"},
    {"id": "drawn_trade", "label": "Drawn trade routes", "colour": "#e7ab61",
     "default": False, "geometry": "line"},
    {"id": "story_pins", "label": "Author landmarks", "colour": "#e57b6f",
     "default": True, "geometry": "point"},
    # Manmade stone islands the author built (world/built_islands.py).
    {"id": "built_islands", "label": "Built islands", "colour": "#b9b0a3",
     "default": True, "geometry": "point"},
    {"id": "passes", "label": "Held passes", "colour": "#a6c86d",
     "default": False, "geometry": "point"},
    {"id": "author_labels", "label": "Hand-written labels", "colour": "#f3d58a",
     "default": True, "geometry": "point"},
    {"id": "drawn_rivers", "label": "Drawn rivers", "colour": "#5fb4ff",
     "default": True, "geometry": "line"},
    {"id": "drawn_realms", "label": "Drawn borders", "colour": "#f0b35a",
     "default": True, "geometry": "line"},
    {"id": "drawn_cities", "label": "Placed cities", "colour": "#ffd8a8",
     "default": True, "geometry": "point"},
    # Named volcanoes, caves and coastal landforms (world/geosites.py), so
    # their names can stand on the relief and any other map. The live
    # volcanoes and the hot ground are on from the start; the dormant and
    # extinct ones are a choice, so ticking only the first reads "active only".
    {"id": "active_volcanoes", "label": "Active volcanoes", "colour": "#e0533f",
     "default": True, "geometry": "point"},
    {"id": "volcanoes", "label": "Dormant & extinct volcanoes", "colour": "#a7867a",
     "default": False, "geometry": "point"},
    {"id": "hot_springs", "label": "Hot springs & geysers", "colour": "#d77a8c",
     "default": True, "geometry": "point"},
    {"id": "sea_vents", "label": "Sea-floor vents", "colour": "#9b8fc4",
     "default": False, "geometry": "point"},
    {"id": "caves", "label": "Caves", "colour": "#a48fc4",
     "default": False, "geometry": "point"},
    {"id": "coastal_landforms", "label": "Coastal landforms", "colour": "#6fb7c9",
     "default": False, "geometry": "point"},
    # The ways down into the Underworld (world/underworld.py): cenotes,
    # sinkholes, cave mouths, lava tubes, caldera vents and mine shafts.
    {"id": "underworld_portals", "label": "Underworld portals", "colour": "#b48ee0",
     "default": False, "geometry": "point"},
    # Proposed from the roads, rivers, ports and passes (world/route_sites.py):
    # waystations, bridges, fords, ferries, lighthouses and watchtowers.
    {"id": "route_sites", "label": "Roadside sites", "colour": "#cfa772",
     "default": False, "geometry": "point"},
    {"id": "mines", "label": "Mines", "colour": "#9c8f7d",
     "default": False, "geometry": "point"},
    {"id": "battlefields", "label": "Battlefields", "colour": "#c4544a",
     "default": False, "geometry": "point"},
    # Wrecks on the sea lanes and hoards at lairs, caves and fallen towns
    # (world/route_sites.py): secrets until a campaign reveals them.
    {"id": "wrecks", "label": "Wrecks", "colour": "#6f9fb8",
     "default": False, "geometry": "point"},
    {"id": "hoards", "label": "Hoards", "colour": "#d9b44a",
     "default": False, "geometry": "point"},
    # Each town's name written in the script of the tongue it was named in
    # (world/tongue_script.py), beside the mark: lettering, not a landmark.
    {"id": "script_names", "label": "Names in their tongue's script", "colour": "#e8dcc0",
     "default": False, "geometry": "point"},
)


def _script_names(world_dir: str, summary: Mapping[str, Any],
                  features: list[dict]) -> tuple[list[dict], Dict[str, Any]]:
    """The capitals', ports' and towns' names in their tongues' scripts:
    a feature beside each, and each tongue's hand once."""
    names = summary.get("names") if isinstance(summary.get("names"), Mapping) else {}
    etymology = (names.get("etymology") or {}).get("cities") or {}
    spoken = names.get("tongues") if isinstance(names.get("tongues"), Mapping) else {}
    towns: Dict[str, list[dict]] = {}
    for row in features:
        if row.get("category") not in ("capitals", "ports", "settlements"):
            continue
        tongue = str((etymology.get(row["id"]) or {}).get("lang") or "")
        if tongue in spoken:
            towns.setdefault(tongue, []).append(row)
    if not towns:
        return [], {}
    from .names import family_specs, installed_tongues
    from .tongue_script import map_writing, script_key
    from .tongue_studio import with_glyphs
    from .tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = with_glyphs(world_dir, family_specs())
    out: list[dict] = []
    hands: Dict[str, Any] = {}
    for tongue, rows in towns.items():
        spec = specs.get(tongue)
        if not spec:
            continue
        key = script_key(tongue, specs)
        hand, written = map_writing(spec, key, sorted({row["name"] for row in rows}))
        hands[tongue] = hand
        meta = spoken.get(tongue) if isinstance(spoken.get(tongue), Mapping) else {}
        label = str(meta.get("label") or tongue.split(":")[-1].title())
        for row in rows:
            feature = _feature(f"script:{row['id']}", row["name"], "script_names", row["lat"], row["lon"],
                               source="tongue_script", properties={"type": "script"})
            feature["script"] = {"tongue": tongue, "signs": written[row["name"]]}
            feature["summary"] = f"{row['name']}, written in {label}"
            out.append(feature)
    return out, hands


#: Filled areas: where each faith and each people of an imported map is held,
#: and each realm's tongue family (and the faiths a generated world's lore
#: records) by realm.
AREA_CATEGORIES = (
    {"id": "religions", "label": "Religions", "colour": "#b69ae0",
     "default": False, "geometry": "area"},
    {"id": "cultures", "label": "Cultures", "colour": "#e0a36a",
     "default": False, "geometry": "area"},
    {"id": "languages", "label": "Languages", "colour": "#7fa6cf",
     "default": False, "geometry": "area"},
    {"id": "reservoirs", "label": "Reservoirs", "colour": "#7eb2d6",
     "default": True, "geometry": "area"},
)


def _json(path: str, default):
    try:
        return load_json(path)
    except (OSError, ValueError, TypeError):
        return default


def _point(value: Mapping[str, Any]) -> tuple[float, float] | None:
    """A generated feature's coordinate, in latitude-first order.

    Lore features are read from four different saved files, so a missing or
    unparsable coordinate is expected rather than exceptional and drops the
    one feature instead of the overlay.
    """
    try:
        return (anno.latitude(value.get("lat")),
                anno.longitude(value.get("lon")))
    except ValueError:
        return None


def feature_shape(feature: Mapping[str, Any]) -> Dict[str, Any]:
    """A generated lore feature in the shared geometry vocabulary."""
    return anno.point_shape(feature)


def _category(properties: Mapping[str, Any]) -> str:
    kind = " ".join(str(properties.get(key) or "")
                    for key in ("type", "kind", "tier")).lower()
    if "capital" in kind:
        return "capitals"
    if "port" in kind or properties.get("port") is True:
        return "ports"
    if any(word in kind for word in ("power", "fireland", "blight", "magic", "wonder")):
        return "wonders"
    if "pass" in kind:
        return "passes"
    return "settlements"


def _icon(category: str, properties: Mapping[str, Any]) -> str:
    kind = " ".join(str(properties.get(key) or "")
                    for key in ("type", "kind", "tier")).lower()
    if category == "capitals":
        return "capital"
    if category == "ports":
        return "port"
    if category == "passes":
        return "pass"
    if category == "wonders":
        return "wonder"
    if category == "settlements":
        return "settlement"
    if category == "author_labels":
        return "label"
    if category == "regiments":
        return "fleet" if properties.get("kind") == "fleet" else "regiment"
    if category == "markets":
        return "market"
    if category in ("volcanoes", "active_volcanoes"):
        return "volcano"
    if category == "hot_springs":
        return "spring"
    if category == "sea_vents":
        return "vent"
    if category == "caves":
        return "dungeon"
    if category == "coastal_landforms":
        return "coast"
    if category == "underworld_portals":
        return "dungeon"
    if any(word in kind for word in ("fort", "citadel", "castle", "keep")):
        return "fortress"
    if any(word in kind for word in ("ruin", "lost", "abandoned")):
        return "ruins"
    if any(word in kind for word in ("shrine", "temple", "holy", "sacred")):
        return "shrine"
    if any(word in kind for word in ("dungeon", "cave", "cavern", "crypt")):
        return "dungeon"
    return "landmark"


def _route_segments(geometry: Mapping[str, Any]) -> list[list[list[float]]]:
    """Return finite, longitude-seam-safe route segments."""
    geometry_type = str(geometry.get("type") or "")
    coordinates = geometry.get("coordinates") or []
    lines = [coordinates] if geometry_type == "LineString" else (
        coordinates if geometry_type == "MultiLineString" else [])
    from .line_geometry import split_longitude
    output = []
    for line in lines:
        try:
            output.extend(split_longitude(line))
        except (TypeError, ValueError):
            continue  # A damaged legacy line cannot establish a connection.
    return output


def _lore_indexes(lore: Mapping[str, Any]) -> Dict[str, dict]:
    index: Dict[str, dict] = {}
    for realm in lore.get("realms") or []:
        capital = str(realm.get("capital") or "").strip().lower()
        if capital:
            index[capital] = {
                "codex_view": "realms",
                "summary": realm.get("government_desc") or realm.get("name"),
                "realm": realm.get("name"),
                "culture": realm.get("culture_name"),
            }
    for culture in lore.get("cultures") or []:
        hearth = str(culture.get("primary_hearth") or "").strip().lower()
        if hearth:
            target = index.setdefault(hearth, {"codex_view": "cultures"})
            target.setdefault("summary", culture.get("philosophy"))
            target.setdefault("culture", culture.get("name"))
    for place in lore.get("places_of_power") or []:
        name = str(place.get("name") or "").strip().lower()
        if name:
            index[name] = {
                "codex_view": "places_of_power",
                "summary": (place.get("supernatural_phenomenon")
                            or place.get("origin_legend")),
                "canon_status": place.get("canon_status"),
            }
    hooks: Dict[str, list[str]] = {}
    for hook in lore.get("story_hooks") or []:
        location = str(hook.get("key_location") or "").strip().lower()
        if location and location != "—":
            hooks.setdefault(location, []).append(str(hook.get("title") or "Untitled hook"))
    for name, titles in hooks.items():
        index.setdefault(name, {})["story_hooks"] = titles
    return index


def _feature(feature_id: str, name: str, category: str, lat: float, lon: float,
             *, source: str, properties: Mapping[str, Any] | None = None,
             lore: Mapping[str, Any] | None = None) -> dict:
    properties = dict(properties or {})
    lore = dict(lore or {})
    result = {
        "id": str(feature_id),
        "name": str(name or feature_id),
        "category": category,
        "lat": round(float(lat), 6),
        "lon": round(float(lon), 6),
        "source": source,
        "kind": str(properties.get("type") or properties.get("kind") or category),
        "icon": _icon(category, properties),
        "summary": (lore.get("summary") or properties.get("description")
                    or properties.get("character") or properties.get("why") or ""),
        "codex_view": lore.get("codex_view"),
        "realm": lore.get("realm") or properties.get("realm"),
        "culture": lore.get("culture") or properties.get("culture"),
        "story_hooks": list(lore.get("story_hooks") or []),
        "canon_status": lore.get("canon_status") or properties.get("canon_status"),
        "label_kind": properties.get("label_kind"),
    }
    return {key: value for key, value in result.items()
            if value not in (None, "", [], {})}


def _summary_rows(summary: Mapping[str, Any], key: str) -> Iterable[Mapping[str, Any]]:
    rows = summary.get(key) or []
    return (row for row in rows if isinstance(row, Mapping))


def build_lore_overlay(world_dir: str, *, prepare: bool = True) -> Dict[str, Any]:
    """Return a deduplicated, map-ready set of lore and author features."""
    from .political_maps import ensure_saved, held_lore
    ensure_saved(world_dir, prepare=prepare)
    summary = _json(os.path.join(world_dir, "world_summary.json"), {})
    if not isinstance(summary, Mapping) or not summary:
        raise FileNotFoundError("This world has no saved summary")
    lore = held_lore(world_dir, _json(os.path.join(world_dir, "world_lore.json"), {}))
    lore_index = _lore_indexes(lore if isinstance(lore, Mapping) else {})
    from .power_places import power_id
    powers = {power_id(row.get("id")): row for row in _summary_rows(lore or {}, "places_of_power")}
    mapped_powers = set()
    from .provinces import capitals
    capital_ids = capitals(lore if isinstance(lore, Mapping) else {}, summary)
    geojson = _json(os.path.join(world_dir, "world_features.geojson"), {})
    features = []
    routes = []
    for row in ((lore or {}).get("trade") or {}).get("drawn_routes") or []:
        routes.append({"id": row["id"], "name": row["title"], "category": "drawn_trade",
                       "kind": "trade", "segments": [row["coordinates"]], "source": "author"})
    areas: list[dict] = []
    seen: set[tuple[str, int, int]] = set()

    # The cities the author built (world/city_world.py): a town is drawn by the
    # name and the size its city has now, wherever the overlay finds it.
    from .city_world import map_marks
    city_marks = map_marks(world_dir)
    from .render import _civilization_town_labels
    sheet_places = {
        f"{prefix}{index}": mark
        for group, prefix, mark in (("cradles", "C", "capital"),
                                    ("secondary_centres", "s", "centre"))
        for index, _row in enumerate(summary.get(group) or [], 1)
    }
    civ = SimpleNamespace(cradles=summary.get("cradles") or [],
                          secondary=summary.get("secondary_centres") or [],
                          towns=summary.get("towns") or [])
    try:
        sheet_places.update({f"t{index}": "town" for index, _row in _civilization_town_labels(civ)})
    except (AttributeError, TypeError, KeyError, ValueError):
        # Some older summaries have towns without valid map coordinates.
        pass

    def add(row: dict, *, distinct: bool = False) -> None:
        mark = city_marks.get(row["id"]) if row.get("category") in ("capitals", "settlements", "ports") else None
        if mark:
            row["name"] = mark["name"]
            # Its outline, walls, main streets, quarters, docks and bridges ([lon, lat]
            # lines) for the maps that can show them, and the figures its dossier gives.
            # A river town's city on its drawn river: the ``centre`` its dot is drawn at.
            row["city"] = {key: mark[key] for key in ("people", "size", "footprint", "walls", "streets", "quarters",
                                                      "docks", "bridges", "figures", "centre") if key in mark}
        if row["id"] in sheet_places:
            row["sheet_mark"] = sheet_places[row["id"]]
        marker = (row["name"].strip().lower(), round(row["lat"] * 20),
                  round(row["lon"] * 20))
        if marker in seen and not distinct:
            return
        seen.add(marker)
        features.append(row)

    def add_power(feature_id, ident, properties, source, fallback=None):
        place = powers.get(ident)
        point = _point(place or {}) or fallback
        if not point or ident in mapped_powers:
            return
        mapped_powers.add(ident)
        shown = {**properties, **(place or {})}
        name = shown.get("name") or shown.get("kind") or feature_id
        feature = _feature(feature_id, name, "wonders", *point, source=source,
                           properties=shown, lore=lore_index.get(str(name).lower()))
        if place is not None:
            feature["power_id"] = ident
        add(feature)

    from .transport_facts import saved_transport_features, is_transport_feature, transport_kind
    mapped = [item for item in (geojson or {}).get("features") or [] if not is_transport_feature(item)]
    mapped.extend(saved_transport_features(world_dir))
    for index, item in enumerate(mapped, 1):
        geometry = item.get("geometry") or {}
        properties = item.get("properties") or {}
        coordinates = geometry.get("coordinates") or []
        route_kind = transport_kind(item)
        segments = _route_segments(geometry)
        if segments and route_kind:
            category = {"sea_lane": "sea_lanes", "railway": "railways",
                        "river_service": "river_services", "road": "roads"}[route_kind]
            route_id = str(properties.get("id") or f"route_{index}")
            entry = {
                "id": route_id,
                "name": str(properties.get("name") or route_id),
                "category": category,
                "kind": str(properties.get("road_kind") or properties.get("route_class")
                            or properties.get("type") or category),
                "segments": segments,
                "length_km": properties.get("length_km"),
                "endpoints": list(properties.get("endpoints") or []),
                # A road the author drew or imported says so.
                "source": ("author" if properties.get("source") == "author"
                           else "world_features"),
            }
            if route_kind == "river_service":
                entry["direction"] = str(properties.get("direction") or "both")
                if isinstance(properties.get("reaches"), list):
                    entry["reaches"] = list(properties["reaches"])
            routes.append(entry)
            continue
        if geometry.get("type") != "Point" or len(coordinates) < 2:
            continue
        # Scientific lake nodes have stable machine IDs, but are not named
        # lore and must not surface as lake_105 in regional authoring tools.
        if (str(properties.get("type") or "").lower() == "lake node"
                and not properties.get("name")):
            continue
        try:
            lon, lat = float(coordinates[0]), float(coordinates[1])
        except (TypeError, ValueError):
            continue
        name = str(properties.get("name") or properties.get("id") or f"Feature {index}")
        feature_id = str(properties.get("id") or f"geo_{index}")
        ident = power_id(feature_id)
        if ident and (ident in powers or properties.get("type") == "Place of Power"):
            add_power(feature_id, ident, properties, "world_features", (lat, lon))
            continue
        category = "capitals" if feature_id in capital_ids else _category(properties)
        add(_feature(
            feature_id, name, category, lat, lon, source="world_features",
            properties=properties, lore=lore_index.get(name.lower())))

    # The author's walls, as drawn (world/walls.py): every map that reads this
    # overlay draws them in their own symbol, by their kind.
    from .walls import saved_walls, wall_segments
    for row in saved_walls(world_dir):
        routes.append({
            "id": str(row["id"]), "name": str(row.get("name") or "Wall"),
            "category": "walls", "kind": str(row.get("kind") or "great_wall"),
            "segments": wall_segments(row["points"]), "length_km": row.get("length_km"),
            "endpoints": [], "source": "author",
        })

    # The author's canals, as drawn, with the lanes that sail them (world/canals.py).
    from .canals import saved_canals
    for row in saved_canals(world_dir):
        edit_id = str(row.get("edit_id") or "")
        routes.append({
            "id": str(row["id"]), "edit_id": edit_id, "name": str(row.get("name") or "Canal"),
            "category": "canals", "kind": "canal",
            "segments": wall_segments(row["points"]), "length_km": row.get("length_km"),
            "cut_km": row.get("cut_km"), "status": row.get("status"),
            "lanes": len(row.get("lanes") or []), "lanes_new": row.get("lanes_new", 0),
            "km_saved": row.get("km_saved_most", 0.0), "days_saved": row.get("days_saved_most", 0.0),
            "gazetteer_id": f"waterworks:canal:{edit_id}" if edit_id else "",
            "endpoints": [], "source": "author",
        })

    # The author's dams (world/dams.py); their reservoirs are filled areas below.
    from .dams import saved_dams
    dams = saved_dams(world_dir)
    for row in dams:
        edit_id = str(row.get("edit_id") or "")
        routes.append({
            "id": str(row["id"]), "edit_id": edit_id, "name": str(row.get("name") or "Dam"),
            "category": "dams", "kind": "dam",
            "segments": wall_segments(row["points"]), "length_km": None,
            "status": row.get("status"), "crest_m": row.get("crest_m"), "bed_m": row.get("bed_m"),
            "reservoir_name": row.get("reservoir_name"), "area_km2": row.get("area_km2"),
            "volume_km3": row.get("volume_km3"), "max_depth_m": row.get("max_depth_m"),
            "submerged": list(row.get("submerged") or []), "flow": row.get("flow"),
            "gazetteer_id": f"waterworks:dam:{edit_id}" if edit_id else "",
            "endpoints": [], "source": "author",
        })

    # These summaries let old worlds participate even when their GeoJSON was
    # created before passes and supernatural sites were exported.
    for index, item in enumerate(_summary_rows(summary, "places_of_power"), 1):
        add_power(item.get("id") or f"power_{index}", f"P{index}", item, "world_summary", _point(item))
    for ident in powers:
        if ident:
            add_power(ident, ident, {}, "world_summary")
    for item in _summary_rows(summary, "built_islands"):
        point = _point(item)
        if point and item.get("name"):
            add(_feature(f"built:{item.get('id')}", str(item["name"]), "built_islands",
                         *point, source="world_summary", properties=item,
                         lore={"canon_status": "author_canon"}))
    # Held passes are saved by their cell, not by latitude and longitude, so
    # read through _point alone the overlay showed none of them.
    # Each named for its range or the town its road leads to
    # (world/held_passes.pass_names), not numbered.
    from .held_passes import pass_names, pass_position
    config = _json(os.path.join(world_dir, "world_config.json"), {})
    shape = ((int(config.get("height") or 0), int(config.get("width") or 0))
             if isinstance(config, Mapping) else (0, 0))
    named_passes = pass_names(summary, shape)
    for index, item in enumerate(summary.get("passes") or [], 1):
        if not isinstance(item, Mapping):
            continue
        point = _point(item) or (pass_position(item, shape) if all(shape) else None)
        if point:
            name = named_passes[index - 1] or f"Pass {index}"
            add(_feature(item.get("id") or f"pass_{index}", name, "passes",
                         *point, source="world_summary", properties=item,
                         lore=lore_index.get(name.lower())))

    city_names = (summary.get("names") or {}).get("cities") or {}
    settlement_groups = (
        ("cradles", "C", "Capital City", None),
        ("secondary_centres", "s", "Regional Centre", None),
        # A continent can contain hundreds of minor sampled towns. Keep the
        # most viable ones so the optional overlay remains legible and fast.
        ("towns", "t", "Town", 120),
    )
    from .nations import settlement_roles
    roles = settlement_roles(summary.get("names") or {})
    for group, prefix, tier, limit in settlement_groups:
        # Numbered by their place in the summary, as the names, the cell
        # inspector and the Sculptor number them: t7 is the seventh town
        # whichever towns the limit keeps. Numbering the kept ones afresh
        # gave a town the name, and the Sculptor id, of another whenever an
        # author-placed town sat out of suitability order.
        rows = [(index, item) for index, item in enumerate(summary.get(group) or [], 1)
                if isinstance(item, Mapping)]
        if limit is not None:
            ranked = sorted(rows, key=lambda pair: float(pair[1].get("suitability") or 0.0), reverse=True)
            rows = [pair for index, pair in enumerate(ranked)
                    if index < limit or f"{prefix}{pair[0]}" in capital_ids
                    or f"{prefix}{pair[0]}" in city_marks or f"{prefix}{pair[0]}" in sheet_places]
        for index, item in rows:
            point = _point(item)
            if not point:
                continue
            feature_id = f"{prefix}{index}"
            name = str((city_marks.get(feature_id) or {}).get("name") or city_names.get(feature_id)
                       or item.get("name") or feature_id)
            properties = {**item, "id": feature_id,
                          "type": roles.get(feature_id, tier)}
            category = ("capitals" if feature_id in capital_ids or (not capital_ids and prefix == "C")
                        else "ports" if item.get("port") else "settlements")
            add(_feature(feature_id, name, category, *point,
                         source="world_summary", properties=properties,
                         lore=lore_index.get(name.lower())))

    overrides = _json(os.path.join(world_dir, "overrides.json"), {})
    for index, item in enumerate((overrides or {}).get("custom_pois") or [], 1):
        if not isinstance(item, Mapping) or (item.get("town_site") and item.get("enabled") is False):
            continue
        point = _point(item)
        if point:
            name = str(item.get("name") or f"Story pin {index}")
            feature = _feature(
                item.get("id") or f"author_pin_{index}", name, "settlements" if item.get("town_site") else "story_pins",
                *point, source="author_override", properties=item,
                lore={"summary": item.get("description"), "codex_view": "overview",
                      "canon_status": "author_canon"})
            if item.get("show_players"):
                # Its Players box: player mode shows it unrevealed.
                feature["show_players"] = True
            # The icon and colour the author chose for it (world/pin_icons.py).
            if clean_icon(item.get("icon")):
                feature["icon"] = clean_icon(item.get("icon"))
            if clean_colour(item.get("colour")):
                feature["colour"] = clean_colour(item.get("colour"))
            add(feature, distinct=bool(item.get("town_site")))

    # What the author wrote and drew on the blank canvas. The simulation never
    # read the labels; the rivers were carved as valleys and the terrain
    # report says how much of each was followed.
    recipe = _json(os.path.join(world_dir, "terrain_import_recipe.json"), {})
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    if isinstance(drawn, Mapping):
        from .drawn_rivers import LABEL_KINDS, normalise_labels, normalise_rivers
        # A GeoJSON import's lines and points take the same path a drawing's
        # do; say which the author used.
        from_file = drawn.get("source") in ("geojson", "azgaar", "merak")
        origin = str(drawn["source"]) if from_file else "blank_canvas"
        where = ("in the imported Azgaar map" if drawn.get("source") == "azgaar"
                 else "in the imported Merak map" if drawn.get("source") == "merak"
                 else "in the imported GeoJSON" if from_file else "on the blank canvas")
        for index, item in enumerate(normalise_labels(drawn.get("labels")), 1):
            kind_label = LABEL_KINDS.get(item["kind"], "Place")
            add(_feature(
                f"drawn_label_{index}", item["text"], "author_labels",
                item["lat"], item["lon"], source=origin,
                properties={"kind": f"{kind_label} label",
                            "label_kind": item["kind"]},
                lore={"summary": (
                    f"Written {where} as a {kind_label.lower()} "
                    "label. The simulation did not read it; it is the "
                    "author's name for this place."),
                      "codex_view": "overview",
                      "canon_status": "author_canon"}))
        terrain_report = _json(
            os.path.join(world_dir, "terrain_import.json"), {})
        verdicts = {}
        if isinstance(terrain_report, Mapping):
            for row in ((terrain_report.get("drawn_rivers") or {})
                        .get("rivers") or []):
                if isinstance(row, Mapping):
                    verdicts[row.get("index")] = row
        for index, item in enumerate(normalise_rivers(drawn.get("rivers")), 1):
            segments = _route_segments(
                {"type": "LineString", "coordinates": item["points"]})
            if not segments:
                continue
            verdict = verdicts.get(index) or {}
            routes.append({
                "id": f"drawn_river_{index}",
                "name": f"{'River' if from_file else 'Drawn river'} {index}",
                "category": "drawn_rivers",
                "kind": "hand-drawn river",
                "segments": segments,
                "source": origin,
                "followed_share": verdict.get("followed_share"),
                "followed": verdict.get("followed"),
            })
        # Borders and cities drawn on the canvas. A border seeded its realm
        # through the realm roster and the terrain report says how much of it
        # the solved realm holds; cities went onto the roster as its capital
        # and towns. Its roads are the world's own roads now, laid by the
        # build as the author's edits (world/recipe_roads.py), so they come
        # with the rest of the roads above.
        from .drawn_rivers import CITY_KINDS, normalise_cities, normalise_realms, realm_rings
        realm_verdicts = {}
        if isinstance(terrain_report, Mapping):
            for row in ((terrain_report.get("drawn_realms") or {})
                        .get("realms") or []):
                if isinstance(row, Mapping):
                    realm_verdicts[row.get("index")] = row
        for index, item in enumerate(normalise_realms(drawn.get("realms")), 1):
            segments = _route_segments({"type": "MultiLineString", "coordinates": [
                list(ring) + [ring[0]] for ring in realm_rings(item)]})
            if not segments:
                continue
            verdict = realm_verdicts.get(index) or {}
            share = verdict.get("coverage_share")
            routes.append({
                "id": f"drawn_realm_{index}",
                "name": item["name"],
                "category": "drawn_realms",
                "kind": "drawn border",
                "colour": item.get("colour"),
                "segments": segments,
                "source": origin,
                "coverage_share": share,
                "honoured": verdict.get("honoured"),
                "dominant": verdict.get("dominant"),
                "summary": (
                    f"The realm {item['name']} holds {share:.0%} of the ground inside "
                    "this drawn border." if isinstance(share, (int, float))
                    else f"A border {where}; its realm was seeded inside it."),
            })
        for index, item in enumerate(normalise_cities(drawn.get("cities")), 1):
            kind_label = CITY_KINDS.get(item["kind"], "Town")
            add(_feature(
                f"drawn_city_{index}", item["name"], "drawn_cities",
                item["lat"], item["lon"], source=origin,
                properties={"kind": f"Placed {kind_label.lower()}",
                            "city_kind": item["kind"], "realm": item.get("realm")},
                lore={"summary": (
                    f"Placed {where} as a {kind_label.lower()}"
                    + (f" of {item['realm']}" if item.get("realm") else "")
                    + ". Its name went onto the realm roster, so the settlement "
                      "model was asked to seat it here."),
                      "codex_view": "realms",
                      "canon_status": "author_canon"}))
        # An Azgaar map's markers (volcanoes, ruins, inns...) are the author's
        # landmarks, standing where FMG put them, with the note written there.
        for index, item in enumerate(drawn.get("markers") or [], 1):
            point = _point(item) if isinstance(item, Mapping) else None
            if not point:
                continue
            kind = str(item.get("type") or "").replace("-", " ")
            row = _feature(
                f"imported_marker_{index}", str(item.get("name") or kind or "Marker"),
                "story_pins", *point, source=origin,
                properties={"kind": f"{kind} marker" if kind else "marker"},
                lore={"summary": (str(item.get("note") or "").strip()
                                  or f"A {kind + ' ' if kind else ''}marker {where}."),
                      "codex_view": "overview", "canon_status": "author_canon"})
            features.append(row)
        # Where each faith and each people of the imported map is held,
        # filled on the map as FMG drew it (world/azgaar_geometry.py).
        for key, category, word in (("religion_areas", "religions", "faith"),
                                    ("culture_areas", "cultures", "people")):
            rings: Dict[str, Dict[str, Any]] = {}
            for item in drawn.get(key) or []:
                if not isinstance(item, Mapping) or len(item.get("points") or []) < 3:
                    continue
                name = str(item.get("name") or "")
                entry = rings.setdefault(name, {"colour": item.get("colour"), "rings": []})
                entry["rings"].append([[float(lon), float(lat)] for lon, lat in item["points"]])
            # The faith's or people's own row, for where its name goes and
            # which dossier it opens (world/imported_structure.py numbers them
            # in this order).
            rows = [row for row in drawn.get(category) or []
                    if isinstance(row, Mapping) and row.get("name")]
            ids = {str(row["name"]): (number, row) for number, row in enumerate(rows, 1)}
            prefix = "religion" if category == "religions" else "culture"
            for number, (name, entry) in enumerate(rings.items(), 1):
                areas.append({"id": f"{category}_area_{number}", "name": name,
                              "category": category, "colour": entry["colour"],
                              "rings": entry["rings"], "source": origin,
                              "summary": f"Where this {word} is held {where}."})
                order, row = ids.get(name, (None, {}))
                centre = _point(row) if "lat" in row else None
                if centre is None:
                    ring = max(entry["rings"], key=len)
                    centre = (sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring))
                label = _feature(f"{category}_label_{number}", name, category, *centre,
                                 source=origin, properties={"kind": word},
                                 lore={"summary": f"Where this {word} is held {where}.",
                                       "canon_status": "author_canon"})
                label["label_kind"] = prefix
                label["area_km2"] = 0
                if order is not None:
                    label["gazetteer_id"] = f"{category}:{prefix}_imported_{order}"
                features.append(label)

    # The reservoirs behind the author's dams, filled as lakes (world/dams.py).
    for row in dams:
        if row.get("shore"):
            drowned = ", ".join(row.get("submerged") or [])
            areas.append({"id": f"reservoir_{row['number']}", "name": str(row.get("reservoir_name") or "Reservoir"),
                          "category": "reservoirs", "colour": "#7eb2d6", "rings": row["shore"],
                          "source": "author",
                          "summary": f"Held back by {row.get('name') or 'a dam'}"
                                     + (f"; under its water stood {drowned}" if drowned else "") + "."})

    # Each realm's tongue family and, where the lore records one, its faith,
    # filled the way an imported map's faiths are (world/culture_maps.py).
    # An imported map's own faith areas stand in place of these.
    from .culture_maps import area_layers, faith_label
    layers = area_layers(world_dir)
    faith_pages = {faith_label(row): str(row["id"]) for row in lore.get("religions") or []
                   if isinstance(row, Mapping) and row.get("id") and row.get("name")}
    imported_faiths = any(area["category"] == "religions" for area in areas)
    for category, prefix in (("languages", "culture"), ("religions", "religion")):
        if category == "religions" and imported_faiths:
            continue
        for item in layers.get(category) or []:
            centre = item.pop("centre")
            areas.append(item)
            # On the map a family is lettered by its name alone ("Qadir");
            # the key carries its flavour.
            text = item["name"].split(" · ")[0] if category == "languages" else item["name"]
            label = _feature(f"{item['id']}_label", text, category,
                             centre["lat"], centre["lon"], source="generated",
                             properties={"kind": "tongue" if category == "languages" else "faith"},
                             lore={"summary": item["summary"], "canon_status": "generated_suggestion"})
            label["label_kind"] = prefix
            label["area_km2"] = 0
            # A faith's name opens its page (world/gazetteer.py).
            if category == "religions" and faith_pages.get(item["name"]):
                label["gazetteer_id"] = f"religions:{faith_pages[item['name']]}"
            features.append(label)

    # Names read off the author's own map picture and accepted in the review
    # (world/map_text.py): lettered and seated like a drawing's, and said to
    # come from the picture.
    if isinstance(recipe, Mapping) and isinstance(recipe.get("map_labels"), Mapping):
        from .drawn_rivers import LABEL_KINDS
        from .map_text import KINDS as MAP_KINDS, recipe_names
        names = recipe_names(recipe)
        for index, item in enumerate(names["labels"], 1):
            kind_label = MAP_KINDS.get(item.get("map_kind") or "",
                                       LABEL_KINDS.get(item["kind"], "Place"))
            add(_feature(
                f"map_label_{index}", item["text"], "author_labels",
                item["lat"], item["lon"], source="imported_map",
                properties={"kind": f"{kind_label} label", "label_kind": item["kind"]},
                lore={"summary": (
                    f"Written on your imported map as a {kind_label.lower()} name, "
                    "read off the picture and accepted by you. The simulation did "
                    "not read it; it is the author's name for this place."),
                      "codex_view": "overview",
                      "canon_status": "author_canon"}))
        for index, item in enumerate(names["cities"], 1):
            add(_feature(
                f"map_town_{index}", item["name"], "drawn_cities",
                item["lat"], item["lon"], source="imported_map",
                properties={"kind": "Placed town", "city_kind": item["kind"]},
                lore={"summary": (
                    "Written beside a town on your imported map, read off the "
                    "picture and accepted by you, so the settlement model was "
                    "asked to seat a town of this name here."),
                      "codex_view": "realms",
                      "canon_status": "author_canon"}))

    # Provinces (world/provinces.py): the lines between provinces of one
    # realm, and each province's name where its land is.
    from .provinces import read as read_provinces
    province_rows = {str(row.get("id")): row for row in (lore or {}).get("provinces") or []
                     if isinstance(row, Mapping) and row.get("id")} if isinstance(lore, Mapping) else {}
    for border in ((read_provinces(world_dir) or {}).get("borders") or []) if province_rows else []:
        first, second = province_rows.get(str(border.get("a"))), province_rows.get(str(border.get("b")))
        if not first or not second:
            continue
        segments = [segment for line in border.get("lines") or []
                    for segment in _route_segments({"type": "LineString", "coordinates": line})]
        if segments:
            routes.append({
                "id": f"province_border_{border['a']}_{border['b']}",
                "name": f"{first.get('name')} | {second.get('name')}",
                "category": "provinces", "kind": "provincial border",
                "segments": segments, "source": "provinces",
            })
    for row in province_rows.values():
        from .divisions import term_word
        kind = term_word(row.get("term")).lower()
        point = row.get("label") or {}
        if not isinstance(point.get("lat"), (int, float)) or not isinstance(point.get("lon"), (int, float)):
            continue
        count = len(row.get("settlements") or [])
        label = _feature(
            str(row["id"]), str(row.get("name")), "provinces", float(point["lat"]), float(point["lon"]),
            source="provinces", properties={"kind": kind, "realm": row.get("realm_name")},
            lore={"summary": (f"{kind.capitalize()} of {row.get('realm_name') or 'its realm'}, seated at {row.get('seat')}: "
                              f"{count} settlement{'' if count == 1 else 's'}, {int(row.get('area_km2') or 0):,} km²."
                              + (f" {row['description']}" if row.get("description") else "")),
                  "canon_status": "author_canon" if row.get("authored") else "generated",
                  "codex_view": "realms"})
        label["label_kind"] = "province"
        label["area_km2"] = int(row.get("area_km2") or 0)   # the larger keeps its name where two meet
        label["region_id"] = f"division:{row['id']}"
        label["gazetteer_id"] = f"divisions:{row['id']}"
        features.append(label)

    # Realm borders, and the counties, baronies and so on below the
    # provinces of a world divided deeper (world/divisions.py).
    from .divisions import overlay_layers
    political = overlay_layers(world_dir, lore if isinstance(lore, Mapping) else {},
                               _route_segments, _feature)
    routes.extend(political["routes"])
    features.extend(political["features"])

    # Armies and fleets (world/regiments.py), at the settlements they hold.
    from .provinces import settlements as summary_settlements
    from .regiments import describe
    stations = {row["id"]: row for row in summary_settlements(summary)}
    for row in (lore or {}).get("regiments") or [] if isinstance(lore, Mapping) else []:
        place = stations.get(str(row.get("station"))) if isinstance(row, Mapping) else None
        if not place:
            continue
        realm = next((item.get("name") for item in lore.get("realms") or []
                      if isinstance(item, Mapping) and item.get("id") == row.get("realm_id")), None)
        marker = _feature(
            str(row["id"]), str(row.get("name")), "regiments", place["lat"], place["lon"],
            source="regiments", properties={"kind": row.get("kind"), "realm": realm},
            lore={"summary": f"{describe(row)}, stationed at {row.get('station_name')}"
                             + (f" for {realm}." if realm else "."),
                  "canon_status": "author_canon" if row.get("authored") else "generated",
                  "codex_view": "realms"})
        features.append(marker)

    # Markets (world/markets.py): what each sells and what it is famous for.
    for row in (lore or {}).get("markets") or [] if isinstance(lore, Mapping) else []:
        if not isinstance(row, Mapping) or not isinstance(row.get("lat"), (int, float)):
            continue
        # What sets it apart first (world/markets.py ``sells``), or for a
        # market of staples alone, its staples.
        sells = ", ".join(item["label"] for item in (row.get("sells") or row.get("staples") or [])[:4])
        features.append(_feature(
            str(row["id"]), f"Market of {row.get('name')}", "markets", float(row["lat"]), float(row["lon"]),
            source="markets", properties={"kind": row.get("tier")},
            lore={"summary": (f"Potential goods: {sells}." if sells else "No qualifying goods recorded.")
                             + (f" {'Author specialty' if (row.get('field_status') or {}).get('famous_for') == 'author' else 'Suggested specialty'}: {row['famous_for']}." if row.get("famous_for") else ""),
                  "canon_status": "author_canon" if row.get("authored") else "generated",
                  "codex_view": "realms"}))

    # Volcanoes, caves and coastal landforms, each opening its dossier.
    try:
        from world.geosite_specs import GAZETTEER_KIND
        from world.geosites import world_geosites
        # Measured once per saved world and kept in its derived cache, as
        # the gazetteer reads them too.
        geosite_rows = world_geosites(world_dir).get("sites") or []
    except (OSError, ValueError, KeyError, TypeError):
        geosite_rows = []
    overlay_category = {"volcano": "volcanoes", "cave": "caves", "coast": "coastal_landforms",
                        "spring": "hot_springs", "vent": "sea_vents"}
    removed_underworld_sources = set()
    underworld_portals_by_source = {}
    try:
        from world import underworld_edits
        if underworld_edits.active(world_dir):
            from world.underworld import world_underworld
            _under, _grids = world_underworld(world_dir)
            removed_underworld_sources = {
                str(row["source_id"]) for row in
                (_under.get("underworld_edits") or {}).get("removed_portals") or []
                if row.get("source_id") is not None and row.get("kind") != "mine"}
            underworld_portals_by_source = {
                str(row["source_id"]): row for row in _under.get("portals") or []
                if row.get("source_id") is not None and row.get("kind") != "mine"
                and row.get("source") in ("geosite", "author")}
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        removed_underworld_sources = set()
        underworld_portals_by_source = {}
    for site in geosite_rows:
        if not site.get("name") or site.get("family") not in overlay_category:
            continue
        if str(site.get("id")) in removed_underworld_sources:
            continue
        category = overlay_category[site["family"]]
        if site["kind"] == "geyser":
            category = "hot_springs"
        elif category == "volcanoes" and site.get("status") == "active":
            category = "active_volcanoes"
        state = site.get("status") or (site.get("vent_type") if site["kind"] == "vent_field"
                                        else site.get("temperature_class"))
        state = f", {state}" if state else ""
        edited_portal = underworld_portals_by_source.get(str(site.get("id")))
        site_name = str(edited_portal["name"]) if edited_portal and edited_portal.get("name") else str(site["name"])
        site_lat = float(edited_portal["lat"]) if edited_portal and edited_portal.get("lat") is not None else float(site["lat"])
        site_lon = float(edited_portal["lon"]) if edited_portal and edited_portal.get("lon") is not None else float(site["lon"])
        row = _feature(
            f"geosite_{site['id']}", site_name, category,
            site_lat, site_lon, source="geosites",
            properties={"kind": f"{site.get('kind_label')}{state}"},
            lore={"summary": site.get("reason"), "canon_status": "generated"})
        row["gazetteer_id"] = f"{GAZETTEER_KIND[site['family']]}:{site['id']}"
        features.append(row)

    # The portals down into the Underworld, each opening its page: a
    # surface geosite's own, or the mine shaft's.
    try:
        from world.underworld import world_underworld
        underworld_records, _grids = world_underworld(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        underworld_records = {}
    portal_family = {"cenote": "caves", "sinkhole": "caves", "cave_mouth": "caves", "lava_tube": "caves",
                     "caldera_vent": "volcanoes"}
    caverns = {row["id"]: row for row in underworld_records.get("caverns") or []}
    for portal in underworld_records.get("portals") or []:
        if not portal.get("name"):
            continue
        below = caverns.get(portal.get("leads_to")) or {}
        row = _feature(
            f"underworld_{portal['id']}", str(portal["name"]), "underworld_portals",
            float(portal["lat"]), float(portal["lon"]), source="underworld",
            properties={"kind": portal.get("kind_label")},
            lore={"summary": (f"A way down to {below['name']}." if below.get("name")
                              else "A way down into the Underworld."),
                  "canon_status": "generated"})
        row["gazetteer_id"] = (f"{portal_family[portal['kind']]}:{portal['source_id']}"
                               if portal.get("source") == "geosite"
                               and not portal.get("renamed_by_author")
                               and portal.get("kind") in portal_family
                               else f"underworld:{portal['id']}")
        features.append(row)

    # A cavern the author made or renamed is a named place on the map; a
    # world with no edits file adds none, so its overlay bytes stay as they were.
    try:
        from world import underworld_edits
        active_underworld = underworld_edits.active(world_dir)
    except (ImportError, OSError, ValueError):
        active_underworld = False
    if active_underworld:
        for cavern in underworld_records.get("caverns") or []:
            if not cavern.get("name") or cavern.get("lat") is None or cavern.get("lon") is None:
                continue
            if cavern.get("source") != "author" and not cavern.get("renamed_by_author"):
                continue
            row = _feature(
                f"underworld_{cavern['id']}", str(cavern["name"]), "caves",
                float(cavern["lat"]), float(cavern["lon"]), source="underworld",
                properties={"kind": cavern.get("kind_label")},
                lore={"summary": (
                    "A cavern made beneath the world by the author." if cavern.get("source") == "author"
                    else "A cavern renamed beneath the world by the author."),
                    "canon_status": "author_canon" if cavern.get("source") == "author" else "generated"})
            row["gazetteer_id"] = f"underworld:{cavern['id']}"
            features.append(row)

    from .lore_import import mapped_pages
    imported, import_warnings = mapped_pages(world_dir)
    for note in imported:
        row = _feature(note['id'], note['name'], 'imported_notes', note['lat'], note['lon'],
            source='imported_lore', properties={'kind': note['kind'], 'entity_type': note['entity_type']},
            lore={'summary': 'An author-placed location for an imported Compendium note.',
                  'canon_status': 'author_canon', 'codex_view': 'lore_import'})
        row.update(batch_id=note['batch_id'], page_id=note['page_id'])
        # Imported pages keep separate identities even at the same named location.
        features.append(row)

    # The author's hotspots: a place on the map that opens a scene, an
    # article or a chapter.
    try:
        from .world_hotspots import read_file, describe
        hotspots = describe(world_dir, read_file(world_dir), choices=False)["pins"]
    except (OSError, ValueError, KeyError):
        hotspots = []
    for pin in hotspots:
        # A regional map's own hotspots are drawn on that map, not here.
        if pin.get("map"):
            continue
        target = pin["target"]
        opens = (target.get("name") or target.get("title") or "")
        row = _feature(f"hotspot_{pin['id']}", pin["label"], "hotspots", pin["lat"], pin["lon"],
                       source="hotspot", properties={"kind": f"hotspot → {target['kind']}"},
                       lore={"summary": pin.get("note") or f"Opens {opens}.",
                             "canon_status": "author_canon"})
        row.update(hotspot_id=pin["id"], target=target, available=pin["available"])
        if pin.get("area"):
            row["area"] = pin["area"]
        features.append(row)

    # The sites the roads, rivers, ports, passes and battles propose; never
    # saved, so a rebuilt road moves its fords with it.
    from .route_sites import route_sites
    for site in route_sites(world_dir, features, routes):
        row = _feature(site["id"], site["name"], site["category"], site["lat"], site["lon"],
                       source="route_sites", properties={"kind": site["kind_label"]},
                       lore={"summary": site["summary"], "canon_status": "generated_proposal"})
        row["icon"] = site["icon"]
        row["site_kind"] = site["kind"]
        if site["kind"] == "battlefield":
            # Whose battle it is, and whether its campaign has shown it to
            # its players; the game master sees every one.
            row["show_players"] = bool(site.get("players"))
            if site.get("campaign_id"):
                row["campaign_id"] = site["campaign_id"]
        if site.get("secret"):
            # A mine its author hid from the players: a secret until a
            # campaign reveals it (world/player_handout.py visible).
            row["secret"] = True
        features.append(row)

    scripted, hands = _script_names(world_dir, summary, features)
    features.extend(scripted)
    order = {row["id"]: index for index, row in enumerate(CATEGORIES)}
    features.sort(key=lambda row: (order.get(row["category"], 99), row["name"]))
    counts = {row["id"]: 0 for row in CATEGORIES}
    for row in features:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
    for row in routes:
        # A province's borders are drawn with it, not counted as provinces;
        # so are a realm's and a division's.
        if row["category"] != "provinces" and row["source"] not in ("realms", "divisions"):
            counts[row["category"]] = counts.get(row["category"], 0) + 1
    # Railways, river services, built islands, walls and scripts are offered only by a world that has one.
    categories = [{**row, "count": counts.get(row["id"], 0)} for row in CATEGORIES
                  if row["id"] not in ("railways", "river_services", "built_islands", "walls", "canals", "dams",
                                       "script_names", "drawn_trade") or counts.get(row["id"])]
    from .provinces import hierarchy_names
    from .divisions import level_label, said_label
    from .ui_text import Text
    lore_overrides = _json(os.path.join(world_dir, "lore_overrides.json"), {})
    hierarchy = hierarchy_names((lore_overrides or {}).get("provinces"))
    if hierarchy:
        for category in categories:
            if category["id"] == "provinces" and province_rows:
                said_label(category, level_label(1, list(province_rows.values())))
            elif category["id"] == "realm_borders":
                said_label(category, Text("Country / realm borders"))
    # Filled areas are offered only by a world that has them: an imported
    # map's religions and cultures.
    for row in AREA_CATEGORIES:
        count = len({area["name"] for area in areas if area["category"] == row["id"]})
        if count:
            categories.append({**row, "count": count})
    # A division level counts its divisions, named on the map or not.
    at = next(index for index, row in enumerate(categories) if row["id"] == "provinces") + 1
    categories[at:at] = [row for row in political["categories"] if row["id"] != "realm_borders"]
    return {
        "schema_version": LORE_OVERLAY_SCHEMA_VERSION,
        "import_warnings": import_warnings,
        "features": features,
        "routes": routes,
        **({"areas": areas} if areas else {}),
        **({"scripts": hands} if hands else {}),
        "categories": categories,
        "count": len(features) + len(routes),
        "note": "Routes come from the solved network; distinct landmark symbols separate generated suggestions from author canon. Overlay choices do not change the simulation.",
    }
