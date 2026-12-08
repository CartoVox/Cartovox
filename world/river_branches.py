"""One branch of a river, added or taken away, in the River line tool.

**Adding a branch** is drawing a river line that ends on a river: the record
is a river line (world/river_inclusion.py) like any other, held in the water
solve and cutting its valley, with ``branch`` saying which river it joins and
where. :func:`join` finds that river on the saved world for the tool, so the
branch's end can sit on the river's own cell.

**Removing a branch** takes one tributary away, not the whole river (the
Sculptor's river removal takes every channel connected to the one clicked).
The record is ``{"domain": "hydrology", "feature_type": "river", "action":
"remove_branch", "lon", "lat"}`` at a cell of the branch. On every build the
branch is read off the channels just traced (:func:`read`): from that cell
down to where it joins a larger river, and every channel that drains into it
above. Those cells stop being channels, as a removed river's do
(``channel_exclusion_mask``). The ground is not touched, so the branch's
water still runs where the terrain sends it -- down the same valley into the
river it joined -- and the river below the junction carries exactly what it
did; only the channel above is gone, whole, so no channel is left ending in
a dry bed. Clicking the main stem of a river is not a branch: the river
removal is the tool for that.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping

import numpy as np

from .ui_text import Text, messages

#: How many cells a branch's drawing may hold, in the tool and the report.
MAX_DRAWN_CELLS = 4000
#: How far from a clicked point, in cells, a river cell may be and still be
#: the one meant.
REACH_CELLS = 1


def is_removal(operation: Any) -> bool:
    """An applied edit that takes one branch of a river away."""
    return (isinstance(operation, Mapping)
            and operation.get("domain") == "hydrology"
            and operation.get("feature_type") == "river"
            and operation.get("action") == "remove_branch")


def _place(cell: int, width: int, height: int) -> Dict[str, float]:
    row, column = divmod(int(cell), width)
    return {"lon": round(-180.0 + (column + 0.5) * 360.0 / width, 4),
            "lat": round(90.0 - (row + 0.5) * 180.0 / height, 4)}


def river_cell(river: np.ndarray, width: int, height: int, lon: Any, lat: Any) -> int | None:
    """The river cell a point is on, or the nearest within ``REACH_CELLS``."""
    try:
        x = (float(lon) + 180.0) / 360.0 * width
        y = (90.0 - float(lat)) / 180.0 * height
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    row = min(height - 1, max(0, int(math.floor(y))))
    column = int(math.floor(x)) % width
    best = None
    for dr in range(-REACH_CELLS, REACH_CELLS + 1):
        r = row + dr
        if not 0 <= r < height:
            continue
        for dc in range(-REACH_CELLS, REACH_CELLS + 1):
            c = (column + dc) % width
            cell = r * width + c
            if not river[cell]:
                continue
            across = abs(c + 0.5 - x)
            across = min(across, width - across)
            distance = math.hypot(r + 0.5 - y, across)
            if best is None or distance < best[0]:
                best = (distance, cell)
    return None if best is None else best[1]


def _upstream(down: np.ndarray):
    """Each cell's contributors along ``down``."""
    sources = np.flatnonzero(down >= 0)
    sources = sources[np.argsort(down[sources], kind="stable")]
    receivers = down[sources]

    def above(cell):
        low, high = np.searchsorted(receivers, [cell, cell + 1])
        return sources[low:high]
    return above


def read(river: Any, down: Any, discharge: Any, cell: int) -> Dict[str, Any]:
    """The branch a river cell belongs to, on traced channels.

    Walks down the channel from ``cell`` (through any lake on the way) while
    it is the larger water at each confluence; the first confluence where a larger river comes in is where
    the branch *joins*, and the branch is every channel cell draining into the
    last cell before it. Returns ``{"cells": flat indices, "root", "joins"}``,
    or ``{"reason": ...}`` when ``cell`` is on a river's main stem.
    """
    river = np.asarray(river, dtype=bool).reshape(-1)
    down = np.asarray(down, dtype=np.int64).reshape(-1)
    flow = np.asarray(discharge, dtype=float).reshape(-1)
    above = _upstream(down)
    here, seen = int(cell), set()
    while True:
        seen.add(here)
        below = int(down[here])
        # Through a lake on its way too; a river that reaches its end (the
        # sea, a closed lake, a hollow) without a larger one coming in is a
        # main stem.
        if below < 0 or below in seen:
            return {"reason": "main"}
        inflows = [int(other) for other in above(below) if river[other] and other != here]
        if any(flow[other] > flow[here] for other in inflows):
            break
        here = below
    cells, queue = [], [here]
    reached = {here}
    for current in queue:
        if river[current]:
            cells.append(current)
        for other in above(current):
            other = int(other)
            if other not in reached:
                reached.add(other)
                queue.append(other)
    return {"cells": np.asarray(cells, dtype=np.int64), "root": here, "joins": below}


