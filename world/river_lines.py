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


def _simplify_nodes(points: List[List[float]], *, max_nodes: int = 24,
                    min_nodes: int = 4) -> List[List[float]]:
    """Reduce a dense river cell chain to clean editable spline control nodes
    using longitude-unwrapped Ramer-Douglas-Peucker, keeping head & mouth exact."""
    n = len(points)
    if n <= min_nodes:
        return [list(p) for p in points]
    arr = np.asarray(points, dtype=float).copy()
    for i in range(1, n):
        dx = arr[i, 0] - arr[i - 1, 0]
        if dx > 180.0:
            arr[i:, 0] -= 360.0
        elif dx < -180.0:
            arr[i:, 0] += 360.0
    # Priority-queue style greedy RDP: keep endpoints and iteratively add the
    # point with the largest perpendicular error until max_nodes is reached or
    # error falls below a fine tolerance (~0.15 cell on typical grids).
    keep = {0, n - 1}
    target = min(max(int(max_nodes), 2), n)
    tol = 0.25 if n > 40 else 0.12
    while len(keep) < target:
        ordered = sorted(keep)
        best_idx = -1
        best_err = -1.0
        for a, b in zip(ordered[:-1], ordered[1:]):
            if b - a <= 1:
                continue
            seg = arr[b] - arr[a]
            seg_len = float(np.hypot(seg[0], seg[1]))
            sub = arr[a + 1:b] - arr[a]
            if seg_len <= 1e-9:
                errs = np.hypot(sub[:, 0], sub[:, 1])
            else:
                errs = np.abs(sub[:, 0] * seg[1] - sub[:, 1] * seg[0]) / seg_len
            local = int(np.argmax(errs))
            err = float(errs[local])
            if err > best_err:
                best_err = err
                best_idx = a + 1 + local
        if best_idx < 0 or (best_err < tol and len(keep) >= min(min_nodes, n)):
            break
        keep.add(best_idx)
    return [[round(float(points[i][0]), 4), round(float(points[i][1]), 4)] for i in sorted(keep)]


def _courses_from_graph(graph: Mapping[str, Any]) -> Dict[int, List[int]]:
    """Reconstruct each numbered river course's ordered cell chain from
    ``hydrology_graph.json``'s ``river_reaches`` (keyed by 1-based rank)."""
    reaches = {int(row["id"]): row for row in graph.get("river_reaches") or []
               if isinstance(row, Mapping) and "id" in row and (row.get("cells") or row.get("path"))}
    if not reaches:
        return {}
    by_rank: Dict[int, List[int]] = {}
    for rid, reach in reaches.items():
        rank = int(reach.get("river_course") or 0)
        if rank > 0:
            by_rank.setdefault(rank, []).append(rid)
    courses: Dict[int, List[int]] = {}
    for rank, rids in by_rank.items():
        rid_set = set(rids)
        incoming = set()
        for rid in rids:
            reach = reaches[rid]
            for key in ("downstream_reach", "lake_outlet_reach"):
                nxt = int(reach.get(key, -1))
                if nxt in rid_set:
                    incoming.add(nxt)
        starts = [rid for rid in rids if rid not in incoming] or [rids[0]]
        best_chain: List[int] = []
        for start in starts:
            chain: List[int] = []
            seen_rids = set()
            cur = start
            while cur in rid_set and cur not in seen_rids:
                seen_rids.add(cur)
                pts = reaches[cur].get("cells") or reaches[cur].get("path") or []
                for c in pts:
                    ci = int(c)
                    if not chain or chain[-1] != ci:
                        chain.append(ci)
                nxt = int(reaches[cur].get("downstream_reach", -1))
                if nxt not in rid_set:
                    nxt = int(reaches[cur].get("lake_outlet_reach", -1))
                cur = nxt
            if len(chain) > len(best_chain):
                best_chain = chain
        if len(best_chain) >= 2:
            courses[rank] = best_chain
    return courses


