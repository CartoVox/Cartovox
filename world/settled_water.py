"""Production lakes, discharge and channels from settled annual water.

Lake routing model 2. Dry land routes on actual ground, one receiver per
cell (the channel forest: the larger branch of split drainage with true pits
and native flats); standing water is the annual fill-spill-merge equilibrium
on the native depression hierarchy (world/lake_equilibrium.py), solved on
that same forest so rivers and lake budgets carry the same water. A full
lake passes its outflow along its native spill path from the saddle; a
closed lake or an unpainted hollow ends its network. No routing step uses
the ocean-filled potential, so a drawn dry channel never climbs out of a
basin. Lake surfaces are flat water: their cells route to the outlet over
standing water, which is a wet contact, not a dry climb. See also
docs/scientific-evidence/channel-discharge-2026-10-15/.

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
ROUTING_ROUNDS = 8  # lake solves on the channel forest before giving up
BRIM_M = 1e-3  # ground this close to a lake's level is its surface at no depth
REGIME_IDS = {"open": 1, "closed_fresh": 2, "closed_saline": 3,
              "small_freshwater_lake": 4}
SALT_PAN_REGIME_ID = 5


def outflow_allocation(net, weights, *, standing: bool):
    """The share of a pool's yearly outflow that leaves in each season.

    Standing water buffers: part of the outflow follows the seasons' lengths,
    the rest what the pool took in. Only standing water can hold a season's
    inflow back for another, though. A pool that brims with no wet cell has
    nothing to store, so its overflow keeps the inflow's own timing; buffered
    like a lake, it passed on less in a wet season than had reached it, and
    the channel past its saddle lost water that no lake had recorded.
    """
    net = np.asarray(net, dtype=float)
    variable = net / max(float(net.sum()), 1.)
    if not standing and float(net.sum()) > 0.:
        return variable / max(float(variable.sum()), 1e-9)
    allocation = (OUTFLOW_SEASON_SHARE * np.asarray(weights, dtype=float)
                  + (1. - OUTFLOW_SEASON_SHARE) * variable)
    return allocation / max(float(allocation.sum()), 1e-9)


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


def _members_holding(hierarchy, members, cells):
    """The member nodes of a merged water body whose subtrees hold ``cells``."""
    owner = hierarchy.owner.ravel()
    group = set(members)
    held = set()
    for cell in cells.tolist():
        node = int(owner[cell])
        while node > 0 and node not in group:
            node = hierarchy.nodes[node - 1].parent
        if node > 0:
            held.add(node)
    return sorted(held)


def solve_with_author_constraints(hydrology, geometry, forcing, receiver=None, spill_targets=None,
                                  memo=None, prefer=(), level_targets=False, exits=None,
                                  fills=(), fill_beside=False, held_levels=None):
    """Equilibrium where authored dry ground or removed lakes hold no water.

    Like the model 1 veto replay, a hollow whose standing water would cover a
    removal anchor or authored land, or would stand mostly on built ground, is
    kept dry and the solve repeats until no new hollow is hit. Its water
    passes over its saddle instead. ``memo`` is ``solve_equilibrium``'s, kept
    by a caller re-solving this geometry and forcing on other routings.
    ``level_targets`` and ``exits`` are ``solve_equilibrium``'s; a solve
    whose overflow then runs round between lakes is made again without
    ``level_targets``.
    """
    from .lake_equilibrium import solve_equilibrium
    anchors, authored, sealed = _constraint_masks(hydrology, geometry.land.shape)
    constrained = anchors | authored
    pass_through: set[int] = set()
    counts = dict(getattr(hydrology, "lake_exclusion_counts", {}) or {})
    reasons: dict[int, str] = {}
    width = geometry.land.shape[1]
    any_sealed = bool(sealed.any())
    rounds: dict = {}  # what every solve below shares: one forcing and one routing
    for _ in range(len(geometry.hierarchy.nodes) + 1):
        result = solve_equilibrium(geometry, forcing, pass_through=pass_through, receiver=receiver,
                                   spill_targets=spill_targets, memo=memo, prefer=prefer,
                                   level_targets=level_targets, exits=exits, fills=fills,
                                   fill_beside=fill_beside, held_levels=held_levels, rounds=rounds,
                                   group_readings=getattr(hydrology, "local_lake_readings", None),
                                   routing_readings=getattr(hydrology, "local_annual_routing", None))
        if level_targets and _spills_round(result):
            result = solve_equilibrium(geometry, forcing, pass_through=pass_through, receiver=receiver,
                                       spill_targets=spill_targets, memo=memo, prefer=prefer,
                                       exits=exits, fills=fills, fill_beside=fill_beside,
                                       held_levels=held_levels, rounds=rounds,
                                       group_readings=getattr(hydrology, "local_lake_readings", None),
                                       routing_readings=getattr(hydrology, "local_annual_routing", None))
        hits = set()
        for pool in result.pools:
            if pool.pass_through:
                continue
            boundary = anchors if pool.authored_level else constrained
            covered = pool.cells[boundary[pool.cells]]
            if not covered.size and not (any_sealed and _built_hollow(pool, sealed, geometry.areas)):
                continue
            removed = pool.cells[anchors[pool.cells]]
            reason = ("lake removal" if removed.size else
                      "authored land" if authored[pool.cells].any() else "sealed ground")
            # One body spanning lakes at one level: only the lakes the
            # constraint falls in are kept dry, as when they stood apart.
            struck = (_members_holding(geometry.hierarchy, pool.nodes, covered)
                      if covered.size and pool.members else pool.nodes)
            for node in struck:
                hits.add(node)
                reasons[node] = reason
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


def _topological_pools(result, edges=None):
    """Pools ordered so every spill source precedes its receiver.

    ``edges`` (source, receiving) replaces the solve's transfers; pools left
    in a cycle of those edges then follow in node order instead of raising.
    """
    nodes = [pool.node for pool in result.pools]
    incoming = {node: 0 for node in nodes}
    outgoing: dict[int, list[int]] = {node: [] for node in nodes}
    pairs = ([(transfer.source, transfer.receiving) for transfer in result.transfers]
             if edges is None else edges)
    for source, receiving in pairs:
        if receiving and receiving != source:
            incoming[receiving] += 1
            outgoing[source].append(receiving)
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
        if edges is None:
            raise ValueError("Lake spill transfers must form an acyclic graph")
        placed = set(ordered)
        ordered += [node for node in sorted(nodes) if node not in placed]
    return ordered


def _spills_round(result):
    """Whether some lake's overflow comes back to it through other lakes."""
    try:
        _topological_pools(result)
    except ValueError:
        return True
    return False


