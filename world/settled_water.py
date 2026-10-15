"""Production lakes, discharge and channels from settled annual water.

Lake routing model 2. Dry land routes on actual ground (split drainage with
true pits and native flats); standing water is the annual fill-spill-merge
equilibrium on the native depression hierarchy (world/lake_equilibrium.py).
A full lake passes its outflow along its native spill path from the saddle;
a closed lake or an unpainted hollow ends its network. No routing step uses
the ocean-filled potential, so a drawn dry channel never climbs out of a
basin. Lake surfaces are flat water: their cells route to the outlet over
standing water, which is a wet contact, not a dry climb.

Seasonal outflow timing keeps the earlier proxy's stated buffering split
(62% by season length, 38% by the season's net surplus); annual volumes come
from the equilibrium. Authored lake removals and imported land pass water on
without standing water, recorded as exceptions. See
docs/scientific-evidence/world-trust-closed-basin-routing-2026-10-10/.
"""
from __future__ import annotations

import math

import numpy as np

from .built_ground import URBAN_LOSS_FRACTION
from .hydrography import LakeNode

MODEL_VERSION = 2
OUTFLOW_SEASON_SHARE = 0.62  # unchanged buffering heuristic from model 1
REGIME_IDS = {"open": 1, "closed_fresh": 2, "closed_saline": 3,
              "small_freshwater_lake": 4}
SALT_PAN_REGIME_ID = 5


def _constraint_masks(hydrology, shape):
    anchors = np.asarray(getattr(hydrology, "lake_exclusion_mask",
                                 np.zeros(shape, dtype=bool)), dtype=bool)
    authored = getattr(hydrology, "authored_land_mask", None)
    authored = (np.zeros(shape, dtype=bool) if authored is None
                else np.asarray(authored, dtype=bool) & np.asarray(hydrology.land, dtype=bool))
    sealed = (np.asarray(hydrology.sealed, dtype=bool) if
              getattr(hydrology, 'sealed_runoff_schema', None) == 1 else np.zeros(shape, dtype=bool))
    return anchors.ravel(), authored.ravel(), sealed.ravel()


def _built_hollow(pool, sealed, areas):
    """Whether at least half of this pool's water would stand on built ground.

    That is a hollow in the town, which drains. A lake the town only reaches
    the edge of keeps its water; ``settle`` gives the built cells it covers
    to the lake.
    """
    cells = np.concatenate((pool.cells, pool.shoreline_cells))
    wet = areas[cells] * np.r_[np.ones(pool.cells.size),
                               np.full(pool.shoreline_cells.size, pool.shoreline_fraction)]
    total = float(wet.sum())
    return total > 0. and 2. * float(wet[sealed[cells]].sum()) >= total


def solve_with_author_constraints(hydrology, geometry, forcing):
    """Equilibrium where authored dry ground or removed lakes hold no water.

    Like the model 1 veto replay, a hollow whose standing water would cover a
    removal anchor or authored land, or would stand mostly on built ground, is
    kept dry and the solve repeats until no new hollow is hit. Its water
    passes over its saddle instead.
    """
    from .lake_equilibrium import solve_equilibrium
    anchors, authored, sealed = _constraint_masks(hydrology, geometry.land.shape)
    constrained = anchors | authored
    pass_through: set[int] = set()
    counts = dict(getattr(hydrology, "lake_exclusion_counts", {}) or {})
    reasons: dict[int, str] = {}
    width = geometry.land.shape[1]
    for _ in range(len(geometry.hierarchy.nodes) + 1):
        result = solve_equilibrium(geometry, forcing, pass_through=pass_through)
        hits = set()
        for pool in result.pools:
            if pool.pass_through:
                continue
            covered = pool.cells[constrained[pool.cells]]
            if not covered.size and not (sealed.any() and _built_hollow(pool, sealed, geometry.areas)):
                continue
            hits.add(pool.node)
            removed = pool.cells[anchors[pool.cells]]
            reasons[pool.node] = ("lake removal" if removed.size else
                                  "authored land" if authored[pool.cells].any() else "sealed ground")
            for cell in removed:
                counts[divmod(int(cell), width)] = int(pool.cells.size)
        if not hits:
            hydrology.lake_exclusion_counts = counts
            return result, {node: reasons[node] for node in sorted(pass_through)}
        pass_through |= hits
    raise ValueError("Authored lake constraints did not settle")


