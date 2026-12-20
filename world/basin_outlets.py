"""Humid basins cut their outlets; dry basins stay closed (outlet incision model 1).

On Earth a closed basin keeps its water only where evaporation can balance
the inflow below the spill point: the Caspian, the Aral, the Great Salt Lake,
Eyre and Chad are dry basins. A basin in a wet climate fills, overflows, and
its outflow cuts down the lowest point of its rim, so over time it drains or
shrinks to a shallow lake held by a lowered sill (Lake Pannon drained by the
Danube's Iron Gates; the lakes the Colorado spilled through). Big humid lakes
survive only where the basin is young: scoured by the last ice sheet (the
Great Lakes, the Canadian Shield, Finland) or kept open by an active rift
(Baikal, Tanganyika, Malawi).

The relief this generator builds has no drainage history: plates, ranges and
an author's sculpt strokes enclose hollows hundreds of metres deep, and the
annual lake equilibrium (world/lake_equilibrium.py) fills every humid one to
its saddle. This model gives those hollows their age:

* The settled lakes on the repaired ground say which basins overflow and by
  how much (their annual outflow). A lake whose balance never reaches its
  saddle is closed: it is left alone, a saline lake or a salt pan.
* An overflowing lake's sill is lowered by bedrock incision, a stream-power
  rate in its outflow (``E = E_ref (Q / Q_ref)^m``, capped at a fast river's
  rate) over the age of the basin.
* The lake keeps the depth that is younger than that: the overdeepening the
  ice scoured below its sill, plus any moraine on the sill, and the part of
  a rift lake that lies in the graben. It never drops below the lake it
  drains into, or a few metres above its own floor.
* What is left (the drained floor's few metres, the depth the cut did not
  reach; not the ice's overdeepening) is finer than the grid when shallower
  than a quarter of the relief between the lake's neighbouring cells: a cell
  that spans that much relief holds a valley deeper than the remnant, and
  the outlet is cut to the old floor. Otherwise every range of a generated
  world held cell-sized lakes; the relief grows with the cell, so the rule
  follows the grid.
* The cut is one channel: from the deepest water left across the old lake
  floor to the saddle, then along the cheapest cut through the rim until the
  ground beyond is no higher, falling all the way; where the ground does not
  decide, both swing with its unresolved relief (world/channel_wander.py).
  Below the saddle, ground cut deeper than a river regrades its valley is a
  gorge, and a gorge longer than a few hundred kilometres is not cut.
  Protected, imported and author ground and the sea are never cut; a cut
  that would reach them is made shallower, or not at all.

Lakes are taken lowest first, so a lake upstream of a lowered lake can follow
it down. The build runs two passes (world/override.py): one on the first
climate, before the climate is solved again on the finished ground, and one
on that final climate, for the basins its rain fills and the pockets of old
lake floor that overflow on their own; a lake whose outlet the first pass cut
is not cut again. A local rebuild (world/local_rebuild.py) runs both passes
over the lakes its edited ground reaches only (``within``) and holds every
other outlet as cut. Limits: one annual climate per pass; no sediment infill
of a drained floor, no isostatic rebound, no outburst flood; one channel per
lake and pass.
See docs/scientific-evidence/humid-basin-outlets-2026-10-23/.
"""
from __future__ import annotations

import heapq
import math
from types import SimpleNamespace

import numpy as np

MODEL_VERSION = 1

