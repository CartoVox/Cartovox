"""Roads and sea lanes a drawing or a map file brought, handed to the world's
own edits.

A road drawn with the Sculptor's Road tool is an applied edit in
``overrides.json`` (``domain: settlement, action: draw, feature_type: road``)
that :meth:`world.settlement.Settlements.build_author_roads` lays exactly as
drawn on every build; a sea lane is the same record with ``feature_type:
sea_lane``, laid by ``build_author_sea_lanes``. Roads drawn on the blank
canvas, or read from an imported GeoJSON or Azgaar map, used to stay in the
import recipe (``terrain_import_recipe.json`` -> ``drawn_canvas.roads``) and
were only drawn over the finished map: no town reached them, no journey used
them, and the Sculptor could not touch them. An Azgaar map's sea routes were
dropped altogether.

Now they are the same records. The first build that sees them -- a new
world's generation, or the next rebuild of a world made before this -- hands
every one to the world's applied edits and marks the recipe
(:data:`ADOPTED`), so a road the author later removes is not handed over
again. From then on the world's edits are the one place its roads live: the
Sculptor selects, removes and redraws them like any road the author drew, and
the Roads and Sea lanes settings (Generated / Only mine / None) cover them.
The recipe keeps them only as the record of what the import brought; a reseed
or a replicated world starts from that record again, and the record keeps
where they came from (``source``), so a replicated world still says so.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Tuple

from .drawn_rivers import normalise_roads
from .manifest import atomic_write_json, read_json

RECIPE = "terrain_import_recipe.json"
#: Set on the recipe's ``drawn_canvas`` once its roads are the world's edits.
ADOPTED = "roads_adopted"

#: Where a recipe's roads came from: the ``origin`` an adopted road carries,
#: the word in its edit id, and how the Sculptor speaks of it.
ORIGINS = {
    "blank_canvas": ("canvas", "your drawing"),
    "geojson": ("geojson", "your imported GeoJSON"),
    "azgaar": ("azgaar", "your imported Azgaar map"),
    "merak": ("merak", "your imported Merak map"),
}
#: Origins that are a map file the author imported, not their own drawing:
#: the dashboard counts these as "from your map".
IMPORTED = ("geojson", "azgaar", "merak")

#: How the recipe holds each kind of route, its feature type, and the word in
#: its edit id.
KINDS = (("roads", "road", "road"), ("sea_lanes", "sea_lane", "lane"))
#: A railway drawn on the blank canvas rides in its ``roads`` with a railway
#: kind (world/route_kinds.RAIL_KINDS) and becomes a railway edit
#: (``edit_canvas_rail_001``).
RAIL_WORD = "rail"
NOUNS = {"road": ("road", "roads"), "sea_lane": ("sea lane", "sea lanes"),
         "railway": ("railway", "railways")}

#: How near a recipe town a route's end must be drawn to be joined to it: the
#: Road tool's own floor (world/settlement.AUTHOR_ROUTE_JOIN_KM). A joined end
#: is recorded as the Road tool records one (``ends``), so it follows its town
#: on every rebuild.
JOIN_KM = 30.0


def origin_of(drawn: Mapping[str, Any]) -> str:
    """``geojson``, ``azgaar``, ``merak`` or ``blank_canvas``: who drew roads."""
    source = str(drawn.get("source") or "")
    return source if source in ORIGINS else "blank_canvas"


def origin_of_edit(operation: Mapping[str, Any]) -> str | None:
    """Where an applied road or sea lane came from: its ``origin``, else the
    word in its edit id; None for one drawn with the Road tool."""
    origin = operation.get("origin")
    if origin in ORIGINS:
        return str(origin)
    text = str(operation.get("id") or "")
    for name, (word, _where) in ORIGINS.items():
        if any(text.startswith(f"edit_{word}_{kind}_")
               for kind in [row[2] for row in KINDS] + [RAIL_WORD]):
            return name
    return None


def where_from(edit_id: Any, origin: Any = None) -> str | None:
    """How the Sculptor says where an applied route came from; None for the
    Road tool's own."""
    found = origin_of_edit({"id": edit_id, "origin": origin})
    return ORIGINS[found][1] if found else None


def is_recipe_road(operation: Any) -> bool:
    """An applied road or sea lane that came from the import recipe, not the
    Road tool."""
    from .feature_edits import is_author_route
    return is_author_route(operation) and operation.get("origin") in ORIGINS


def _joined_ends(points: List[List[float]], cities: List[Mapping[str, Any]]) -> List[str]:
    """The recipe town each end was drawn on, by name ('' for open country)."""
    from .settlement import ground_km
    ends = []
    for lon, lat in (points[0], points[-1]):
        best = None
        for city in cities:
            try:
                distance = float(ground_km(lon, lat, float(city["lon"]), float(city["lat"]),
                                           6371.0))
            except (KeyError, TypeError, ValueError):
                continue
            if distance <= JOIN_KM and (best is None or distance < best[0]):
                best = (distance, str(city.get("name") or "town"))
        ends.append(best[1] if best else "")
    return ends