def paths(cells: np.ndarray, down: Any, width: int, height: int) -> List[List[List[float]]]:
    """A branch as polylines of ``[lon, lat]``: each channel from its head down
    to the root or to the channel it joins, longest first."""
    down = np.asarray(down, dtype=np.int64).reshape(-1)
    members = set(int(cell) for cell in np.asarray(cells).reshape(-1)[:MAX_DRAWN_CELLS])
    fed = {int(down[cell]) for cell in members if int(down[cell]) in members}
    heads = sorted((cell for cell in members if cell not in fed))
    drawn: set = set()
    lines = []
    for head in heads:
        line, cell = [], head
        while cell in members and cell not in drawn:
            drawn.add(cell)
            line.append(cell)
            cell = int(down[cell])
        if cell in drawn:
            line.append(cell)
        if len(line) >= 2:
            lines.append(line)
    lines.sort(key=len, reverse=True)
    return [[[place["lon"], place["lat"]] for place in (_place(cell, width, height)
                                                         for cell in line)] for line in lines]


def _river_label(world_dir: str, graph: Mapping[str, Any], basin_id: np.ndarray,
                 cell: int) -> str:
    """``the <name>`` for the named river whose basin a cell lies in, or ''."""
    from .river_lines import _basin_names
    name = _basin_names(world_dir, basin_id).get(int(basin_id.reshape(-1)[cell]), "")
    bare = name[4:] if name.lower().startswith("the ") else name
    return Text("the {river}", river=bare) if bare else ""


def _saved(world_dir: str):
    import os
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved cell data")
    with np.load(path, allow_pickle=False) as saved:
        needed = ("is_river", "channel_receiver", "discharge_mean_m3s", "land")
        if any(name not in saved.files for name in needed):
            raise FileNotFoundError("This world has no saved channels; rebuild it first")
        fields = {name: np.asarray(saved[name]) for name in needed}
        fields["drainage_basin_id"] = (np.asarray(saved["drainage_basin_id"], dtype=np.int64)
                                       if "drainage_basin_id" in saved.files
                                       else np.zeros(fields["land"].shape, dtype=np.int64))
    return fields


def _said(check: Dict[str, Any]) -> Dict[str, Any]:
    """``check`` with its message's sidecar, so the tool says it in the
    reader's language (world/ui_text.py)."""
    said = messages(check, ("message",))
    if said is not None:
        check["i18n"] = said
    return check


def check_removal(world_dir: str, lon: Any, lat: Any) -> Dict[str, Any]:
    """The branch a click would take away, read off the saved world."""
    import os
    from .manifest import load_manifest, read_json
    fields = _saved(world_dir)
    height, width = fields["land"].shape
    river = fields["is_river"].astype(bool).reshape(-1)
    revision = str((load_manifest(world_dir) or {}).get("active_revision") or "legacy")
    cell = river_cell(river, width, height, lon, lat)
    if cell is None:
        return _said({"active_revision": revision, "found": False,
                      "message": Text("Click on a river to take one of its branches away.")})
    branch = read(river, fields["channel_receiver"], fields["discharge_mean_m3s"], cell)
    if "reason" in branch:
        return _said({"active_revision": revision, "found": False, **_place(cell, width, height),
                      "message": Text("This is the river's main stem, not a branch. "
                                      "Use Remove in the Sculptor to take the whole river away.")})
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    label = _river_label(world_dir, graph, fields["drainage_basin_id"], branch["joins"]) or Text("the river")
    flow = fields["discharge_mean_m3s"].reshape(-1)
    count = int(branch["cells"].size)
    return _said({
        "active_revision": revision, "found": True,
        **_place(cell, width, height),
        "cells": count,
        "joins": _place(branch["joins"], width, height),
        "river": label,
        "discharge_m3s": round(float(flow[branch["root"]]), 1),
        "paths": paths(branch["cells"], fields["channel_receiver"], width, height),
        "message": Text("Takes away a {count}-cell branch of {river}. Its water still runs "
                        "down the same valley into {river}, without a channel.", count=count, river=label),
    })