#: Bedrock incision of an outlet carrying ``REFERENCE_DISCHARGE_M3S``. Large
#: rivers cut bedrock at 0.1 to 1 mm a year (Burbank and Anderson 2012,
#: Tectonic Geomorphology; Whipple 2004).
INCISION_RATE_M_YR = 3.0e-4
REFERENCE_DISCHARGE_M3S = 1000.0
#: Stream-power area/discharge exponent (Whipple and Tucker 1999: m about 0.5).
DISCHARGE_EXPONENT = 0.5
#: The fastest sustained bedrock incision of a big river outside active
#: uplift, so no outflow cuts faster however large.
MAXIMUM_INCISION_RATE_M_YR = 1.0e-3
#: How long a basin's outlet has overflowed: the age of an inherited
#: landscape's drainage. Lake Pannon took a few million years to drain.
BASIN_AGE_YR = 1.0e6
#: Depth left in a drained basin's lowest point: a shallow remnant or marsh
#: (the Congo's cuvette lakes, Balaton).
RESIDUAL_DEPTH_M = 5.0
#: What an outlet leaves is finer than the grid when shallower than this
#: share of the relief between the lake's neighbouring cells. That relief
#: spans two cells; the ground inside one spans about half of it, and a
#: valley through that ground cuts about half again, deeper than the
#: remnant, so real ground there drains. The relief grows with the cell, so
#: the rule follows the grid. On a balanced Quick world it dried 148 of 276
#: one-cell lakes and none of the 30 lakes of ten cells or more.
SUBGRID_RELIEF_SHARE = 0.25
#: Cuts smaller than this are not made.
MINIMUM_LOWERING_M = 1.0
#: Fall of the cut channel: the least that keeps it running downhill, a big
#: lowland river's gradient (the lower Amazon, about 1e-5). It is cut only
#: where the ground stands above it.
CHANNEL_GRADIENT = 1.0e-5
#: Below the old saddle, a channel cut deeper than this into the ground is
#: a gorge; shallower, it is the river regrading its own valley floor, which
#: rivers do by tens of metres over a glacial cycle.
GORGE_DEPTH_M = 25.0
#: Longest gorge an outlet cuts through its rim and beyond, measured from the
#: old saddle (the Iron Gates are about 130 km, the Grand Canyon 450 km).
MAXIMUM_GORGE_KM = 600.0
#: Share of a lake's area that must lie in its own graben for it to count as
#: a rift lake at that level. The grabens are the tectonics' half-grabens
#: (Tectonics.rift_graben, 60 km wide, one segment between two transfer
#: zones): a lake that tops a transfer zone into the next graben, or spreads
#: beyond its own graben's walls, is no longer held there.
RIFT_SHARE = 0.9
#: The ice's overdeepening is read from the scour under the lake's deepest
#: tenth, against the scour on its sill.
GLACIAL_FLOOR_PERCENTILE = 90.0
#: A lowered lake stands at least this far above the sea or the lake its
#: overflow drains into; its channel falls to that water and no lower, and
#: stays this far above the sea so it does not become sea itself.
FREEBOARD_M = 1.0
CHANNEL_FREEBOARD_M = 0.5
#: Shares of the full lowering tried, deepest first, when a cut cannot be
#: made (protected ground, the sea, a gorge too long).
LOWERING_FRACTIONS = (1.0, 0.75, 0.5, 0.35, 0.2, 0.1)
#: The unresolved relief of an old lake floor or a rim, metres: what the
#: terrain does not carry and a channel across it still finds (older
#: channels, beach ridges, the grain of the rock). A cut pays for it by the
#: kilometre, between none and twice this by the wander field
#: (world/channel_wander.py), on top of the ground above the channel, so
#: across an even floor the channel follows the field's low ground and
#: swings with it. Paying for each cell entered, whatever its length, made
#: every step alike and the cheapest course a ruled grid line; one about
#: 1,200 km long crossed a drained floor of a seed-23 world.
FLOOR_RELIEF_M = 25.0


def subgrid_relief(elevation, land, adjacent):
    """The relief between each cell's land neighbours in metres, flat (sea ones read as the cell)."""
    z = np.asarray(elevation, dtype=np.float64).ravel()
    around = np.where(np.asarray(land, dtype=bool).ravel()[adjacent], z[adjacent], z[None, :])
    return around.max(axis=0) - around.min(axis=0)


def lowering_m(outflow_m3s: float) -> float:
    """Sill lowering a basin's outflow cuts over the basin's age."""
    if outflow_m3s <= 0.0:
        return 0.0
    rate = INCISION_RATE_M_YR * (outflow_m3s / REFERENCE_DISCHARGE_M3S) ** DISCHARGE_EXPONENT
    return min(rate, MAXIMUM_INCISION_RATE_M_YR) * BASIN_AGE_YR


