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

- **Moving a course** (:func:`old_course`, part of the check): when the line
  leaves a river on the saved world and rejoins it downstream, or carries it
  to a new mouth at the sea, the stretch of the old course in between. The
  tool offers *Replace the old course* and draws that stretch dashed; the
  line record then carries it as ``replaces`` and the rebuild leaves it dry
  (world/river_inclusion.retire_courses). A river removal could not do
  this: it takes the whole connected river, the line with it.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Mapping

import numpy as np

from .drawn_rivers import MAX_RIVER_POINTS
from .manifest import load_manifest, read_json
from .ui_text import Joined, Text, messages

#: A line holds as many points as a drawn road or a blank-canvas river.
MAX_POINTS = MAX_RIVER_POINTS
#: The fewest cells of river a line must leave to replace a course. A river
#: one cell off its line is the grid rounding a corner the line takes
#: diagonally (a line is one cell wide, world/river_inclusion.line_cells),
#: even on a world whose river was laid along that very line.
MIN_COURSE_CELLS = 2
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


def _river_names(world_dir: str) -> Dict[str, str]:
    """Each named river's displayed name by its registry id (``rivers:R1``).

    Names are the registry's with any name chosen since, not the summary's:
    the summary is ten times the size and this is read while the author
    waits.
    """
    from .naming import REGISTRY_FILE, load_name_choices
    registry = read_json(os.path.join(world_dir, REGISTRY_FILE), {}) or {}
    names = {str(record.get("id")): str(record.get("canonical") or "")
             for record in registry.get("records") or []
             if isinstance(record, Mapping) and record.get("type") == "rivers"}
    for entity, choice in (load_name_choices(world_dir).get("entities") or {}).items():
        if str(entity).startswith("rivers:") and isinstance(choice, Mapping) and choice.get("selected"):
            names[str(entity)] = str(choice["selected"])
    return names


def _river_order(world_dir: str):
    """The rank each river number points at, as the names keep it
    (``feature_order``, world/name_continuity.keep_features), or None."""
    generated = read_json(os.path.join(world_dir, "world_names.generated.json"), {}) or {}
    return (generated.get("feature_order") or {}).get("rivers") or None


def _basin_names(world_dir: str, basin_id: np.ndarray) -> Dict[int, str]:
    """The basin each named main river drains, by that river's name.

    The largest river wins a basin it shares with a smaller one. Rivers are
    numbered as their names are, through their lakes and with the names'
    kept ``feature_order`` (hydrology_export.saved_named_rivers): the saved
    ``main_rivers`` order is generation's tracing order, not ``R1``, ``R2``.
    A graph saved without courses has only that order to go by.
    """
    from .hydrology_export import saved_river_records
    from .river_courses import course_stretches, numbered_courses
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    names = _river_names(world_dir)
    flat = basin_id.reshape(-1)
    records = saved_river_records(graph) if names else None
    if records is not None:
        from types import SimpleNamespace
        hydro = SimpleNamespace(rivers=records[0], river_courses=records[1])
        ends = []
        for number, course in numbered_courses(hydro, _river_order(world_dir)):
            stretches = course_stretches(hydro, course)
            lowest = np.asarray(stretches[0], dtype=np.int64).reshape(-1)
            highest = np.asarray(stretches[-1], dtype=np.int64).reshape(-1)
            ends.append((number, lowest[-1:].tolist() + highest[:1].tolist()))
    else:
        ends = [(rank, [row.get("mouth"), row.get("head")])
                for rank, row in enumerate(graph.get("main_rivers") or [], 1)
                if isinstance(row, Mapping)]
    out: Dict[int, str] = {}
    for number, cells in ends:
        name = names.get(f"rivers:R{number}", "").strip()
        if not name:
            continue
        for value in cells:
            try:
                cell = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= cell < flat.size and flat[cell] > 0:
                out.setdefault(int(flat[cell]), name)
                break
    return out


def _basin_label(name: str | None, ends: str, other: bool) -> str:
    if name:
        bare = name[4:] if name.lower().startswith("the ") else name
        return Text("the {name} basin", name=bare)
    if other:
        return Text("another unnamed basin draining to {ends}", ends=Text(ends))
    return Text("an unnamed basin draining to {ends}", ends=Text(ends))