def _sea_boundary(grid, elevation, land, level=0.):
    """Water-routing land and terrain under the fixed sea surface.

    Below-datum land joined to the ocean through below-datum land would be
    flooded by the sea; routing treats it as sea and reports it. Seabed above
    the sea surface is held at that surface. Enclosed below-datum basins stay
    land and settle like any other hollow. The world's land mask is unchanged.
    """
    from .surface_topology import neighbours
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(land, dtype=bool)
    below = mask & (z < level)
    flooded = np.zeros(mask.shape, dtype=bool)
    if below.any() and (~mask).any():
        adjacent = neighbours(grid)
        flat_below = below.ravel()
        reached = flat_below & (~mask.ravel()[adjacent]).any(axis=0)
        frontier = np.flatnonzero(reached)
        while frontier.size:
            candidates = np.unique(adjacent[:, frontier].ravel())
            candidates = candidates[flat_below[candidates] & ~reached[candidates]]
            reached[candidates] = True
            frontier = candidates
        flooded = reached.reshape(mask.shape)
    raised = ~mask & (z > level)
    water_land = mask & ~flooded
    ground = np.where(~water_land, np.minimum(z, level), z)
    return water_land, ground, flooded, raised


class _RoutingSources:
    """Production sources restricted to water-routing land (read-only view)."""

    def __init__(self, hydrology, water_land, ground):
        self._hydrology = hydrology
        self.land = water_land
        self.elev = ground
        keep = water_land[None]
        for name in ("runoff_seasonal_mm", "surface_liquid_seasonal_mm"):
            setattr(self, name, np.where(keep, getattr(hydrology, name), 0.))
        for name in ("surface_liquid_annual_mm", "snow_accumulation_mm_yr"):
            setattr(self, name, np.where(water_land, getattr(hydrology, name), 0.))
        self.sealed = (None if hydrology.sealed is None
                       else np.asarray(hydrology.sealed, dtype=bool) & water_land)

    def __getattr__(self, name):
        return getattr(self._hydrology, name)


def _topological_pools(result):
    """Pools ordered so every spill source precedes its receiver."""
    nodes = [pool.node for pool in result.pools]
    incoming = {node: 0 for node in nodes}
    outgoing: dict[int, list[int]] = {node: [] for node in nodes}
    for transfer in result.transfers:
        if transfer.receiving:
            incoming[transfer.receiving] += 1
            outgoing[transfer.source].append(transfer.receiving)
    ready = sorted(node for node, count in incoming.items() if count == 0)
    ordered = []
    while ready:
        node = ready.pop()
        ordered.append(node)
        for target in outgoing[node]:
            incoming[target] -= 1
            if incoming[target] == 0:
                ready.append(target)
    if len(ordered) != len(nodes):
        raise ValueError("Lake spill transfers must form an acyclic graph")
    return ordered


def _forest_order(down, land):
    """Contributors before receivers for a single-receiver forest; no cycles."""
    count = down.size
    valid = down >= 0
    indegree = np.bincount(down[valid], minlength=count)
    frontier = np.flatnonzero(indegree == 0)
    order = []
    seen = 0
    while frontier.size:
        order.append(frontier)
        seen += frontier.size
        targets = down[frontier]
        targets = targets[targets >= 0]
        if not targets.size:
            break
        np.subtract.at(indegree, targets, 1)
        unique = np.unique(targets)
        frontier = unique[indegree[unique] == 0]
    if seen != count:
        raise ValueError("Channel routing contains a cycle")
    return np.concatenate(order) if order else np.empty(0, dtype=np.int64)


def forest_drainage(down, land, area_km2, lake):
    """Drainage area on the channel forest the rivers follow, lakes as nodes.

    Every land cell hands its whole catchment to its one channel receiver, so
    a river's catchment never shrinks downstream; a sea cell holds what
    arrives. ``lake`` labels standing water (> 0). An open lake's surface runs
    to its outlet, so its catchment is the most any of its cells gathers; a
    closed lake's cells each end the water arriving there, so its catchment
    is their sum. Every cell of a lake carries its catchment.
    """
    down = np.asarray(down, dtype=np.int64)
    drainage = np.where(land, area_km2, 0.)
    valid = down >= 0
    indegree = np.bincount(down[valid], minlength=down.size)
    frontier = np.flatnonzero(indegree == 0)
    while frontier.size:
        frontier = frontier[down[frontier] >= 0]
        targets = down[frontier]
        np.add.at(drainage, targets, drainage[frontier])
        np.subtract.at(indegree, targets, 1)
        targets = np.unique(targets)
        frontier = targets[indegree[targets] == 0]
    cells = np.flatnonzero(lake > 0)
    if cells.size:
        ids, inverse = np.unique(lake[cells], return_inverse=True)
        total = np.zeros(ids.size)
        most = np.zeros(ids.size)
        flowing = np.zeros(ids.size, dtype=bool)
        np.add.at(total, inverse, drainage[cells])
        np.maximum.at(most, inverse, drainage[cells])
        np.logical_or.at(flowing, inverse, down[cells] >= 0)
        drainage[cells] = np.where(flowing, most, total)[inverse]
    return drainage


