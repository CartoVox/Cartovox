"""Exact coasts a drawing brought, handed to the world's own edits.

The Draw canvas's Outline tool has Exact shape: filled with it, the coast is
the traced line itself, corner to corner, on the canvas. The built world
used to read only the canvas's heightmap, at its own cell size, so the line
came back a stair of whole cells on the world map and, on every finer map
(the continent, region and disc maps, the HD region), the coast's generated
detail was grown over it: spits, bays and a wobble the author had asked not
to have.

Now each Exact shape land fill travels with the drawing
(``drawn_canvas.exact_coasts``: its corners in longitude and latitude, and
whether its Overwrite was ticked) and becomes the record Sculpt's Exact
shape makes for a crisp island (world/crisp_coasts.py, ``mode: island``,
``shape: polygon``, ``crisp: true``), handed over as the recipe's roads and
rivers are (world/recipe_roads.py, world/recipe_rivers.py): the first build
that sees them adds them to the world's applied edits and marks the recipe
(:data:`ADOPTED`), so a coast the author later removes in the Edits list is
not handed over again. The record says its ground was drawn with it
(``ground_drawn``): the heights inside are the canvas's own, and the island
makes only its edge, so every map draws the coast as the drawn line. A
coast the canvas has open sea all round (``open_sea``) also puts the cells
beside the line under the sea: the importer's resampling reads the drawing's
land a cell wider than drawn, and without this the coast would stand a cell
outside the line all the way round.

A Cut water outline with Exact shape has no Sculpt record to become (an
island's edge has land inside it), so it builds from the heightmap as before.

Nothing here reads settings.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .manifest import atomic_write_json, read_json
from .recipe_roads import RECIPE, origin_of

#: Set on the recipe's ``drawn_canvas`` once its exact coasts are the
#: world's edits.
ADOPTED = "coasts_adopted"
#: Where an adopted coast came from, and the word in its edit id.
ORIGIN = "blank_canvas"
WORD = "canvas"
#: The canvas holds this many outlines at most (web/world-canvas-settings.js
#: MAX_OUTLINES), and a drawn island this many corners
#: (world/terrain_protection.MAX_POLYGON_VERTICES).
MAX_COASTS = 64
MAX_SOURCE_POINTS = 600
#: The summit an island record needs; with drawn ground it raises nothing
#: but its edge (world/crisp_coasts.ground_drawn), so the least there is.
SUMMIT_M = 50.0
#: Islands placed from one drawing spare each other when they overwrite
#: (world/crisp_coasts.overwrite_group).
GROUP = "canvas_drawing"
#: The straightest a simplified coast stays to the traced one, in canvas
#: pixels, before it is loosened to fit the corner limit.
TOLERANCE_PX = 0.25


def _corner_limit() -> int:
    from .terrain_protection import MAX_POLYGON_VERTICES
    return MAX_POLYGON_VERTICES


def _offline(point, start, end) -> float:
    """How far ``point`` lies from the segment ``start``-``end``."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    if length <= 0.0:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    t = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length))
    return math.hypot(point[0] - start[0] - t * dx, point[1] - start[1] - t * dy)


