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

import math
from dataclasses import dataclass, replace
from types import SimpleNamespace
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


def replaces_course(operation: Any) -> bool:
    """A line that replaces the old course of the river it leaves."""
    return (is_line(operation) and isinstance(operation.get("replaces"), Mapping)
            and isinstance(operation["replaces"].get("points"), (list, tuple)))


def course_cells(points: Any, width: int, height: int) -> np.ndarray:
    """Flat indices of the cells of an old course, in order.

    The points are cell centres one cell apart, so each is taken as its own
    cell: rasterising the segments between them would pick up a corner cell
    beside every diagonal step. Two points further apart (a course read on a
    coarser grid) are joined by the cells under the segment between them.
    """
    from .drawn_rivers import river_cells
    out: List[int] = []
    seen = set()
    previous = None
    for point in points or []:
        try:
            lon, lat = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(lon) and math.isfinite(lat)):
            continue
        cell = (min(height - 1, max(0, int(math.floor((90. - lat) / 180. * height)))),
                int(math.floor((lon + 180.) / 360. * width)) % width)
        between = []
        if previous is not None:
            across = abs(cell[1] - previous[0][1])
            if abs(cell[0] - previous[0][0]) > 1 or min(across, width - across) > 1:
                between = river_cells([previous[1], (lon, lat)], width, height)[1:-1]
        for row, column in [*between, cell]:
            flat = row * width + column
            if flat not in seen:
                seen.add(flat)
                out.append(flat)
        previous = (cell, (lon, lat))
    return np.asarray(out, dtype=np.int64)


def inclusion_mask(operations: Iterable[Mapping[str, Any]], width: int,
                   height: int) -> np.ndarray:
    """Every line as one mask on the grid.

    An old course a line replaces is no longer routed along: another line's
    cells on it lose their routing there, so the water the replacing line
    takes is not led back down the old bed.
    """
    mask = np.zeros(width * height, dtype=bool)
    operations = list(operations)
    for operation in operations:
        mask[line_cells(operation, width, height)] = True
    for operation in operations:
        if replaces_course(operation):
            old = course_cells(operation["replaces"]["points"], width, height)
            mask[old[~np.isin(old, line_cells(operation, width, height))]] = False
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
    #: Each cell's receiver by the ground's own route, before any line
    #: redirected it: where a line cell's water would go without the line.
    ground: np.ndarray

    @property
    def redirect(self):
        cells = np.flatnonzero(self.target >= 0)
        return cells, self.target[cells]


def _line_components(adjacent, line, height, rank):
    """Each connected line as ``(mouth, cells by distance, distance)``.

    A line drains toward its lowest cell; on equal ground, toward the one
    latest in the native order (nearest the flat's own exit). Cells are
    numbered by their distance from it along the line.
    """
    seen = np.zeros(line.size, dtype=bool)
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
        mouth = min(component, key=lambda cell: (height[cell], -rank[cell]))
        distance = {mouth: 0}
        queue = [mouth]
        for cell in queue:
            for other in adjacent[:, cell]:
                other = int(other)
                if line[other] and other not in distance:
                    distance[other] = distance[cell] + 1
                    queue.append(other)
        yield mouth, queue, distance


def _line_trees(adjacent, line, height, rank, downstream=None):
    """Each line that drains to one mouth, as ``(cells, each after the one
    below it, the next cells down each may take)``.

    ``downstream`` says which way the author's own rivers run
    (world/author_drainage.py: the next cell, -1 at a mouth, -2 where it has
    nothing to say). Every other connected line drains to its lowest cell."""
    rest = line
    if downstream is not None:
        down = np.asarray(downstream, dtype=np.int64).ravel()
        known = line & (down > -2)
        rest = line & ~known
        above: Dict[int, List[int]] = {}
        mouths = []
        for cell in np.flatnonzero(known).tolist():
            below = int(down[cell])
            if below >= 0 and known[below]:
                above.setdefault(below, []).append(cell)
            else:
                mouths.append(cell)
        for mouth in mouths:
            queue = [mouth]
            for cell in queue:
                queue.extend(above.get(cell, ()))
            # A river's last cell above a lake still steps down into it.
            yield queue, {cell: [int(down[cell])] for cell in queue if down[cell] >= 0}
    for _mouth, queue, distance in _line_components(adjacent, rest, height, rank):
        yield queue, {cell: sorted({int(other) for other in adjacent[:, cell]
                                    if distance.get(int(other), -1) == distance[cell] - 1})
                      for cell in queue[1:]}