def _path_order(result, owner, land):
    """Pools in spill order by where each spill path itself ends.

    Claims on shared crest cells go by the native paths, not by where an
    overflow was sent after the forest was drawn: a lake a path runs into
    claims its own outlet crest first, whatever the overflow reaches.
    """
    pool_node = result.pool_node.ravel()
    edges = []
    for transfer in result.transfers:
        end = int(transfer.cells[-1])
        reached = (int(pool_node[end]) if pool_node[end] > 0 else
                   int(result.node_pool[owner[end]]) if land[end] else 0)
        edges.append((transfer.source, reached))
    return _topological_pools(result, edges)


def _level_spills(result, hierarchy):
    """(source, receiving) of each overflow between full lakes at one saddle.

    Which of two such lakes (an equal head) overflows into the other is set
    by which fills first, so by where the water on the ground between them
    goes, and that follows the outflow courses drawn for the direction the
    solve before took. Two such lakes could trade the direction, and their
    crest, for ever; ``settle`` holds it once it has turned round.
    """
    pools = {pool.node: pool for pool in result.pools}
    nodes = hierarchy.nodes
    return {(transfer.source, transfer.receiving) for transfer in result.transfers
            if transfer.receiving and pools[transfer.receiving].full
            and nodes[transfer.source - 1].junction == nodes[transfer.receiving - 1].junction}


def _hold_turned(history, down, dry_now, full, ground, kept):
    """Hold the dry channel cells that turned back to a receiver they had before.

    ``history`` lists this pass's earlier forests as (receivers, dry ground,
    number of full lakes); ``down``, ``dry_now`` and ``full`` are this one's.
    A cell turned back keeps a receiver from then on (``kept``, the receiver
    in ``ground``): its receiver in whichever of this forest and the one
    before had more lakes full. Where the forest turned with a lake filling
    and running dry, the channel the full lake's overflow ran in stays.
    Returns the new ``ground`` and ``kept``.
    """
    if len(history) < 2:
        return ground, kept
    previous, previous_dry, previous_full = history[-1]
    turned = np.zeros(down.size, dtype=bool)
    for old, old_dry, _full in history[:-1]:
        turned |= old_dry & (old == down)
    turned &= dry_now & ~kept & (down != previous)
    if not turned.any():
        return ground, kept
    pick = down if full >= previous_full else np.where(previous_dry, previous, down)
    return np.where(turned, pick, ground), kept | turned


def _dry_channels(flow, runoff_m3, land):
    """One receiver per dry cell: the split branch that carries more water.

    Decided on the dispersed split field of annual runoff before any lake
    stands, with a small lean toward the branch the slope favours, so a
    river follows its larger stream instead of a side share. A cell with no
    branch (a pit, the sea) has none; spill paths and lakes are laid over it.
    """
    shape = flow.receiver_a.shape
    receiver_a = flow.receiver_a.ravel()
    receiver_b = flow.receiver_b.ravel()
    fraction_a = flow.fraction_a.ravel()
    fraction_b = flow.fraction_b.ravel()
    annual = flow.accumulate(np.asarray(runoff_m3, dtype=float).reshape((1,) + shape))[0].ravel()
    valid_a = (receiver_a >= 0) & (fraction_a > 1e-12)
    valid_b = (receiver_b >= 0) & (fraction_b > 1e-12)
    qa = np.where(valid_a, annual[np.maximum(receiver_a, 0)], 0.)
    qb = np.where(valid_b, annual[np.maximum(receiver_b, 0)], 0.)
    scale = np.maximum(qa + qb, 1.)
    choose_b = valid_b & (~valid_a | (qb + fraction_b * scale * .08 > qa + fraction_a * scale * .08))
    down = np.where(choose_b, receiver_b, np.where(valid_a, receiver_a, -1)).astype(np.int64)
    down[~land] = -1
    return down


def _shore_mouths(down, land, heads, adjacent, distance, fixed):
    """A channel that reaches the shore enters the sea there.

    A shore cell sent its water to the next shore cell when that branch
    carried more of the split flow, or the swing turned it along the coast,
    so a river ran beside the sea for a few cells before it entered it.
    Such a cell now drains to its steepest sea neighbour below it. Cells on
    a line the author drew (``fixed``) keep their course. The sea has no
    receiver, so no cycle can form, and every edge still descends.
    """
    down = np.asarray(down, dtype=np.int64).copy()
    heads = np.asarray(heads, dtype=float).ravel()
    near = adjacent[:8]
    sea_beside = (~land[near]).any(axis=0)
    cells = np.flatnonzero(land & (down >= 0) & sea_beside & ~np.asarray(fixed, dtype=bool))
    # Only a course that runs on along the shore: its receiver is land with
    # the sea beside it too.
    cells = cells[land[down[cells]] & sea_beside[down[cells]]]
    if not cells.size:
        return down
    around = near[:, cells]
    fall = heads[cells][None, :] - heads[around]
    slope = np.where(~land[around] & (fall > 0.0),
                     fall / np.maximum(distance[:8, cells], 1e-9), -np.inf)
    best = np.argmax(slope, axis=0)
    found = np.isfinite(slope[best, np.arange(cells.size)])
    down[cells[found]] = around[best[found], np.flatnonzero(found)]
    return down


