"""Canals the author cuts: a ship canal across an isthmus, a Suez or a Panama.

A canal is drawn with the Sculptor's Road tool (its Kind list's Canal) and
kept in the record a drawn road is kept in (``domain: settlement, action:
draw, feature_type: canal``), so it is listed, undone and withdrawn as any
applied edit, and a rebuild that starts at the peoples applies it.

At world scale a cell is tens of kilometres across, so a canal is not cut
into the height field (a fifty-kilometre strait would change the climate
around it). It is a line of navigable water over the land: the cells under
the line, joined edge to edge so a ship never squeezes through a corner,
count as sea when the sea lanes are laid (world/settlement.py
``_build_generated_sea_lanes``). The harbours either side then share one
sea, a lane the long way round gives way to the short one through the cut,
and the markets, which price every good along the lanes
(world/markets.py, world/trade_flows.py), buy along the new way.

What the canal did is measured on the rebuild that lays it: each lane that
sails through it, and how far that lane would sail with the canal shut
(solved again on the same sea without the cut), so the author reads how
many kilometres and days under sail it saves, or that the two harbours had
no way by sea at all before.

A world with no canal writes nothing here, so it saves exactly what it
always has (:data:`SAVED_FILE` is written only when a canal is drawn).
"""

from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .manifest import atomic_write_json, read_json

SAVED_FILE = "canals.json"
SCHEMA_VERSION = 1
#: A canal the author drew is known by the edit that drew it.
CANAL_PREFIX = "settlement:canal:drawn:"
MAX_CANALS = 32
#: At most this many lanes through one canal are solved again without it.
MAX_COMPARED = 24


def is_author_canal(operation: Any) -> bool:
    """A canal the author drew with the Road tool's Canal kind."""
    return (isinstance(operation, Mapping) and operation.get("domain") == "settlement"
            and operation.get("action") == "draw" and operation.get("feature_type") == "canal")


def author_canal(operation: Mapping[str, Any]) -> Optional[dict]:
    """One drawn canal as the settlements cut it, or None when it has no line."""
    from .drawn_rivers import normalise_roads
    rows = normalise_roads([{"points": operation.get("points")}])
    if not rows:
        return None
    return {"id": str(operation.get("id") or ""), "points": rows[0]["points"],
            "name": str(operation.get("name") or "").strip()[:120]}


def configure_author_canals(settlement, operations: Iterable[Mapping[str, Any]]) -> None:
    """Hand the settlements every enabled canal the author drew, in drawing order."""
    from .edit_schema import enabled_operations
    canals, invalid = [], []
    for operation in enabled_operations(operations):
        if not is_author_canal(operation):
            continue
        canal = author_canal(operation)
        if canal is None:
            invalid.append(str(operation.get("id")))
            continue
        canals.append(canal)
    settlement.author_canals = canals[:MAX_CANALS]
    settlement.author_canal_invalid = invalid