def route_lines(grid, heads, land, native, mask, *, receivers=None, downstream=None):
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
    if receivers is not None:
        # The survey records the downstream direction of each reach. Keep
        # that direction wherever the conditioned DEM supports the step.
        supplied = np.asarray(receivers).ravel()
        cells = np.flatnonzero(line & (supplied >= 0))
        other = supplied[cells]
        usable = ((height[other] < height[cells]) |
                  ((height[other] == height[cells]) & (rank[other] > rank[cells])))
        toward[cells] = other
        target[cells[usable]] = other[usable]
        blocked[cells[~usable]] = 1
        outlet[line & (supplied < 0)] = True
    else:
        for queue, ways in _line_trees(adjacent, line, height, rank, downstream):
            outlet[queue[0]] = queue[0] not in ways
            for cell in queue:
                closer = ways.get(cell)
                if closer is None:
                    continue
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
    ground = receiver.copy()
    for array in (toward, target, outlet, blocked, line, ground):
        array.setflags(write=False)
    routed.setflags(write=False)
    return (replace(native, receiver=routed),
            LineRouting(line, toward, target, outlet, blocked, ground))


#: A held river's valley, cut in every erosion pass (:func:`carve_valleys`).
#: Per pass the channel goes this far below its ground, and never more than
#: ``VALLEY_MAX_CUT_M`` anywhere; the banks come down to ``VALLEY_BANK_M``
#: above the channel in the first ring and climb ``VALLEY_BANK_SLOPE_M`` a
#: ring for ``VALLEY_CELLS`` rings. Two passes (the default) give the valley
#: the cut author rivers had before they were held to a line: 60 m channel,
#: banks to 26 / 81 / 136 m above it, 400 m at most.
VALLEY_DEPTH_M = 30.0
VALLEY_MAX_CUT_M = 200.0
VALLEY_CELLS = 3
VALLEY_BANK_M = 26.0
VALLEY_BANK_SLOPE_M = 55.0
#: The fall per cell along a cut channel: only enough to beat a flat's
#: tie-breaking, and less on a long line so the whole fall stays under
#: ``VALLEY_MAX_PROFILE_M``.
VALLEY_STEP_M = 0.4
VALLEY_MAX_PROFILE_M = 450.0


def shaped_lines(operations):
    """Enabled ordinary lines with an author-specified valley cross section."""
    return [op for op in operations if is_line(op) and op.get("enabled", True)
            and "valley_width_km" in op and "cut_depth_m" in op]


def valley_profiles(grid, operations, active, land):
    """Channel masks and linear bank tapers measured on the world's own grid."""
    from .sphere import jump_flood_distance
    profiles = []
    for op in shaped_lines(operations):
        if active is None:
            continue
        width = float(op["valley_width_km"])
        depth = float(op["cut_depth_m"])
        if not (0 <= width <= 1000 and 0 <= depth <= 500):
            raise ValueError("River valley dimensions are outside the slider range")
        channel = np.zeros((grid.h, grid.w), dtype=bool)
        channel.flat[line_cells(op, grid.w, grid.h)] = True
        channel &= active & land
        if not channel.any():
            continue
        taper = np.zeros(channel.shape)
        if width > 0 and depth > 0:
            distance, _ = jump_flood_distance(grid, channel)
            taper = np.maximum(0., 1. - distance / (width / 2))
            taper[channel | ~land] = 0.
        profiles.append((channel, taper, depth))
    return profiles