def _channel_forest(result, dry, land, z, adjacent, previous, owner, fixed=None):
    """The channel forest over settled lakes: one receiver per cell.

    Dry ground keeps its ``dry`` receiver except along spill paths, which
    carry a lake's overflow down its native course; a lake's surface runs to
    its outlet over standing water. A built delta's channels (``fixed``) keep
    theirs: overflow reaching one runs on down the delta to the sea. Returns the forest, each painted lake's
    outlet transfer, the override and conflict counts and the lakes' outlet
    entries (``_outlet_entries``).
    """
    n = dry.size
    painted = result.pool_node.ravel() > 0
    pools = {pool.node: pool for pool in result.pools}
    out_transfers: dict[int, list] = {}
    for transfer in result.transfers:
        out_transfers.setdefault(transfer.source, []).append(transfer)
    down = dry.copy()
    down[painted] = -1
    if fixed is None:
        fixed = np.zeros(n, dtype=bool)
    overrides = conflicts = 0
    claimed: dict[int, int] = {}
    outlets = {}
    # Receivers claim shared saddle cells first: water entering a full lake
    # at its own crest joins that lake's outflow instead of turning back.
    order = _path_order(result, owner, land)
    brims = _body_brims(result, land, painted, fixed, z, adjacent)
    for node in reversed(order):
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
                if painted[cell] or not land[cell] or fixed[cell]:
                    break
                # Ground at a level body's level beside its water is its
                # surface: other overflow reaching it has entered the body.
                if brims.get(cell, node) != node:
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
    # Each lake's cells and brim are read cell by cell as its surface is
    # walked, never as whole-map masks: a map holds thousands of lakes.
    pool_node = result.pool_node.ravel()
    open_ground = land & ~painted & ~fixed
    if claimed:
        open_ground[np.fromiter(claimed, dtype=np.int64)] = False
    for node, transfer in outlets.items():
        pool = pools[node]
        level = pool.level_m
        root = transfer.cells[0]
        # Parts of one full lake can meet only at ground exactly at its level
        # (a zero-depth neck). Their shared surface crosses that brim; the
        # lake's own outlet course is never folded back into it.
        if not (pool_node[root] == node
                or (open_ground[root] and z[root] == level and not surface_claimed[root])):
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
            if (painted[cell] or not land[cell] or cell in claimed or surface_claimed[cell]
                    or fixed[cell]):
                break
            surface_claimed[cell] = True
            if down[cell] != nxt:
                down[cell] = nxt
                overrides += 1
        queue = [root]
        reached = int(pool_node[root] == node)
        phase = 0
        while queue:
            for cell in queue:
                for other in adjacent[:, cell].tolist():
                    if surface_claimed[other]:
                        continue
                    member = pool_node[other] == node
                    if not (member or (open_ground[other] and z[other] == level)):
                        continue
                    surface_claimed[other] = True
                    reached += int(member)
                    down[other] = cell
                    queue.append(other)
            queue = []
            phase += 1
            if reached == pool.cells.size or not pool.members:
                break
            # Lakes at one level that are one body meet across ground at
            # that level, which courses can cross: first the body's own
            # outflow, then another lake's overflow passing over it to other
            # water. The surface beyond runs onto that course.
            if phase == 1:
                queue = _level_course(out_transfers[node], down, land, painted, z, level)
            elif phase == 2:
                queue = [cell for cell in claimed
                         if z[cell] == level and _leaves(down, cell, node, pool_node)]
        if reached != pool.cells.size:
            raise ValueError("A lake's standing water must be one connected surface")
    overrides += _free_outlets(down, outlets, result.transfers, result.pool_node.ravel(), land)
    entries = _outlet_entries(result, down, land, adjacent, previous, order)
    # Ground at a full lake's level is its surface at no depth, also where
    # it touches only the lake's brim: the crossing courses' claims can cut
    # it off from the lake's own cells. It runs onto the brim and joins the
    # lake there. Left on its dry receivers it ran off the brim, the lake
    # fell short and gave up its outflow, and in the next solve, with no
    # course across it, the same ground drained into the lake again. Ground
    # that a brim's water itself runs on over (through lakes and down their
    # outflows) keeps its way, or that water would come round to it again.
    levels = {pool.node: pool.level_m for pool in result.pools}
    below = np.zeros(n, dtype=bool)
    for brim in entries:
        cell = int(down[brim])
        while cell >= 0 and not below[cell]:
            below[cell] = True
            cell = int(down[cell])
    for brim, (node, _inside) in list(entries.items()):
        queue = [brim]
        for cell in queue:
            for other in adjacent[:, cell].tolist():
                if (surface_claimed[other] or not open_ground[other] or below[other]
                        or z[other] != levels[node]):
                    continue
                surface_claimed[other] = True
                down[other] = cell
                queue.append(other)
    _end_cycles(down, outlets)
    return down, outlets, overrides, conflicts, entries


def _body_brims(result, land, painted, fixed, z, adjacent):
    """Dry ground at each level body's level joined to its water: cell -> body.

    Lakes brimming at one level that are one body (``Pool.members``) meet
    across such ground; it is their surface at no depth.
    """
    brims: dict[int, int] = {}
    for pool in result.pools:
        if not pool.members:
            continue
        level = pool.level_m
        queue = [int(cell) for cell in pool.cells]
        for cell in queue:
            for other in adjacent[:, cell].tolist():
                if (other in brims or painted[other] or not land[other] or fixed[other]
                        or z[other] != level):
                    continue
                brims[other] = pool.node
                queue.append(other)
    return brims


def _level_course(transfers, down, land, painted, z, level):
    """Dry cells at ``level`` a lake's own drawn overflow courses run over."""
    cells = []
    for transfer in transfers:
        path = transfer.cells
        for index in range(1, len(path) - 1):
            cell = int(path[index])
            if (painted[cell] or not land[cell] or z[cell] != level
                    or down[cell] != path[index + 1]):
                break
            cells.append(cell)
    return cells


def _leaves(down, cell, node, pool_node):
    """Whether the course from ``cell`` ends away from lake ``node``."""
    seen = set()
    while cell >= 0 and pool_node[cell] <= 0 and cell not in seen:
        seen.add(cell)
        cell = int(down[cell])
    return cell not in seen and (cell < 0 or pool_node[cell] != node)


def _end_cycles(down, outlets):
    """End the surface of a lake whose outflow comes round to it again.

    Lakes at one level can trade crests until one lake's outflow runs
    through others and back into it, a loop that ``_free_outlets`` does not
    see, as it follows each course only to the next water. The lake on the
    loop with the lowest node ends its surface there, as a lake whose own
    course returns does: its overflow is then followed on the forest like
    any other water.
    """
    valid = down >= 0
    indegree = np.bincount(down[valid], minlength=down.size)
    left = np.ones(down.size, dtype=bool)
    frontier = np.flatnonzero(indegree == 0)
    while frontier.size:
        left[frontier] = False
        targets = down[frontier]
        targets = targets[targets >= 0]
        np.subtract.at(indegree, targets, 1)
        targets = np.unique(targets)
        frontier = targets[indegree[targets] == 0]
    if not left.any():
        return
    roots = {int(transfer.cells[0]): node for node, transfer in outlets.items()}
    for node, root in sorted((node, root) for root, node in roots.items()):
        if left[root]:
            cell = root
            while left[cell]:
                left[cell] = False
                cell = int(down[cell])
            down[root] = -1
    if left.any():
        raise ValueError("Channel routing contains a cycle")