def _rift_level(cells, z, area, graben):
    """Highest level at which the lake lies in its deepest point's graben, or None."""
    order = cells[np.argsort(z[cells], kind="stable")]
    own = graben[order[0]]
    if own < 0:
        return None
    inside = np.cumsum(np.where(graben[order] == own, area[order], 0.0))
    total = np.cumsum(area[order])
    valid = np.flatnonzero(inside >= RIFT_SHARE * total)
    last = int(valid[-1])
    # A lake at a level covers the cells strictly below it.
    return float(z[order[last + 1]]) if last + 1 < order.size else math.inf


def _remaining_lake(pit, cells, z, level, adjacent):
    """The old lake bed below the new level that still holds the deepest water."""
    if z[pit] >= level:
        return set()
    domain = {int(cell) for cell in cells if z[cell] < level}
    kept = {int(pit)}
    queue = [int(pit)]
    for cell in queue:
        for other in adjacent[:, cell]:
            other = int(other)
            if other in domain and other not in kept:
                kept.add(other)
                queue.append(other)
    return kept


def _step_cost(above, length_m, wander, cell):
    """What a cut pays to cross ``length_m`` of ground standing ``above``
    the channel: per kilometre, with the floor's unresolved relief where
    the grid carries the wander field (``FLOOR_RELIEF_M``)."""
    relief = 0.0 if wander is None else FLOOR_RELIEF_M * (1.0 + float(wander[cell]))
    return length_m * 1e-3 * (above + relief) + 1e-6


def _inner_path(start, cells, z, level, adjacent, remaining, wander=None, steps=None):
    """Cheapest channel from the lowered lake to the old outlet cell.

    Dijkstra over the old lake bed: crossing a cell costs its height above
    the new level by the kilometre (``_step_cost``), so the channel follows
    the lowest floor down to the part of the bed still under water. With
    ``wander`` (world/channel_wander.py, in (-1, 1)) it also pays the floor's
    relief the terrain does not carry, and the channel is laid as a course
    that keeps getting cheaper to finish and swings with that relief
    (``channel_wander.wandering_path``), not as the cheapest path, which
    ran dead straight across an even floor. ``steps`` are the
    neighbour step lengths in metres (a kilometre where absent). Returns the
    path from the cell next to that water to ``start``, or None when it
    cannot be reached.
    """
    if int(start) in remaining:
        return []
    domain = {int(cell) for cell in cells}
    domain.add(int(start))
    if wander is not None and steps is not None:
        # What is left to pay from each cell to the water, then a course
        # that keeps getting nearer it and swings with the floor's relief
        # (channel_wander.wandering_path): the cheapest path itself runs
        # ruled wherever the floor is even.
        from .channel_wander import wandering_path
        left = {int(cell): 0.0 for cell in remaining if int(cell) in domain}
        heap = [(0.0, cell) for cell in left]
        heapq.heapify(heap)
        while heap:
            cost, cell = heapq.heappop(heap)
            if cost > left.get(cell, math.inf):
                continue
            for k in range(adjacent.shape[0]):
                other = int(adjacent[k, cell])
                if other == cell or other not in domain or other in remaining:
                    continue
                # The course from ``other`` enters ``cell``.
                above = max(float(z[cell]) - level, 0.0)
                step = cost + _step_cost(above, float(steps[k, cell]), wander, cell)
                if step < left.get(other, math.inf):
                    left[other] = step
                    heapq.heappush(heap, (step, other))
        if int(start) not in left:
            return None
        def entering(cell, k, other):
            return _step_cost(max(float(z[other]) - level, 0.0), float(steps[k, cell]),
                              wander, other)

        course = wandering_path(int(start), left, adjacent, steps, wander, entering,
                                2.0 * FLOOR_RELIEF_M * 1e-3)
        if course is None:
            return None
        return course[-2::-1]
    best = {int(start): 0.0}
    previous = {}
    heap = [(0.0, int(start))]
    while heap:
        cost, cell = heapq.heappop(heap)
        if cost > best.get(cell, math.inf):
            continue
        if cell in remaining:
            path = []
            cursor = previous.get(cell)
            while cursor is not None:
                path.append(cursor)
                cursor = previous.get(cursor)
            return path
        for k in range(adjacent.shape[0]):
            other = int(adjacent[k, cell])
            if other == cell or other not in domain:
                continue
            above = max(float(z[other]) - level, 0.0)
            length = 1000.0 if steps is None else float(steps[k, cell])
            step = cost + _step_cost(above, length, wander, other)
            if step < best.get(other, math.inf):
                best[other] = step
                previous[other] = cell
                heapq.heappush(heap, (step, other))
    return None


