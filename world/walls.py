"""Walls the author draws: a long, narrow, built wall drawn as a line.

A tester's world has "pretty much the great wall of china but in the ocean".
At world scale a cell is tens of kilometres wide, so a wall carved into the
height field would be a ridge fifty kilometres across. A wall is therefore a
drawn line feature, not terrain: it is kept in the record a drawn road is
kept in (``domain: settlement, action: draw``, ``feature_type: wall``), laid
exactly where it was drawn over sea and land alike, and drawn by every map
in one symbol of its own (world/route_kinds.py).

It is not a route. It joins no town, has no pace, and neither ships nor
travellers take it or are stopped by it: a sea wall does not block the sea
lanes, which the Wall tool's help says. So it stays out of the transport
record (world/transport_facts.py) and out of everything that reads it.

A world with no wall writes nothing here, so it saves exactly what it
always has (:data:`SAVED_FILE` is written only when a wall is drawn).
"""

from __future__ import annotations

import math
import os
import zlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import atomic_write_json, read_json

#: The walls a rebuild laid, for everything that reads a saved world.
SAVED_FILE = "walls.json"
SCHEMA_VERSION = 1
#: A wall the author drew is known by the edit that drew it.
WALL_PREFIX = "settlement:wall:drawn:"
#: As many walls, and points in each, as a world holds drawn roads.
MAX_WALLS = 64

#: What an unnamed wall is called, in the world's old tongue
#: ("{s}" is a word of that tongue).
NAME_PATTERNS = {
    "great_wall": ("The {s} Wall", "The Great Wall of {s}", "{s} Wall"),
    "sea_wall": ("The {s} Sea Wall", "The {s} Mole", "{s} Breakwater"),
    "earthwork": ("The {s} Dyke", "{s} Dyke", "The {s} Bank"),
}