def _crossing_message(labels: List[str]) -> str:
    if len(labels) < 2:
        return ""
    later = labels[1:]
    into = (later[0] if len(later) == 1
            else Text("{list} and {last}", list=Joined(later[:-1], ", "), last=later[-1]))
    return Text("This line crosses from {first} into {later}; water can't flow uphill "
                "over the divide, so part of it may stay dry.", first=labels[0], later=into)


def _course_steps(graph: Mapping[str, Any]) -> tuple[Dict[int, int], Dict[int, int]]:
    """Each saved channel cell's next cell downstream, and its course rank.

    Read off the saved reaches: along each reach, then on into the reach
    below at a junction, or from a reach that ends at a lake's shore to the
    reach its outflow enters. A cell missing from the first map is not on a
    channel or is where one ends.
    """
    reaches = {int(row["id"]): row for row in graph.get("river_reaches") or []
               if isinstance(row, Mapping) and row.get("cells")}
    steps: Dict[int, int] = {}
    ranks: Dict[int, int] = {}
    confluences: Dict[int, int] = {}
    for reach in reaches.values():
        cells = [int(cell) for cell in reach["cells"]]
        rank = int(reach.get("river_course") or 0)
        # A confluence is the reach below's first cell, so its river's.
        own = cells
        if int(reach.get("downstream_reach", -1)) in reaches:
            own = cells[:-1]
            if rank:
                confluences.setdefault(cells[-1], rank)
        for cell in own:
            if rank and not ranks.get(cell):
                ranks[cell] = rank
        for here, there in zip(cells, cells[1:]):
            steps.setdefault(here, there)
        after = reaches.get(int(reach.get("downstream_reach", -1)))
        if after is None and "lake_outlet_reach" in reach:
            after = reaches.get(int(reach["lake_outlet_reach"]))
        if after is not None:
            run = [int(cell) for cell in after["cells"]]
            following = run[1] if len(run) > 1 and run[0] == cells[-1] else run[0]
            if following != cells[-1]:
                steps.setdefault(cells[-1], following)
    for cell, rank in confluences.items():
        if not ranks.get(cell):
            ranks[cell] = rank
    return steps, ranks


def old_course(world_dir: str, graph: Mapping[str, Any], cells: np.ndarray,
               land: np.ndarray, discharge: np.ndarray) -> Dict[str, Any] | None:
    """The stretch of a river on the saved world this line would replace.

    A line *leaves* a river at a line cell whose next cell down the saved
    channel is off the line. From there the old course is followed down
    until it meets the line again (it *rejoins*) or, when the line itself
    reaches the sea, until it reaches the sea (the line is a new mouth). Of
    every river the line leaves, the one carrying the most water is taken.
    None when the line leaves no river that way, or the stretch is shorter
    than :data:`MIN_COURSE_CELLS` or longer than a line may be.
    """
    height, width = land.shape
    flat_land = land.reshape(-1)
    flow = discharge.reshape(-1)
    steps, ranks = _course_steps(graph)
    order = [int(cell) for cell in cells]
    on_line = set(order)
    ends_at_sea = False
    for end in (order[:1] + order[-1:]):
        row, column = divmod(end, width)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                r = row + dr
                if 0 <= r < height and not flat_land[r * width + (column + dc) % width]:
                    ends_at_sea = True
    best = None
    for cell in order:
        nxt = steps.get(cell)
        if nxt is None or nxt in on_line:
            continue
        path, seen = [], {cell}
        while nxt is not None and nxt not in on_line and nxt not in seen and len(path) <= MAX_POINTS:
            seen.add(nxt)
            path.append(nxt)
            nxt = steps.get(nxt)
        if nxt in on_line:
            ends = "rejoins"
        elif path and not flat_land[path[-1]] and ends_at_sea:
            ends = "sea"
            path = [step for step in path if flat_land[step]]
        else:
            continue
        if len(path) < MIN_COURSE_CELLS or len(path) > MAX_POINTS:
            continue
        if best is None or flow[cell] > best[0]:
            best = (float(flow[cell]), cell, path, ends, nxt if ends == "rejoins" else path[-1])
    if best is None:
        return None
    flow_at, leaves, path, ends, meets = best
    rank = ranks.get(leaves) or ranks.get(path[0]) or 0
    # A course's saved rank is the rank its number is drawn from, with the
    # names' kept order (world/river_courses.course_number), not its number.
    from .river_courses import course_number
    number = course_number(rank - 1, _river_order(world_dir)) if rank else None
    name = _river_names(world_dir).get(f"rivers:R{number}", "").strip() if number else ""
    bare = name[4:] if name.lower().startswith("the ") else name
    river = Text("the {river}", river=bare) if bare else Text("the river")
    cells_text = (Text("{count} cell", count=len(path)) if len(path) == 1
                  else Text("{count} cells", count=len(path)))
    message = (Text("This line leaves {river} and rejoins it {cells} further down.",
                    river=river, cells=cells_text)
               if ends == "rejoins" else
               Text("This line leaves {river} and takes it to the sea by a new mouth; "
                    "its old lower course is {cells} long.", river=river, cells=cells_text))
    course = {
        "river": name or None,
        "label": river,
        "ends": ends,
        "leaves": _place(leaves, width, height),
        "meets": _place(meets, width, height),
        "points": [[point["lon"], point["lat"]] for point in
                   (_place(step, width, height) for step in path)],
        "cells": len(path),
        "discharge_m3s": round(flow_at, 1),
        "message": message,
    }
    # The tool says the offer in the reader's language (world/ui_text.py).
    course["i18n"] = messages(course, ("message", "label"))
    return course