def _free_outlets(down, outlets, transfers, pool_node, land):
    """Let every lake's overflow course leave the lake; returns cells re-routed.

    Lakes at one level can share a crest, and a claim made for one lake's
    spill can turn another lake's overflow course back into that lake (for
    its outlet, a loop). Such a course takes its own spill path until it
    leaves; outlets go first. A lake whose outlet course still returns after
    every course has had its turn ends its surface instead: its overflow is
    then followed on the forest like any other water.
    """
    def returns(node, cell):
        seen = set()
        while cell >= 0 and pool_node[cell] <= 0 and cell not in seen:
            seen.add(cell)
            cell = int(down[cell])
        return cell in seen or (cell >= 0 and pool_node[cell] == node)

    courses = list(outlets.values())
    first = set(courses)
    courses += [transfer for transfer in transfers
                if pool_node[int(transfer.cells[0])] == transfer.source and transfer not in first]
    moved = 0
    freed = set()
    pending = True
    while pending:
        pending = False
        for transfer in courses:
            node = transfer.source
            if transfer in freed or not returns(node, int(transfer.cells[1])):
                continue
            freed.add(transfer)
            pending = True
            path = transfer.cells
            for index in range(1, len(path) - 1):
                cell, nxt = int(path[index]), int(path[index + 1])
                if pool_node[cell] > 0 or not land[cell]:
                    break
                if down[cell] != nxt:
                    down[cell] = nxt
                    moved += 1
                if not returns(node, nxt):
                    break
    for node, transfer in outlets.items():
        if returns(node, int(transfer.cells[1])):
            down[int(transfer.cells[0])] = -1
    return moved


def _outlet_entries(result, down, land, adjacent, previous, order):
    """The dry crest each lake overflow crosses at the lake's own level.

    Maps each crest cell to (lake node, the cell its water joins the lake
    through: a cell of the lake beside the first crest cell, else the crest
    cell before it). Water reaching that brim joins the lake there and
    leaves again as part of its outflow: the drawn course runs on out of the
    lake, so the crest cannot also drain into it. Without this a lake filled
    only by water arriving at its own saddle would flip between full and dry
    as its outlet claimed and released that saddle. A crest stays with the
    lake that held it in the ``previous`` solve while that lake still
    overflows there; the lake that lake overflows into still takes the rest
    of its own crest beyond it.
    """
    pool_node = result.pool_node.ravel()
    entries = {}
    by_source: dict[int, list] = {}
    for transfer in result.transfers:
        by_source.setdefault(transfer.source, []).append(transfer)
    # Receivers first: two lakes brimming at one saddle (an equal head)
    # share its crest, and the one the other spills into owns it.
    ordered = [transfer for node in reversed(order) for transfer in by_source.get(node, [])]
    held = {cell: node for cell, (node, _inside) in previous.items()}
    ordered.sort(key=lambda transfer: held.get(int(transfer.cells[1])) != transfer.source)
    feeds = {(transfer.source, transfer.receiving) for transfer in result.transfers}
    for transfer in ordered:
        node = int(transfer.source)
        before = last = None
        for cell in transfer.cells[1:transfer.crest_end + 1]:
            cell = int(cell)
            if not land[cell] or pool_node[cell] > 0 or down[cell] < 0:
                break
            if last is not None and down[last] != cell:
                # The drawn course leaves the crest here: the rest of it
                # carries no outflow, so it is not the lake's brim.
                break
            last = cell
            if cell in entries:
                if entries[cell][0] == node:
                    before = cell
                    continue
                if (entries[cell][0], node) not in feeds:
                    break
                # The crest a lake overflowing into this one keeps. This
                # lake's crest beyond it is still its brim, where a cell of
                # the lake lies beside it: ground at the level there (and
                # all that drains onto it) is cut off from both lakes'
                # surfaces by the crossing courses, so left out it drained
                # off the brim, the lake fell short, gave up its outflow and
                # took it back in the next solve.
                before = None
                continue
            if before is None:
                inside = [int(other) for other in adjacent[:, cell] if pool_node[other] == node]
                if not inside:
                    break
                before = min(inside)
            entries[cell] = (node, before)
            before = cell
    return entries


def _overflow_course(transfer, down, ends, entries, starts, splits=None, joins=None):
    """The cells a lake's overflow runs through on the forest, and its stop.

    It leaves its own outlet entry, passes other lakes' entries and stops at
    standing water, a pit, the sea, or where the outflow of the pool it was
    sent to starts: a pool brimming at the same saddle (an equal head) whose
    own outflow carries it on. At a delta's branch (``splits``: cell to
    (arm head, share)) the arm takes its share down to its own mouth.
    Returns the cells with the share of the overflow each carries, the stop,
    whether it joined that outflow, and each arm's mouth with its share.
    ``joins`` replaces the cells where it meets the receiving pool's outflow.
    """
    splits = splits or {}
    cell = int(transfer.cells[1])
    if joins is None:
        joins = starts.get(transfer.receiving, ())
    cells, shares, arms = [], [], []
    share = 1.
    if cell not in joins and entries.get(cell, (None,))[0] == transfer.source:
        cells.append(cell)
        shares.append(1.)
        if cell in splits:
            head, part = splits[cell]
            arms.append((head, part))
            share = 1. - part
        cell = int(down[cell])
    while not (cell in joins or ends[cell]):
        cells.append(cell)
        shares.append(share)
        if cell in splits:
            head, part = splits[cell]
            arms.append((head, share * part))
            share *= 1. - part
        cell = int(down[cell])
    mouths = []
    while arms:
        arm, part = arms.pop()
        while not ends[arm]:
            cells.append(arm)
            shares.append(part)
            if arm in splits:
                head, cut = splits[arm]
                arms.append((head, part * cut))
                part *= 1. - cut
            arm = int(down[arm])
        mouths.append((arm, part))
    return (np.asarray(cells, dtype=np.int64), np.asarray(shares, dtype=float),
            cell, cell in joins, mouths)


def _overflow_starts(result):
    """Per pool node, the first cells of its own overflow courses."""
    starts: dict[int, set] = {}
    for transfer in result.transfers:
        starts.setdefault(int(transfer.source), set()).add(int(transfer.cells[1]))
    return starts