def carve_valleys(grid, elevation, land, mask, *, depth=VALLEY_DEPTH_M, bank_taper=None,
                  downstream=None):
    """One erosion pass of the author's held rivers cutting their valleys.

    A river the author holds to a line has run there while the ground
    formed, so the erosion passes cut its valley along the line wherever
    the line runs. Each pass lowers every line cell but the lowest
    (``VALLEY_DEPTH_M`` below its ground) and cuts on down the line from its
    head, so a sill across the line is worn toward the level of the channel
    above it, by at most ``VALLEY_MAX_CUT_M`` a pass. No cell is cut below
    the channel downstream of it: a cut never opens a hollow on the line
    that was not there, and the lowest cell, where the line hands its water
    to the ground's own route, keeps its height. The ground beside the line
    is brought down toward the channel over ``VALLEY_CELLS`` rings, so the
    cut is a valley rather than a slot. Land above the datum stays above it.
    Nothing is raised. Returns the carved elevation (a copy).
    """
    from .map_rivers import _dilate
    from .surface_topology import neighbours
    z = np.asarray(elevation, dtype=float)
    land = np.asarray(land, dtype=bool)
    line = np.asarray(mask, dtype=bool).ravel() & land.ravel()
    out = z.ravel().copy()
    if not line.any():
        return out.reshape(z.shape)
    original = z.ravel()
    # Land above the datum stays at least a metre above it, as the erosion
    # kernel keeps it (world/hydrology.erosion_increment).
    max_cut = VALLEY_MAX_CUT_M if bank_taper is None else depth
    floor = np.maximum(original - max_cut,
                       np.where(land.ravel() & (original > 0.), 1., -np.inf))
    floor = np.minimum(floor, original)
    adjacent = neighbours(grid)
    order = np.arange(line.size)
    for queue, ways in _line_trees(adjacent, line, original, -order, downstream):
        step = min(VALLEY_STEP_M, VALLEY_MAX_PROFILE_M / max(len(queue) - 1, 1))
        toward = {}
        for cell in queue[1:]:
            toward[cell] = min(ways[cell], key=lambda other: (original[other], other))
        # Down the line from its heads: below its own ground, and below the
        # channel above it.
        above = {}
        for cell in reversed(queue[1:]):
            want = original[cell] - depth
            if cell in above:
                want = min(want, above[cell] - step)
            out[cell] = max(want, floor[cell])
            below = toward[cell]
            above[below] = min(above.get(below, np.inf), out[cell])
        # Up the line from its lowest cell: never below the channel
        # downstream, never above the ground.
        for cell in queue[1:]:
            out[cell] = min(original[cell], max(out[cell], out[toward[cell]] + step))
    if bank_taper is not None:
        # Explicit width is bank to bank. At the edge the cut fades to zero.
        return np.maximum(floor.reshape(z.shape), out.reshape(z.shape) - depth * bank_taper)
    # The banks, toward the channel level, a ring at a time.
    channel = line.reshape(z.shape)
    level = np.where(channel, out.reshape(z.shape), np.inf)
    frontier = channel.copy()
    reached = channel.copy()
    carved = out.reshape(z.shape)
    floor = floor.reshape(z.shape)
    for ring in range(1, VALLEY_CELLS + 1):
        frontier = _dilate(frontier, 1, True) & land
        band = frontier & ~reached
        if not band.any():
            break
        level = _lowest_beside(level)
        ceiling = level + VALLEY_BANK_M + VALLEY_BANK_SLOPE_M * (ring - 1)
        carved[band] = np.maximum(floor[band], np.minimum(z[band], ceiling[band]))
        reached |= band
    return carved


def _lowest_beside(values: np.ndarray) -> np.ndarray:
    """Each cell takes the lowest value among itself and its eight
    neighbours (longitude wraps; nothing beyond a pole)."""
    out = values.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if not (dy or dx):
                continue
            shifted = np.roll(values, (dy, dx), axis=(0, 1))
            if dy > 0:
                shifted[:dy, :] = np.inf
            elif dy < 0:
                shifted[dy:, :] = np.inf
            out = np.minimum(out, shifted)
    return out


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