def edge_joined(cells: Sequence[Sequence[int]], width: int) -> List[tuple]:
    """The cells of a line with a corner cell added at every diagonal step, so
    consecutive cells share an edge (the routers join water only through
    edges, world/transport_routing.py)."""
    out: List[tuple] = []
    seen = set()
    for row, col in cells:
        here = (int(row), int(col))
        if out:
            last_row, last_col = out[-1]
            step = (here[1] - last_col + width // 2) % width - width // 2
            if here[0] != last_row and step != 0:
                corner = (last_row, here[1])
                if corner not in seen:
                    seen.add(corner)
                    out.append(corner)
        if here not in seen:
            seen.add(here)
            out.append(here)
    return out


def waterwork_cells(points, shape, grid=None):
    """Cells crossed by a waterwork, following the actual map's joined edges."""
    from .drawn_rivers import river_cells
    height, width = shape
    plane = getattr(grid, "plane", False)
    torus = plane and grid.wraps
    cells = river_cells(points, width, height, wrap_x=not plane or torus, wrap_y=torus and getattr(grid, "wraps_y", True))
    return edge_joined(cells, width)


def lay_canals(settlement) -> None:
    """Cut the author's canals: the cells under each line, edge to edge, and
    the mask of land they open to ships (``settlement.canal_mask``, None when
    the world has no canal).

    The parallel lists are ``canals`` (cells), ``canal_points`` (the line as
    drawn, [lon, lat]), ``canal_drawn`` (the edit) and ``canal_names``.
    """
    grid = getattr(settlement, "g", None)
    land = np.asarray(settlement.land, dtype=bool)
    lake = np.asarray(getattr(getattr(settlement, "hyd", None), "lake", np.zeros_like(land)), dtype=bool)
    sea = ~land & ~lake & getattr(grid, "inside", True)
    settlement.canals, settlement.canal_points = [], []
    settlement.canal_drawn, settlement.canal_names = [], []
    results: Dict[str, dict] = {}
    mask = np.zeros_like(land)
    for canal in getattr(settlement, "author_canals", None) or []:
        key = str(canal.get("id") or "")
        points = [[float(lon), float(lat)] for lon, lat in canal.get("points") or []]
        cells = waterwork_cells(points, land.shape, grid)
        if len(cells) < 2 or (getattr(grid, "plane", False) and any(not grid.inside[cell] for cell in cells)):
            results[key] = {"status": "invalid"}
            continue
        rows, cols = np.asarray(cells).T
        cut = land[rows, cols]
        # A canal joins waters: each end must reach the sea (on it, or a cell
        # from it), or the cut opens nothing to ships.
        ends = [_touches(sea, cells[0], grid), _touches(sea, cells[-1], grid)]
        results[key] = {"status": "applied" if all(ends) else "dry", "cells": len(cells),
                        "land_cells": int(cut.sum()), "ends_at_sea": ends}
        mask[rows, cols] |= land[rows, cols]
        settlement.canals.append(np.asarray(cells, dtype=int))
        settlement.canal_points.append(points)
        settlement.canal_drawn.append(key)
        settlement.canal_names.append(str(canal.get("name") or "").strip() or None)
    for key in getattr(settlement, "author_canal_invalid", None) or []:
        results[key] = {"status": "invalid"}
    settlement.author_canal_results = results
    settlement.canal_mask = mask if mask.any() else None


def waterwork_neighbours(row, col, shape, grid=None):
    """Four connected cells, respecting walls, the globe seam and torus seams."""
    height, width = shape
    plane = getattr(grid, "plane", False)
    torus = plane and grid.wraps
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        r, c = row + dr, col + dc
        if torus and getattr(grid, "wraps_y", True):
            r %= height
        if not plane or torus:
            c %= width
        if 0 <= r < height and 0 <= c < width:
            if not plane or grid.edge != "walled" or grid.inside[r, c]:
                yield r, c


def _touches(sea: np.ndarray, cell: Sequence[int], grid=None) -> bool:
    row, col = map(int, cell)
    return bool(sea[row, col] or any(sea[near] for near in waterwork_neighbours(row, col, sea.shape, grid)))


def report_author_canals(settlement, operations: Iterable[Mapping[str, Any]]) -> list:
    """Say, canal by canal, whether it was cut and how many lanes sail it."""
    from .edit_schema import enabled_operations
    from .feature_edits import _result
    results = getattr(settlement, "author_canal_results", None) or {}
    reports = []
    for operation in enabled_operations(operations):
        if not is_author_canal(operation):
            continue
        row = results.get(str(operation.get("id"))) or {"status": "invalid"}
        extra = {key: row[key] for key in ("lanes", "km_saved") if key in row}
        reports.append(_result(operation, row.get("status", "invalid"), int(row.get("cells", 0)),
                               action="draw", **extra))
    return reports


# ---------------------------------------------------------------------------
# What the cut changed
# ---------------------------------------------------------------------------

def measure_canals(settlement, marine_without, cost, dearest) -> None:
    """For every canal, the sea lanes that sail through it and how far each
    would sail with the canal shut, solved on the sea without the cut.

    ``marine_without`` is the marine router of the sea alone (no canal);
    ``cost`` the lanes' cost field. Sets ``settlement.canal_lanes``: per
    canal, rows ``{"lane", "ends", "km", "km_without"}`` (``km_without``
    None where the harbours share no way by sea without it).
    """
    from .transport_routing import path_km
    settlement.canal_lanes = []
    lanes = list(getattr(settlement, "sea_lanes", None) or [])
    roles = list(getattr(settlement, "sea_lane_roles", None) or [])
    for index, cells in enumerate(getattr(settlement, "canals", None) or []):
        mine = {(int(r), int(c)) for r, c in np.asarray(cells).tolist()}
        rows = []
        for number, path in enumerate(lanes):
            path = np.asarray(path, dtype=int).reshape(-1, 2)
            if not any((int(r), int(c)) in mine for r, c in path.tolist()):
                continue
            ends = list(roles[number]) if number < len(roles) and roles[number] else []
            km = float(path_km([tuple(cell) for cell in path.tolist()], marine_without))
            without = None
            if len(rows) < MAX_COMPARED:
                without = _km_without(path, marine_without, cost, settlement.canal_mask)
            rows.append({"lane": f"sea_lane_{number + 1}", "ends": ends,
                         "km": round(km, 1), "km_without": None if without is None else round(without, 1)})
        settlement.canal_lanes.append(rows)
        key = settlement.canal_drawn[index]
        result = settlement.author_canal_results.get(key)
        if result is not None:
            result["lanes"] = len(rows)
            saved = [row["km_without"] - row["km"] for row in rows if row["km_without"] is not None]
            if saved:
                result["km_saved"] = round(float(max(saved)), 1)


def _km_without(path: np.ndarray, marine, cost, canal_mask) -> Optional[float]:
    """The sea way between the lane's two waters with the canal shut: from the
    first open-sea cell of the lane to the last, or None if there is none."""
    from .transport_routing import path_km
    open_sea = [tuple(cell) for cell in path.tolist()
                if marine.mask[cell[0], cell[1]] and not canal_mask[cell[0], cell[1]]]
    if len(open_sea) < 2:
        return None
    start, goal = open_sea[0], open_sea[-1]
    if marine.labels[start] != marine.labels[goal]:
        return None
    found = marine.solve(cost, start, goal)
    if not found:
        return None
    # The lane's harbour steps at either end are the same with or without it.
    first = [tuple(cell) for cell in path.tolist()].index(start)
    last = [tuple(cell) for cell in path.tolist()].index(goal)
    ends_km = (path_km([tuple(c) for c in path[:first + 1].tolist()], marine) if first else 0.0) + (
        path_km([tuple(c) for c in path[last:].tolist()], marine) if last < len(path) - 1 else 0.0)
    return float(path_km(found, marine)) + float(ends_km)


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------

def name_canals(settlement, cities: Mapping[str, str]) -> None:
    """A canal the author left unnamed is called after the harbour nearest
    its middle among the lanes that sail it ("The Yamoka Canal"), else
    numbered."""
    names = list(getattr(settlement, "canal_names", None) or [])
    lanes = list(getattr(settlement, "canal_lanes", None) or [])
    taken = {str(name).casefold() for name in names if name}
    for index, name in enumerate(names):
        if name:
            continue
        chosen = None
        for row in lanes[index] if index < len(lanes) else []:
            for role in row.get("ends") or []:
                town = cities.get(str(role))
                if town and f"the {town} canal".casefold() not in taken:
                    chosen = f"The {town} Canal"
                    break
            if chosen:
                break
        names[index] = chosen or f"Canal {index + 1}"
        taken.add(names[index].casefold())
    settlement.canal_names = names


def canal_records(settlement, grid) -> List[dict]:
    from .measurements import route_length_km
    from .travel_settings import MODES
    land = np.asarray(settlement.land, dtype=bool)
    results = getattr(settlement, "author_canal_results", None) or {}
    lanes = list(getattr(settlement, "canal_lanes", None) or [])
    ship = float(MODES["ship"]["speed_km_day"])
    rows = []
    for index, cells in enumerate(getattr(settlement, "canals", None) or []):
        cells = np.asarray(cells, dtype=int).reshape(-1, 2)
        key = settlement.canal_drawn[index]
        through = lanes[index] if index < len(lanes) else []
        saved = [row["km_without"] - row["km"] for row in through if row["km_without"] is not None]
        rows.append({
            "id": f"{CANAL_PREFIX}{key}", "edit_id": key, "number": index + 1,
            "name": settlement.canal_names[index] or f"Canal {index + 1}",
            "points": [[round(float(lon), 4), round(float(lat), 4)]
                       for lon, lat in settlement.canal_points[index]],
            "cells": cells.tolist(),
            "cut_km": round(route_length_km(grid, cells[land[cells[:, 0], cells[:, 1]]])
                            if land[cells[:, 0], cells[:, 1]].sum() >= 2 else 0.0, 1),
            "length_km": round(route_length_km(grid, cells), 1),
            "status": (results.get(key) or {}).get("status", "applied"),
            "lanes": through,
            "lanes_new": sum(1 for row in through if row["km_without"] is None),
            "km_saved_most": round(float(max(saved)), 1) if saved else 0.0,
            "days_saved_most": round(float(max(saved)) / ship, 1) if saved else 0.0,
        })
    return rows


def write_saved_canals(world_dir: str, settlement, grid) -> None:
    """Save the canals a rebuild cut, or take away the file of a world whose
    last canal was withdrawn; a world that never had one writes nothing."""
    path = os.path.join(world_dir, SAVED_FILE)
    rows = canal_records(settlement, grid)
    if not rows:
        if os.path.exists(path):
            os.remove(path)
        return
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION,
                             "grid": {"width": int(grid.w), "height": int(grid.h)},
                             "canals": rows}, compact=True)