def _simplified(points: Sequence[Sequence[float]], tolerance: float) -> List[List[float]]:
    """The closed outline's corners that matter: Douglas-Peucker from its
    first corner and the one furthest from it, so a square traced with many
    points keeps its four corners and nothing between them."""
    count = len(points)
    if count <= 3:
        return [list(point) for point in points]
    far = max(range(count), key=lambda index: math.hypot(
        points[index][0] - points[0][0], points[index][1] - points[0][1]))
    keep = {0, far}
    # Each half of the ring, (start, end) as indices round it.
    stack = [(0, far), (far, count)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            continue
        a, b = points[start], points[end % count]
        best, at = -1.0, start
        for index in range(start + 1, end):
            distance = _offline(points[index], a, b)
            if distance > best:
                best, at = distance, index
        if best > tolerance:
            keep.add(at)
            stack.extend(((start, at), (at, end)))
    return [list(points[index]) for index in sorted(keep)]


def _corners(points: List[List[float]], canvas_width: int) -> List[List[float]]:
    """The outline in at most the corner limit, as straight as it can stay."""
    pixel = 360.0 / max(1, canvas_width or 2048)
    tolerance = TOLERANCE_PX * pixel
    corners = _simplified(points, tolerance)
    while len(corners) > _corner_limit():
        tolerance *= 1.5
        corners = _simplified(points, tolerance)
    return corners


def _unwrapped(points: List[List[float]]) -> List[List[float]]:
    """Longitudes carried on from the previous corner, so an outline over
    the canvas's east-west seam is one shape."""
    out = [list(points[0])]
    for lon, lat in points[1:]:
        while lon - out[-1][0] > 180.0:
            lon -= 360.0
        while lon - out[-1][0] < -180.0:
            lon += 360.0
        out.append([lon, lat])
    return out


def normalise_coasts(raw: Any, canvas_width: int = 0) -> List[Dict[str, Any]]:
    """Bounded ``{"points": [[lon, lat], ...], "overwrite": bool}`` rows (and
    ``open_sea`` when the canvas has sea all round one): the canvas's Exact
    shape land fills, each at most the corner limit."""
    from .drawn_rivers import _coordinate
    coasts: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return coasts
    for coast in raw:
        if not isinstance(coast, Mapping):
            continue
        source = coast.get("points")
        if not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        points = [list(point) for point in
                  (_coordinate(entry) for entry in list(source)[:MAX_SOURCE_POINTS]) if point]
        if len(points) < 3:
            continue
        corners = _corners(_unwrapped(points), int(canvas_width or 0))
        if len(corners) < 3:
            continue
        row = {
            "points": [[round(((lon + 180.0) % 360.0) - 180.0, 4), round(lat, 4)]
                       for lon, lat in corners],
            "overwrite": coast.get("overwrite") is True,
        }
        # The canvas found sea all round it (web/world-canvas-files.js).
        if coast.get("open_sea") is True:
            row["open_sea"] = True
        coasts.append(row)
        if len(coasts) >= MAX_COASTS:
            break
    return coasts


def _reach_km(corners: List[List[float]], lat: float, lon: float, radius_km: float) -> float:
    """The furthest corner from the centre, on the ground."""
    reach = 10.0
    for corner_lon, corner_lat in corners:
        a, b = math.radians(lat), math.radians(corner_lat)
        dlon = math.radians(corner_lon - lon)
        cosine = math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(dlon)
        reach = max(reach, math.acos(max(-1.0, min(1.0, cosine))) * radius_km)
    return reach


def coast_operations(drawn: Mapping[str, Any], radius_km: float = 6371.0
                     ) -> List[Dict[str, Any]]:
    """Every exact coast of a recipe's drawing as Sculpt's crisp island.

    Ids are fixed by order (``edit_canvas_coast_001``), so the same drawing
    always gives the same edits.
    """
    if origin_of(drawn) != ORIGIN:
        return []
    operations = []
    for index, coast in enumerate(normalise_coasts(
            drawn.get("exact_coasts"), int(drawn.get("canvas_width") or 0)), 1):
        corners = _unwrapped(coast["points"])
        lons = [point[0] for point in corners]
        lats = [point[1] for point in corners]
        lat = (min(lats) + max(lats)) / 2.0
        lon = (min(lons) + max(lons)) / 2.0
        operation = {
            "id": f"edit_{WORD}_coast_{index:03d}",
            "mode": "island", "shape": "polygon",
            "polygon": [{"lat": point[1], "lon": point[0]} for point in coast["points"]],
            "lat": round(lat, 4), "lon": round(((lon + 180.0) % 360.0) - 180.0, 4),
            "radius_km": round(_reach_km(corners, lat, lon, float(radius_km)), 1),
            "delta_m": SUMMIT_M,
            "crisp": True,
            "ground_drawn": True,
            "origin": ORIGIN,
            "label": "island",
        }
        if coast.get("open_sea"):
            operation["open_sea"] = True
        if coast["overwrite"]:
            operation["overwrite"] = True
            operation["overwrite_group"] = GROUP
        operations.append(operation)
    return operations


def is_recipe_coast(operation: Any) -> bool:
    """An applied island that came from the drawing's exact coasts."""
    return (isinstance(operation, Mapping) and operation.get("mode") == "island"
            and operation.get("origin") == ORIGIN and operation.get("ground_drawn") is True)


def _drawing(world_dir: str) -> Mapping[str, Any] | None:
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return drawn if isinstance(drawn, Mapping) else None


def pending(world_dir: str, radius_km: float = 6371.0) -> List[Dict[str, Any]]:
    """The drawing's exact coasts not yet handed to the world's edits."""
    drawn = _drawing(world_dir)
    if drawn is None or drawn.get(ADOPTED):
        return []
    return coast_operations(drawn, radius_km)


def adopt(world_dir: str, overrides: Mapping[str, Any], radius_km: float = 6371.0
          ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The edits with the drawing's exact coasts first among the terrain
    edits, and the coasts that were added.

    First, because they are the drawing's ground: an island or a stroke the
    author makes later in Sculpt is made on them. Nothing is written: the
    build saves the edits and calls :func:`mark_adopted` at its commit
    point, so a cancelled build hands nothing over.
    """
    from .edit_schema import normalise_overrides
    coasts = pending(world_dir, radius_km)
    out = normalise_overrides(overrides)
    if not coasts:
        return out, []
    present = {str(operation.get("id")) for operation in out["elevation_nudges"]}
    added = [coast for coast in coasts if coast["id"] not in present]
    out["elevation_nudges"] = added + list(out["elevation_nudges"])
    return normalise_overrides(out), added


def mark_adopted(world_dir: str) -> None:
    """Say on the recipe that its exact coasts are the world's edits now."""
    path = os.path.join(world_dir, RECIPE)
    recipe = read_json(path, None)
    if not isinstance(recipe, dict) or not isinstance(recipe.get("drawn_canvas"), dict):
        return
    recipe["drawn_canvas"][ADOPTED] = True
    atomic_write_json(path, recipe)


def describe(added: List[Mapping[str, Any]]) -> str:
    """The build log's line for the exact coasts a build handed over."""
    if not added:
        return ""
    count = len(added)
    return (f"  {count} exact coast{'' if count == 1 else 's'} from your drawing "
            f"{'are' if count != 1 else 'is'} now in the Edits list: the coast follows "
            "the drawn line on every map")