def _bearing(grid, cells, targets):
    lat = grid.lat2d.ravel()
    lon = grid.lon2d.ravel()
    delta = lon[targets] - lon[cells]
    east = np.sin(delta) * np.cos(lat[targets])
    north = (np.cos(lat[cells]) * np.sin(lat[targets])
             - np.sin(lat[cells]) * np.cos(lat[targets]) * np.cos(delta))
    return np.mod(np.arctan2(east, north), 2 * np.pi)


def settle(hydrology):
    """Replace the filled-surface routing and one-level lakes on ``hydrology``.

    Requires final terrain, the seasonal runoff/liquid sources and actual
    ground slopes. Writes lakes, lake nodes, discharge, drainage and the
    channel forest consumed by ``Hydrology.trace_rivers``.
    """
    from .depression_storage import StorageGeometry
    from .lake_equilibrium import annual_forcing, seasonal_forcing
    from .lake_forcing import prepare_hydrology_storage_cycle
    from .surface_topology import step_lengths_m

    g, cfg = hydrology.g, hydrology.cfg
    shape = hydrology.land.shape
    n = hydrology.land.size
    water_land, ground, flooded, raised = _sea_boundary(g, hydrology.elev, hydrology.land)
    land = water_land.ravel()
    z = np.asarray(hydrology.elev, dtype=float).ravel()
    area_km2 = np.broadcast_to(np.asarray(g.cell_area_km2, dtype=float), shape).ravel()

    inclusion = getattr(hydrology, "channel_inclusion_mask", None)
    geometry = StorageGeometry(
        g, ground, water_land,
        channel_inclusion=None if inclusion is None else np.asarray(inclusion, dtype=bool) & water_land,
        distributaries=getattr(hydrology, "delta_routing", None))
    sources = (hydrology if not (flooded.any() or raised.any())
               else _RoutingSources(hydrology, water_land, ground))
    cycle = prepare_hydrology_storage_cycle(geometry, sources, steps_per_season=1)
    result, authored = solve_with_author_constraints(
        hydrology, geometry, annual_forcing(cycle))
    names, seasonal = seasonal_forcing(cycle)
    seasons = len(names)
    weights = np.asarray(hydrology.discharge_season_weights, dtype=float)
    hierarchy = geometry.hierarchy
    owner = hierarchy.owner.ravel()
    painted = result.pool_node.ravel() > 0
    wet_fraction = result.wet_fraction.ravel()
    areas_m2 = geometry.areas
    flow = geometry.split_flow
    receiver_a = flow.receiver_a.ravel()
    receiver_b = flow.receiver_b.ravel()
    fraction_a = flow.fraction_a.ravel()
    fraction_b = flow.fraction_b.ravel()
    sink = land & (fraction_a <= 0) & (fraction_b <= 0)

    # Where every cell's water stops: a painted lake, a pit or the sea.
    stop_pool = np.zeros(n, dtype=np.int64)
    stop_pool[painted] = result.pool_node.ravel()[painted]
    pits = sink & ~painted
    stop_pool[pits] = result.node_pool[owner[pits]]
    stops = painted | pits | ~land

    def arrivals(sources):
        """Seasonal arrival per pool node (column 0: the ocean)."""
        moved = flow.accumulate(sources.reshape((-1,) + shape),
                                stop_mask=painted.reshape(shape)).reshape(len(sources), n)
        counts = len(hierarchy.nodes) + 1
        table = np.stack([np.bincount(stop_pool[stops], weights=row[stops], minlength=counts)
                          for row in moved])
        return moved, table

    runoff = seasonal["runoff_m3"] * (1. - wet_fraction)[None]
    moved, arrived = arrivals(runoff)
    pools = {pool.node: pool for pool in result.pools}
    for node, pool in pools.items():
        total = math.fsum(arrived[:, node].tolist())
        # Both sides are sums over the same catchment; compare at the scale
        # of the water handled, since runoff_in is a difference of large terms.
        scale = max(1., pool.runoff_in_m3 + pool.transfer_in_m3 + pool.outflow_m3
                    + pool.evaporation_m3 + pool.seepage_m3 + pool.liquid_m3)
        if abs(total - pool.runoff_in_m3) > 1e-9 * scale:
            raise ValueError(
                f"Seasonal routing disagrees with the lake equilibrium at node {node}: "
                f"{total!r} vs {pool.runoff_in_m3!r} m3/yr (scale {scale:.6g})")

    # Seasonal lake budgets and outflow, sources before receivers.
    effective = {}
    for node, pool in pools.items():
        cells = np.concatenate((pool.cells, pool.shoreline_cells))
        share = np.r_[np.ones(pool.cells.size), np.full(pool.shoreline_cells.size, pool.shoreline_fraction)]
        effective[node] = (cells, share)
    def seasonal_sum(key, node, scale_area=True):
        cells, share = effective[node]
        values = seasonal[key][:, cells] * share[None]
        if scale_area:
            values = values * areas_m2[cells][None]
        return values.sum(axis=1)
    transfer_in = {node: np.zeros(seasons) for node in pools}
    outflow_seasonal = {node: np.zeros(seasons) for node in pools}
    transfer_seasonal = []
    out_transfers: dict[int, list] = {}
    for transfer in result.transfers:
        out_transfers.setdefault(transfer.source, []).append(transfer)
    budgets = {}
    for node in _topological_pools(result):
        pool = pools[node]
        inflow = arrived[:, node] + transfer_in[node]
        liquid = seasonal_sum("rain_m", node)
        evaporation = seasonal_sum("evaporation_m", node)
        seepage = seasonal_sum("seepage_m", node)
        covered = seasonal_sum("runoff_m3", node, scale_area=False)
        budgets[node] = dict(inflow=inflow, liquid=liquid, evaporation=evaporation,
                             seepage=seepage, covered=covered)
        if pool.outflow_m3 > 0:
            net = np.maximum(inflow + liquid - evaporation - seepage, 0.)
            variable = net / max(float(net.sum()), 1.)
            allocation = OUTFLOW_SEASON_SHARE * weights + (1. - OUTFLOW_SEASON_SHARE) * variable
            allocation /= max(float(allocation.sum()), 1e-9)
            outflow_seasonal[node] = pool.outflow_m3 * allocation
            for transfer in out_transfers.get(node, []):
                amount = outflow_seasonal[node] * (transfer.rate_m3 / pool.outflow_m3)
                transfer_seasonal.append((transfer, amount))
                if transfer.receiving:
                    transfer_in[transfer.receiving] = transfer_in[transfer.receiving] + amount

    # Discharge: dry runoff as split, lake outflow along its spill path.
    discharge = moved.copy()

    def tail(transfer):
        """Dry path cells from the crest to receiving water or the sea."""
        cells = []
        for cell in transfer.cells[1:]:
            if painted[cell] or not land[cell]:
                break
            cells.append(cell)
        return np.asarray(cells, dtype=np.int64)

    for transfer, amount in transfer_seasonal:
        cells = tail(transfer)
        discharge[:, cells] += amount[:, None]
        if not transfer.receiving:
            # The sea cell the spill enters holds its arrival, as runoff
            # arriving by split flow does.
            entry = transfer.cells[1 + cells.size] if 1 + cells.size < len(transfer.cells) else transfer.terminal
            if not land[entry]:
                discharge[:, entry] += amount
    lake_ids = result.pool_node.ravel()
    for node in pools:
        cells = pools[node].cells
        if cells.size:
            discharge[:, cells] = (budgets[node]["inflow"])[:, None]

    # Channel forest: actual ground, lake surfaces toward their outlet.
    annual = discharge.sum(axis=0)
    adjacent = geometry.adjacent
    valid_a = (receiver_a >= 0) & (fraction_a > 1e-12)
    valid_b = (receiver_b >= 0) & (fraction_b > 1e-12)
    qa = np.where(valid_a, annual[np.maximum(receiver_a, 0)], 0.)
    qb = np.where(valid_b, annual[np.maximum(receiver_b, 0)], 0.)
    scale = np.maximum(qa + qb, 1.)
    choose_b = valid_b & (~valid_a | (qb + fraction_b * scale * .08 > qa + fraction_a * scale * .08))
    down = np.where(choose_b, receiver_b, np.where(valid_a, receiver_a, -1)).astype(np.int64)
    down[~land] = -1
    down[painted] = -1
    overrides = conflicts = 0
    claimed: dict[int, int] = {}
    outlets = {}
    # Receivers claim shared saddle cells first: water entering a full lake
    # at its own crest joins that lake's outflow instead of turning back.
    for node in reversed(_topological_pools(result)):
        transfers = sorted(out_transfers.get(node, []), key=lambda item: -item.rate_m3)
        if transfers and pools[node].cells.size:
            outlets[node] = transfers[0]
        for transfer in transfers:
            path = transfer.cells
            target = pools.get(transfer.receiving) if transfer.receiving else None
            arrive = (target.level_m if target is not None and target.cells.size
                      else None)
            for index in range(1, len(path) - 1):
                cell, nxt = path[index], path[index + 1]
                if painted[cell] or not land[cell]:
                    break
                # Water at the receiving lake's level has arrived: a neck of
                # ground exactly at that level is the lake's own surface,
                # which its outlet search must be free to cross.
                if arrive is not None and z[cell] <= arrive:
                    break
                if claimed.get(cell, nxt) != nxt:
                    # Both volumes are already on their own native paths
                    # above; the drawn course keeps the downstream claim.
                    conflicts += 1
                    continue
                claimed[cell] = nxt
                if down[cell] != nxt:
                    down[cell] = nxt
                    overrides += 1
    surface_claimed = np.zeros(n, dtype=bool)
    for node, transfer in outlets.items():
        pool = pools[node]
        member = np.zeros(n, dtype=bool)
        member[pool.cells] = True
        root = transfer.cells[0]
        # Parts of one full lake can meet only at ground exactly at its level
        # (a zero-depth neck). Their shared surface crosses that brim; the
        # lake's own outlet course is never folded back into it.
        brim = land & ~painted & (z == pool.level_m) & ~surface_claimed
        if claimed:
            brim[np.fromiter(claimed, dtype=np.int64)] = False
        if not (member[root] or brim[root]):
            raise ValueError("A full lake's spill must start at its standing water")
        down[root] = transfer.cells[1]
        surface_claimed[root] = True
        # A lake spilling into a neighbour that brims at the same saddle (an
        # equal head, sent there while the neighbour was still filling) has
        # arrived on its own crest, so no claim above took its outlet. The
        # crest is still its way out: it follows the spill path to water or a
        # course already drawn, never folded back into this lake's surface.
        path = transfer.cells
        for index in range(1, len(path) - 1):
            cell, nxt = path[index], path[index + 1]
            if painted[cell] or not land[cell] or cell in claimed or surface_claimed[cell]:
                break
            surface_claimed[cell] = True
            if down[cell] != nxt:
                down[cell] = nxt
                overrides += 1
        queue = [root]
        reached = int(member[root])
        for cell in queue:
            for other in adjacent[:, cell]:
                other = int(other)
                if surface_claimed[other] or not (member[other] or brim[other]):
                    continue
                surface_claimed[other] = True
                reached += int(member[other])
                down[other] = cell
                queue.append(other)
        if reached != pool.cells.size:
            raise ValueError("A lake's standing water must be one connected surface")
    order = _forest_order(down, land)
    # Drainage area follows the rivers' own receivers, not the dispersed
    # split field: there a river's catchment fell downstream wherever a
    # share of it slipped sideways. Discharge above stays on the split.
    drainage = forest_drainage(down, np.asarray(hydrology.land, dtype=bool).ravel(),
                               area_km2, result.pool_node.ravel())
    flat = np.arange(n)
    has_down = down >= 0
    direction = np.zeros(n, dtype=np.int64)
    match = adjacent == np.where(has_down, down, -2)[None]
    direction[has_down] = match[:, has_down].argmax(axis=0)
    if not match[direction[has_down], flat[has_down]].all():
        raise ValueError("Channel receivers must be native neighbours")
    steps = step_lengths_m(g, adjacent)
    step_km = np.zeros(n)
    step_km[has_down] = steps[direction[has_down], flat[has_down]] / 1000.
    angle = np.asarray(flow.angle_rad, dtype=float).ravel().copy()
    redirected = has_down & ((down != receiver_a) | ~valid_a) & ((down != receiver_b) | ~valid_b)
    angle[redirected] = _bearing(g, flat[redirected], down[redirected])

    # Lakes, salt pans and lake nodes in pool order.
    seconds_year = float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.
    precip = np.asarray(hydrology.precip, dtype=float).ravel()
    aridity_cell = np.clip(1. - precip / 850., 0., 1.)
    depression = np.asarray(getattr(hydrology, "depression_id", np.full(shape, -1)), dtype=np.int64).ravel()
    lake = np.zeros(n, dtype=bool)
    pan = np.zeros(n, dtype=bool)
    lake_id = np.full(n, -1, dtype=np.int32)
    regime_id = np.zeros(n, dtype=np.int8)
    depth = np.zeros(n, dtype=np.float32)
    nodes = []
    terminal_hollows = []
    for pool in sorted(result.pools, key=lambda value: value.node):
        node = hierarchy.nodes[pool.node - 1]
        budget = budgets[pool.node]
        subtree = hierarchy.cells(pool.node)
        weights_area = area_km2[subtree]
        aridity = float(np.average(aridity_cell[subtree], weights=weights_area))
        if not pool.cells.size:
            if pool.inflow_m3 > 0 or pool.pass_through:
                # A dry closed hollow that receives water and evaporates all
                # of it before covering one cell is a playa: its floor is an
                # evaporite pan, not standing water or a lake budget.
                playa = (not pool.full and not pool.pass_through and pool.inflow_m3 > 0
                         and pool.shoreline_cells.size
                         and aridity >= float(cfg.lake_closed_salinity_aridity))
                if playa:
                    pan[pool.shoreline_cells] = True
                    regime_id[pool.shoreline_cells] = SALT_PAN_REGIME_ID
                terminal_hollows.append({
                    "hierarchy_node": int(pool.node), "pit": int(node.pit),
                    "level_m": float(pool.level_m),
                    "shoreline_fraction": float(pool.shoreline_fraction),
                    "shoreline_cells": [int(cell) for cell in pool.shoreline_cells],
                    "wet_area_km2": pool.wet_area_m2 / 1e6,
                    "inflow_m3yr": pool.inflow_m3, "outflow_m3yr": pool.outflow_m3,
                    "aridity": aridity,
                    "kind": ("authored_dry" if pool.pass_through else
                             "spilling_floor" if pool.full else
                             "playa" if playa else "subgrid_terminal")})
            continue
        wet_area = float(area_km2[pool.cells].sum())
        maximum_depth = float(pool.level_m - z[pool.cells].min())
        permanent = (maximum_depth >= float(cfg.lake_min_depth_m)
                     and wet_area >= float(cfg.lake_min_area_km2))
        saline = (not pool.full) and aridity >= float(cfg.lake_closed_salinity_aridity)
        if permanent:
            regime = "open" if pool.full else ("closed_saline" if saline else "closed_fresh")
        else:
            regime = "seasonal_salt_pan" if saline else "small_freshwater_lake"
        node_id = len(nodes)
        if permanent or not saline:
            lake[pool.cells] = True
            regime_id[pool.cells] = REGIME_IDS[regime]
        else:
            pan[pool.cells] = True
            regime_id[pool.cells] = SALT_PAN_REGIME_ID
        lake_id[pool.cells] = node_id
        depth[pool.cells] = pool.level_m - z[pool.cells]
        outlet = outlets.get(pool.node)
        volume_m3 = pool.volume_m3
        storage = (pool.inflow_m3 + pool.liquid_m3 - pool.evaporation_m3
                   - pool.seepage_m3 - pool.outflow_m3 - pool.unresolved_m3)
        incoming = budget["inflow"]
        nodes.append(LakeNode(
            id=node_id,
            basin_id=int(depression[node.pit]),
            cells=np.column_stack(np.unravel_index(pool.cells, shape)).astype(np.int64),
            regime=regime,
            hydrologically_open=bool(pool.full),
            level_m=float(pool.level_m),
            area_km2=wet_area,
            volume_km3=volume_m3 / 1e9,
            maximum_depth_m=maximum_depth,
            pit=int(node.pit),
            spill_cell=int(node.spill_from) if node.spill_m is not None else -1,
            outlet_cell=int(outlet.cells[1]) if outlet is not None else -1,
            inflow_m3yr=pool.inflow_m3,
            precipitation_m3yr=pool.liquid_m3,
            evaporation_m3yr=pool.evaporation_m3,
            seepage_m3yr=pool.seepage_m3,
            outflow_m3yr=pool.outflow_m3,
            seasonal_outflow_m3yr=tuple(float(value) for value in outflow_seasonal[pool.node]),
            storage_change_m3yr=storage,
            residence_time_years=volume_m3 / max(pool.outflow_m3, pool.inflow_m3, 1.),
            routing={
                "model_version": MODEL_VERSION,
                "surface_liquid_schema": 1,
                "hierarchy_node": int(pool.node),
                "direct_liquid_seasonal_m3": budget["liquid"].tolist(),
                "intercepted_seasonal_m3": incoming.tolist(),
                "displaced_runoff_seasonal_m3": budget["covered"].tolist(),
                "transfer_in_m3yr": pool.transfer_in_m3,
                "level_basis": ("saddle" if pool.full else
                                "pinned shoreline" if pool.shoreline_cells.size else "floor"),
                "shoreline_fraction": float(pool.shoreline_fraction),
                "shoreline_cells": [int(cell) for cell in pool.shoreline_cells],
                "effective_wet_area_km2": pool.wet_area_m2 / 1e6,
                "regime_basis": "Size/depth and annual water-balance class; size alone does not establish seasonal drying.",
            }))

    names_tuple = tuple(names)
    discharge_seasonal = discharge.reshape(seasons, *shape)
    lake_of = {int(item.routing["hierarchy_node"]): int(item.id) for item in nodes}
    transfers = [{
        "source_hierarchy_node": int(transfer.source),
        "receiving_hierarchy_node": int(transfer.receiving),
        "source_lake": lake_of.get(int(transfer.source), -1),
        "receiving_lake": lake_of.get(int(transfer.receiving), -1),
        "to_ocean": not transfer.receiving,
        "rate_m3yr": float(transfer.rate_m3),
        "seasonal_m3": [float(value) for value in amount],
        "crest_end": int(transfer.crest_end),
        "cells": [int(cell) for cell in transfer.cells],
    } for transfer, amount in transfer_seasonal]
    hydrology.lake = lake.reshape(shape)
    hydrology.salt_pan = pan.reshape(shape)
    hydrology.water = hydrology.lake | hydrology.salt_pan
    hydrology.lake_id = lake_id.reshape(shape)
    hydrology.lake_regime_id = regime_id.reshape(shape)
    hydrology.lake_depth = depth.reshape(shape)
    hydrology.lake_nodes = nodes
    hydrology.lake_outlet = np.zeros(shape, dtype=bool)
    for item in nodes:
        if item.outlet_cell >= 0 and land[item.outlet_cell] and not painted[item.outlet_cell]:
            hydrology.lake_outlet.reshape(-1)[item.outlet_cell] = True
    hydrology.terminal_hollows = terminal_hollows
    hydrology.discharge_seasonal_m3yr = discharge_seasonal
    hydrology.discharge_m3yr = discharge_seasonal.sum(axis=0)
    durations = np.maximum(weights, 1e-6)
    rates = discharge_seasonal / (seconds_year * durations[:, None, None])
    hydrology.discharge_mean_m3s = hydrology.discharge_m3yr / seconds_year
    hydrology.discharge_min_m3s = rates.min(axis=0)
    hydrology.discharge_peak_m3s = rates.max(axis=0)
    hydrology.permanence_index = np.divide(
        hydrology.discharge_min_m3s, np.maximum(hydrology.discharge_mean_m3s, 1e-9),
        out=np.zeros(shape, dtype=float), where=hydrology.discharge_mean_m3s > 0.)
    hydrology.drainage_km2 = drainage.reshape(shape)
    # Exported distributed routing is the water routing itself: dry runoff
    # splits on actual ground and stops at standing water; a lake's outflow
    # leaves along its recorded spill path (lake_routing transfers).
    hydrology.flow_receiver_a = np.where(painted, -1, receiver_a).reshape(shape)
    hydrology.flow_receiver_b = np.where(painted, -1, receiver_b).reshape(shape)
    hydrology.flow_fraction_a = np.where(painted, 0., fraction_a).reshape(shape)
    hydrology.flow_fraction_b = np.where(painted, 0., fraction_b).reshape(shape)
    hydrology.flow_angle_rad = angle.reshape(shape)
    # Exact float64 lake levels: rounded depths would make a dry cell at the
    # lake's level appear to climb into its own water.
    surface = z.copy()
    for pool in result.pools:
        surface[pool.cells] = pool.level_m
    hydrology.routing_elevation = surface.reshape(shape)
    hydrology.channel_downstream = down
    lines = geometry.channel_inclusion
    if lines is not None:
        # The cells whose channel runs on along the author's line, and each
        # line's lowest cell; trace_rivers keeps them as channels. A lake's
        # overflow can carry a line where a cell's own water could not step
        # (across a brim). Standing water takes a line under it.
        along = (lines.toward >= 0) & (down == lines.toward)
        hydrology.channel_inclusion = lines
        hydrology.channel_inclusion_routed = (
            (along | lines.outlet) & lines.line & ~painted).reshape(shape)
    hydrology.flow_dir = direction.reshape(shape).astype(np.int8)
    hydrology.channel_step_km = step_km.reshape(shape)
    hydrology.channel_order = order
    hydrology.is_sink = (~land | (down < 0)).reshape(shape)
    hydrology.routing_land = water_land
    # Pinned shoreline shares: partly wet ground at a lake's exact level.
    hydrology.shoreline_wet_fraction = np.where(painted, 0., wet_fraction).reshape(shape)
    hydrology.discharge_season_names = names_tuple
    hydrology.lake_routing = {
        "model_version": MODEL_VERSION,
        "equilibrium_model_version": result.model_version,
        "method": ("Annual fill-spill-merge equilibrium on the native depression hierarchy; "
                   "actual-ground split routing; full lakes release along native spill paths"),
        "surface_liquid": {
            "schema_version": 1, "snow_model_version": hydrology.snow_model_version,
            "annual_field": "surface_liquid_annual_mm",
            "seasonal_fields": [f"surface_liquid_{name}_mm" for name in names_tuple],
            "scope": "Direct rain plus shared degree-day snowmelt on the settled wet surface. Excludes glacier melt; not a lake ice/thermal model or finite storage forecast."},
        "season_weights": weights.tolist(), "seconds_per_year": seconds_year,
        "solved_basins": len(nodes),
        "hierarchy_nodes": len(hierarchy.nodes),
        "pools": len(result.pools),
        "terminal_hollows": len(terminal_hollows),
        "authored_dry_hollows": [{"hierarchy_node": int(node), "reason": reason}
                                 for node, reason in authored.items()],
        "budget_m3yr": {"runoff": result.runoff_m3, "ocean_runoff": result.ocean_runoff_m3,
                        "ocean_spill": result.ocean_spill_m3, "consumed": result.consumed_m3,
                        "unresolved": result.unresolved_m3},
        "sea_boundary": {
            "flooded_coastal_land_cells": int(flooded.sum()),
            "seabed_above_sea_cells": int(raised.sum()),
            "flooded_land_runoff_m3yr": float((np.asarray(hydrology.runoff_annual_mm, dtype=float)
                                               * np.asarray(g.cell_area_km2, dtype=float) * 1000.)[flooded].sum()),
            "scope": "Below-datum land joined to the sea through below-datum land is treated as sea for water; "
                     "its runoff goes straight to the sea. Seabed above datum is held at the sea surface."},
        "channel_overrides": overrides, "channel_override_conflicts": conflicts,
        "transfers": transfers,
        "terminal_hollow_records": terminal_hollows,
        "outflow_seasonality": "62% by season length, 38% by seasonal net surplus (model 1 heuristic)",
        "limits": ("Annual equilibrium lakes reached from dry under fixed climate, not a time-resolved "
                   "lake forecast. Water that cannot cover a whole height group is reported as a "
                   "pinned shoreline share and never painted. Authored dry ground and lake removals "
                   "pass water on without standing water. No lake ice, returned seepage or backwater."),
    }
    if getattr(hydrology, 'sealed_runoff_schema', None) == 1:
        # Built cells under a lake the town only reaches the edge of are lake,
        # not streets: they leave the drain ledger.
        hydrology.sealed = np.asarray(hydrology.sealed, dtype=bool) & ~hydrology.water
        hydrology.sealed_glacier_melt_mm_yr = np.where(hydrology.sealed, hydrology.sealed_glacier_melt_mm_yr, 0.)
        hydrology.sealed_urban_loss_mm_yr = np.where(hydrology.sealed, hydrology.sealed_urban_loss_mm_yr, 0.)
        if not hydrology.sealed.any():
            hydrology.sealed_runoff_schema = None
    if getattr(hydrology, 'sealed_runoff_schema', None) == 1:
        mask = np.asarray(hydrology.sealed, dtype=bool)
        volume = np.asarray(g.cell_area_km2, dtype=float) * 1000.
        hydrology.lake_routing['sealed_runoff'] = {
            'model_version': 1, 'mask_field': 'sealed_runoff_mask',
            'runoff_m3yr': float((hydrology.runoff_annual_mm * volume)[mask].sum()),
            'liquid_rain_and_snowmelt_m3yr': float((hydrology.surface_liquid_annual_mm * volume)[mask].sum()),
            'snow_accumulation_m3yr': float((hydrology.snow_accumulation_mm_yr * volume)[mask].sum()),
            'glacier_melt_m3yr': float((hydrology.sealed_glacier_melt_mm_yr * volume)[mask].sum()),
            'urban_loss_fraction': URBAN_LOSS_FRACTION, 'urban_loss_field': 'sealed_urban_loss_mm_yr',
            'urban_loss_m3yr': float((hydrology.sealed_urban_loss_mm_yr * volume)[mask].sum()),
            'scope': ('Prompt-drain convention with a fixed urban loss: sealed land has '
                      'zero infiltration, recharge, vegetation interception and terrestrial ET; '
                      'liquid rain, shared degree-day snowmelt and existing glacier melt enter drains once, '
                      'less the urban loss fraction (surface wetting evaporated and pipe leakage), which leaves the budget. '
                      'Drains follow existing actual-ground split routing; hollows mostly under built ground pass their water '
                      'over native spill paths without standing water; built cells under any other lake are lake and leave this ledger. '
                      'Rivers pass in culverts: linked across built ground on the reach graph, not drawn there. '
                      'Existing glacier melt is a prescribed flux, not a finite glacier-stock balance. '
                      'Drain capacity and overflow are reported (built_ground in the graph), not routed; '
                      'no flooding forecast or river rerouting around built ground.'),
        }
    return result