def _outer_path(path, crest_end, cells, z, level, land, adjacent, steps, wander):
    """The way an outlet's gorge leaves its saddle: the cheapest cut.

    Dijkstra from the saddle over the ground outside the lake: crossing a
    cell costs its height above the channel there by the kilometre (the
    channel falls ``CHANNEL_GRADIENT`` from ``level``, its height at the
    saddle), with the ground's unresolved relief (``_step_cost``), so the
    gorge follows the low ground through the rim; the gorge is then laid
    from the saddle to the cell it found as a swinging course
    (``_swung_tail``). The spill path itself ran steepest down the rim's
    outer side, a dead straight gorge hundreds of kilometres long on an
    even flank. The search ends at the first cell
    the channel no longer stands below (lower ground, the sea, other water's
    floor); returns the cells after the saddle down to and with it, or None
    when none lies within the gorge's reach.
    """
    start = int(path[crest_end])
    inside = {int(cell) for cell in cells}
    reach = MAXIMUM_GORGE_KM * 1000.0
    best = {start: 0.0}
    distance = {start: 0.0}
    previous = {}
    heap = [(0.0, start)]
    while heap:
        cost, cell = heapq.heappop(heap)
        if cost > best.get(cell, math.inf):
            continue
        head = level - CHANNEL_GRADIENT * distance[cell]
        if cell != start and (not land[cell] or z[cell] <= head):
            tail = [cell]
            while previous.get(tail[-1], start) != start:
                tail.append(previous[tail[-1]])
            tail = tail[::-1]
            if wander is not None:
                tail = _swung_tail(start, tail, best, distance, z, level, land, adjacent,
                                   steps, wander, inside) or tail
            return tail
        if not land[cell]:
            continue
        for k in range(adjacent.shape[0]):
            other = int(adjacent[k, cell])
            if other == cell or other in inside:
                continue
            length = float(steps[k, cell])
            along = distance[cell] + length
            if along > reach:
                continue
            above = max(float(z[other]) - (level - CHANNEL_GRADIENT * along), 0.0)
            step = cost + _step_cost(above, length, wander, other)
            if step < best.get(other, math.inf):
                best[other] = step
                distance[other] = along
                previous[other] = cell
                heapq.heappush(heap, (step, other))
    return None


def _swung_tail(start, tail, explored, distance, z, level, land, adjacent, steps, wander,
                inside):
    """The gorge from ``start`` to the end of ``tail``, swung with the
    ground's unresolved relief (``channel_wander.wandering_path``) over the
    ground the search reached, or None. The cheapest cut ran ruled down an
    even flank, a diagonal trench of ten cells on a seed-23 world."""
    from .channel_wander import wandering_path
    end = int(tail[-1])
    domain = set(explored)

    def entering(cell, k, other):
        length = float(steps[k, cell])
        channel = level - CHANNEL_GRADIENT * (distance.get(cell, 0.0) + length)
        return _step_cost(max(float(z[other]) - channel, 0.0), length, wander, other)

    left = {end: 0.0}
    heap = [(0.0, end)]
    while heap:
        cost, cell = heapq.heappop(heap)
        if cost > left.get(cell, math.inf):
            continue
        for k in range(adjacent.shape[0]):
            other = int(adjacent[k, cell])
            if other == cell or other not in domain or other in inside or other == end:
                continue
            if not land[other] and other != start:
                continue
            back = np.flatnonzero(adjacent[:, other] == cell)
            if not back.size:
                continue
            step = cost + entering(other, int(back[0]), cell)
            if step < left.get(other, math.inf):
                left[other] = step
                heapq.heappush(heap, (step, other))
    if start not in left:
        return None
    course = wandering_path(start, left, adjacent, steps, wander, entering,
                            2.0 * FLOOR_RELIEF_M * 1e-3)
    if course is None or len(course) - 1 > 2 * len(tail):
        return None
    return course[1:]


