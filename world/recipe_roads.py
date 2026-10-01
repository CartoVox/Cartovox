"""Roads a drawing or a map file brought, handed to the world's own edits.

A road drawn with the Sculptor's Road tool is an applied edit in
``overrides.json`` (``domain: settlement, action: draw, feature_type: road``)
that :meth:`world.settlement.Settlements.build_author_roads` lays exactly as
drawn on every build. Roads drawn on the blank canvas, or read from an
imported GeoJSON or Azgaar map, used to stay in the import recipe
(``terrain_import_recipe.json`` -> ``drawn_canvas.roads``) and were only
drawn over the finished map: no town reached them, no journey used them, and
the Sculptor could not touch them.

Now they are the same records. The first build that sees them -- a new
world's generation, or the next rebuild of a world made before this -- hands
every one to the world's applied edits and marks the recipe
(:data:`ADOPTED`), so a road the author later removes is not handed over
again. From then on the world's edits are the one place its roads live: the
Sculptor selects, removes and redraws them like any road the author drew, and
the Roads setting (Generated / Only the roads I draw / No roads) covers them.
The recipe keeps them only as the record of what the import brought; a reseed
or a replicated world starts from that record again.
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
}


def origin_of(drawn: Mapping[str, Any]) -> str:
    """``geojson``, ``azgaar`` or ``blank_canvas``: who drew a recipe's roads."""
    source = str(drawn.get("source") or "")
    return source if source in ORIGINS else "blank_canvas"


def where_from(edit_id: Any) -> str | None:
    """Where an applied road came from, by its edit id; None for the Road tool's."""
    text = str(edit_id or "")
    for word, where in ORIGINS.values():
        if text.startswith(f"edit_{word}_road_"):
            return where
    return None


def is_recipe_road(operation: Any) -> bool:
    """An applied road that came from the import recipe, not the Road tool."""
    return (isinstance(operation, Mapping) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw" and operation.get("feature_type") == "road"
            and operation.get("origin") in ORIGINS)


def road_operations(drawn: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every road of a recipe's drawing as the Road tool's applied edit.

    Ids are fixed by origin and order (``edit_canvas_road_001``), so the same
    recipe always gives the same edits. A road keeps the name and rank its
    file gave it; a canvas road has neither and gets none invented.
    """
    origin = origin_of(drawn)
    word, where = ORIGINS[origin]
    operations = []
    for index, road in enumerate(normalise_roads(drawn.get("roads")), 1):
        points = road["points"]
        middle = points[(len(points) - 1) // 2]
        label = road.get("name") or f"Road {index} from {where}"
        operation = {
            "id": f"edit_{word}_road_{index:03d}",
            "domain": "settlement", "action": "draw", "feature_type": "road",
            "origin": origin,
            "feature_name": label,
            "feature_action_label": f"Lay {label}",
            "road_class": road.get("road_class") or "spur",
            "points": [list(point) for point in points],
            "lat": middle[1], "lon": middle[0],
        }
        if road.get("name"):
            operation["name"] = road["name"]
        operations.append(operation)
    return operations


def _drawing(world_dir: str) -> Mapping[str, Any] | None:
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return drawn if isinstance(drawn, Mapping) else None


def pending(world_dir: str) -> List[Dict[str, Any]]:
    """The recipe's roads not yet handed to the world's edits."""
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
    """The build log's line for the roads a build handed over."""
    count = len(added)
    where = ORIGINS[str(added[0].get("origin"))][1] if added else ""
    return (f"  {count} road{'s' if count != 1 else ''} from {where} "
            f"{'are' if count != 1 else 'is'} now {'roads' if count != 1 else 'a road'} "
            "you can select, remove or redraw in the Sculptor")