def check_line(world_dir: str, points: Any, *, keep_valley: bool = False,
               branch: bool = False, parent: Mapping[str, Any] | None = None,
               expected_revision: str | None = None) -> Dict[str, Any]:
    """The basins a line passes through on the saved world, and the divide
    warning when it crosses one; with ``keep_valley``, the valley keep; with
    ``branch`` (the tool's Add a branch), the river its end joins
    (world/river_branches.check_join) as ``join``."""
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
        discharge = (np.asarray(saved["discharge_mean_m3s"], dtype=float)
                     if "discharge_mean_m3s" in saved.files else np.zeros(land.shape))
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
                    else Text("This line does not cross land, so no river can run along it.")),
    }
    said = messages(result, ("message",))
    if said is not None:
        result["i18n"] = said
    for row in basins:
        row["i18n"] = messages(row, ("label",))
    course = old_course(world_dir, graph, cells, land, discharge) if on_land.size else None
    if course is not None:
        result["course"] = course
    if keep_valley and on_land.size:
        result["keep_operation"] = _valley_keep(world_dir, manifest, land, on_land, revision)
    if branch:
        from .river_branches import check_join
        result["join"] = check_join(world_dir, points, parent=parent, shape=land.shape)
    return result


def _valley_keep(world_dir: str, manifest: Mapping[str, Any], land: np.ndarray,
                 cells: np.ndarray, revision: str) -> Dict[str, Any]:
    """The terrain keep a kept river gets, on the line's own cells."""
    from .feature_terrain import _kept_valley, _radius
    from .grid_for import grid_for
    height, width = land.shape
    line = np.zeros(land.size, dtype=bool)
    line[cells] = True
    grid = grid_for(world_dir, width, height, _radius(world_dir, manifest))
    operation = dict(_kept_valley(grid, line.reshape(land.shape), land, "", revision)["operation"])
    operation.pop("source_feature_id", None)
    operation["feature_name"] = "River line"
    operation["feature_action_label"] = "Keep the valley of a river line"
    return operation


def outcomes(world_dir: str) -> Dict[str, Any]:
    """Each river line's and branch removal's row of the last build's
    hydrology edit report."""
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
                or row.get("action") not in ("draw", "remove_branch")):
            continue
        lines.append({**row, "outcome": outcome(row)})
    return {"active_revision": str(manifest.get("active_revision") or "legacy"),
            "lines": lines}


def outcome(row: Mapping[str, Any]) -> str:
    """``river`` (water all along it, as river or lake), ``partial`` (a river
    with stretches the water could not follow or too dry to hold one),
    ``dry`` (no river or lake on it) or ``sea`` (no land under it). A branch
    removal is ``removed`` or ``unmatched`` (world/river_branches.py)."""
    if row.get("action") == "remove_branch":
        return "removed" if row.get("status") == "applied" else "unmatched"
    if not row.get("affected_cells"):
        return "sea"
    if not row.get("river_cells") and not row.get("under_water"):
        return "dry"
    return "river" if row.get("status") == "applied" else "partial"
