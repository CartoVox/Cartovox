"""Rivers a drawing or a map file brought, handed to the world's own edits.

A river drawn with the Sculptor's River line tool is an applied edit in
``overrides.json`` (``domain: hydrology, action: draw, feature_type:
river``) that the water solve holds on every build (world/river_inclusion.py):
the routing carries its water along the line wherever the ground lets it run
downhill, and the erosion passes cut its valley. Rivers drawn on the blank
canvas, or read off an imported map (GeoJSON, Azgaar, Merak, traced from
a picture, or a river guide: world/river_guide.py), used to stay in the import recipe and were cut into the ground
as trenches before the solve (the old ``force_channels``): a different model
from the tool's, which the Sculptor could not touch.

Now they are the same records, handed over as the recipe's roads are
(world/recipe_roads.py). The first build that sees them -- a new world's
generation, or the next rebuild of a world made before this -- adds every
river the author asked the world to keep (``rivers_mode``/``mode``
``author``) to the world's applied edits and marks the recipe
(:data:`ADOPTED`), so a river the author later deletes is not handed over
again. Rivers the author left to the simulation stay a record the world is
measured against (world/drawn_rivers.evaluate_from_recipe), and so do all of
them when the author asked for their ground as supplied: holding a line
cuts a valley, and that ground was promised as it is.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Tuple

from .manifest import atomic_write_json, read_json
from .recipe_roads import ORIGINS as DRAWN_ORIGINS, RECIPE, origin_of

#: Set on the recipe's ``drawn_canvas`` and ``map_rivers`` once their rivers
#: are the world's edits.
ADOPTED = "rivers_adopted"

#: Where a recipe's rivers came from: the ``origin`` an adopted line carries,
#: the word in its edit id, and how the River line tool speaks of it.
ORIGINS = {**DRAWN_ORIGINS, "imported-map": ("map", "your imported map"),
           "river-guide": ("guide", "your river guide")}
#: Recipe sections that carry rivers, in the order their rivers are listed.
SECTIONS = ("drawn_canvas", "map_rivers", "river_guide")


def is_recipe_river(operation: Any) -> bool:
    """An applied river line that came from the import recipe, not the tool."""
    from .river_inclusion import is_line
    return is_line(operation) and operation.get("origin") in ORIGINS


def _operation(points: List[List[float]], origin: str, index: int) -> Dict[str, Any]:
    word, where = ORIGINS[origin]
    label = f"River {index} from {where}"
    middle = points[(len(points) - 1) // 2]
    return {
        "id": f"edit_{word}_river_{index:03d}",
        "domain": "hydrology", "action": "draw", "feature_type": "river",
        "origin": origin,
        "feature_name": label,
        "feature_action_label": f"Draw {label}",
        "points": [list(point) for point in points],
        "lat": middle[1], "lon": middle[0],
    }


def _rivers(recipe: Mapping[str, Any]):
    """Every river a recipe holds, as ``(section, origin, index, points,
    held)``: ``held`` when the author asked the world to keep it."""
    from .drawn_rivers import normalise_rivers
    drawn = recipe.get("drawn_canvas")
    if isinstance(drawn, Mapping):
        origin = origin_of(drawn)
        held = str(drawn.get("rivers_mode") or "author") == "author"
        for index, river in enumerate(normalise_rivers(drawn.get("rivers")), 1):
            yield "drawn_canvas", origin, index, river["points"], held
    guide = recipe.get("river_guide")
    read = recipe.get("map_rivers")
    # A river guide draws the rivers; lines also read off the main map
    # would only lie beside its own.
    if (isinstance(read, Mapping) and read.get("enabled") is not False
            and not isinstance(guide, Mapping)):
        from .map_rivers import MAX_RIVERS, as_geometry
        placed = read.get("placed")
        if not placed:
            placed = as_geometry(read)
        held = str(read.get("mode") or "author") == "author"
        for index, river in enumerate(normalise_rivers(placed, limit=MAX_RIVERS), 1):
            yield "map_rivers", "imported-map", index, river["points"], held
    if isinstance(guide, Mapping):
        # Every river a guide draws is the author's, held as drawn.
        from .river_guide import MAX_RIVERS, as_geometry
        placed = (guide.get("placed") or {}).get("rivers") if isinstance(
            guide.get("placed"), Mapping) else None
        for index, river in enumerate(normalise_rivers(
                placed or as_geometry(guide)["rivers"], limit=MAX_RIVERS), 1):
            yield "river_guide", "river-guide", index, river["points"], True


def river_operations(recipe: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every river the recipe asks the world to keep, not yet handed over, as
    the River line tool's applied edit.

    Ids are fixed by origin and order (``edit_canvas_river_001``,
    ``edit_map_river_002``), so the same recipe always gives the same edits.
    """
    return [_operation(points, origin, index)
            for section, origin, index, points, held in _rivers(recipe)
            if held and not recipe[section].get(ADOPTED)]


def recorded(world_dir: str, *, ground_kept: bool = False) -> List[Dict[str, Any]]:
    """Every river the import brought, as the record the world is measured
    against (world/drawn_rivers.evaluate_from_recipe): its ``points``, the
    ``id`` of the river line it was handed over as, and ``forced`` when the
    author asked the world to keep it. With ``ground_kept`` (the author's
    ground as supplied) none is kept: water runs where their heights send
    it, and the lines are measured against it."""
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    if not isinstance(recipe, Mapping):
        return []
    rows = []
    for _section, origin, index, points, held in _rivers(recipe):
        row = {"points": points, "origin": origin,
               "id": _operation(points, origin, index)["id"],
               "forced": held and not ground_kept}
        if ground_kept:
            row["ground_kept"] = True
        rows.append(row)
    return rows


def pending(world_dir: str, *, ground_kept: bool = False) -> List[Dict[str, Any]]:
    """The recipe's rivers not yet handed to the world's edits."""
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    if not isinstance(recipe, Mapping) or ground_kept:
        return []
    return river_operations(recipe)


def adopt(world_dir: str, overrides: Mapping[str, Any], *, ground_kept: bool = False
          ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The edits with the recipe's rivers added, and the rivers that were added.

    Nothing is written: the build saves the edits and calls
    :func:`mark_adopted` at its commit point, so a cancelled build hands
    nothing over.
    """
    from .edit_schema import normalise_overrides
    rivers = pending(world_dir, ground_kept=ground_kept)
    out = normalise_overrides(overrides)
    if not rivers:
        return out, []
    present = {str(operation.get("id")) for operation in out["feature_removals"]}
    added = [river for river in rivers if river["id"] not in present]
    out["feature_removals"] = list(out["feature_removals"]) + added
    return normalise_overrides(out), added


def mark_adopted(world_dir: str) -> None:
    """Say on the recipe that its rivers are the world's edits now."""
    path = os.path.join(world_dir, RECIPE)
    recipe = read_json(path, None)
    if not isinstance(recipe, dict):
        return
    for key in SECTIONS:
        if isinstance(recipe.get(key), dict):
            recipe[key][ADOPTED] = True
    atomic_write_json(path, recipe)


def describe(added: List[Mapping[str, Any]]) -> str:
    """The build log's line for the rivers a build handed over."""
    if not added:
        return ""
    count = len(added)
    origins = {str(row.get("origin")) for row in added}
    where = ORIGINS[origins.pop()][1] if len(origins) == 1 else "your drawing and map"
    return (f"  {count} river{'' if count == 1 else 's'} from {where} "
            f"{'are' if count != 1 else 'is'} now held as river lines: edit or delete "
            f"{'them' if count != 1 else 'it'} with the Sculptor's River line tool")
