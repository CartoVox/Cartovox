"""Exact coasts a drawing brought, handed to the world's own edits.

The Draw canvas's Outline tool has Exact shape: filled with it, the coast is
the traced line itself, corner to corner, on the canvas. The built world
used to read only the canvas's heightmap, at its own cell size, so the line
came back a stair of whole cells on the world map and, on every finer map
(the continent, region and disc maps, the HD region), the coast's generated
detail was grown over it: spits, bays and a wobble the author had asked not
to have.

The drawing carries each exact outline's number, corners, fill direction
and Overwrite choice. Land fills become crisp islands; water cuts become
cut_water polygons. A surrounding land bank or an open sea verified on
the canvas can correct the other side of the imported line as well.
The source signatures saved at build commit distinguish a changed drawing
from a coast subsequently disabled or removed in Sculpt.

Nothing here reads settings.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .manifest import atomic_write_json, read_json
from .recipe_roads import RECIPE, origin_of

#: Set on the recipe's ``drawn_canvas`` once its exact coasts are the
#: world's edits.
ADOPTED = "coasts_adopted"
SOURCES = "canvas_coast_sources"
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
    used_numbers = set()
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
        number = coast.get("coast_id")
        if type(number) is int and 0 < number < 2**31 and number not in used_numbers:
            row["coast_id"] = number
            used_numbers.add(number)
        # The canvas found sea all round it (web/world-canvas-files.js).
        if coast.get("water") is True:
            row["water"] = True
            if coast.get("surrounding_land") is True:
                row["surrounding_land"] = True
        elif coast.get("open_sea") is True:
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
    """Every exact coast of the drawing as a durable Sculpt operation.

    Each canvas outline keeps its number through later fills and deletions.
    Drawings without numbers take the original one-based order.
    """
    if origin_of(drawn) != ORIGIN:
        return []
    operations = []
    coasts = normalise_coasts(drawn.get("exact_coasts"), int(drawn.get("canvas_width") or 0))
    reserved = {row["coast_id"] for row in coasts if "coast_id" in row}
    for index, coast in enumerate(coasts, 1):
        number = coast.get("coast_id")
        if number is None:
            number = index
            while number in reserved:
                number += 1
            reserved.add(number)
        corners = _unwrapped(coast["points"])
        lons = [point[0] for point in corners]
        lats = [point[1] for point in corners]
        lat = (min(lats) + max(lats)) / 2.0
        lon = (min(lons) + max(lons)) / 2.0
        operation = {
            "id": f"edit_{WORD}_coast_{number:03d}",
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
        if coast.get("water"):
            operation.update(mode="cut_water", label="cut_water", delta_m=0.0)
            if coast.get("surrounding_land"):
                operation["surrounding_land"] = True
        if coast.get("open_sea"):
            operation["open_sea"] = True
        if coast["overwrite"]:
            operation["overwrite"] = True
            operation["overwrite_group"] = GROUP
        operations.append(operation)
    return operations


def is_recipe_coast(operation: Any) -> bool:
    """An applied coast that belongs to the drawing."""
    return (isinstance(operation, Mapping) and operation.get("mode") in ("island", "cut_water")
            and operation.get("origin") == ORIGIN and operation.get("ground_drawn") is True)


def _drawing(world_dir: str) -> Mapping[str, Any] | None:
    recipe = read_json(os.path.join(world_dir, RECIPE), None)
    drawn = recipe.get("drawn_canvas") if isinstance(recipe, Mapping) else None
    return drawn if isinstance(drawn, Mapping) else None


def _sources(coasts):
    """Sign the drawing-owned geometry independently of the world's radius."""
    return {op["id"]: hashlib.sha256(json.dumps(
        [op["mode"], op["polygon"], bool(op.get("overwrite")), bool(op.get("open_sea")),
         bool(op.get("surrounding_land"))], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        for op in coasts}


def saved_sources(record):
    """Read only bounded canvas edit identities and their SHA-256 signatures."""
    value = record.get(SOURCES)
    if value is None:
        return None
    if (not isinstance(value, dict) or len(value) > MAX_COASTS or any(
            not re.fullmatch(r"edit_canvas_coast_[0-9]{3,10}", str(key))
            or not re.fullmatch(r"[0-9a-f]{64}", str(digest)) for key, digest in value.items())):
        raise ValueError("Invalid drawing coast signatures")
    return dict(value)


def pending(world_dir: str, radius_km: float = 6371.0) -> List[Dict[str, Any]]:
    drawn = _drawing(world_dir)
    if drawn is None:
        return []
    coasts = coast_operations(drawn, radius_km)
    sources = _sources(coasts)
    previous = saved_sources(drawn)
    if previous is None:
        previous = sources if drawn.get(ADOPTED) else {}
    return [op for op in coasts if previous.get(op["id"]) != sources[op["id"]]]


def adopt(world_dir: str, overrides: Mapping[str, Any], radius_km: float = 6371.0
          ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Reconcile drawing edits while respecting edits made in Sculpt.

    A signature remains even if its coast was removed in Sculpt. An unchanged
    drawing therefore leaves that decision alone on reopen and retry.
    """
    from .edit_schema import normalise_overrides
    out = normalise_overrides(overrides)
    drawn = _drawing(world_dir)
    if drawn is None or origin_of(drawn) != ORIGIN:
        return out, []
    coasts = coast_operations(drawn, radius_km)
    sources = _sources(coasts)
    previous = saved_sources(out)
    if previous is None:
        previous = saved_sources(drawn)
    edits = out["elevation_nudges"]
    existing = {op["id"]: op for op in edits if is_recipe_coast(op)}
    if previous is None:
        previous = {}
        if drawn.get(ADOPTED):
            # Previously adopted recipes only kept a boolean. Missing rows
            # may have been removed in Sculpt. Existing rows still identify
            # the original shape if the drawing was edited since.
            previous.update(sources)
            previous.update(_sources(op for op in existing.values() if op.get("polygon")))
    if not (sources or previous or existing):
        return out, []
    out[SOURCES] = sources
    if (sources == previous and list(sources) == list(previous)
            and set(existing) <= sources.keys()):
        return out, []
    other = [op for op in edits if not is_recipe_coast(op)]
    occupied = {op["id"] for op in other}
    changed = [{"id": key, "removed": True} for key in existing if key not in sources]
    revised = []
    for op in coasts:
        key = op["id"]
        if key in occupied:
            continue
        if sources[key] == previous.get(key):
            if key in existing:
                revised.append(existing[key])
            continue
        if key in existing:
            op["enabled"] = existing[key]["enabled"]
        revised.append(op)
        changed.append(op)
    if not changed and list(existing) != [op["id"] for op in revised]:
        changed = list(revised)
    out["elevation_nudges"] = revised + other
    return normalise_overrides(out), changed


def mark_adopted(world_dir: str, sources=None) -> None:
    """Record exactly the drawing accepted by the successful build."""
    path = os.path.join(world_dir, RECIPE)
    recipe = read_json(path, None)
    if not isinstance(recipe, dict) or not isinstance(recipe.get("drawn_canvas"), dict):
        return
    drawn = recipe["drawn_canvas"]
    if sources is None:
        sources = _sources(coast_operations(drawn))
    if (drawn.get(ADOPTED) and drawn.get(SOURCES) == sources
            and list(drawn[SOURCES]) == list(sources)):
        return
    drawn[ADOPTED] = True
    drawn[SOURCES] = sources
    atomic_write_json(path, recipe)


def describe(changes: List[Mapping[str, Any]]) -> str:
    count = len(changes)
    return (f"  Updated {count} exact coast record{'s' if count != 1 else ''} "
            "from your drawing in the Edits list") if count else ""