def road_operations(drawn: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every road and sea lane of a recipe's drawing as the Road tool's
    applied edit.

    Ids are fixed by origin, kind and order (``edit_canvas_road_001``,
    ``edit_azgaar_lane_002``), so the same recipe always gives the same
    edits. A route keeps the name and rank its file or the canvas gave it;
    none is invented. An end drawn on one of the recipe's towns is joined to
    it, as the Road tool joins one.
    """
    from .drawn_rivers import normalise_cities
    from .route_kinds import RAIL_KINDS
    origin = origin_of(drawn)
    word, where = ORIGINS[origin]
    cities = normalise_cities(drawn.get("cities"))
    operations = []
    for key, base_type, base_kind in KINDS:
        numbers = {}
        for road in normalise_roads(drawn.get(key)):
            rail = base_type == "road" and road.get("road_class") in RAIL_KINDS
            feature_type, kind = ("railway", RAIL_WORD) if rail else (base_type, base_kind)
            numbers[kind] = index = numbers.get(kind, 0) + 1
            noun = NOUNS[feature_type][0]
            points = road["points"]
            middle = points[(len(points) - 1) // 2]
            label = road.get("name") or f"{noun.capitalize()} {index} from {where}"
            operation = {
                "id": f"edit_{word}_{kind}_{index:03d}",
                "domain": "settlement", "action": "draw", "feature_type": feature_type,
                "origin": origin,
                "feature_name": label,
                "feature_action_label": f"Lay {label}",
                "points": [list(point) for point in points],
                "ends": _joined_ends(points, cities),
                "lat": middle[1], "lon": middle[0],
            }
            if feature_type == "road":
                operation["road_class"] = road.get("road_class") or "spur"
            elif feature_type == "railway":
                operation["road_class"] = road["road_class"]
            if road.get("name"):
                operation["name"] = road["name"]
            operations.append(operation)
    return operations


def _drawing(world_dir: str) -> Mapping[str, Any] | None:
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return drawn if isinstance(drawn, Mapping) else None


def pending(world_dir: str) -> List[Dict[str, Any]]:
    """The recipe's roads and sea lanes not yet handed to the world's edits."""
    drawn = _drawing(world_dir)
    if drawn is None or drawn.get(ADOPTED):
        return []
    return road_operations(drawn)


def adopt(world_dir: str, overrides: Mapping[str, Any]
          ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The edits with the recipe's roads added, and the roads that were added.

    Nothing is written: the build saves the edits and calls
    :func:`mark_adopted` at its commit point, so a cancelled build hands
    nothing over.
    """
    from .edit_schema import normalise_overrides
    roads = pending(world_dir)
    out = normalise_overrides(overrides)
    if not roads:
        return out, []
    present = {str(operation.get("id")) for operation in out["feature_removals"]}
    added = [road for road in roads if road["id"] not in present]
    out["feature_removals"] = list(out["feature_removals"]) + added
    return normalise_overrides(out), added


def mark_adopted(world_dir: str) -> None:
    """Say on the recipe that its roads are the world's edits now."""
    path = os.path.join(world_dir, RECIPE)
    recipe = read_json(path, None)
    if not isinstance(recipe, dict) or not isinstance(recipe.get("drawn_canvas"), dict):
        return
    recipe["drawn_canvas"][ADOPTED] = True
    atomic_write_json(path, recipe)


def describe(added: List[Mapping[str, Any]]) -> str:
    """The build log's line for the roads and sea lanes a build handed over."""
    if not added:
        return ""
    where = where_from(added[0].get("id"), added[0].get("origin")) or ""
    parts = []
    for feature_type, (one, many) in NOUNS.items():
        count = sum(1 for row in added if row.get("feature_type") == feature_type)
        if count:
            parts.append(f"{count} {one if count == 1 else many}")
    total = len(added)
    return (f"  {' and '.join(parts)} from {where} "
            f"{'are' if total != 1 else 'is'} now yours to select, remove or redraw "
            "in the Sculptor")


def counts(operations: List[Mapping[str, Any]]) -> Dict[str, int]:
    """The author's roads and sea lanes, by who made them: drawn (the Road
    tool or the blank canvas) or from a map file the author imported."""
    from .feature_edits import is_author_route
    out = {"roads_drawn": 0, "roads_imported": 0,
           "sea_lanes_drawn": 0, "sea_lanes_imported": 0,
           "railways_drawn": 0, "railways_imported": 0}
    for operation in operations:
        if not is_author_route(operation) or operation.get("enabled", True) is False:
            continue
        kind = {"road": "roads", "railway": "railways"}.get(
            operation.get("feature_type"), "sea_lanes")
        made = "imported" if origin_of_edit(operation) in IMPORTED else "drawn"
        out[f"{kind}_{made}"] += 1
    return out
