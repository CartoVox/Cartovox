"""Rivers the author says run along a line: the channel inclusion mask.

The mirror of ``channel_exclusion_mask`` (built ground, removed rivers). A
line is an applied edit kept as the Road tool keeps a road
(world/recipe_roads.py): in ``overrides.json`` ``feature_removals``,
``{"domain": "hydrology", "action": "draw", "feature_type": "river",
"points": [[lon, lat], ...]}``.

Cutting a channel to carry a line was measured to weaken the river it was
meant to keep (A-1c: a kept course fell from 84% to 57% on channel),
because depression filling levels the trench it digs. So the ground is not
touched here. Each connected line drains toward its lowest cell. Along it,
the water routing takes the next cell of the line as a cell's receiver and
sends it all of that cell's water -- in the lake solve, the spill paths, the
discharge, the drainage area and the channel forest alike -- but only where
water can go there without climbing: a step down, or a step across a flat
the way that flat already drains. The line then carries every drop that
reaches it, and its cells are channels whatever their catchment, as long as
water runs in them (world/hydrology.py ``trace_rivers``). A hollow on the
line fills to a lake as any hollow does; when the line runs on downhill from
the lake's saddle, the overflow leaves that way (world/depression_paths.py).

A step that would climb is never taken. The water leaves the line there by
the ground's own route, the cell is reported with the reason, and the river
shows where the water went. The lowest cell of a line drains by the
ground's own route too: into the sea, a lake, a river, or a hollow.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, Iterable, List, Mapping

import numpy as np

#: Why a cell of a line could not pass its water on along the line. Codes
#: are the values of ``LineRouting.blocked``; 0 is a cell that could.
#: ``climbs``: the next cell of the line is higher ground. ``flat``: the line
#: crosses a flat against the way the flat drains. ``pit``: a closed hollow,
#: where water gathers before it can go on.
BLOCKED = {1: "climbs", 2: "flat", 3: "pit"}
#: How many blocked cells a report lists by position; its counts are whole.
LISTED_CELLS = 24
#: Where a line's water ends, by the basin's terminal (Hydrology.drainage_basins).
ENDS = {"ocean": "the sea", "closed_lake": "a lake with no outlet",
        "closed_sink": "a closed hollow"}


def is_line(operation: Any) -> bool:
    """An applied edit that lays a river along a line."""
    return (isinstance(operation, Mapping)
            and operation.get("domain") == "hydrology"
            and operation.get("feature_type") == "river"
            and operation.get("action") == "draw")


def line_cells(operation: Mapping[str, Any], width: int, height: int) -> np.ndarray:
    """Flat indices of the grid cells under one line, in drawing order.

    One cell wide: a cell whose neighbours along the line already touch
    corner to corner is left out, so a diagonal is a chain of diagonal
    steps rather than a staircase whose corners would each become a
    one-cell side channel.
    """
    from .drawn_rivers import normalise_rivers, river_cells
    rows = normalise_rivers([{"points": operation.get("points")}])
    if not rows:
        return np.empty(0, dtype=np.int64)

    def touching(a, b):
        across = abs(a[1] - b[1])
        return abs(a[0] - b[0]) <= 1 and min(across, width - across) <= 1

    path: List[tuple] = []
    for cell in river_cells(rows[0]["points"], width, height):
        while len(path) >= 2 and touching(path[-2], cell):
            path.pop()
        path.append(cell)
    return np.asarray([row * width + column for row, column in path], dtype=np.int64)


def inclusion_mask(operations: Iterable[Mapping[str, Any]], width: int,
                   height: int) -> np.ndarray:
    """Every line as one mask on the grid."""
    mask = np.zeros(width * height, dtype=bool)
    for operation in operations:
        mask[line_cells(operation, width, height)] = True
    return mask.reshape(height, width)


@dataclass(frozen=True)
class LineRouting:
    """How the lines route, one value per grid cell (flat)."""
    #: Line cells on routing land.
    line: np.ndarray
    #: The next cell along the line toward its lowest cell; -1 elsewhere.
    toward: np.ndarray
    #: ``toward`` where water may step there, so the cell sends it all of its
    #: water; -1 elsewhere.
    target: np.ndarray
    #: The lowest cell of each connected line, which drains by the ground.
    outlet: np.ndarray
    #: A ``BLOCKED`` code where a line cell cannot pass its water on.
    blocked: np.ndarray

    @property
    def redirect(self):
        cells = np.flatnonzero(self.target >= 0)
        return cells, self.target[cells]


def route_lines(grid, heads, land, native, mask):
    """The native forest with line cells pointed along their lines.

    ``heads`` and ``native`` are the geometry's own surface heads and native
    drainage, so a step is allowed exactly when the split-flow check in
    world/surface_flow.py would allow it: lower ground, or equal ground
    later in the native order (a flat, the way it drains). Every redirected
    edge therefore runs forward in that order, and no cycle can form.
    Returns ``(native, LineRouting)``; the native order is unchanged.
    """
    from .surface_topology import neighbours
    land_flat = np.asarray(land, dtype=bool).ravel()
    height = np.asarray(heads, dtype=float).ravel()
    line = np.asarray(mask, dtype=bool).ravel() & land_flat
    count = line.size
    adjacent = neighbours(grid)
    receiver = np.asarray(native.receiver).ravel()
    rank = np.empty(count, dtype=np.int64)
    rank[np.asarray(native.order)] = np.arange(count)
    toward = np.full(count, -1, dtype=np.int64)
    target = np.full(count, -1, dtype=np.int64)
    outlet = np.zeros(count, dtype=bool)
    blocked = np.zeros(count, dtype=np.int8)
    seen = np.zeros(count, dtype=bool)
    for start in np.flatnonzero(line):
        if seen[start]:
            continue
        seen[start] = True
        component = [int(start)]
        for cell in component:
            for other in adjacent[:, cell]:
                other = int(other)
                if line[other] and not seen[other]:
                    seen[other] = True
                    component.append(other)
        # A line drains toward its lowest cell; on equal ground, toward the
        # one latest in the native order (nearest the flat's own exit).
        mouth = min(component, key=lambda cell: (height[cell], -rank[cell]))
        outlet[mouth] = True
        distance = {mouth: 0}
        queue = [mouth]
        for cell in queue:
            for other in adjacent[:, cell]:
                other = int(other)
                if line[other] and other not in distance:
                    distance[other] = distance[cell] + 1
                    queue.append(other)
        for cell in queue[1:]:
            closer = {int(other) for other in adjacent[:, cell]
                      if distance.get(int(other), -1) == distance[cell] - 1}
            steps = [other for other in closer
                     if height[other] < height[cell]
                     or (height[other] == height[cell] and rank[other] > rank[cell])]
            toward[cell] = min(steps or closer, key=lambda other: (height[other], -rank[other]))
            if steps:
                target[cell] = toward[cell]
            elif receiver[cell] < 0:
                blocked[cell] = 3
            elif any(height[other] == height[cell] for other in closer):
                blocked[cell] = 2
            else:
                blocked[cell] = 1
    redirected = target >= 0
    routed = receiver.copy()
    routed[redirected] = target[redirected]
    routed = routed.reshape(np.shape(native.receiver))
    for array in (toward, target, outlet, blocked, line):
        array.setflags(write=False)
    routed.setflags(write=False)
    return replace(native, receiver=routed), LineRouting(line, toward, target, outlet, blocked)


def _place(grid, cell: int) -> Dict[str, float]:
    row, column = divmod(int(cell), grid.w)
    return {"lon": round(float(grid.lon2d_deg[row, column]), 4),
            "lat": round(float(grid.lat2d_deg[row, column]), 4)}


def _field(hydrology, name: str, dtype=bool) -> np.ndarray:
    """A hydrology field, flat; zeros where this world has none."""
    value = getattr(hydrology, name, None)
    if value is None:
        return np.zeros(hydrology.land.size, dtype=dtype)
    return np.asarray(value, dtype=dtype).reshape(-1)


def report(grid, hydrology, operation: Mapping[str, Any]) -> Dict[str, Any]:
    """What became of one line, after the rivers are traced.

    Every cell of the line on land is accounted for: carried along the line
    (``routed_cells``), under standing water, under built ground or a
    removed river, too dry to hold a channel, or blocked with a reason.
    """
    cells = line_cells(operation, grid.w, grid.h)
    base = {"id": operation.get("id"), "feature_id": operation.get("feature_id"),
            "feature_type": "river", "action": "draw"}
    routing_land = np.asarray(getattr(hydrology, "routing_land", hydrology.land),
                              dtype=bool).ravel()
    on_land = cells[routing_land[cells]]
    if not on_land.size:
        return {**base, "status": "unmatched", "affected_cells": 0,
                "reason": "The line does not cross land."}
    routing = getattr(hydrology, "channel_inclusion", None)
    wet = _field(hydrology, "water") | (_field(hydrology, "shoreline_wet_fraction", float) > 0.)
    excluded = _field(hydrology, "channel_exclusion_mask")
    routed = _field(hydrology, "channel_inclusion_routed")
    river = _field(hydrology, "is_river")
    # A hollow the water fills is a lake on the line, which passes it on;
    # a lake's overflow running on along the line carries it past a cell
    # whose own water could not step.
    blocked = (np.zeros(routing_land.size, dtype=np.int8) if routing is None
               else np.where(wet | routed, 0, routing.blocked))
    counts = {name: int(np.sum(blocked[on_land] == code)) for code, name in BLOCKED.items()}
    listed = [{**_place(grid, cell), "reason": BLOCKED[int(blocked[cell])]}
              for cell in on_land if blocked[cell]][:LISTED_CELLS]
    dry = routed & ~river & ~wet & ~excluded
    open_cells = on_land[~wet[on_land]]
    drain = _field(hydrology, "channel_drainage_km2", float)
    row = {
        **base,
        "affected_cells": int(on_land.size),
        "routed_cells": int(routed[on_land].sum()),
        "river_cells": int(river[on_land].sum()),
        "under_water": int(wet[on_land].sum()),
        "under_built_ground": int((excluded & ~wet)[on_land].sum()),
        "dry_cells": int(dry[on_land].sum()),
        "blocked": counts,
        "blocked_cells": listed,
    }
    if open_cells.size:
        mouth = int(open_cells[np.argmax(drain[open_cells])])
        basin_id = _field(hydrology, "drainage_basin_id", np.int64)
        basin = int(basin_id[mouth])
        summaries = getattr(hydrology, "drainage_basins", [])
        kind = (summaries[basin - 1]["terminal_kind"]
                if 0 < basin <= len(summaries) else "")
        from .catchments import path_basins
        row["mouth"] = {
            **_place(grid, mouth),
            "discharge_mean_m3s": round(float(
                _field(hydrology, "discharge_mean_m3s", float)[mouth]), 3),
            "drainage_km2": round(float(_field(hydrology, "drainage_km2", float)[mouth]), 1),
            "basin_id": basin, "ends_in": ENDS.get(kind, kind),
        }
        row["basins"] = path_basins(basin_id, on_land)["basins"]
    row["status"] = ("applied" if not any(counts.values()) and not row["dry_cells"]
                     else "partial" if row["routed_cells"] else "unmatched")
    return row
