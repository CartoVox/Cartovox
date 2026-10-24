"""Annual fill-spill-merge lake equilibrium on the native depression hierarchy.

The finite storage reference integrates pools through time from an explicit
origin. Under fixed annual forcing its long-run state is reached only after
hundreds to thousands of modeled years. This module solves that steady state
directly. A pool rises from dry while delivered water exceeds the net demand
of its wet surface; once its whole subtree is wet it spills at its saddle,
and full siblings merge into their parent. Per-cell rates are the finite
forcing's own annual totals (runoff, direct liquid, evaporation, seepage), so
both models share geometry and laws; only time is removed.

The level rises through whole cells. A pool whose water runs out part-way
through a height group is pinned at that group's ground height, with the wet
share recorded; only cells strictly below the level are painted. A basin
whose water cannot cover one whole cell is a dry or subgrid terminal, never a
painted minimum pool. Equilibria are reached from dry: with gaining wet
surfaces (rain above losses) the first sufficient level is the one reported.

Limits: annual totals; no lake ice/energy, returned seepage, backwater or
travel time. Seasonal outflow timing is the caller's stated approximation.
See docs/scientific-evidence/world-trust-closed-basin-routing-2026-10-10/.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

MODEL_VERSION = 1
CLOSURE_TOLERANCE = 1e-9


@dataclass(frozen=True)
class AnnualForcing:
    """Per-cell annual totals on the native grid, flattened.

    runoff_m3 is terrestrial runoff generated while a cell is dry; liquid_m,
    evaporation_m and seepage_m are depths over one year on wet surface.
    """
    runoff_m3: np.ndarray
    liquid_m: np.ndarray
    evaporation_m: np.ndarray
    seepage_m: np.ndarray


@dataclass(frozen=True)
class Pool:
    """One standing-water body (or dry terminal) at equilibrium.

    ``node`` is the active hierarchy node. Volumes are m3 per year except
    volume_m3 (standing storage). inflow_m3 counts dry-ground runoff that
    reaches the water plus spills from other pools; it excludes rain that
    falls on the wet surface itself, which is liquid_m3.
    """
    node: int
    level_m: float
    full: bool
    cells: np.ndarray
    shoreline_cells: np.ndarray
    shoreline_fraction: float
    wet_area_m2: float
    volume_m3: float
    runoff_in_m3: float
    transfer_in_m3: float
    liquid_m3: float
    evaporation_m3: float
    seepage_m3: float
    outflow_m3: float
    unresolved_m3: float = 0.
    pass_through: bool = False

    @property
    def inflow_m3(self) -> float:
        return self.runoff_in_m3 + self.transfer_in_m3

    @property
    def painted(self) -> bool:
        return bool(self.cells.size)


@dataclass(frozen=True)
class Transfer:
    """Annual overflow from a full pool along its native spill path."""
    source: int
    receiving: int  # active pool node; 0 for the ocean
    rate_m3: float
    cells: tuple[int, ...]
    crest_end: int
    terminal: int


@dataclass(frozen=True)
class LakeEquilibrium:
    pools: tuple[Pool, ...]
    transfers: tuple[Transfer, ...]
    depth_m: np.ndarray
    pool_node: np.ndarray      # active pool node of every painted cell, else 0
    wet_fraction: np.ndarray   # 1 painted, shoreline share on pinned cells
    runoff_m3: float
    ocean_runoff_m3: float
    ocean_spill_m3: float
    consumed_m3: float
    unresolved_m3: float
    node_pool: np.ndarray      # final active pool of every hierarchy node
    model_version: int = MODEL_VERSION

    def pool(self, node):
        for pool in self.pools:
            if pool.node == node:
                return pool
        raise KeyError(node)


def annual_forcing(cycle) -> AnnualForcing:
    """Sum a prepared finite StorageCycle into its exact annual totals."""
    steps = cycle.steps
    if not steps:
        raise ValueError('Annual forcing needs at least one prepared step')
    totals = {}
    for key in ('runoff_m3', 'rain_m', 'evaporation_m', 'seepage_m'):
        values = [np.asarray(step[key], dtype=float) for step in steps]
        totals[key] = np.sum(values, axis=0).ravel()
    return AnnualForcing(totals['runoff_m3'], totals['rain_m'],
                         totals['evaporation_m'], totals['seepage_m'])


def seasonal_forcing(cycle):
    """Per-season totals (seasons x cells) of a prepared StorageCycle."""
    n = cycle.steps_per_season
    names = tuple(cycle.season_names)
    result = {}
    for key in ('runoff_m3', 'rain_m', 'evaporation_m', 'seepage_m'):
        result[key] = np.stack([
            np.sum([np.asarray(step[key], dtype=float)
                    for step in cycle.steps[index * n:(index + 1) * n]], axis=0).ravel()
            for index in range(len(names))])
    return names, result


def _check_forcing(geometry, forcing):
    count = geometry.elevation.size
    land = geometry.land.ravel()
    arrays = []
    for name in ('runoff_m3', 'liquid_m', 'evaporation_m', 'seepage_m'):
        value = np.asarray(getattr(forcing, name), dtype=float).ravel()
        if value.shape != (count,) or not np.isfinite(value).all() or (value < 0).any():
            raise ValueError(f'Equilibrium {name} must be finite nonnegative native values')
        arrays.append(value)
    if np.any(arrays[0][~land]):
        raise ValueError('Equilibrium runoff can only start on land')
    return arrays


def _own_groups(hierarchy, z, demand):
    """Per node: own-cell height groups (ascending) with summed demand."""
    owner = hierarchy.owner.ravel()
    cells = np.flatnonzero(owner > 0)
    order = cells[np.lexsort((z[cells], owner[cells]))]
    groups = {}
    if not order.size:
        return groups
    keys = owner[order]
    heights = z[order]
    breaks = np.flatnonzero((np.diff(keys) != 0) | (np.diff(heights) != 0)) + 1
    starts = np.r_[0, breaks]
    stops = np.r_[breaks, order.size]
    for start, stop in zip(starts, stops):
        groups.setdefault(int(keys[start]), []).append(
            (float(heights[start]), math.fsum(demand[order[start:stop]].tolist()),
             order[start:stop]))
    return groups


def solve_equilibrium(geometry, forcing: AnnualForcing, *,
                      pass_through=(), receiver=None, spill_targets=None,
                      memo=None, prefer=(), level_targets=False) -> LakeEquilibrium:
    """Steady annual pools reached from dry on a prepared StorageGeometry.

    Demand of a wet cell is (evaporation + seepage - liquid) x area, plus the
    runoff it no longer generates once covered. A node is full when the water
    delivered into its subtree exceeds the largest demand met on the way up
    from dry; it then passes the remainder over its saddle. Water and transfer
    order follow the finite reference's split-flow terminals and spill routes.

    ``pass_through`` names hierarchy nodes an author keeps free of standing
    water. Their whole subtree stays unpainted and loses nothing, so delivered
    water crosses their saddle as if the hollow were full. That is an explicit
    authored exception, not evaporation, an underground route or a dry climb.

    ``receiver`` routes dry runoff on one receiver per cell (the channel
    forest the rivers follow) instead of both split branches; it may only
    end at native sinks, so every drop still reaches a leaf hollow or the
    sea. ``spill_targets`` maps a spill path's cells to the cell its overflow
    actually reaches on that forest, where that is not the path's own end.

    ``memo`` is a dict a caller keeps while it re-solves one geometry and one
    forcing on other routings: the height groups and node demands depend on
    neither routing nor spill targets, so they are worked out once.

    ``prefer`` holds (source, receiving) pools of an earlier solve that
    brimmed at one saddle; where both ways are possible, overflow between
    them takes that direction.

    With ``level_targets``, overflow whose given target is a full pool
    brimming at the same saddle (an equal head) goes there too, instead of on
    to a lower side: the forest carries it into that pool's water, and the
    pool's outflow carries it on. ``settle`` asks for it only where lakes
    and channels have not agreed without it.
    """
    runoff, liquid, evaporation, seepage = _check_forcing(geometry, forcing)
    hierarchy = geometry.hierarchy
    nodes = hierarchy.nodes
    count = len(nodes)
    z = geometry.elevation.ravel()
    area = geometry.areas
    land = geometry.land.ravel()
    owner = hierarchy.owner.ravel()
    loss_rate = (evaporation + seepage - liquid) * area
    dry = np.zeros(z.size, dtype=bool)
    authored = sorted({int(node_id) for node_id in pass_through})
    for node_id in authored:
        if not 1 <= node_id <= count:
            raise ValueError('Pass-through hollows must be hierarchy nodes')
        dry[hierarchy.cells(node_id)] = True

    # Every drop's terminal: both split branches, as the finite model routes
    # dry runoff, or the one receiver given. Water draining straight to the
    # ocean never meets a pool.
    sinks = geometry._sinks
    if receiver is None:
        accumulated = geometry.split_flow.accumulate(
            runoff.reshape(geometry.elevation.shape)[None])[0].ravel()
    else:
        from .surface_flow import forest_accumulate
        receiver = np.asarray(receiver, dtype=np.int64).ravel()
        native = np.zeros(z.size, dtype=bool)
        native[sinks] = True
        if receiver.shape != z.shape or (~native & (receiver < 0)).any():
            raise ValueError('Equilibrium routing may only end at native sinks')
        accumulated = forest_accumulate(receiver, runoff)
        sinks = np.flatnonzero(receiver < 0)
    direct = np.bincount(owner[sinks], weights=accumulated[sinks], minlength=count + 1)
    # Ocean cells are native sinks owned by node 0.
    ocean_runoff = float(direct[0])
    direct[0] = 0.

    key = tuple(authored)
    known = memo.get(key) if memo is not None else None
    if known is None:
        demand = np.where(dry, 0., loss_rate + runoff)
        groups = _own_groups(hierarchy, z, demand)
        capacity = np.zeros(count + 1)  # demand with the whole subtree wet
        need = np.zeros(count + 1)      # largest demand met while rising from dry
        for node in nodes:              # children precede their parent
            base = math.fsum(capacity[child] for child in node.children)
            own = groups.get(node.id, [])
            running = base
            highest = base
            for _height, value, _cells in own:
                running += value
                highest = max(highest, running)
            capacity[node.id] = running
            need[node.id] = math.inf if node.spill_m is None else highest
        known = (groups, capacity, need, math.fsum(runoff.tolist()))
        if memo is not None:
            memo[key] = known
    groups, capacity, need, total = known

    received = np.zeros(count + 1)
    full = np.zeros(count + 1, dtype=bool)
    events = []
    ocean_spill = 0.

    def active_pool(node_id):
        while nodes[node_id - 1].parent > 0:
            parent = nodes[node_id - 1].parent
            if not all(full[child] for child in nodes[parent - 1].children):
                break
            node_id = parent
        return node_id

    def accept(node_id, value):
        while node_id > 0:
            received[node_id] += value
            node_id = nodes[node_id - 1].parent

    # Lakes brimming at one saddle (an equal head) can each overflow into the
    # other; which does is set by which fills first, so by the order their
    # water arrives. To keep a direction in ``prefer``, a full pool's
    # overflow into the neighbour that should overflow into it, while that
    # neighbour is still filling, waits until every catchment has been
    # poured. If the neighbour fills on its own, its overflow comes this way
    # even though this pool is full, and the waiting water then leaves by a
    # lower side; if not, the waiting water fills it after all.
    prefer = set(prefer)
    passing = set()
    waiting = []
    poured: dict[int, set] = {}  # pools each pool has overflowed into

    def reaches(start, goal):
        seen, pending = {start}, [start]
        while pending:
            for node_id in poured.get(pending.pop(), ()):
                if node_id == goal:
                    return True
                if node_id not in seen:
                    seen.add(node_id)
                    pending.append(node_id)
        return False

    def held_back(target_pool, current):
        node_id = target_pool
        while node_id > 0:
            if (node_id, current) in prefer:
                return node_id
            node_id = nodes[node_id - 1].parent
        return 0

    def pour(current, volume, visited, resumed=False):
        nonlocal ocean_spill
        while volume > 0:
            current = active_pool(current)
            if not full[current]:
                room = need[current] - received[current]
                if volume <= room:
                    accept(current, volume)
                    volume = 0.
                    break
                overflow = received[current] + volume - capacity[current]
                accept(current, capacity[current] - received[current])
                full[current] = True
                volume = overflow
                visited.clear()
                merged = active_pool(current)
                if merged != current:
                    current = merged
                    continue
            visited.add(current)
            destination = None
            # The given routing's ends first; where they lead nowhere new,
            # the paths' own ends.
            for given in ((spill_targets, None) if spill_targets else (None,)):
                for path in geometry.spill_routes(current):
                    target = int((given or {}).get(path.cells, path.terminal))
                    if not land[target]:
                        events.append((current, path, volume, 0, target))
                        ocean_spill += volume
                        volume = 0.
                        break
                    target_pool = active_pool(int(owner[target]))
                    level = (full[target_pool]
                             and nodes[target_pool - 1].junction == nodes[current - 1].junction)
                    # Sent there by the given routing, it goes, unless that
                    # pool's overflow already comes round to this one.
                    sent = (level and level_targets and given and path.cells in given
                            and not reaches(target_pool, current))
                    if level and not sent:
                        # A full neighbour brims at this same saddle: equal
                        # head, so the overflow continues to a lower side.
                        if (current, target_pool) not in passing:
                            continue
                    elif prefer and not full[target_pool] and target_pool not in visited:
                        source = held_back(target_pool, current)
                        if source and not resumed:
                            waiting.append((current, volume, visited))
                            passing.add((source, current))
                            return
                        prefer.discard((source, current))
                        passing.discard((source, current))
                    if target_pool not in visited:
                        if level_targets:
                            poured.setdefault(current, set()).add(target_pool)
                        events.append((current, path, volume, target_pool, target))
                        destination = target_pool
                        break
                if volume <= 0 or destination is not None:
                    break
            if volume <= 0:
                break
            if destination is None:
                raise ValueError('A full pool has no reachable unvisited spill destination')
            current = destination

    for leaf in np.flatnonzero(direct):
        pour(int(leaf), float(direct[leaf]), set())
    for current, volume, visited in waiting:
        pour(current, volume, visited, resumed=True)

    # Final pools: the highest active node on every root-to-leaf path.
    active = []
    pending = [node.id for node in nodes if node.parent <= 0]
    while pending:
        node_id = pending.pop()
        node = nodes[node_id - 1]
        if node.children and not all(full[child] for child in node.children):
            pending.extend(node.children)
            continue
        active.append(node_id)
    pool_of = np.zeros(count + 1, dtype=np.int64)
    for node_id in active:
        stack = [node_id]
        while stack:
            current = stack.pop()
            pool_of[current] = node_id
            stack.extend(nodes[current - 1].children)

    # Transfers between distinct final pools; internal ones joined a merge.
    transfer_rate = {}
    transfer_path = {}
    for source, path, rate, receiving, target in events:
        source_pool = int(pool_of[source])
        target_pool = 0 if receiving == 0 else int(pool_of[receiving])
        if source_pool == target_pool:
            continue
        # One path can carry overflow to two pools: to where the given
        # routing ends while that leads somewhere new, then to its own end.
        key = (source_pool, tuple(path.cells), target_pool)
        transfer_rate[key] = transfer_rate.get(key, 0.) + rate
        transfer_path[key] = (path, target_pool, target)
    transfers = []
    transfer_in = {}
    transfer_out = {}
    for key in sorted(transfer_rate):
        path, target_pool, terminal = transfer_path[key]
        rate = transfer_rate[key]
        # The terminal is where the overflow ends: the path's own end, or
        # the cell the given routing carries it to instead.
        transfers.append(Transfer(key[0], target_pool, rate, tuple(int(c) for c in path.cells),
                                  int(path.crest_end), int(terminal)))
        transfer_out[key[0]] = transfer_out.get(key[0], 0.) + rate
        if target_pool:
            transfer_in[target_pool] = transfer_in.get(target_pool, 0.) + rate

    depth = np.zeros(z.size)
    pool_node = np.zeros(z.size, dtype=np.int32)
    wet_fraction = np.zeros(z.size)
    pools = []
    consumed = []
    unresolved_total = []
    for node_id in sorted(active):
        node = nodes[node_id - 1]
        subtree = hierarchy.cells(node_id)
        delivered = float(received[node_id])
        shoreline = np.empty(0, dtype=np.int64)
        fraction = 0.
        unresolved = 0.
        if full[node_id]:
            level = float(node.spill_m)
            used = float(capacity[node_id])
        else:
            base = math.fsum(capacity[child] for child in node.children)
            own = groups.get(node_id, [])
            level = None
            running = base
            if delivered <= base and own:
                # No water beyond what reached the floor: dry at the pit.
                level = own[0][0]
                shoreline = np.asarray(own[0][2], dtype=np.int64)
            for height, value, group_cells in ([] if level is not None else own):
                if running + value >= delivered and value > 0:
                    level = height
                    fraction = min(max((delivered - running) / value, 0.), 1.)
                    shoreline = np.asarray(group_cells, dtype=np.int64)
                    break
                running += value
            if level is None:
                # A terminal root wet to its highest cell, still gaining.
                level = own[-1][0] if own else node.birth_m
                unresolved = max(delivered - running, 0.)
                shoreline = (np.asarray(own[-1][2], dtype=np.int64)
                             if own else np.empty(0, dtype=np.int64))
                fraction = 1. if own else 0.
            used = delivered - unresolved
        wet = subtree[(z[subtree] < level) & ~dry[subtree]]
        shoreline = shoreline[~dry[shoreline]]
        if wet.size:
            depth[wet] = level - z[wet]
            pool_node[wet] = node_id
            wet_fraction[wet] = 1.
        if shoreline.size:
            wet_fraction[shoreline] = fraction
        effective = np.concatenate((wet, shoreline))
        weights = np.r_[np.ones(wet.size), np.full(shoreline.size, fraction)]
        wet_area = math.fsum((area[effective] * weights).tolist())
        rain = math.fsum((liquid[effective] * area[effective] * weights).tolist())
        evap = math.fsum((evaporation[effective] * area[effective] * weights).tolist())
        seep = math.fsum((seepage[effective] * area[effective] * weights).tolist())
        covered = math.fsum((runoff[effective] * weights).tolist())
        inflow_total = delivered + transfer_out.get(node_id, 0.) if full[node_id] else delivered
        # Water entering the subtree from its own terminals versus other pools.
        incoming = transfer_in.get(node_id, 0.)
        runoff_in = inflow_total - incoming - covered
        outflow = transfer_out.get(node_id, 0.)
        pool = Pool(
            node=node_id, level_m=level, full=bool(full[node_id]),
            cells=np.sort(wet), shoreline_cells=np.sort(shoreline),
            shoreline_fraction=float(fraction), wet_area_m2=wet_area,
            volume_m3=math.fsum((area[wet] * (level - z[wet])).tolist()),
            runoff_in_m3=runoff_in, transfer_in_m3=incoming, liquid_m3=rain,
            evaporation_m3=evap, seepage_m3=seep, outflow_m3=outflow,
            unresolved_m3=unresolved, pass_through=bool(dry[subtree].all()))
        residual = (pool.inflow_m3 + pool.liquid_m3 - pool.evaporation_m3
                    - pool.seepage_m3 - pool.outflow_m3 - pool.unresolved_m3)
        scale = max(pool.inflow_m3 + pool.liquid_m3, pool.evaporation_m3 + pool.seepage_m3, 1.)
        if abs(residual) > CLOSURE_TOLERANCE * scale:
            raise ValueError(f'Equilibrium pool {node_id} does not close its annual budget')
        if outflow and not pool.full:
            raise ValueError('Only full pools may spill')
        pools.append(pool)
        consumed.append(used if not full[node_id] else float(capacity[node_id]))
        unresolved_total.append(unresolved)
    consumed_total = math.fsum(consumed)
    unresolved_sum = math.fsum(unresolved_total)
    closure = total - ocean_runoff - ocean_spill - consumed_total - unresolved_sum
    if abs(closure) > CLOSURE_TOLERANCE * max(total, 1.):
        raise ValueError('Equilibrium does not conserve the delivered annual runoff')
    shape = geometry.elevation.shape
    for array in (depth, pool_node, wet_fraction, pool_of):
        array.setflags(write=False)
    return LakeEquilibrium(
        tuple(pools), tuple(transfers), depth.reshape(shape), pool_node.reshape(shape),
        wet_fraction.reshape(shape), total, ocean_runoff, ocean_spill,
        consumed_total, unresolved_sum, pool_of)