def saved_canals(world_dir: str) -> List[dict]:
    """The canals a saved world holds; none for a world that has none."""
    data = read_json(os.path.join(world_dir, SAVED_FILE), {}) or {}
    if not isinstance(data, Mapping) or data.get("schema_version") != SCHEMA_VERSION:
        return []
    return [row for row in data.get("canals") or [] if isinstance(row, Mapping)
            and isinstance(row.get("points"), list) and len(row["points"]) >= 2]


def canal_features(world_dir: str) -> List[dict]:
    """The saved canals as GeoJSON lines, with their names and what they saved."""
    from .walls import _rounded, wall_segments
    out = []
    for row in saved_canals(world_dir):
        runs = wall_segments(row["points"])
        if not runs:
            continue
        geometry = ({"type": "LineString", "coordinates": runs[0]} if len(runs) == 1
                    else {"type": "MultiLineString", "coordinates": runs})
        out.append({"type": "Feature", "geometry": _rounded(geometry), "properties": {
            "id": f"canal_{row['number']}", "name": row["name"], "type": "Canal",
            "source": "author", "edit_id": row["edit_id"], "length_km": row["length_km"],
            "sea_lanes": len(row.get("lanes") or []), "km_saved_most": row.get("km_saved_most", 0.0)}})
    return out


def saved_canal_mask(world_dir: str, shape: tuple) -> Optional[np.ndarray]:
    """The land the saved canals open to ships, as a mask, or None."""
    mask = None
    for row in saved_canals(world_dir):
        cells = np.asarray(row.get("cells") or [], dtype=np.int64).reshape(-1, 2)
        if not len(cells):
            continue
        if mask is None:
            mask = np.zeros(shape, dtype=bool)
        keep = (cells[:, 0] < shape[0]) & (cells[:, 1] < shape[1])
        mask[cells[keep, 0], cells[keep, 1]] = True
    return mask