def _step(a, b, steps, adjacent):
    match = np.flatnonzero(adjacent[:, a] == b)
    return float(steps[match[0], a]) if match.size else 0.0


def _plan(level, inner, path, crest_end, z, land, blocked, steps, adjacent, floor):
    """Target heights of one outlet cut, or the reason it cannot be made.

    The channel falls from the new level across the old lake bed to the old
    saddle, then down the spill path until the ground beyond is no higher.
    ``floor`` is the lowest height any cut may reach: the surface of the lake
    the overflow drains into, or the sea with a freeboard. When the channel
    would fall below it, the reason carries how much higher the lake must
    stand.
    """
    targets = {}
    head = level
    previous = None
    # Across the old lake floor, then through the saddle.
    for cell in [*inner, *path[1:crest_end + 1]]:
        if previous is not None:
            head -= CHANNEL_GRADIENT * _step(previous, cell, steps, adjacent)
        if z[cell] > head:
            targets[cell] = head
        previous = cell
    reached = False
    gorge_m = 0.0
    for cell in path[crest_end + 1:]:
        # Down the spill path until the ground is no higher than the channel
        # (the native path falls on from there) or under the receiving water.
        if not land[cell] or z[cell] <= head or z[cell] < floor:
            reached = True
            break
        length = _step(previous, cell, steps, adjacent)
        head -= CHANNEL_GRADIENT * length
        if z[cell] - head > GORGE_DEPTH_M:
            gorge_m += length
        targets[cell] = head
        previous = cell
    if not reached:
        return None, "no_lower_ground"
    if gorge_m > MAXIMUM_GORGE_KM * 1000.0:
        return None, "gorge_too_long"
    cut = np.fromiter(targets, dtype=np.int64, count=len(targets))
    if cut.size and blocked[cut].any():
        return None, "protected"
    if targets and min(targets.values()) < floor:
        # How much higher the lake must stand for its channel to fall to the
        # water it drains into and no lower.
        return None, ("at_receiving_water", floor - min(targets.values()))
    return targets, "applied"


def _spill_paths(routing):
    """Each settled lake's overflow by its largest transfer, by source lake."""
    outlets = {}
    for transfer in routing.get("transfers", []):
        source = int(transfer.get("source_lake", -1))
        if source < 0:
            continue
        if source not in outlets or transfer["rate_m3yr"] > outlets[source]["rate_m3yr"]:
            outlets[source] = transfer
    return outlets


def lakes_meeting(grid, settled, mask):
    """The water and spill paths of the settled lakes that meet ``mask``.

    A lake meets it where its cells or its spill path do, as :func:`incise`
    takes lakes with ``within``. Returns two boolean grids: those lakes'
    cells and their spill paths.
    """
    mask = np.asarray(mask, dtype=bool).ravel()
    outlets = _spill_paths(getattr(settled, "lake_routing", None) or {})
    water = np.zeros(mask.size, dtype=bool)
    paths = np.zeros(mask.size, dtype=bool)
    for node in getattr(settled, "lake_nodes", None) or []:
        cells = np.asarray(node.cells, dtype=np.int64)
        if not cells.size:
            continue
        cells = cells[:, 0] * grid.w + cells[:, 1]
        transfer = outlets.get(int(node.id))
        path = np.asarray([] if transfer is None else transfer["cells"], dtype=np.int64)
        if mask[cells].any() or mask[path].any():
            water[cells] = True
            paths[path] = True
    shape = (grid.h, grid.w)
    return water.reshape(shape), paths.reshape(shape)