def is_author_wall(operation: Any) -> bool:
    """A wall the author drew with the Sculptor's Wall tool."""
    return (isinstance(operation, Mapping) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw" and operation.get("feature_type") == "wall")


def author_wall(operation: Mapping[str, Any]) -> Optional[dict]:
    """One drawn wall as the settlements lay it, or None when it has no line.

    The line is bounded and read as a drawn road's is
    (world/drawn_rivers.normalise_roads); the name and the kind are the
    author's, the kind kept in ``road_class`` as a road's is.
    """
    from .drawn_rivers import normalise_roads
    from .route_kinds import wall_kind
    rows = normalise_roads([{"points": operation.get("points")}])
    if not rows:
        return None
    return {"id": str(operation.get("id") or ""), "points": rows[0]["points"],
            "name": str(operation.get("name") or "").strip()[:120],
            "road_class": wall_kind(operation.get("road_class"))}


def configure_author_walls(settlement, operations: Iterable[Mapping[str, Any]]) -> None:
    """Hand the settlements every enabled wall the author drew, in drawing order."""
    from .edit_schema import enabled_operations
    walls, invalid = [], []
    for operation in enabled_operations(operations):
        if not is_author_wall(operation):
            continue
        wall = author_wall(operation)
        if wall is None:
            invalid.append(str(operation.get("id")))
            continue
        walls.append(wall)
    settlement.author_walls = walls[:MAX_WALLS]
    settlement.author_wall_invalid = invalid


def lay_walls(settlement) -> None:
    """Lay the author's walls exactly as drawn: the cells under each line
    (for selecting and inspecting it) and the line itself (for drawing it).

    Nothing is solved and no end is taken to a town. The parallel lists are
    ``walls`` (cells), ``wall_points`` (the drawn line, [lon, lat]),
    ``wall_class``, ``wall_drawn`` and ``wall_names``.
    """
    from .drawn_rivers import river_cells
    from .route_kinds import wall_kind
    land = np.asarray(settlement.land, dtype=bool)
    height, width = land.shape
    settlement.walls, settlement.wall_points, settlement.wall_class = [], [], []
    settlement.wall_drawn, settlement.wall_names = [], []
    results = {}
    for wall in getattr(settlement, "author_walls", None) or []:
        key = str(wall.get("id") or "")
        points = [[float(lon), float(lat)] for lon, lat in wall.get("points") or []]
        cells = river_cells(points, width, height) if len(points) >= 2 else []
        if len(cells) < 2:
            results[key] = {"status": "invalid"}
            continue
        rows, cols = np.asarray(cells).T
        results[key] = {"status": "applied", "cells": len(cells),
                        "land_share": round(float(np.mean(land[rows, cols])), 3)}
        settlement.walls.append(np.asarray(cells, dtype=int))
        settlement.wall_points.append(points)
        settlement.wall_class.append(wall_kind(wall.get("road_class")))
        settlement.wall_drawn.append(key)
        settlement.wall_names.append(str(wall.get("name") or "").strip() or None)
    for key in getattr(settlement, "author_wall_invalid", None) or []:
        results[key] = {"status": "invalid"}
    settlement.author_wall_results = results


def report_author_walls(settlement, operations: Iterable[Mapping[str, Any]]) -> list:
    """Say, wall by wall, whether each drawn wall was laid."""
    from .edit_schema import enabled_operations
    from .feature_edits import _result
    results = getattr(settlement, "author_wall_results", None) or {}
    reports = []
    for operation in enabled_operations(operations):
        if not is_author_wall(operation):
            continue
        row = results.get(str(operation.get("id"))) or {"status": "invalid"}
        extra = {"land_share": row["land_share"]} if "land_share" in row else {}
        reports.append(_result(operation, row.get("status", "invalid"), int(row.get("cells", 0)),
                               action="draw", **extra))
    return reports


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def _taken(named: Mapping[str, Any]) -> set:
    taken = set()
    for bucket in named.values():
        if isinstance(bucket, Mapping):
            taken.update(str(value).casefold() for value in bucket.values()
                         if isinstance(value, str))
    return taken


def _world_tongue(named: Mapping[str, Any]) -> Optional[str]:
    """The world's old tongue, the one its oldest names are in.

    Not the tongue of the realm the wall stands in: realms move with every
    sculpt and are drawn afresh by a resolution upgrade, and a wall's name
    must not move with them (measured: a Sketch-to-Quick upgrade put the
    same wall in another realm's tongue)."""
    families = named.get("languages") if isinstance(named.get("languages"), Mapping) else {}
    intent = named.get("language_intent") if isinstance(named.get("language_intent"), Mapping) else {}
    return intent.get("ancient_family") or next(iter(families.values()), None)


def name_walls(settlement, named: Mapping[str, Any], seed: int, world_dir: str) -> None:
    """Give each wall the author left unnamed a name in the world's old
    tongue: "The Varn Wall", "The Osk Mole", "Tavi Dyke".

    Drawn from the world's seed and the edit that drew the wall, so every
    rebuild, Update to this version and resolution upgrade calls it the same;
    a name the author gives always wins. A world with no tongue of its own
    (an imported map, say) numbers its walls instead.
    ``settlement.wall_name_roots`` keeps each generated name's meaning.
    """
    walls = list(getattr(settlement, "walls", None) or [])
    settlement.wall_name_roots = [None] * len(walls)
    if not walls:
        return
    from .route_kinds import route_noun
    # The author's own names, from the records: asked twice (a rebuild that
    # resumes from a saved simulation), the names come out the same.
    given = {str(wall.get("id") or ""): str(wall.get("name") or "").strip()
             for wall in getattr(settlement, "author_walls", None) or []}
    settlement.wall_names = [given.get(key) or None for key in settlement.wall_drawn]
    taken = _taken(named)
    taken.update(str(name).casefold() for name in settlement.wall_names if name)
    specs = {}
    try:
        from .tongues import specs_from_world_dir
        specs = specs_from_world_dir(world_dir)
    except (OSError, ValueError, TypeError, ImportError):
        specs = {}
    languages: Dict[str, Any] = {}
    family = _world_tongue(named)
    for index in range(len(walls)):
        if settlement.wall_names[index]:
            continue
        key = settlement.wall_drawn[index]
        kind = settlement.wall_class[index]
        named_here = _tongue_name(family, kind, key, int(seed), specs, languages, taken)
        if named_here is None:
            settlement.wall_names[index] = f"{route_noun('wall').capitalize()} {index + 1}"
            continue
        settlement.wall_names[index] = named_here["name"]
        settlement.wall_name_roots[index] = {
            key: value for key, value in named_here.items() if key != "name" and value}
        taken.add(named_here["name"].casefold())


def _tongue_name(family: Optional[str], kind: str, key: str, seed: int, specs, languages,
                 taken: set) -> Optional[dict]:
    if not family:
        return None
    from .names import FAMILIES, Language, installed_tongues
    patterns = NAME_PATTERNS.get(kind, NAME_PATTERNS["great_wall"])
    try:
        with installed_tongues(specs):
            if family not in FAMILIES and family not in specs:
                return None
            language = languages.get(family)
            if language is None:
                language = languages[family] = Language(
                    family, zlib.crc32(f"{seed}:walls:{family}".encode()))
            for attempt in range(8):
                draw = np.random.default_rng(zlib.crc32(f"{seed}:wall-name:{key}:{attempt}".encode()))
                composed = language.compose(draw, "range")
                stem = str(composed.get("stem") or "").strip()
                if not stem:
                    continue
                full = patterns[int(draw.integers(len(patterns)))].format(s=stem)
                if full.casefold() in taken:
                    continue
                return {"name": full, "name_meaning": composed.get("gloss"),
                        "name_say": composed.get("say"), "name_language": family}
    except (KeyError, ValueError, TypeError, ImportError):
        return None
    return None


# ---------------------------------------------------------------------------
# Lines on the map
# ---------------------------------------------------------------------------

def wall_segments(points: Sequence[Sequence[float]]) -> List[List[List[float]]]:
    """A drawn wall as [lon, lat] runs, walked a degree at a time the short
    way round and cut at the date line, so every map and export draws the
    same line the Sculptor showed."""
    dense: List[List[float]] = []
    for start, end in zip(points, points[1:]):
        lon0, lat0 = float(start[0]), float(start[1])
        dlon = float(end[0]) - lon0
        if dlon > 180.0:
            dlon -= 360.0
        elif dlon < -180.0:
            dlon += 360.0
        dlat = float(end[1]) - lat0
        steps = max(1, int(math.ceil(max(abs(dlon), abs(dlat)))))
        if not dense:
            dense.append([lon0, lat0])
        for step in range(1, steps + 1):
            dense.append([lon0 + dlon * step / steps, lat0 + dlat * step / steps])
    runs: List[List[List[float]]] = []
    current: List[List[float]] = []
    for lon, lat in dense:
        wrapped = (lon + 180.0) % 360.0 - 180.0
        if current and abs(wrapped - current[-1][0]) > 180.0:
            # Cut where the line crosses the date line, on the line itself.
            last = current[-1]
            edge = 180.0 if last[0] > 0 else -180.0
            span = (wrapped + (360.0 if edge > 0 else -360.0)) - last[0]
            share = (edge - last[0]) / span if span else 0.0
            cross = last[1] + (lat - last[1]) * share
            current.append([edge, cross])
            runs.append(current)
            current = [[-edge, cross]]
        current.append([wrapped, lat])
    if len(current) >= 2:
        runs.append(current)
    return [run for run in runs if len(run) >= 2]


def wall_records(settlement, grid) -> List[dict]:
    """Every laid wall as the saved world keeps it."""
    from .measurements import route_length_km
    from .route_kinds import WALL_KIND_LABELS
    land = np.asarray(getattr(settlement, "land", None), dtype=bool)
    roots = list(getattr(settlement, "wall_name_roots", None) or [])
    rows = []
    for index, cells in enumerate(getattr(settlement, "walls", None) or []):
        cells = np.asarray(cells, dtype=int).reshape(-1, 2)
        on_land = land[cells[:, 0], cells[:, 1]] if land.ndim == 2 else np.zeros(len(cells), bool)
        key = settlement.wall_drawn[index]
        kind = settlement.wall_class[index]
        record = {
            "id": f"{WALL_PREFIX}{key}", "edit_id": key, "number": index + 1,
            "name": settlement.wall_names[index] or f"Wall {index + 1}",
            "kind": kind, "kind_label": WALL_KIND_LABELS.get(kind, "Wall"),
            "points": [[round(float(lon), 4), round(float(lat), 4)]
                       for lon, lat in settlement.wall_points[index]],
            "cells": cells.tolist(),
            "length_km": round(_points_km(settlement.wall_points[index], grid.radius_km, grid), 1),
            "cell_length_km": round(route_length_km(grid, cells), 1),
            "land_share": round(float(on_land.mean()), 3) if len(on_land) else 0.0,
            "crosses_coast": bool(on_land.any() and not on_land.all()),
        }
        if index < len(roots) and roots[index]:
            record.update(roots[index])
        rows.append(record)
    return rows


def _points_km(points: Sequence[Sequence[float]], radius_km: float, grid=None) -> float:
    """A drawn line's length: great circles, or straight across a flat
    world's sheet when ``grid`` is its plane (world/planar_grid.py)."""
    from .settlement import ground_km
    total = 0.0
    if getattr(grid, "plane", False):
        from .planar_grid import sheet_of
        sheet = sheet_of(grid)
        for start, end in zip(points, points[1:]):
            total += sheet.km(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        return total
    for start, end in zip(points, points[1:]):
        total += float(ground_km(float(start[0]), float(start[1]),
                                 float(end[0]), float(end[1]), radius_km))
    return total


def write_saved_walls(world_dir: str, settlement, grid) -> None:
    """Save the walls a rebuild laid, or take away a file a world whose last
    wall was removed still has; a world that never had one writes nothing."""
    path = os.path.join(world_dir, SAVED_FILE)
    rows = wall_records(settlement, grid)
    if not rows:
        if os.path.exists(path):
            os.remove(path)
        return
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION,
                             "grid": {"width": int(grid.w), "height": int(grid.h)},
                             "walls": rows}, compact=True)