def _overflow_courses(result, down, ends, entries, splits, z=None):
    """Every overflow's course (``_overflow_course``), by transfer.

    With ``z``, overflow sent to a full pool also joins that pool's outflow
    where it first reaches the pool's brim: the cells its own outflow runs
    over at its level, its surface at no depth. Lakes brimming at one level
    can share a crest, or a flat their outflows all run along; overflow
    sent to one of them reaches it there, not at its outflow's first cell.
    Followed on past it, that overflow left the lake it filled, which dried
    or gave up the crest and took it back on the next solve, so the lakes
    never agreed. The pool's outflow carries the water on from its start,
    so a join is taken only where none of it already ran there: no
    overflow feeding the joining lake ran over the brim before that cell,
    and every cell up to it is an outlet entry of another lake (runoff
    reaching it joins that lake, not the joining one).
    """
    starts = _overflow_starts(result)
    courses = {transfer: _overflow_course(transfer, down, ends, entries, starts, splits)
               for transfer in result.transfers}
    if z is None:
        return courses
    levels = {pool.node: pool.level_m for pool in result.pools}
    brims: dict[int, dict] = {}  # pool node -> brim cell -> cells its outflow ran before it
    carried: dict[tuple, set] = {}  # (pool node, receiving) -> cells that overflow runs over
    routes: dict[int, list] = {}
    feeders: dict[int, set] = {}
    for transfer, (cells, _shares, _end, _joined, _mouths) in courses.items():
        carried.setdefault((transfer.source, transfer.receiving), set()).update(cells.tolist())
        routes.setdefault(transfer.source, []).append(cells.tolist())
        if transfer.receiving:
            feeders.setdefault(transfer.receiving, set()).add(transfer.source)
        brim = brims.setdefault(transfer.source, {})
        before = []
        for cell in cells.tolist():
            if abs(z[cell] - levels[transfer.source]) > BRIM_M:
                break
            brim.setdefault(cell, frozenset(before))
            before.append(cell)
    for transfer, (cells, _shares, _end, joined, _mouths) in list(courses.items()):
        brim = brims.get(transfer.receiving)
        if joined or not brim:
            continue
        cell = next((cell for cell in cells.tolist() if cell in brim), None)
        if cell is None:
            continue
        upstream, pending = {transfer.source}, [transfer.source]
        while pending:
            for node in feeders.get(pending.pop(), ()):
                if node not in upstream:
                    upstream.add(node)
                    pending.append(node)
        ran = set().union(*(path for (node, receiving), path in carried.items()
                            if receiving in upstream and node != transfer.source))
        for route in routes[transfer.source]:
            # The joining lake's own overflow runs on from where it joins.
            ran.update(route[:route.index(cell)] if cell in route else route)
        over = brim[cell] | {cell}
        if over & ran or any(entries.get(other, (None,))[0] in upstream | {None} for other in over):
            continue
        joins = set(starts.get(transfer.receiving, ())) | {cell}
        courses[transfer] = _overflow_course(transfer, down, ends, entries, starts, splits, joins)
    return courses


def forest_drainage(down, land, area_km2, lake, *, readings=None):
    """Drainage area on the channel forest the rivers follow, lakes as nodes.

    Every land cell hands its whole catchment to its one channel receiver, so
    a river's catchment never shrinks downstream; a sea cell holds what
    arrives. ``lake`` labels standing water (> 0). An open lake's surface runs
    to its outlet, so its catchment is the most any of its cells gathers; a
    closed lake's cells each end the water arriving there, so its catchment
    is their sum. Every cell of a lake carries its catchment.

    Optional request-owned ``readings`` reuse only the raw cell accumulation;
    current lake membership is applied afterwards, even when routing matches.
    """
    down = np.asarray(down, dtype=np.int64)
    drainage = np.where(land, area_km2, 0.)
    if readings is not None:
        drainage = readings.accumulate(down, drainage)
    else:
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
    from copy import copy
    from .depression_hierarchy import build_hierarchy

    footprint = getattr(hydrology, "sealed", None)
    paved = footprint
    if paved is None or not np.any(paved) or not np.any(hydrology.land & ~paved):
        return _settle(hydrology, None)[0]

    # A footprint reaching into a natural lake only seals its dry shore.
    # Consult the unconstrained routing when the footprint touches a bowl.
    # On ordinary slopes the terrain alone rules out existing standing water.
    land, ground, _, _ = _sea_boundary(hydrology.g, hydrology.elev, hydrology.land)
    if np.any(build_hierarchy(hydrology.g, ground, land).owner[paved]):
        shoreline = copy(hydrology)
        _settle(shoreline, None)
        paved = paved & ~shoreline.water
        del shoreline
    counts = dict(getattr(hydrology, "lake_exclusion_counts", {}) or {})
    while True:
        if not np.array_equal(hydrology.sealed, paved):
            # A lakeshore cell given to standing water no longer loses a
            # tenth of its rain in a street drain. Recompute the actual
            # source and soil ledgers before settling the final lake.
            hydrology.sealed = paved
            hydrology.sealed_runoff_schema = 1 if paved.any() else None
            hydrology._prepare_sources()
        result, exposed = _settle(hydrology, paved, footprint=footprint)
        if exposed is None:
            return result
        # A diverted catchment can lower a lake. Restore its newly exposed
        # streets to the drainage boundary before publishing the receivers.
        paved = paved | exposed
        hydrology.lake_exclusion_counts = counts.copy()