def _trace_saved_river(river: np.ndarray, down: np.ndarray, discharge: np.ndarray,
                       start_cell: int) -> List[int]:
    """Trace the full river passing through ``start_cell``: upstream along the
    largest-discharge river feeder to its headwater, and downstream to its
    mouth (sea, lake, or channel end)."""
    from .river_branches import _upstream
    n = river.size
    riv = river.reshape(-1)
    d = down.reshape(-1)
    q = discharge.reshape(-1)
    above = _upstream(d)
    # Walk upstream along the dominant river feeder.
    up_path = [int(start_cell)]
    seen = {int(start_cell)}
    cur = int(start_cell)
    while len(up_path) < MAX_POINTS:
        inflows = [int(c) for c in above(cur) if riv[c] and int(c) not in seen]
        if not inflows:
            break
        nxt = max(inflows, key=lambda c: (float(q[c]), -c))
        seen.add(nxt)
        up_path.append(nxt)
        cur = nxt
    up_path.reverse()
    # Walk downstream to mouth / end.
    cur = int(start_cell)
    while len(up_path) < MAX_POINTS:
        nxt = int(d[cur]) if 0 <= cur < n else -1
        if nxt < 0 or nxt >= n or nxt in seen:
            break
        seen.add(nxt)
        up_path.append(nxt)
        if not riv[nxt]:
            break
        cur = nxt
    return up_path


def _river_label_for(world_dir: str, rank: int | None) -> tuple[str | None, Any]:
    from .river_courses import course_number
    number = course_number(rank - 1, _river_order(world_dir)) if rank else None
    name = _river_names(world_dir).get(f"rivers:R{number}", "").strip() if number else ""
    bare = name[4:] if name.lower().startswith("the ") else name
    label = Text("the {river}", river=bare) if bare else Text("the river")
    return (name or None), label