def traced_fields(hydrology) -> SimpleNamespace:
    """The traced world's fields every line's :func:`report` reads: worked
    out once for all the lines of a map, which may be a thousand."""
    routing_land = np.asarray(getattr(hydrology, "routing_land", hydrology.land),
                              dtype=bool).ravel()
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
    ends: Dict[int, str] = {}
    for summary in getattr(hydrology, "drainage_basins", []):
        ends.setdefault(int(summary["id"]), summary["terminal_kind"])
    cut = getattr(hydrology, "line_valley_cut_m", None)
    return SimpleNamespace(
        routing_land=routing_land, wet=wet, excluded=excluded, routed=routed, river=river,
        blocked=blocked, dry=routed & ~river & ~wet & ~excluded,
        drain=_field(hydrology, "channel_drainage_km2", float),
        basin_id=_field(hydrology, "drainage_basin_id", np.int64), ends=ends,
        discharge=_field(hydrology, "discharge_mean_m3s", float),
        drainage=_field(hydrology, "drainage_km2", float),
        cut=None if cut is None else np.asarray(cut, dtype=float).reshape(-1))


def report(grid, hydrology, operation: Mapping[str, Any],
           replaced: Mapping[str, Any] | None = None,
           fields: SimpleNamespace | None = None) -> Dict[str, Any]:
    """What became of one line, after the rivers are traced. ``fields`` are
    the world's :func:`traced_fields`, kept by a caller with many lines.

    Every cell of the line on land is accounted for: carried along the line
    (``routed_cells``), under standing water, under built ground or a
    removed river, too dry to hold a channel, or blocked with a reason.
    """
    cells = line_cells(operation, grid.w, grid.h)
    base = {"id": operation.get("id"), "feature_id": operation.get("feature_id"),
            "feature_type": "river", "action": "draw"}
    fields = traced_fields(hydrology) if fields is None else fields
    on_land = cells[fields.routing_land[cells]]
    if not on_land.size:
        return {**base, "status": "unmatched", "affected_cells": 0,
                "reason": "The line does not cross land.",
                **({"replaced": replaced_report(grid, hydrology, replaced)}
                   if replaced is not None else {})}
    wet, blocked = fields.wet, fields.blocked
    counts = {name: int(np.sum(blocked[on_land] == code)) for code, name in BLOCKED.items()}
    listed = [{**_place(grid, cell), "reason": BLOCKED[int(blocked[cell])]}
              for cell in on_land if blocked[cell]][:LISTED_CELLS]
    open_cells = on_land[~wet[on_land]]
    row = {
        **base,
        "affected_cells": int(on_land.size),
        "routed_cells": int(fields.routed[on_land].sum()),
        "river_cells": int(fields.river[on_land].sum()),
        "under_water": int(wet[on_land].sum()),
        "under_built_ground": int((fields.excluded[on_land] & ~wet[on_land]).sum()),
        "dry_cells": int(fields.dry[on_land].sum()),
        "blocked": counts,
        "blocked_cells": listed,
    }
    if fields.cut is not None:
        # How deep the erosion passes cut its valley (:func:`carve_valleys`).
        along = fields.cut[on_land]
        row["valley_cut_m"] = {"max": round(float(along.max()), 1),
                               "mean": round(float(along.mean()), 1)}
    if open_cells.size:
        mouth = int(open_cells[np.argmax(fields.drain[open_cells])])
        basin = int(fields.basin_id[mouth])
        kind = fields.ends.get(basin, "")
        from .catchments import path_basins
        row["mouth"] = {
            **_place(grid, mouth),
            "discharge_mean_m3s": round(float(fields.discharge[mouth]), 3),
            "drainage_km2": round(float(fields.drainage[mouth]), 1),
            "basin_id": basin, "ends_in": ENDS.get(kind, kind),
        }
        row["basins"] = path_basins(fields.basin_id, on_land)["basins"]
    row["status"] = ("applied" if not any(counts.values()) and not row["dry_cells"]
                     else "partial" if row["routed_cells"] else "unmatched")
    if replaced is not None:
        row["replaced"] = replaced_report(grid, hydrology, replaced)
    return row


