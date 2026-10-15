"""The Sculptor's River line tool: what a line will meet, and what became of it.

A river line is an applied edit kept as a drawn road is kept
(world/river_inclusion.py): one ``feature_removals`` record with ``domain:
hydrology, action: draw, feature_type: river`` and its points, honoured
inside the water solve on every rebuild. This module answers the two
questions the tool asks around that record, reading the saved world and
writing nothing:

- **Before it is saved** (:func:`check_line`): which drainage basins the
  line passes through on the world as saved, by name where a named river
  drains the basin, and where it crosses a divide
  (world/catchments.path_basins). Water cannot climb over a divide, so a
  line that crosses one starts in another river system and part of it may
  stay dry; the tool says so and the author decides. With *Keep its valley*
  it also builds the terrain keep a kept river gets
  (world/feature_terrain.py): the line's cells and one cell either side keep
  their saved heights, so a later sculpt cannot raise ground over it.
- **After a rebuild** (:func:`outcomes`): each line's row of the build's
  hydrology edit report (``world_summary.json`` ``feature_edits``), with the
  one word the tool shows it by: ``river``, ``partial``, ``dry`` or ``sea``.

"Replace the old course" is not offered: a river removal takes the whole
connected river at its anchor after the lines are routed, so paired with a
line that joins that river it would remove the line too. Moving a course
needs a removal limited to the old cells off the line first.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping

import numpy as np

from .drawn_rivers import MAX_RIVER_POINTS
from .manifest import load_manifest, read_json

#: A line holds as many points as a drawn road or a blank-canvas river.
MAX_POINTS = MAX_RIVER_POINTS
#: Where a basin's water ends, in the words of the divide warning.
DRAINS = {"ocean": "the sea", "closed_lake": "a lake with no outlet",
          "closed_sink": "a closed hollow"}


def clean_points(raw: Any) -> List[List[float]]:
    """``[[lon, lat], ...]`` as drawn, or ValueError saying what is wrong."""
    if not isinstance(raw, (list, tuple)):
        raise ValueError("A river line needs its points as [[longitude, latitude], ...]")
    if len(raw) < 2:
        raise ValueError("A river line needs at least two points")
    if len(raw) > MAX_POINTS:
        raise ValueError(f"A river line holds at most {MAX_POINTS} points")
    points = []
    for point in raw:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or isinstance(point[0], bool) or isinstance(point[1], bool)):
            raise ValueError("Each point of a river line is [longitude, latitude]")
        try:
            lon, lat = float(point[0]), float(point[1])
        except (TypeError, ValueError) as exc:
            raise ValueError("Each point of a river line is [longitude, latitude]") from exc
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise ValueError("A river line's points must be finite numbers")
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            raise ValueError("A river line's points must lie on the map: "
                             "longitude -180 to 180, latitude -90 to 90")
        points.append([round(lon, 4), round(lat, 4)])
    return points


def _place(cell: int, width: int, height: int) -> Dict[str, float]:
    row, column = divmod(int(cell), width)
    return {"lon": round(-180.0 + (column + 0.5) * 360.0 / width, 4),
            "lat": round(90.0 - (row + 0.5) * 180.0 / height, 4)}


def _basin_names(world_dir: str, basin_id: np.ndarray) -> Dict[int, str]:
    """The basin each named main river drains, by that river's name.

    The largest river wins a basin it shares with a smaller one. Ranks are
    the saved ``main_rivers`` order, which is the names' ``R1``, ``R2``...
    (world/hydrology_export.py). Names are the registry's displayed ones
    with any name chosen since, not the summary's: the summary is ten times
    the size and this is read while the author waits.
    """
    from .naming import REGISTRY_FILE, load_name_choices
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    registry = read_json(os.path.join(world_dir, REGISTRY_FILE), {}) or {}
    names = {str(record.get("id")): str(record.get("canonical") or "")
             for record in registry.get("records") or []
             if isinstance(record, Mapping) and record.get("type") == "rivers"}
    for entity, choice in (load_name_choices(world_dir).get("entities") or {}).items():
        if str(entity).startswith("rivers:") and isinstance(choice, Mapping) and choice.get("selected"):
            names[str(entity)] = str(choice["selected"])
    flat = basin_id.reshape(-1)
    out: Dict[int, str] = {}
    for rank, row in enumerate(graph.get("main_rivers") or [], 1):
        name = names.get(f"rivers:R{rank}", "").strip()
        if not name or not isinstance(row, Mapping):
            continue
        for key in ("mouth", "head"):
            try:
                cell = int(row.get(key))
            except (TypeError, ValueError):
                continue
            if 0 <= cell < flat.size and flat[cell] > 0:
                out.setdefault(int(flat[cell]), name)
                break
    return out


def _basin_label(name: str | None, ends: str, other: bool) -> str:
    if name:
        bare = name[4:] if name.lower().startswith("the ") else name
        return f"the {bare} basin"
    return f"{'another' if other else 'an'} unnamed basin draining to {ends}"


def _crossing_message(labels: List[str]) -> str:
    if len(labels) < 2:
        return ""
    later = labels[1:]
    into = later[0] if len(later) == 1 else f"{', '.join(later[:-1])} and {later[-1]}"
    return (f"This line crosses from {labels[0]} into {into}; water can't flow uphill "
            "over the divide, so part of it may stay dry.")


def check_line(world_dir: str, points: Any, *, keep_valley: bool = False,
               expected_revision: str | None = None) -> Dict[str, Any]:
    """The basins a line passes through on the saved world, and the divide
    warning when it crosses one; with ``keep_valley``, the valley keep."""
    from .catchments import path_basins
    from .river_inclusion import line_cells

    points = clean_points(points)
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(path, allow_pickle=False) as saved:
        if "drainage_basin_id" not in saved.files or "land" not in saved.files:
            raise FileNotFoundError("This world has no saved drainage basins; rebuild it first")
        basin_id = np.asarray(saved["drainage_basin_id"], dtype=np.int64)
        land = np.asarray(saved["land"], dtype=bool)
    height, width = land.shape
    cells = line_cells({"points": points}, width, height)
    on_land = cells[land.reshape(-1)[cells]] if cells.size else cells
    route = path_basins(basin_id, on_land)
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    terminals = {int(row["id"]): str(row.get("terminal_kind") or "")
                 for row in graph.get("drainage_basins") or []
                 if isinstance(row, Mapping) and isinstance(row.get("id"), int)}
    names = _basin_names(world_dir, basin_id) if route["basins"] else {}
    basins, labels, seen = [], [], set()
    for basin in route["basins"]:
        ends = DRAINS.get(terminals.get(basin, ""), "the sea")
        label = _basin_label(names.get(basin), ends,
                             other=not names.get(basin) and ends in seen)
        if not names.get(basin):
            seen.add(ends)
        labels.append(label)
        basins.append({"id": basin, "name": names.get(basin) or None,
                       "label": label, "drains_to": ends})
    crossings = [{"from": row["from"], "to": row["to"],
                  **_place(on_land[row["index"]], width, height)}
                 for row in route["crossings"]]
    result: Dict[str, Any] = {
        "active_revision": revision,
        "points": points,
        "cells": int(cells.size),
        "land_cells": int(on_land.size),
        "basins": basins,
        "crossings": crossings,
        "crosses_divide": len(basins) > 1,
        "message": (_crossing_message(labels) if len(basins) > 1
                    else "" if on_land.size
                    else "This line does not cross land, so no river can run along it."),
    }
    if keep_valley and on_land.size:
        result["keep_operation"] = _valley_keep(world_dir, manifest, land, on_land, revision)
    return result


def _valley_keep(world_dir: str, manifest: Mapping[str, Any], land: np.ndarray,
                 cells: np.ndarray, revision: str) -> Dict[str, Any]:
    """The terrain keep a kept river gets, on the line's own cells."""
    from .feature_terrain import _kept_valley, _radius
    from .sphere import Grid
    height, width = land.shape
    line = np.zeros(land.size, dtype=bool)
    line[cells] = True
    grid = Grid(width, height, _radius(world_dir, manifest))
    operation = dict(_kept_valley(grid, line.reshape(land.shape), land, "", revision)["operation"])
    operation.pop("source_feature_id", None)
    operation["feature_name"] = "River line"
    operation["feature_action_label"] = "Keep the valley of a river line"
    return operation


def outcomes(world_dir: str) -> Dict[str, Any]:
    """Each river line's row of the last build's hydrology edit report."""
    manifest = load_manifest(world_dir) or {}
    path = os.path.join(world_dir, "world_summary.json")
    try:
        with open(path, encoding="utf-8") as handle:
            summary = json.load(handle)
    except FileNotFoundError:
        summary = {}
    report = ((summary.get("feature_edits") or {}).get("hydrology") or []
              if isinstance(summary, Mapping) else [])
    lines = []
    for row in report:
        if (not isinstance(row, Mapping) or row.get("feature_type") != "river"
                or row.get("action") != "draw"):
            continue
        lines.append({**row, "outcome": outcome(row)})
    return {"active_revision": str(manifest.get("active_revision") or "legacy"),
            "lines": lines}


def outcome(row: Mapping[str, Any]) -> str:
    """``river`` (water all along it, as river or lake), ``partial`` (a river
    with stretches the water could not follow or too dry to hold one),
    ``dry`` (no river or lake on it) or ``sea`` (no land under it)."""
    if not row.get("affected_cells"):
        return "sea"
    if not row.get("river_cells") and not row.get("under_water"):
        return "dry"
    return "river" if row.get("status") == "applied" else "partial"