def _cut(ctx, z, settled, cut_before, records, counts):
    """Every overflowing lake of one settled water state, lowest first."""
    grid = ctx.grid
    routing = getattr(settled, "lake_routing", None) or {}
    seconds_year = float(routing.get("seconds_per_year") or 365.25 * 86400.0)
    outlets = _spill_paths(routing)
    nodes = {int(node.id): node for node in getattr(settled, "lake_nodes", None) or []}
    new_level = {}

    def note(node, status, **extra):
        counts[status] = counts.get(status, 0) + 1
        records.append({"lake": int(node.id), "status": status,
                        "level_m": round(float(node.level_m), 2),
                        "area_km2": round(float(node.area_km2), 1), "pit": int(node.pit),
                        **extra})

    # Lowest first: a lake drains into one already lowered, never below it.
    for node in sorted(nodes.values(), key=lambda item: (float(item.level_m), int(item.id))):
        if not node.hydrologically_open or node.outflow_m3yr <= 0.0:
            continue
        cells = np.asarray(node.cells, dtype=np.int64)
        if not cells.size:
            continue
        cells = cells[:, 0] * grid.w + cells[:, 1]
        transfer = outlets.get(int(node.id))
        path = [] if transfer is None else [int(cell) for cell in transfer["cells"]]
        if ctx.within is not None and not (ctx.within[cells].any() or ctx.within[path].any()):
            # Outside the ground this pass may cut (a local rebuild's edit).
            continue
        if transfer is None:
            note(node, "no_outlet_path")
            continue
        crest_end = int(transfer["crest_end"])
        if cut_before[path[:crest_end + 1]].any():
            # Its outlet is a channel an earlier pass already cut.
            continue
        if ctx.blocked[cells].any():
            note(node, "protected")
            continue
        level = float(node.level_m)
        discharge = float(node.outflow_m3yr) / seconds_year
        lowering = lowering_m(discharge)
        floor_z = float(z[cells].min())
        # The depth younger than the basin: the ice's overdeepening below its
        # sill and a moraine on the sill, or the part of a rift lake that
        # lies in the graben. The outlet cannot have cut that away.
        floors = {"drained": floor_z + RESIDUAL_DEPTH_M}
        if ctx.erosion is not None:
            sill = np.asarray(path[1:crest_end + 1], dtype=np.int64)
            scour = float(np.percentile(ctx.erosion[cells], GLACIAL_FLOOR_PERCENTILE))
            young = (max(scour - float(ctx.erosion[sill].max()), 0.0)
                     + float(ctx.deposition[sill].max()))
            if young > 0.0:
                floors["glacial"] = floor_z + young
        if ctx.has_graben:
            rift_level = _rift_level(cells, z, ctx.area, ctx.graben)
            if rift_level is not None:
                floors["rift"] = rift_level
        receiving = int(transfer.get("receiving_lake", -1))
        # The channel falls to the sea or to the lake it drains into, and the
        # lake stands at least a freeboard above that water.
        floor = ctx.sea_level + CHANNEL_FREEBOARD_M
        floors["sea"] = ctx.sea_level + FREEBOARD_M
        if receiving >= 0 and receiving in nodes:
            # Never below the lake this one drains into, as that lake now stands.
            water = new_level.get(receiving, float(nodes[receiving].level_m))
            floors["downstream"] = water + FREEBOARD_M
            floor = max(floor, water)
        bound = max(floors, key=floors.get)
        target = max(level - lowering, floors[bound])
        # What the outlet leaves (a drained floor's marsh, the depth the cut
        # did not reach) is finer than the grid when shallower than a share
        # of the relief between the lake's neighbours: a valley the cell does
        # not resolve drains it, and it stood as a cell-sized lake in every
        # range (LK2). The ice's overdeepening is the young depth of real
        # lake country and is kept.
        fine = SUBGRID_RELIEF_SHARE * float(ctx.relief[cells].min())
        holding = bound if floors[bound] > level - lowering else "incision"
        if lowering > 0.0 and holding in ("drained", "incision") and target - floor_z < fine:
            subgrid = max([floor_z, *(floors[name] for name in ("sea", "downstream", "rift")
                                      if name in floors)])
            if subgrid < target:
                target = floors["subgrid"] = subgrid
                bound = "subgrid"
        details = {"outflow_m3s": round(discharge, 2), "lowering_m": round(lowering, 1),
                   "held_by": bound if floors[bound] > level - lowering else "incision"}
        if level - target < MINIMUM_LOWERING_M:
            note(node, "kept", **details)
            continue
        if "downstream" in floors:
            details["drains_into"] = receiving
        status = "no_cut"
        for fraction in LOWERING_FRACTIONS:
            attempt = level - fraction * (level - target)
            targets = None
            # A channel that would fall below the water it drains into is
            # raised by what it lacks, a few times, before a shallower cut.
            for _rise in range(3):
                if level - attempt < MINIMUM_LOWERING_M:
                    break
                remaining = _remaining_lake(int(node.pit), cells, z, attempt, ctx.adjacent)
                if not remaining and bound == "subgrid":
                    # Cut to its floor, no water is left: the channel starts
                    # at the lowest point of the old bed.
                    remaining = {int(node.pit)}
                inner = _inner_path(path[0], cells, z, attempt, ctx.adjacent, remaining,
                                    ctx.wander, ctx.steps)
                if inner is None:
                    status = "no_inner_path"
                    break
                # The channel's height at the saddle, as ``_plan`` falls to it.
                head, previous = attempt, None
                for cell in [*inner, *path[1:crest_end + 1]]:
                    if previous is not None:
                        head -= CHANNEL_GRADIENT * _step(previous, cell, ctx.steps, ctx.adjacent)
                    previous = cell
                route = path
                tail = (None if ctx.wander is None else
                        _outer_path(path, crest_end, cells, z, head, ctx.land,
                                    ctx.adjacent, ctx.steps, ctx.wander))
                if tail is not None:
                    route = [*path[:crest_end + 1], *tail]
                targets, status = _plan(attempt, inner, route, crest_end, z, ctx.land,
                                        ctx.blocked, ctx.steps, ctx.adjacent, floor)
                if targets is not None or not isinstance(status, tuple):
                    break
                status, lacking = status
                attempt += lacking + 1e-6
            if isinstance(status, tuple):
                status = status[0]
            if level - attempt < MINIMUM_LOWERING_M:
                break
            if targets is None:
                # Why the full lowering could not be cut; a shallower one is tried.
                details.setdefault("shallower_because", status)
                continue
            for cell, height in targets.items():
                z[cell] = min(z[cell], height)
            new_level[int(node.id)] = attempt
            note(node, "applied", new_level_m=round(attempt, 2), cut_cells=len(targets),
                 cut_m=round(level - attempt, 1), **details)
            break
        if int(node.id) not in new_level:
            note(node, status, **details)