#: Why part of an old course stays a river, by what still runs into it.
#: ``line``: the river itself, where its water could not leave along the
#: line; ``lake``: a lake that still overflows into it; ``river``: a
#: tributary or another channel joining it.
FED_BY = {3: "line", 2: "lake", 1: "river"}


def _beside(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    """Flat cells of ``mask`` and its eight neighbours (longitude wraps)."""
    grid = np.asarray(mask, dtype=bool).reshape(height, width)
    out = grid.copy()
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            shifted = np.roll(grid, dc, axis=1)
            if dr > 0:
                out[dr:] |= shifted[:-dr]
            elif dr < 0:
                out[:dr] |= shifted[-dr:]
            else:
                out |= shifted
    return out.reshape(-1)


#: How far along a line, in cells, the place a river leaves it may have moved
#: since the line was drawn and still be the same departure.
LEAVE_REACH_CELLS = 3


def _cell_at(point: Any, width: int, height: int) -> int | None:
    """The flat cell under a ``{"lon", "lat"}`` place, or None."""
    try:
        lon, lat = float(point["lon"]), float(point["lat"])
    except (TypeError, ValueError, KeyError):
        return None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    row = min(height - 1, max(0, int(math.floor((90. - lat) / 180. * height))))
    return row * width + int(math.floor((lon + 180.) / 360. * width)) % width


def current_course(hydrology, operation: Mapping[str, Any]) -> np.ndarray:
    """The old course a line replaces, read again on the ground just solved.

    The course stored with the line is where the river ran when the line was
    drawn. A sculpt since may have moved it: the valley the line takes the
    river out of now drains another way. So it is read again as the old
    course was read (world/river_lines.old_course): from the line cell the
    river leaves by (the stored one, or the nearest within
    ``LEAVE_REACH_CELLS`` whose water the ground sends off the line), down
    the ground's own route and on down the channels until it meets the line
    again, reaches the sea or ends in a hollow. Empty when the ground no
    longer takes the water off the line there: the line is the river's own
    course now, and nothing is left to go dry. The stored course is used
    only when the solve has no line routing to read.
    """
    g = hydrology.g
    routing = getattr(hydrology, "channel_inclusion", None)
    replaces = operation["replaces"]
    if routing is None:
        return course_cells(replaces.get("points"), g.w, g.h)
    cells = line_cells(operation, g.w, g.h)
    on_line = np.zeros(g.w * g.h, dtype=bool)
    on_line[cells] = True
    ground_field = getattr(hydrology, "channel_inclusion_ground", None)
    ground = np.asarray(routing.ground if ground_field is None else ground_field,
                        dtype=np.int64).ravel()
    land = np.asarray(getattr(hydrology, "routing_land", hydrology.land), dtype=bool).ravel()
    down = np.asarray(hydrology.channel_downstream, dtype=np.int64).ravel()
    stored_course = course_cells(replaces.get("points"), g.w, g.h)
    stored = _cell_at(replaces.get("leaves"), g.w, g.h)
    order = [int(cell) for cell in cells]
    if stored not in order:
        # No departure stored on the line: the line cell beside the stored
        # course's first cell.
        first = stored_course[:1]
        if not first.size or not order:
            return np.empty(0, dtype=np.int64)
        row, column = divmod(int(first[0]), g.w)

        def apart(cell):
            r, c = divmod(cell, g.w)
            across = abs(c - column)
            return max(abs(r - row), min(across, g.w - across))
        stored = min(order, key=apart)
        if apart(stored) > LEAVE_REACH_CELLS:
            return np.empty(0, dtype=np.int64)
    start = order.index(stored)
    candidates = sorted(range(max(0, start - LEAVE_REACH_CELLS),
                              min(len(order), start + LEAVE_REACH_CELLS + 1)),
                        key=lambda index: (abs(index - start), index))
    leaves = next((order[index] for index in candidates
                   if ground[order[index]] >= 0 and not on_line[ground[order[index]]]), None)
    from .drawn_rivers import MAX_RIVER_POINTS as MAX_POINTS
    if leaves is not None:
        cell, seen = int(ground[leaves]), {leaves}
    else:
        # When the line's own valley erosion lowers the carved channel below
        # the old bed at the departure cell, every candidate cell on the line
        # now drains along the line. Follow the old valley from the stored
        # course's first off-line land cell on the rebuilt ground instead.
        first_off = next((int(c) for c in stored_course if land[c] and not on_line[c]), None)
        if first_off is None:
            return np.empty(0, dtype=np.int64)
        cell, seen = first_off, set()
    path: List[int] = []
    while cell >= 0 and land[cell] and not on_line[cell] and cell not in seen:
        if len(path) >= MAX_POINTS:
            break
        seen.add(cell)
        path.append(cell)
        cell = int(down[cell])
    return np.asarray(path, dtype=np.int64)


def retire_courses(hydrology, operations: Iterable[Mapping[str, Any]]):
    """The old courses the lines replace that stop being channels.

    Reads the solved, traced hydrology (lines already routed). Each line's
    old course is read again on this ground (:func:`current_course`); its
    cells on routing land that are neither standing water nor under a line
    are the stretch. A cell of it stays open to a channel
    when water from another channel still reaches it: the river where the
    line could not take it, a lake whose outflow makes a channel, or a
    tributary draining into the course keeps every course cell below that
    point (along the channel forest) open. The rest are returned to be
    excluded, with any channel lying wholly beside the old bed that drained
    into them, so no channel can end in a dry bed. Returns ``(retired mask
    (flat), {operation index: details})``.
    """
    g = hydrology.g
    size = g.w * g.h
    land = np.asarray(getattr(hydrology, "routing_land", hydrology.land), dtype=bool).ravel()
    water = _field(hydrology, "water") | (_field(hydrology, "shoreline_wet_fraction", float) > 0.)
    river = _field(hydrology, "is_river")
    routing = getattr(hydrology, "channel_inclusion", None)
    line = (np.zeros(size, dtype=bool) if routing is None
            else np.asarray(routing.line, dtype=bool).ravel())
    down = np.asarray(hydrology.channel_downstream, dtype=np.int64).ravel()
    union = np.zeros(size, dtype=bool)
    owner = np.full(size, -1, dtype=np.int64)
    details: Dict[int, Dict[str, Any]] = {}
    for index, operation in enumerate(operations):
        if not replaces_course(operation):
            continue
        # Read again on this ground: a sculpt may have moved it.
        cells = current_course(hydrology, operation)
        stored = course_cells(operation["replaces"]["points"], g.w, g.h)
        own = np.isin(cells, line_cells(operation, g.w, g.h))
        stretch = cells[land[cells] & ~water[cells] & ~line[cells] & ~own]
        union[stretch] = True
        owner[stretch] = index
        details[index] = {"cells": cells, "stretch": stretch, "side_cells": 0,
                          "moved_cells": int(np.sum(~np.isin(cells, stored)))}
    has_down = down >= 0
    target = np.where(has_down, down, 0)
    into = has_down & union[target] & ~union
    feeders = np.flatnonzero(into & (river | (water & river[target])))
    # Channels by what they drain into, to walk a feeder's channel upstream.
    sources = np.flatnonzero(river & has_down)
    sources = sources[np.argsort(down[sources], kind="stable")]
    receivers = down[sources]
    fed = np.zeros(size, dtype=bool)
    side = np.zeros(size, dtype=bool)
    kind = np.zeros(size, dtype=np.int8)
    beside = _beside(union, g.w, g.h)

    def upstream(cell):
        low, high = np.searchsorted(receivers, [cell, cell + 1])
        return sources[low:high]

    def channel_of(feeder):
        """The channel above a feeder, off the old course, and whether it is
        a tributary: it comes from beyond the cells beside the old course,
        or carries water that runs in the old course above (a river that
        left the bed and comes back to it)."""
        channel, seen = [int(feeder)], {int(feeder)}
        for cell in channel:
            if not beside[cell]:
                return channel, True
            for other in upstream(cell):
                other = int(other)
                if union[other]:
                    if fed[other]:
                        return channel, True
                elif other not in seen:
                    seen.add(other)
                    channel.append(other)
        return channel, False

    # The river itself where it could not leave along the line, and lakes
    # that still overflow, keep the course below them; so does a tributary.
    # Without the river, the old valley's own water gathers anew and can
    # start a channel right beside the old bed. That is the old course's own
    # drainage, not a tributary: it goes dry with the course, so no channel
    # ends in the dry bed. Which is which can depend on what else keeps the
    # course, so feeders are settled until none changes.
    waiting = [int(feeder) for feeder in feeders]
    while waiting:
        still = []
        for feeder in waiting:
            if not (line[feeder] or water[feeder]) and not channel_of(feeder)[1]:
                still.append(feeder)
                continue
            cell = int(down[feeder])
            # Counted where it enters; the cells below are kept all the same.
            kind[cell] = max(kind[cell], 3 if line[feeder] else 2 if water[feeder] else 1)
            # Down the channel, through any cells beside the bed it wanders
            # into, to where it leaves the old course for good.
            seen = set()
            while cell >= 0 and (union[cell] or beside[cell]) and not line[cell] and cell not in seen:
                seen.add(cell)
                fed[cell] |= union[cell]
                cell = int(down[cell])
        if len(still) == len(waiting):
            break
        waiting = still
    for feeder in waiting:
        channel = channel_of(feeder)[0]
        side[channel] = True
        details[int(owner[down[feeder]])]["side_cells"] += len(channel)
    for row in details.values():
        stretch = row["stretch"]
        row["fed_by"] = {name: int(np.sum(kind[stretch] == code))
                         for code, name in FED_BY.items()}
    return (union & ~fed) | side, details


def replaced_report(grid, hydrology, detail: Mapping[str, Any]) -> Dict[str, Any]:
    """What became of a replaced course, after the last trace.

    ``dry_cells`` are old-course cells no channel runs in now; ``river_cells``
    still carry one, kept by what ``fed_by`` counts. Lakes the old course
    ran through are listed with their outflow now, so a lake the river used
    to fill that no longer overflows is seen.
    """
    stretch = np.asarray(detail["stretch"], dtype=np.int64)
    river = _field(hydrology, "is_river")
    discharge = _field(hydrology, "discharge_mean_m3s", float)
    dry = stretch[~river[stretch]]
    lake_id = _field(hydrology, "lake_id", np.int64)
    nodes = {int(node.id): node for node in getattr(hydrology, "lake_nodes", [])}
    seconds = float((getattr(hydrology, "lake_routing", None) or {}).get("seconds_per_year")
                    or 365.25 * 86400.)
    lakes, seen = [], set()
    for cell in np.asarray(detail["cells"], dtype=np.int64):
        node = nodes.get(int(lake_id[cell]))
        if node is None or node.id in seen:
            continue
        seen.add(node.id)
        lakes.append({**_place(grid, cell), "id": int(node.id),
                      "overflows": bool(node.hydrologically_open),
                      "outflow_m3s": round(float(node.outflow_m3yr) / seconds, 3)})
    rivers = int(river[stretch].sum())
    course = np.asarray(detail["cells"], dtype=np.int64)
    return {
        # The course as read on this build's ground (:func:`current_course`),
        # and how many of its cells the stored course did not have.
        "points": [[place["lon"], place["lat"]] for place in
                   (_place(grid, cell) for cell in course)],
        "moved_cells": int(detail.get("moved_cells") or 0),
        "status": ("unmatched" if not stretch.size
                   else "dry" if not rivers else "kept" if not dry.size else "partial"),
        "cells": int(stretch.size),
        "dry_cells": int(dry.size),
        "river_cells": rivers,
        "fed_by": dict(detail.get("fed_by") or {}),
        # Channels the old valley's own water started right beside the bed,
        # dry with it.
        "side_cells": int(detail.get("side_cells") or 0),
        # The valley's own water still crosses the dry bed, without a channel.
        "dry_discharge_max_m3s": round(float(discharge[dry].max()), 3) if dry.size else 0.,
        "lakes": lakes,
    }