def _settle(hydrology, paved, *, footprint=None):
    from .depression_storage import StorageGeometry
    from .lake_equilibrium import annual_forcing, seasonal_forcing
    from .lake_forcing import prepare_hydrology_storage_cycle
    from .lake_suggestions import levels_for_ground
    from .surface_flow import forest_accumulate, forest_layers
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
        g, ground, water_land, sealed=paved,
        channel_inclusion=None if inclusion is None else np.asarray(inclusion, dtype=bool) & water_land,
        channel_receivers=getattr(hydrology, "observed_downstream", None),
        line_downstream=getattr(hydrology, "line_downstream", None),
        distributaries=getattr(hydrology, "delta_routing", None),
        swing_seed=int(getattr(cfg, "seed", 0)))
    sources = (hydrology if not (flooded.any() or raised.any())
               else _RoutingSources(hydrology, water_land, ground))
    # Runoff can arrive from anywhere, but evaporation is charged only to
    # wet surface. The hierarchy already identifies every possible wet cell
    # (including merged and authored pools) before we do the Penman solve.
    cycle = prepare_hydrology_storage_cycle(
        geometry, sources, evaporation_cells=geometry.hierarchy.owner > 0)
    authored_fills = getattr(hydrology, "authored_lake_fills", None)
    was_fresh = getattr(hydrology, "carried_lake_sign", None)
    was_fresh = None if was_fresh is None else np.asarray(was_fresh, dtype=np.int64).reshape(-1)
    held_levels = (levels_for_ground(g, geometry.hierarchy, ground, authored_fills)
                   if authored_fills else None)
    forcing = annual_forcing(cycle)
    flow = geometry.split_flow
    receiver_a = flow.receiver_a.ravel()
    receiver_b = flow.receiver_b.ravel()
    fraction_a = flow.fraction_a.ravel()
    fraction_b = flow.fraction_b.ravel()
    valid_a = (receiver_a >= 0) & (fraction_a > 1e-12)
    valid_b = (receiver_b >= 0) & (fraction_b > 1e-12)
    adjacent = geometry.adjacent

    # Lakes are solved on the routing the rivers follow, so the water a
    # river carries into a lake is the water the lake's budget receives.
    # The forest over the lakes sends spill paths and lake surfaces their own
    # way; the solve repeats on it until lakes and channels agree.
    dry = _dry_channels(flow, forcing.runoff_m3, land)
    # On even ground the relief a smooth terrain does not carry swings the
    # channels off the grid's lines (world/channel_wander.py); a line the
    # author says carries a river keeps its course.
    from .channel_wander import swing_channels, wander_flats
    redirect = getattr(geometry.channel_inclusion, "redirect", None)
    on_lines = np.zeros(n, dtype=bool)
    if redirect is not None:
        on_lines[np.asarray(redirect[0], dtype=np.int64)] = True
    seed = int(getattr(cfg, "seed", 0))
    dry_raw = dry
    dry = swing_channels(g, geometry.surface_heads, land, adjacent,
                         seed, dry_raw, on_lines, lowland_wander=True)
    steps_m = step_lengths_m(g, adjacent)
    flat_steps = np.asarray(geometry.flow.flat_distance, dtype=np.int64).ravel()
    if (flat_steps > 0).any():
        # Exact flats (filled valleys, level plains) have zero slope so
        # swing_channels leaves them on native BFS rays; route them through
        # flat_courses so channels wander across wide flats while steep ground
        # and flat-free worlds stay untouched.
        dry = wander_flats(g, geometry.surface_heads, land, adjacent, steps_m,
                           seed, dry, flat_steps > 0,
                           waters=np.where(~land, 0, -1), fixed=on_lines)
    dry = _shore_mouths(dry, land, geometry.surface_heads, adjacent,
                        steps_m, on_lines)
    channel_ground = None
    if geometry.channel_inclusion is not None and on_lines.any():
        # Un-redirected channel receiver using the same lowland_wander and flat
        # wander rules that formed the river before the line redirected it, so
        # current_course() finds where the river leaves a lowland floodplain.
        ground_dry = dry_raw.copy()
        ground_dry[on_lines] = np.asarray(
            geometry.channel_inclusion.ground, dtype=np.int64).ravel()[on_lines]
        ground_dry = swing_channels(g, geometry.surface_heads, land, adjacent,
                                    seed, ground_dry, None, lowland_wander=True)
        if (flat_steps > 0).any():
            ground_dry = wander_flats(g, geometry.surface_heads, land, adjacent, steps_m,
                                      seed, ground_dry, flat_steps > 0,
                                      waters=np.where(~land, 0, -1), fixed=None)
        channel_ground = _shore_mouths(ground_dry, land, geometry.surface_heads, adjacent,
                                       steps_m, np.zeros(n, dtype=bool))
    # A built delta's channels are routing (world/delta_building.py): the
    # forest follows each of its channels and, at a branch, the trunk; the
    # branch also sends its arm an exact share, the one place water splits.
    delta = getattr(hydrology, "delta_routing", None) or {}
    splits = {}
    delta_cells = np.zeros(n, dtype=bool)
    if len(delta.get("cells", ())):
        forced = np.asarray(delta["cells"], dtype=np.int64)
        on_land = land[forced]
        dry[forced[on_land]] = np.asarray(delta["receiver_a"], dtype=np.int64)[on_land]
        delta_cells[forced[on_land]] = True
        for cell, arm, share in zip(forced, delta["receiver_b"], delta["fraction_b"]):
            if land[cell] and arm >= 0 and share > 0.:
                splits[int(cell)] = (int(arm), float(share))
    branches = None
    if splits:
        branches = (np.fromiter(splits, dtype=np.int64),
                    np.array([arm for arm, _share in splits.values()], dtype=np.int64),
                    np.array([share for _arm, share in splits.values()]))
    owner = geometry.hierarchy.owner.ravel()
    solves = 0
    memo: dict = {}
    # Where lakes and channels never agree, they are solved again from the
    # start with overflow also joining a lake at its brim (``_overflow_courses``).
    # Where they still never agree, they are solved once more with two
    # holds. Lakes brimming at one level that touch through ground at that
    # level trade their water round: the channels across that ground follow
    # whichever lake fills, and the lake that fills follows the channels. So
    # a channel cell that turns back to a receiver it had before keeps one
    # (``_hold_turned``), as delta channels keep theirs, and overflow the
    # forest carries into a full lake at the same saddle is sent there
    # (``solve_equilibrium``: ``level_targets``). Lakes that agree in the
    # first two passes never meet either hold. Full lakes that touch at one
    # level are solved as one body (``solve_equilibrium``), which keeps the
    # way out it was given in the solve before (``exits``), so most such
    # trades no longer start. Where all three passes fail, a last pass lets a
    # body fill the hollows beside its level ground before its water leaves
    # (``solve_equilibrium``: ``fill_beside``): a hollow that only the body's
    # overflow reaches then fills and joins the body, where otherwise the
    # body's lakes traded which of two such hollows they held.
    unheld = None
    for brims, hold, filling in ((None, False, False), (z, False, False), (z, True, False),
                                 (z, False, True)):
        if hold:
            # Held and still not agreeing, the second pass's last solve stands.
            unheld = (result, authored, down, outlets, overrides, conflicts, entries, courses,
                      hydrology.lake_exclusion_counts)
        routing = dry
        entries: dict = {}
        targets: dict = {}
        prefer: set = set()
        spills: set = set()
        ground, kept, history = dry, delta_cells, []
        exits, fills = None, ()
        for _round in range(ROUTING_ROUNDS):
            solves += 1
            result, authored = solve_with_author_constraints(
                hydrology, geometry, forcing, receiver=routing, spill_targets=targets, memo=memo,
                prefer=prefer, level_targets=hold, exits=exits, fills=fills, fill_beside=filling,
                held_levels=held_levels)
            exits, fills = result.exits, result.fills
            try:
                drawn = _channel_forest(result, ground, land, z, adjacent, entries, owner, kept)
            except ValueError:
                if kept is delta_cells:
                    raise
                # A held channel can cut a lake's surface in two or close a
                # loop through ground a lake no longer covers: let them go.
                ground, kept = dry, delta_cells
                drawn = _channel_forest(result, ground, land, z, adjacent, entries, owner, kept)
            down, outlets, overrides, conflicts, entries = drawn
            pool_node = result.pool_node.ravel()
            # Standing water (and a surface ended above) keeps its dry receivers
            # for the solve: water reaching a lake ends in it either way.
            settled = np.where((pool_node > 0) | (down < 0), dry, down)
            for cell, (_node, inside) in entries.items():
                settled[cell] = inside
            # Overflow goes where the forest takes it: where a drawn course
            # carries it to other water than its native spill path's end, the
            # lakes are solved again with it sent there.
            ends = (pool_node > 0) | ~land | (down < 0)
            courses = _overflow_courses(result, down, ends, entries, splits, brims)
            moved_targets = dict(targets)
            consistent = True
            for transfer in result.transfers:
                _cells, _shares, end, joined, mouths = courses[transfer]
                pool = (transfer.receiving if joined else int(pool_node[end]) if pool_node[end] > 0
                        else int(result.node_pool[owner[end]]) if land[end] else 0)
                if any(land[mouth] for mouth, _part in mouths):
                    consistent = False
                if pool == transfer.receiving:
                    continue
                consistent = False
                if pool == transfer.source:
                    # A course back into its own lake is no way out: keep the path.
                    moved_targets.pop(transfer.cells, None)
                else:
                    # Sent to the native pit the water there drains to: lakes fill
                    # from their hollows' pits, never from a cell above them.
                    moved_targets[transfer.cells] = int(geometry.terminal[end]) if land[end] else end
            agreed = consistent and np.array_equal(settled, routing) and moved_targets == targets
            if agreed:
                break
            routing, targets = settled, moved_targets
            if hold:
                dry_now = land & (pool_node <= 0) & (down >= 0)
                full = sum(pool.full for pool in result.pools)
                ground, kept = _hold_turned(history, down, dry_now, full, ground, kept)
                history.append((down, dry_now, full))
            # Lakes brimming at one saddle whose overflow between them turned
            # round from one solve to the next go back to the way it first went,
            # and keep the way it then goes (``solve_equilibrium``: ``prefer``).
            last, spills = spills, _level_spills(result, geometry.hierarchy)
            held = {frozenset(pair) for pair in prefer}
            prefer = ({pair for pair in spills if frozenset(pair) in held}
                      | {pair for pair in last if pair[::-1] in spills and frozenset(pair) not in held})
        if agreed:
            break
    if not agreed:
        (result, authored, down, outlets, overrides, conflicts, entries, courses,
         hydrology.lake_exclusion_counts) = unheld
    # Rarely the solve and the forest keep trading a saddle between lakes at
    # one level even so (none of the 1,501 stepped test terrains since bodies
    # fill the hollows beside them, stepped-lake-fill-order-2026-11-11).
    # The second pass's last solve then stands, everything is still routed on the forest, and each lake's
    # difference between what reaches it and what its level was solved for
    # is recorded as its storage change.
    names, seasonal = seasonal_forcing(cycle)
    seasons = len(names)
    weights = np.asarray(hydrology.discharge_season_weights, dtype=float)
    hierarchy = geometry.hierarchy
    painted = result.pool_node.ravel() > 0
    wet_fraction = result.wet_fraction.ravel()
    areas_m2 = geometry.areas
    layers = forest_layers(down, branches)

    # Where every cell's water stops: a painted lake, a lake's outlet entry
    # (it joins that lake there), a pit or the sea.
    stop_pool = np.zeros(n, dtype=np.int64)
    stop_pool[painted] = result.pool_node.ravel()[painted]
    pits = land & ~painted & (down < 0)
    stop_pool[pits] = result.node_pool[owner[pits]]
    delivery = np.zeros(n, dtype=bool)
    for cell, (node, _inside) in entries.items():
        delivery[cell] = True
        stop_pool[cell] = node
    stops = painted | delivery | pits | ~land

    def arrivals(sources):
        """Seasonal water along the channel forest, and its arrival per pool
        node (column 0: the ocean)."""
        readings = getattr(hydrology, "local_seasonal_routing", None)
        if readings is None:
            moved = forest_accumulate(down, sources, stop=painted | delivery, layers=layers,
                                      branches=branches)
        else:
            moved = readings.accumulate(down, sources, stop=painted | delivery,
                                        branches=branches)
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
        if agreed and abs(total - pool.runoff_in_m3) > 1e-9 * scale:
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
    # Where each overflow runs on the forest and the pool it reaches. Where
    # the lakes never agreed, overflow simply runs on to standing water, a
    # pit or the sea, wherever that is.
    ends = painted | pits | ~land
    routed = courses
    if not agreed:
        routed = {transfer: _overflow_course(transfer, down, ends, entries, {}, splits)
                  for transfer in result.transfers}
    starts = _overflow_starts(result)
    courses = {}
    for transfer in result.transfers:
        cells, shares, end, joined, mouths = routed[transfer]
        reached = transfer.receiving if joined else int(stop_pool[end])
        if agreed and reached != transfer.receiving:
            raise ValueError("Lake overflow leaves the channel forest for other water "
                             f"(node {transfer.source} to {transfer.receiving})")
        courses[transfer] = (cells, shares, end, joined, reached, mouths)
    budgets = {}
    reach_edges = [(transfer.source, courses[transfer][4]) for transfer in result.transfers]
    for node in _topological_pools(result, reach_edges):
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
            allocation = outflow_allocation(net, weights, standing=bool(pool.cells.size))
            outflow_seasonal[node] = pool.outflow_m3 * allocation
            for transfer in out_transfers.get(node, []):
                amount = outflow_seasonal[node] * (transfer.rate_m3 / pool.outflow_m3)
                transfer_seasonal.append((transfer, amount))
                reached = courses[transfer][4]
                if reached:
                    transfer_in[reached] = transfer_in[reached] + amount
    for node in pools:
        # Where lakes never agreed, overflow can reach a lake budgeted
        # before it; every lake's inflow is all that reached it.
        budgets[node]["inflow"] = arrived[:, node] + transfer_in[node]

    # Discharge: everything on the channel forest. A lake's outflow leaves its
    # outlet entry (the first cell past its saddle), which carries it whole:
    # dry water arriving there joined the lake. Overflow runs on down the
    # forest past other lakes' entries to the water it was sent to, or to
    # where the outflow of a lake brimming at the same saddle (an equal head)
    # starts, which carries it on. So a channel only ever loses water to a
    # lake's recorded losses.
    spilled = np.zeros((seasons, n))
    for transfer, amount in transfer_seasonal:
        cells, shares, end, joined, _reached, mouths = courses[transfer]
        np.add.at(spilled, (slice(None), cells), amount[:, None] * shares[None])
        if not (joined or painted[end]):
            # A dry hollow's pit or the sea holds what arrives, as with runoff.
            spilled[:, end] += amount * (1. - sum(part for _mouth, part in mouths))
        for mouth, part in mouths:
            spilled[:, mouth] += amount * part
    moved[:, delivery] = 0.
    discharge = moved + spilled
    for node in pools:
        cells = pools[node].cells
        if cells.size:
            discharge[:, cells] = (budgets[node]["inflow"])[:, None]
    order = np.concatenate(layers) if layers else np.empty(0, dtype=np.int64)
    # Drainage area follows the rivers' own receivers, as discharge does, not
    # the dispersed split field: there a river's catchment fell downstream
    # wherever a share of it slipped sideways.
    drainage = forest_drainage(down, np.asarray(hydrology.land, dtype=bool).ravel(),
                               area_km2, result.pool_node.ravel(),
                               readings=getattr(hydrology, "local_drainage_routing", None))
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
        subtree = np.concatenate([hierarchy.cells(member) for member in pool.nodes])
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
        if saline and pool.authored_level and was_fresh is not None and was_fresh[pool.cells].sum() > 0:
            saline = False  # An imported map's lake, fresh there (world/held_lakes.py).
        if permanent:
            regime = "open" if pool.full else ("closed_saline" if saline else "closed_fresh")
        else:
            regime = "seasonal_salt_pan" if saline else "small_freshwater_lake"
        # The hierarchy's pit is the lowest (height, cell) in this pool.
        # Its native cell is an identity, not a slot in ``nodes``: unchanged
        # lakes keep it even when other pools appear, disappear or reorder.
        # Hierarchy node numbers remain private compact solver indices.
        node_id = int(node.pit)
        if permanent or not saline or pool.authored_level:
            if pool.authored_level and regime == "seasonal_salt_pan":
                regime = "closed_saline"
            lake[pool.cells] = True
            regime_id[pool.cells] = REGIME_IDS[regime]
        else:
            pan[pool.cells] = True
            regime_id[pool.cells] = SALT_PAN_REGIME_ID
        lake_id[pool.cells] = node_id
        depth[pool.cells] = pool.level_m - z[pool.cells]
        outlet = outlets.get(pool.node)
        volume_m3 = pool.volume_m3
        incoming = budget["inflow"]
        inflow = pool.inflow_m3 if agreed else float(incoming.sum())
        storage = (inflow + pool.liquid_m3 - pool.evaporation_m3
                   - pool.seepage_m3 - pool.outflow_m3 - pool.unresolved_m3)
        if pool.authored_level:
            storage += pool.author_exchange_m3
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
            inflow_m3yr=inflow,
            precipitation_m3yr=pool.liquid_m3,
            evaporation_m3yr=pool.evaporation_m3,
            seepage_m3yr=pool.seepage_m3,
            outflow_m3yr=pool.outflow_m3,
            seasonal_outflow_m3yr=tuple(float(value) for value in outflow_seasonal[pool.node]),
            storage_change_m3yr=storage,
            residence_time_years=volume_m3 / max(pool.outflow_m3, inflow, 1.),
            routing={
                "model_version": MODEL_VERSION,
                "surface_liquid_schema": 1,
                "hierarchy_node": int(pool.node),
                "direct_liquid_seasonal_m3": budget["liquid"].tolist(),
                "intercepted_seasonal_m3": incoming.tolist(),
                "displaced_runoff_seasonal_m3": budget["covered"].tolist(),
                "transfer_in_m3yr": pool.transfer_in_m3,
                **({"authored_level": True, "author_exchange_m3yr": pool.author_exchange_m3}
                   if pool.authored_level else {}),
                "level_basis": ("authored" if pool.authored_level else "saddle" if pool.full else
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
        "receiving_hierarchy_node": int(courses[transfer][4]),
        "source_lake": lake_of.get(int(transfer.source), -1),
        "receiving_lake": lake_of.get(int(courses[transfer][4]), -1),
        "to_ocean": not courses[transfer][4],
        "joins_outflow": bool(courses[transfer][3]),
        # Where overflow joined a lake at its brim, not its outflow's start.
        **({"joins_at": int(courses[transfer][2])} if courses[transfer][3] and int(courses[transfer][2])
           not in starts.get(transfer.receiving, ()) else {}),
        "rate_m3yr": float(transfer.rate_m3),
        "seasonal_m3": [float(value) for value in amount],
        "crest_end": int(transfer.crest_end),
        "cells": [int(cell) for cell in transfer.cells],
    } for transfer, amount in transfer_seasonal]
    if paved is not None:
        exposed = footprint & ~paved & ~(lake | pan).reshape(shape)
        if exposed.any():
            return None, exposed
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
    # The dispersed split field stays saved for readers that spread water
    # over the ground (overland moisture, art); it stops at standing water.
    # Discharge, lakes and rivers follow channel_receiver.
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
        if channel_ground is not None:
            hydrology.channel_inclusion_ground = channel_ground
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
                   "dry runoff on the channel forest (one actual-ground receiver per cell); "
                   "full lakes release along native spill paths"),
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
                        "unresolved": result.unresolved_m3,
                        **({"author_exchange": math.fsum(pool.author_exchange_m3 for pool in result.pools)}
                           if any(pool.authored_level for pool in result.pools) else {})},
        "sea_boundary": {
            "flooded_coastal_land_cells": int(flooded.sum()),
            "seabed_above_sea_cells": int(raised.sum()),
            "flooded_land_runoff_m3yr": float((np.asarray(hydrology.runoff_annual_mm, dtype=float)
                                               * np.asarray(g.cell_area_km2, dtype=float) * 1000.)[flooded].sum()),
            "scope": "Below-datum land joined to the sea through below-datum land is treated as sea for water; "
                     "its runoff goes straight to the sea. Seabed above datum is held at the sea surface."},
        "channel_overrides": overrides, "channel_override_conflicts": conflicts,
        "channel_routing": {
            "solves": solves, "agreed": bool(agreed),
            "storage_change_lakes": ([] if agreed else
                                     [int(item.id) for item in nodes if abs(item.storage_change_m3yr) > 1.]),
            "scope": ("Lakes solved on the channel forest the rivers follow, repeated until the "
                      "water reaching each lake is the water its level was solved for; where lakes "
                      "at one level keep trading a saddle, the last solve stands and the difference "
                      "is the lake's recorded storage change.")},
        "outlet_entries": [{"cell": int(cell), "hierarchy_node": int(node), "lake": lake_of.get(int(node), -1)}
                           for cell, (node, _inside) in sorted(entries.items())],
        "distributary_splits": [{"cell": int(cell), "arm": int(arm), "share": float(share)}
                                for cell, (arm, share) in sorted(splits.items())],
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
                      'Rivers follow the natural ground around paving; local drain water can spill onto its bank. '
                      'Existing glacier melt is a prescribed flux, not a finite glacier-stock balance. '
                      'Drain capacity and overflow are reported (built_ground in the graph), not routed; '
                      'seasonal load is not a storm flood forecast.'),
        }
    return result, None