def check_join(world_dir: str, points: Any, *, parent=None, shape=None) -> Dict[str, Any]:
    """Where a branch being drawn meets a river on the saved world.

    The branch's end is the end of the line nearer a river: the river cell
    under it, or beside it. Returns ``{"joins": {lon, lat}, "end": "first" |
    "last", "river": label, "discharge_m3s"}`` or ``{"joins": None,
    "message"}`` when neither end is on a river.
    """
    import os
    from .manifest import read_json
    from .river_lines import clean_points
    points = clean_points(points)
    if parent is not None:
        from .river_inclusion import line_cells
        if not isinstance(parent, Mapping):
            raise ValueError("A river line needs its points as [[longitude, latitude], ...]")
        height, width = shape
        river = np.zeros(height * width, dtype=bool)
        river[line_cells({"points": clean_points(parent.get("points"))}, width, height)] = True
    else:
        fields = _saved(world_dir)
        height, width = fields["land"].shape
        river = fields["is_river"].astype(bool).reshape(-1)
    found = []
    for end, point in (("last", points[-1]), ("first", points[0])):
        cell = river_cell(river, width, height, point[0], point[1])
        if cell is not None:
            found.append((end, cell))
    if not found:
        return _said({"joins": None,
                      "message": Text("A branch has to end on a river: finish it on the river it joins.")})
    end, cell = found[0]
    if parent is not None:
        label = str(parent.get("feature_name") or "") or Text("the river")
        return _said({"joins": _place(cell, width, height), "end": end, "river": label,
                      "message": Text("Joins {river} here.", river=label)})
    flow = fields["discharge_mean_m3s"].reshape(-1)
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    label = _river_label(world_dir, graph, fields["drainage_basin_id"], cell) or Text("the river")
    return _said({"joins": _place(cell, width, height), "end": end, "river": label,
                  "discharge_m3s": round(float(flow[cell]), 1),
                  "message": Text("Joins {river} here.", river=label)})


def apply(grid, hydrology, operation: Mapping[str, Any],
          exclusion: np.ndarray) -> tuple[Dict[str, Any], np.ndarray | None]:
    """Read one branch removal off the traced hydrology: its report row, and
    the cells to exclude (None when there is nothing to take away)."""
    river = np.asarray(hydrology.is_river, dtype=bool).reshape(-1) & ~exclusion.reshape(-1)
    down = np.asarray(hydrology.channel_downstream, dtype=np.int64).reshape(-1)
    flow = np.asarray(hydrology.discharge_mean_m3s, dtype=float).reshape(-1)
    base = {"id": operation.get("id"), "feature_id": operation.get("feature_id"),
            "feature_type": "river", "action": "remove_branch"}
    cell = river_cell(river, grid.w, grid.h, operation.get("lon"), operation.get("lat"))
    if cell is None:
        return {**base, "status": "unmatched", "affected_cells": 0,
                "reason": "No river runs there now."}, None
    branch = read(river, down, flow, cell)
    if "reason" in branch:
        return {**base, "status": "unmatched", "affected_cells": 0,
                "reason": "The river's main stem runs there now, not a branch."}, None
    mask = np.zeros(grid.w * grid.h, dtype=bool)
    mask[branch["cells"]] = True
    return {**base, "status": "applied", "affected_cells": int(branch["cells"].size),
            "joins": _place(branch["joins"], grid.w, grid.h),
            "discharge_m3s": round(float(flow[branch["root"]]), 3),
            "paths": paths(branch["cells"], down, grid.w, grid.h)}, mask.reshape(grid.h, grid.w)