def saved_walls(world_dir: str) -> List[dict]:
    """The walls a saved world holds; none for a world that has none."""
    data = read_json(os.path.join(world_dir, SAVED_FILE), {}) or {}
    if not isinstance(data, Mapping) or data.get("schema_version") != SCHEMA_VERSION:
        return []
    return [row for row in data.get("walls") or [] if isinstance(row, Mapping)
            and isinstance(row.get("points"), list) and len(row["points"]) >= 2]


def saved_settlement_walls(world_dir: str) -> Dict[str, list]:
    """A saved world's walls as the settlement lists the maps read."""
    rows = saved_walls(world_dir)
    return {"walls": [np.asarray(row.get("cells") or [], dtype=int).reshape(-1, 2) for row in rows],
            "wall_points": [list(row["points"]) for row in rows],
            "wall_class": [str(row.get("kind") or "great_wall") for row in rows],
            "wall_drawn": [str(row.get("edit_id") or "") for row in rows],
            "wall_names": [str(row.get("name") or "") for row in rows]}


def wall_features(settlement, grid) -> List[dict]:
    """The walls as GeoJSON lines: the line the author drew, cut at the date
    line, with its name, kind and length."""
    from .route_kinds import WALL_KIND_LABELS
    out = []
    for index, points in enumerate(getattr(settlement, "wall_points", None) or []):
        kind = settlement.wall_class[index]
        runs = wall_segments(points)
        if not runs:
            continue
        geometry = ({"type": "LineString", "coordinates": runs[0]} if len(runs) == 1
                    else {"type": "MultiLineString", "coordinates": runs})
        out.append({"type": "Feature", "geometry": _rounded(geometry),
                    "properties": {
                        "id": f"wall_{index + 1}", "name": settlement.wall_names[index]
                        or f"Wall {index + 1}", "type": "Wall", "wall_kind": kind,
                        "kind_label": WALL_KIND_LABELS.get(kind, "Wall"), "source": "author",
                        "edit_id": settlement.wall_drawn[index],
                        "length_km": round(_points_km(points, float(grid.radius_km), grid), 1)}})
    return out


def _rounded(geometry: dict) -> dict:
    def point(value):
        return [round(float(value[0]), 4), round(float(value[1]), 4)]
    coordinates = geometry["coordinates"]
    if geometry["type"] == "LineString":
        return {"type": "LineString", "coordinates": [point(value) for value in coordinates]}
    return {"type": geometry["type"],
            "coordinates": [[point(value) for value in run] for run in coordinates]}


def is_wall_feature(row: Any) -> bool:
    return (isinstance(row, Mapping)
            and str((row.get("properties") or {}).get("type") or "") == "Wall"
            and (row.get("geometry") or {}).get("type") in ("LineString", "MultiLineString"))