def list_rivers(world_dir: str, limit: int = 40) -> List[Dict[str, Any]]:
    """Top saved rivers of a world for keyboard selection in the River spline tool."""
    npz = os.path.join(world_dir, "world_data.npz")
    width = height = 0
    discharge = None
    if os.path.isfile(npz):
        with np.load(npz, allow_pickle=False) as saved:
            if "land" in saved.files:
                land = np.asarray(saved["land"], dtype=bool)
                height, width = land.shape
                discharge = (np.asarray(saved["discharge_mean_m3s"], dtype=float)
                             if "discharge_mean_m3s" in saved.files
                             else np.asarray(saved["discharge"], dtype=float)
                             if "discharge" in saved.files else np.zeros(land.shape))
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    courses = _courses_from_graph(graph) if width and height else {}
    rows: List[Dict[str, Any]] = []
    if courses and discharge is not None:
        flat_q = discharge.reshape(-1)
        for rank, cells in courses.items():
            if len(cells) < 3:
                continue
            name, label = _river_label_for(world_dir, rank)
            valid = [c for c in cells if 0 <= c < flat_q.size]
            flow = float(np.max(flat_q[valid])) if valid else 0.0
            mid = _place(cells[len(cells) // 2], width, height)
            row = {
                "rank": rank,
                "name": name or (f"River {rank}"),
                "label": label,
                "cells": len(cells),
                "discharge_m3s": round(flow, 1),
                "lon": mid["lon"],
                "lat": mid["lat"],
            }
            row["i18n"] = messages(row, ("label",))
            rows.append(row)
        rows.sort(key=lambda r: (-r["discharge_m3s"], -r["cells"], r["rank"]))
        return rows[:limit]
    # Flat/ring fallback from atlas_source.json
    atlas = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    reaches = ((atlas.get("hydrology") or {}).get("river_reaches")
               or atlas.get("rivers") or [])
    for idx, reach in enumerate(reaches):
        if not isinstance(reach, Mapping):
            continue
        pts = reach.get("points") or reach.get("path") or reach.get("cells") or []
        if len(pts) < 3:
            continue
        if isinstance(pts[0], (list, tuple)) and len(pts[0]) >= 2:
            mid_pt = pts[len(pts) // 2]
            mid = {"lon": round(float(mid_pt[0]), 4), "lat": round(float(mid_pt[1]), 4)}
        elif width and height:
            mid = _place(int(pts[len(pts) // 2]), width, height)
        else:
            mid = {"lon": 0.0, "lat": 0.0}
        flow = float(reach.get("mean_discharge_m3s") or reach.get("discharge_m3s") or 0.0)
        rank = int(reach.get("rank") or (idx + 1))
        name = str(reach.get("name") or "").strip() or f"River {rank}"
        label = Text("the {river}", river=name[4:] if name.lower().startswith("the ") else name) if reach.get("name") else Text("River {number}", number=rank)
        row = {
            "rank": rank,
            "name": name,
            "label": label,
            "cells": len(pts),
            "discharge_m3s": round(flow, 1),
            "lon": mid["lon"],
            "lat": mid["lat"],
        }
        row["i18n"] = messages(row, ("label",))
        rows.append(row)
    rows.sort(key=lambda r: (-r["discharge_m3s"], -r["cells"], r["rank"]))
    return rows[:limit]


def pick_river(world_dir: str, lon: Any = None, lat: Any = None, *,
               river_rank: int | None = None,
               expected_revision: str | None = None) -> Dict[str, Any]:
    """Select an existing generated river (by map click or river rank) and
    return its editable spline control nodes plus the original course record
    needed to replace the old channel on rebuild (RV2b)."""
    from .river_branches import river_cell

    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    npz = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(npz):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(npz, allow_pickle=False) as saved:
        down_key = ("channel_receiver" if "channel_receiver" in saved.files
                    else "receiver" if "receiver" in saved.files else None)
        if "is_river" not in saved.files or down_key is None:
            raise FileNotFoundError("This world has no saved rivers; rebuild it first")
        river = np.asarray(saved["is_river"], dtype=bool)
        down = np.asarray(saved[down_key], dtype=np.int64)
        land = np.asarray(saved["land"], dtype=bool)
        discharge = (np.asarray(saved["discharge_mean_m3s"], dtype=float)
                     if "discharge_mean_m3s" in saved.files
                     else np.asarray(saved["discharge"], dtype=float)
                     if "discharge" in saved.files else np.zeros(land.shape))
    height, width = land.shape
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    steps, ranks = _course_steps(graph)
    courses = _courses_from_graph(graph)

    start_cell: int | None = None
    rank: int | None = None
    path_cells: List[int] = []

    if river_rank is not None:
        rank = int(river_rank)
        if rank in courses:
            path_cells = list(courses[rank])
            start_cell = path_cells[len(path_cells) // 2]
        if not path_cells:
            # Flat/ring world lookup by 1-based reach index
            atlas = read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
            reaches = (atlas.get("hydrology") or {}).get("river_reaches") or []
            if 1 <= rank <= len(reaches):
                pts = reaches[rank - 1].get("path") or reaches[rank - 1].get("cells") or []
                if pts:
                    start_cell = int(pts[len(pts) // 2])
    else:
        if lon is None or lat is None:
            raise ValueError("Click a river on the map or choose one from the list.")
        # Search within 2 cells so clicking near a drawn meander hits cleanly.
        start_cell = river_cell(river.reshape(-1), width, height, lon, lat)
        if start_cell is None:
            try:
                x = (float(lon) + 180.0) / 360.0 * width
                y = (90.0 - float(lat)) / 180.0 * height
            except (TypeError, ValueError) as exc:
                raise ValueError("Invalid coordinates") from exc
            if math.isfinite(x) and math.isfinite(y):
                r0 = min(height - 1, max(0, int(math.floor(y))))
                c0 = int(math.floor(x)) % width
                best = None
                rf = river.reshape(-1)
                for dr in range(-2, 3):
                    rr = r0 + dr
                    if not 0 <= rr < height:
                        continue
                    for dc in range(-2, 3):
                        cc = (c0 + dc) % width
                        cell = rr * width + cc
                        if not rf[cell]:
                            continue
                        across = min(abs(cc + 0.5 - x), width - abs(cc + 0.5 - x))
                        dist = math.hypot(rr + 0.5 - y, across)
                        if best is None or dist < best[0]:
                            best = (dist, cell)
                if best is not None:
                    start_cell = best[1]

    if start_cell is None:
        result = {
            "found": False,
            "active_revision": revision,
            "message": Text("No river runs there. Click directly on a river or pick one from the list."),
        }
        result["i18n"] = messages(result, ("message",))
        return result

    if not path_cells:
        if ranks.get(start_cell) and int(ranks[start_cell]) in courses:
            rank = int(ranks[start_cell])
            path_cells = list(courses[rank])
        else:
            path_cells = _trace_saved_river(river, down, discharge, start_cell)
    if len(path_cells) < 2:
        result = {
            "found": False,
            "active_revision": revision,
            "message": Text("That channel is too short to reshape as a spline."),
        }
        result["i18n"] = messages(result, ("message",))
        return result

    land_flat = land.reshape(-1)
    ends = "sea" if not land_flat[path_cells[-1]] else "rejoins"
    land_cells = [c for c in path_cells if land_flat[c]]
    if len(land_cells) < 2:
        land_cells = path_cells
    if rank is None:
        for c in land_cells:
            if ranks.get(c):
                rank = int(ranks[c])
                break
    name, label = _river_label_for(world_dir, rank)
    flow_at = float(np.max(discharge.reshape(-1)[land_cells]))
    full_points = [[p["lon"], p["lat"]] for p in (_place(c, width, height) for c in path_cells)]
    nodes = _simplify_nodes(full_points, max_nodes=24, min_nodes=4)
    old_points = [[p["lon"], p["lat"]] for p in (_place(c, width, height) for c in land_cells)]
    leaves = _place(land_cells[0], width, height)
    meets = _place(land_cells[-1], width, height)
    cells_text = (Text("{count} cell", count=len(land_cells)) if len(land_cells) == 1
                  else Text("{count} cells", count=len(land_cells)))
    course_msg = Text("Reshaping {river} ({cells}); the old channel goes dry on rebuild.",
                      river=label, cells=cells_text)
    course = {
        "river": name,
        "label": label,
        "ends": ends,
        "leaves": leaves,
        "meets": meets,
        "points": old_points,
        "cells": len(land_cells),
        "discharge_m3s": round(flow_at, 1),
        "message": course_msg,
    }
    course["i18n"] = messages(course, ("message", "label"))
    out = {
        "found": True,
        "active_revision": revision,
        "river": name,
        "label": label,
        "rank": rank,
        "ends": ends,
        "cells": len(land_cells),
        "discharge_m3s": round(flow_at, 1),
        "nodes": nodes,
        "course": course,
        "message": Text("Selected {river} ({nodes} nodes). Drag nodes, smooth, add or remove bends, or use arrow keys; Enter stages it.",
                        river=label, nodes=len(nodes)),
    }
    out["i18n"] = messages(out, ("message", "label"))
    return out


def outcomes(world_dir: str) -> Dict[str, Any]:
    """Each river line's and branch removal's row of the last build's
    hydrology edit report, plus top saved rivers for keyboard spline selection."""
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
    sources = []
    for row in report:
        if not isinstance(row, Mapping):
            continue
        if row.get("feature_type") == "river_source" and row.get("action") == "source":
            sources.append(dict(row))
            continue
        if (row.get("feature_type") != "river"
                or row.get("action") not in ("draw", "remove_branch")):
            continue
        lines.append({**row, "outcome": outcome(row)})
    return {"active_revision": str(manifest.get("active_revision") or "legacy"),
            "lines": lines,
            "sources": sources,
            "rivers": list_rivers(world_dir)}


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