def incise(grid, cfg, elevation, land, settle, *, protected=None,
           glacial=None, graben=None, already_cut=None, within=None):
    """Lower the sills of overflowing humid basins on ``elevation``, one pass.

    ``settle(ground)`` returns a Hydrology whose lakes were settled on that
    ground (``lake_nodes`` and ``lake_routing``). ``glacial`` carries the
    ice's ``erosion_m`` and ``deposition_m``; ``graben`` numbers each rift
    graben (Tectonics.rift_graben; -1 elsewhere); a lake whose outlet runs
    over ``already_cut`` ground (an earlier pass's channels) is not cut
    again. With ``within``, only the lakes whose water or spill path meets
    it are taken (a local rebuild's edited basins, world/local_rebuild.py);
    the rest are left out of the pass and its report. Returns the cut
    ground, the change (zero or negative, exact at the archive's float32
    precision) and a report.
    """
    from .surface_topology import neighbours, step_lengths_m

    before = np.asarray(elevation, dtype=np.float64)
    shape = before.shape
    land = np.asarray(land, dtype=bool)
    z = before.ravel().copy()
    blocked = (np.zeros(z.size, dtype=bool) if protected is None
               else np.asarray(protected, dtype=bool).ravel().copy())
    blocked |= ~land.ravel()
    ctx = SimpleNamespace(grid=grid, land=land.ravel(), blocked=blocked,
                          area=np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float),
                                               shape).ravel(),
                          sea_level=float(getattr(cfg, "sea_level_m", 0.0)),
                          erosion=None, deposition=None,
                          graben=np.full(z.size, -1, dtype=np.int64), has_graben=False,
                          within=(None if within is None
                                  else np.asarray(within, dtype=bool).ravel()))
    ctx.adjacent = neighbours(grid)
    ctx.steps = step_lengths_m(grid, ctx.adjacent)
    ctx.relief = subgrid_relief(before, land, ctx.adjacent)
    from .channel_wander import wander_field
    # A grid too coarse for the unresolved relief cuts along the spill path.
    ctx.wander = wander_field(grid, int(getattr(cfg, "seed", 0)))
    if ctx.wander is not None:
        ctx.wander = ctx.wander.ravel()
    if glacial is not None:
        ctx.erosion = np.asarray(getattr(glacial, "erosion_m", np.zeros(shape)), dtype=float).ravel()
        ctx.deposition = np.asarray(getattr(glacial, "deposition_m", np.zeros(shape)),
                                    dtype=float).ravel()
    if graben is not None:
        ctx.graben = np.where(ctx.land, np.asarray(graben, dtype=np.int64).ravel(), -1)
    # Asked at every cut; the grabens do not change while the outlets cut.
    ctx.has_graben = bool((ctx.graben >= 0).any())

    records = []
    counts = {}
    cut_before = (np.zeros(z.size, dtype=bool) if already_cut is None
                  else np.asarray(already_cut, dtype=bool).ravel())
    _cut(ctx, z, settle(before), cut_before, records, counts)

    after = z.reshape(shape)
    # The change at the archive's precision: the saved ground minus this
    # change gives back the repaired ground exactly (drainage_validation).
    change = (after.astype(np.float32).astype(np.float64)
              - before.astype(np.float32).astype(np.float64))
    cut = change < 0.0
    change = np.where(cut, change, 0.0)
    result = np.where(cut, after, before)
    report = {
        "model_version": MODEL_VERSION,
        "method": ("Overflowing settled lakes lower their sills by stream-power bedrock incision "
                   "over the basin's age; closed lakes, glacial overdeepenings and rift grabens "
                   "are kept"),
        "lakes_considered": len(records),
        "outcomes": dict(sorted(counts.items())),
        "cut_cells": int(cut.sum()),
        "maximum_cut_m": round(float(max(0.0, -change.min())), 2),
        "cut_volume_km3": round(float((-change.ravel() * ctx.area).sum() / 1000.0), 1),
        # Every cut, and every lake its youth kept.
        "lakes": [record for record in records if record["status"] != "kept"
                  or record["held_by"] in ("glacial", "rift")],
        "constants": {
            "incision_rate_m_yr": INCISION_RATE_M_YR,
            "reference_discharge_m3s": REFERENCE_DISCHARGE_M3S,
            "discharge_exponent": DISCHARGE_EXPONENT,
            "maximum_incision_rate_m_yr": MAXIMUM_INCISION_RATE_M_YR,
            "basin_age_yr": BASIN_AGE_YR,
            "residual_depth_m": RESIDUAL_DEPTH_M,
            "channel_gradient": CHANNEL_GRADIENT,
            "gorge_depth_m": GORGE_DEPTH_M,
            "maximum_gorge_km": MAXIMUM_GORGE_KM,
            "rift_share": RIFT_SHARE,
        },
        "limits": ("One annual climate on the repaired ground; no sediment infill of a drained "
                   "floor, isostatic rebound or outburst flood; one channel per lake and pass."),
    }
    return SimpleNamespace(elevation=result, change_m=change, report=report)


