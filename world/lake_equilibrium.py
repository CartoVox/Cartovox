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

Full pools that brim at one level and touch across land lying exactly at
that level are one water body (one surface, one budget, one way out), not
separate lakes trading water at an equal head; see
docs/scientific-evidence/lake-bodies-2026-11-06/.

Limits: annual totals; no lake ice/energy, returned seepage, backwater or
travel time. Seasonal outflow timing is the caller's stated approximation.
See docs/scientific-evidence/world-trust-closed-basin-routing-2026-10-10/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np

MODEL_VERSION = 1
CLOSURE_TOLERANCE = 1e-9
LEVEL_BODY_POURS = 2  # pours with level bodies' ways out fixed before standing down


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
    # Every hierarchy node this water body spans: full lakes brimming at one
    # level that touch through ground at that level are one surface
    # (``solve_equilibrium``). Empty: ``node`` alone.
    members: tuple[int, ...] = ()
    authored_level: bool = False
    author_exchange_m3: float = 0.

    @property
    def nodes(self) -> tuple[int, ...]:
        return self.members or (self.node,)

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
    # Level bodies' ways out, by lake: (lake it leaves from, path, end).
    exits: dict = field(default_factory=dict)
    # Hollows level bodies fill before their water leaves (``solve_equilibrium``).
    fills: frozenset = frozenset()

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


def _own_groups(hierarchy, z, demand, readings=None, undried=None, dry=None):
    """Per node: own-cell height groups (ascending) with summed demand.

    ``undried`` is the earlier reading (``solve_equilibrium``'s memo) with no
    ground kept ``dry``: only hollows holding such ground are read again.
    """
    owner = hierarchy.owner.ravel()
    cells = np.flatnonzero(owner > 0)
    if readings is not None:
        return _local_own_groups(owner, cells, z, demand, readings)
    groups = {}
    if undried is not None:
        changed = np.zeros(len(hierarchy.nodes) + 1, dtype=bool)
        changed[owner[dry]] = True
        cells = cells[changed[owner[cells]]]
        groups = {node_id: own for node_id, own in undried[0].items() if not changed[node_id]}
    order = cells[np.lexsort((z[cells], owner[cells]))]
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


def _local_own_groups(owner, cells, z, demand, readings):
    """Height/demand readings of unchanged hollows across outlet passes.

    Node numbers can change after a cut. A reading is identified by its
    native cells and their exact heights/demands, never by a numbered lake.
    Parent capacity, routing, transfers and merged bodies are solved anew.
    """
    import hashlib
    order = cells[np.argsort(owner[cells], kind="stable")]
    groups = {}
    if not order.size:
        return groups
    breaks = np.flatnonzero(np.diff(owner[order])) + 1
    for start, stop in zip(np.r_[0, breaks], np.r_[breaks, order.size]):
        own = order[start:stop]
        heights = z[own]
        rates = demand[own]
        digest = hashlib.sha256(own.astype(np.int64, copy=False).tobytes())
        digest.update(np.asarray(heights, dtype=float).tobytes())
        digest.update(np.asarray(rates, dtype=float).tobytes())
        key = (own.size, digest.digest())
        held = readings.get(key)
        if held is None:
            # Stable height ordering keeps equal-height cells in native
            # order, including the summation order of the original lexsort.
            ranked = np.argsort(heights, kind="stable")
            ids, levels = own[ranked], heights[ranked]
            cuts = np.flatnonzero(np.diff(levels) != 0) + 1
            held = [(float(levels[a]), math.fsum(demand[ids[a:b]].tolist()), ids[a:b])
                    for a, b in zip(np.r_[0, cuts], np.r_[cuts, ids.size])]
            readings.put(key, held)
        groups[int(owner[own[0]])] = held
    return groups


class _BodyStuck(ValueError):
    """A lake of a level body found no way on: that body's way out is given up."""

    def __init__(self, exit_lake):
        super().__init__('A level body has no reachable unvisited spill destination')
        self.exit = exit_lake


def _body_exits(geometry, bodies, spill_targets, land, owner, held):
    """Each level body's one way out, by lake: lake -> (exit lake, path, end).

    A way out one of its lakes ``held`` (in node order) whose lake is still
    in the body and whose path still leads out of it; else the first spill
    path, lakes in node order and paths in their own order, whose end (where
    the given routing takes it, else its own) lies outside the body, one
    crossing none of the body's other lakes first. Bodies with none are
    left out.
    """
    nodes = geometry.hierarchy.nodes

    def within(cell, inside):
        node = int(owner[cell]) if land[cell] else 0
        while node > 0 and node not in inside:
            node = nodes[node - 1].parent
        return node in inside

    exits = {}
    for group in sorted(bodies):
        inside = set(group)
        kept = sorted((member, held[member]) for member in group
                      if member in held and held[member][0] in inside)
        for _member, way in kept:
            # The way out a body held, while it still leads out of the body.
            target = int((spill_targets or {}).get(way[1].cells, way[1].terminal))
            if not within(target, inside):
                exits.update((node_id, way) for node_id in group)
                break
        if group[0] in exits:
            continue
        found = []
        for given in ((spill_targets, None) if spill_targets else (None,)):
            for node_id in group:
                for path in geometry.spill_routes(node_id):
                    target = int((given or {}).get(path.cells, path.terminal))
                    if not within(target, inside):
                        # A path that crosses another of the body's lakes on
                        # its way out leaves from that lake, not this one.
                        crosses = any(within(cell, inside) for cell in path.cells[1:])
                        found.append((crosses, len(found), (node_id, path, target)))
        if found:
            exit_ = min(found)[-1]
            for node_id in group:
                exits[node_id] = exit_
    return exits


def _level_ground(geometry, node_id, dry, stretch_of):
    """The stretches of land at a node's spill level beside its cells.

    A stretch is connected land lying exactly at that level (not authored
    dry); ``stretch_of`` maps each cell of a stretch found so far to the
    stretch's id, so each is walked once.
    """
    hierarchy = geometry.hierarchy
    level = hierarchy.nodes[node_id - 1].spill_m
    z = geometry.elevation.ravel()
    land = geometry.land.ravel()
    adjacent = geometry.adjacent
    beside = np.unique(adjacent[:, hierarchy.cells(node_id)].ravel())
    beside = beside[(z[beside] == level) & land[beside] & ~dry[beside]]
    found = set()
    for start in beside.tolist():
        if start not in stretch_of:
            stretch_of[start] = start
            pending = [start]
            for cell in pending:
                for other in adjacent[:, cell].tolist():
                    if (other not in stretch_of and z[other] == level and land[other]
                            and not dry[other]):
                        stretch_of[other] = start
                        pending.append(other)
        found.add(stretch_of[start])
    return frozenset(found)


def _level_bodies(pools, ground):
    """Groups (ascending, two or more) of full pools that touch at one level.

    ``ground`` gives a pool's stretches of land at its level
    (``_level_ground``). Pools whose wet cells border one stretch share one
    surface there; a stretch lies at one height, so they brim at one level.
    """
    union = {node_id: node_id for node_id in pools}

    def find(node_id):
        while union[node_id] != node_id:
            union[node_id] = union[union[node_id]]
            node_id = union[node_id]
        return node_id

    first: dict[int, int] = {}  # stretch -> first pool found beside it
    for node_id in pools:
        for stretch in ground(node_id):
            if stretch in first:
                union[find(first[stretch])] = find(node_id)
            else:
                first[stretch] = node_id
    joined: dict[int, list] = {}
    for node_id in pools:
        joined.setdefault(find(node_id), []).append(node_id)
    return [tuple(sorted(group)) for group in joined.values() if len(group) > 1]


def _direct_runoff(geometry, runoff, receiver, routing_readings):
    """(what runs off into each leaf hollow, what runs straight to the sea)."""
    owner = geometry.hierarchy.owner.ravel()
    sinks = geometry._sinks
    if receiver is None:
        accumulated = geometry.split_flow.accumulate(
            runoff.reshape(geometry.elevation.shape)[None])[0].ravel()
    else:
        from .surface_flow import forest_accumulate
        receiver = np.asarray(receiver, dtype=np.int64).ravel()
        native = np.zeros(owner.size, dtype=bool)
        native[sinks] = True
        if receiver.shape != owner.shape or (~native & (receiver < 0)).any():
            raise ValueError('Equilibrium routing may only end at native sinks')
        accumulated = (forest_accumulate(receiver, runoff) if routing_readings is None
                       else routing_readings.accumulate(receiver, runoff))
        sinks = np.flatnonzero(receiver < 0)
    direct = np.bincount(owner[sinks], weights=accumulated[sinks],
                         minlength=len(geometry.hierarchy.nodes) + 1)
    # Ocean cells are native sinks owned by node 0.
    ocean_runoff = float(direct[0])
    direct[0] = 0.
    return direct, ocean_runoff


def solve_equilibrium(geometry, forcing: AnnualForcing, *,
                      pass_through=(), receiver=None, spill_targets=None,
                      memo=None, prefer=(), level_targets=False, exits=None,
                      fills=(), fill_beside=False, group_readings=None,
                      routing_readings=None, held_levels=None, rounds=None) -> LakeEquilibrium:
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
    neither routing nor spill targets, so they are worked out once. A pool
    that takes in and lets out exactly what it did in an earlier solve, over
    the same dry ground, is that solve's pool.

    ``rounds`` is a dict a caller keeps while it re-solves one geometry,
    forcing and ``receiver`` with other hollows passed through: what runs off
    into each hollow is the same every time.

    ``group_readings`` may span successive geometries/forcings within a
    local rebuild. It retains only each hollow's own-cell height/demand
    groups by exact native cells and values; all hierarchy capacities and
    spill decisions are computed for the current solve.

    ``routing_readings`` may retain a previous channel accumulation. Changed
    sources and edges rebuild their old and new downstream closure, including
    incoming tributaries. Leaf ownership and pool budgets remain current.

    ``prefer`` holds (source, receiving) pools of an earlier solve that
    brimmed at one saddle; where both ways are possible, overflow between
    them takes that direction.

    With ``level_targets``, overflow whose given target is a full pool
    brimming at the same saddle (an equal head) goes there too, instead of on
    to a lower side: the forest carries it into that pool's water, and the
    pool's outflow carries it on. ``settle`` asks for it only where lakes
    and channels have not agreed without it.

    ``exits`` is an earlier solve's ``LakeEquilibrium.exits``: level bodies
    that still hold the lake they left from leave the same way.

    With ``fill_beside``, a level body's water fills the hollows still
    filling beside its level ground before any of it leaves (``passed_by``),
    so a hollow fed only by the body's overflow fills and joins it. ``fills``
    is an earlier solve's ``LakeEquilibrium.fills``: the hollows found so,
    which are filled first again. ``settle`` asks for it only where lakes and
    channels have not agreed without it.

    ``held_levels`` maps a basin to its authored head and whether surplus can
    leave over its outer sill. Signed water exchange accounts for makeup or
    withdrawal needed to hold a lake at that elevation.
    """
    rounds = {} if rounds is None else rounds
    if 'forcing' not in rounds:
        checked = _check_forcing(geometry, forcing)
        _runoff, rain, vapour, seeping = checked
        rounds['forcing'] = (*checked, (vapour + seeping - rain) * geometry.areas)
    runoff, liquid, evaporation, seepage, loss_rate = rounds['forcing']
    hierarchy = geometry.hierarchy
    nodes = hierarchy.nodes
    count = len(nodes)
    z = geometry.elevation.ravel()
    area = geometry.areas
    land = geometry.land.ravel()
    owner = hierarchy.owner.ravel()
    dry = np.zeros(z.size, dtype=bool)
    authored = sorted({int(node_id) for node_id in pass_through})
    for node_id in authored:
        if not 1 <= node_id <= count:
            raise ValueError('Pass-through hollows must be hierarchy nodes')
        dry[hierarchy.cells(node_id)] = True
    # A held pool starts with its lower bowls connected. Their demand is
    # accounted for together when the held pool's annual budget is closed.
    held = {}
    submerged = []
    for node_id, setting in (held_levels or {}).items():
        if dry[hierarchy.cells(node_id)].any():
            continue
        held[node_id] = setting
        pending = list(nodes[node_id - 1].children)
        while pending:
            child = pending.pop()
            submerged.append(child)
            pending.extend(nodes[child - 1].children)

    # Every drop's terminal: both split branches, as the finite model routes
    # dry runoff, or the one receiver given. Water draining straight to the
    # ocean never meets a pool.
    if 'direct' not in rounds:
        rounds['direct'] = _direct_runoff(geometry, runoff, receiver, routing_readings)
    direct, ocean_runoff = rounds['direct']

    key = tuple(authored)
    known = memo.get(key) if memo is not None else None
    if known is None:
        demand = np.where(dry, 0., loss_rate + runoff)
        groups = _own_groups(hierarchy, z, demand, group_readings,
                             memo.get(()) if memo is not None else None, dry)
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
        # The last entry holds the level ground found beside each node
        # (``_level_ground``), filled in as it is asked for.
        known = (groups, capacity, need, math.fsum(runoff.tolist()), ({}, {}))
        if memo is not None:
            memo[key] = known
    groups, capacity, need, total, stretches = known

    def ground(node_id):
        """Stretches of land at this node's level beside it (``_level_ground``)."""
        found, stretch_of = stretches
        if node_id not in found:
            found[node_id] = _level_ground(geometry, node_id, dry, stretch_of)
        return found[node_id]

    levels_of: dict = {}

    def by_level():
        """Hierarchy nodes by spill level, worked out when first asked."""
        if not levels_of:
            for node in nodes:
                if node.spill_m is not None:
                    levels_of.setdefault(float(node.spill_m), []).append(node.id)
        return levels_of

    def active_in(node_id, full):
        """The pool a node's water stands in: its highest ancestor whose
        children are all full."""
        while nodes[node_id - 1].parent > 0:
            parent = nodes[node_id - 1].parent
            if not all(full[child] for child in nodes[parent - 1].children):
                break
            node_id = parent
        return node_id

    def hollows_beside(lakes, full, visited=()):
        """Hollows still filling that full ``lakes`` at one level, or full
        lakes joined to them across ground at that level, have spill paths
        into: (lake, path, hollow, target cell), lakes and paths in order,
        and the stretches of that ground."""
        level = nodes[lakes[0] - 1].spill_m
        same = [node_id for node_id in by_level().get(level, ())
                if node_id not in lakes and full[node_id] and active_in(node_id, full) == node_id
                and not dry[hierarchy.cells(node_id)].any()]
        body, shared = list(lakes), set()
        for node_id in lakes:
            shared |= ground(node_id)
        grown = bool(shared)
        while grown:
            grown = False
            for node_id in same:
                if node_id not in body and shared & ground(node_id):
                    body.append(node_id)
                    shared |= ground(node_id)
                    grown = True
        found = []
        if not shared:
            return found, shared
        order = list(lakes) + sorted(body[len(lakes):])
        for given in ((spill_targets, None) if spill_targets else (None,)):
            for member in order:
                for path in geometry.spill_routes(member):
                    target = int((given or {}).get(path.cells, path.terminal))
                    if not land[target]:
                        continue
                    hollow = active_in(int(owner[target]), full)
                    if not full[hollow] and hollow not in visited:
                        found.append((member, path, hollow, target))
        return found, shared

    def flood(designate=None):
        """Pour every catchment from dry; ``designate`` maps a lake of a
        level body to (the lake it leaves from, that lake's way out)."""
        received = np.zeros(count + 1)
        full = np.zeros(count + 1, dtype=bool)
        full[submerged] = True
        events = []
        ocean_spill = 0.
        designate = {} if designate is None else designate
        beside = {}  # (lake a body leaves from, stretch) -> the body's lakes beside it
        for member, way in designate.items():
            for stretch in ground(member):
                beside.setdefault((way[0], stretch), []).append(member)

        def joined(start, goal):
            """Whether ``start`` touches ``goal`` across its body's level
            ground, through lakes of the body already full."""
            way = designate[start][0]
            seen, pending = {start}, [start]
            while pending:
                for stretch in ground(pending.pop()):
                    for other in beside.get((way, stretch), ()):
                        if other == goal:
                            return True
                        if other not in seen and full[other]:
                            seen.add(other)
                            pending.append(other)
            return False

        def active_pool(node_id):
            return active_in(node_id, full)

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
        wanted = set(prefer)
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
                if (node_id, current) in wanted:
                    return node_id
                node_id = nodes[node_id - 1].parent
            return 0

        def fill_first(current, visited):
            """A hollow of ``fills`` beside the level ground ``current``
            brims at: (lake, path, hollow, target cell), or None."""
            if not fills:
                return None
            for found in hollows_beside((current,), full, visited)[0]:
                if found[2] in fills:
                    return found
            return None

        def pour(current, volume, visited, resumed=False):
            nonlocal ocean_spill
            while volume > 0:
                current = active_pool(current)
                if not full[current]:
                    setting = held.get(current)
                    if setting is not None and not setting[1]:
                        accept(current, volume)
                        break
                    room = ((need[current] if setting is None else max(capacity[current], 0.))
                            - received[current])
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
                # A lake of a known level body overflows by the body's one way
                # out (``_body_exits``): the others pour onto the lake it leaves
                # from across the ground they share at their level.
                plan = designate.get(current)
                if (plan is not None and plan[0] != current and plan[0] not in visited
                        and all(full[child] for child in nodes[plan[0] - 1].children)
                        and joined(current, plan[0])):
                    events.append((current, None, volume, plan[0], None))
                    current = plan[0]
                    continue
                if plan is not None and plan[0] != current and not resumed:
                    # Not yet joined to the lake it leaves from: it waits
                    # until every catchment has been poured.
                    waiting.append((current, volume, visited))
                    return
                filling = (fill_first(current, visited)
                           if plan is not None and (plan[0] == current or resumed) else None)
                if filling is not None:
                    # A lower hollow beside the body's level ground fills
                    # before the body lets any water out (``passed_by``).
                    member, path, hollow, target = filling
                    if member != current:
                        events.append((current, None, volume, member, None))
                        visited.add(member)
                    events.append((member, path, volume, hollow, target))
                    current = hollow
                    continue
                # The given routing's ends first; where they lead nowhere new,
                # the paths' own ends.
                for given in ((spill_targets, None) if spill_targets else (None,)):
                    routes = geometry.spill_routes(current)
                    if plan is not None and plan[0] == current:
                        routes = (plan[1],) + tuple(route for route in routes if route is not plan[1])
                    for path in routes:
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
                        elif wanted and not full[target_pool] and target_pool not in visited:
                            source = held_back(target_pool, current)
                            if source and not resumed:
                                waiting.append((current, volume, visited))
                                passing.add((source, current))
                                return
                            wanted.discard((source, current))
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
                if (destination is None and plan is not None and plan[0] != current
                        and plan[0] not in visited and all(full[child] for child in nodes[plan[0] - 1].children)):
                    # Every other way is closed: across the level ground to
                    # the lake its body leaves from, which must then hold it.
                    events.append((current, None, volume, plan[0], None))
                    destination = plan[0]
                if destination is None and plan is not None:
                    raise _BodyStuck(plan[0])
                if destination is None:
                    raise ValueError('A full pool has no reachable unvisited spill destination')
                current = destination

        for leaf in np.flatnonzero(direct):
            pour(int(leaf), float(direct[leaf]), set())
        for current, volume, visited in waiting:
            pour(current, volume, visited, resumed=True)
        return received, full, events, ocean_spill

    def final_pools(full):
        """Active pools, each with the nodes of its level body."""
        # The highest active node on every root-to-leaf path.
        active = []
        pending = [node.id for node in nodes if node.parent <= 0]
        while pending:
            node_id = pending.pop()
            node = nodes[node_id - 1]
            if node.children and not all(full[child] for child in node.children):
                pending.extend(node.children)
                continue
            active.append(node_id)
        # Full pools brimming at one level whose surfaces touch through ground
        # at that level (a shared junction's plateau, or level ground one lake's
        # saddle crosses beside another) are one water surface: one body whose
        # outflow is all that leaves the group. Kept apart, the water passed
        # between them depended on which filled first, and the channels across
        # the shared ground followed whichever let the water out, so lakes and
        # channels could trade it round for ever. Authored-dry ground holds no
        # surface, so a pool with any keeps to itself.
        members = {node_id: (node_id,) for node_id in active}
        levels: dict[float, list] = {}
        for node_id in active:
            if full[node_id]:
                levels.setdefault(float(nodes[node_id - 1].spill_m), []).append(node_id)
        candidates = [node_id for same in levels.values() if len(same) > 1 for node_id in same
                      if not dry[hierarchy.cells(node_id)].any()]
        for group in _level_bodies(candidates, ground):
            for node_id in group:
                del members[node_id]
            members[group[0]] = group
        return members

    def pool_map(members):
        """The final pool of every hierarchy node."""
        pool_of = np.zeros(count + 1, dtype=np.int64)
        for head, group in members.items():
            stack = list(group)
            while stack:
                current = stack.pop()
                pool_of[current] = head
                stack.extend(nodes[current - 1].children)
        return pool_of

    def designed(plan):
        """Pour with ``plan``; a body whose lakes did not all end in one pool
        (the lake it was to leave from filled into a larger hollow, or never
        filled) or whose water found no way on gives up its way out and the
        rest are poured again. Returns the pour, its pools' members and the
        plan that held, or None."""
        while plan:
            try:
                trial = flood(plan)
            except _BodyStuck as stuck:
                plan = {member: way for member, way in plan.items() if way[0] != stuck.exit}
                continue
            except ValueError:
                return None
            trial_members = final_pools(trial[1])
            head = pool_map(trial_members)
            failed = {plan[source][0] for source, path, _rate, receiving, _target in trial[2]
                      if path is None and head[source] != head[receiving]}
            if failed:
                plan = {member: way for member, way in plan.items() if way[0] not in failed}
                continue
            more = passed_by(trial, trial_members, head) - fills if fill_beside else ()
            if not more:
                return trial, trial_members, plan
            fills.update(more)
        return None

    def passed_by(trial, members, head):
        """Hollows a level body's outflow passed by, still filling beside its
        level ground.

        Water on a body's level ground runs down into a lower hollow beside
        it before any leaves at that level. Poured the other way, a hollow
        fed only by the body's overflow never filled to join the body, and
        the channels drawn over the two states sent the water so that each
        solve made the other (stepped-lake-fill-order-2026-11-11).
        """
        full, events = trial[1], trial[2]
        leaving = sorted({int(head[source]) for source, path, _rate, receiving, _target in events
                          if path is not None and (receiving == 0 or head[receiving] != head[source])})
        found = set()
        for body in leaving:
            group = members.get(body, ())
            if len(group) < 2:
                continue
            level = nodes[group[0] - 1].spill_m
            reached, shared = hollows_beside(group, full)
            for _lake, _path, hollow, _target in reached:
                # Filled, the hollow (or the parent it completes) brims at the
                # body's level beside its ground, so it joins the body.
                top = hollow
                while nodes[top - 1].spill_m == level and not shared & ground(top):
                    parent = nodes[top - 1].parent
                    if parent <= 0 or not all(full[child] for child in nodes[parent - 1].children
                                              if child != top):
                        break
                    top = parent
                if nodes[top - 1].spill_m != level or not shared & ground(top):
                    continue
                found.add(hollow)
        return found

    # Which lake of a level body lets its water out is set by which filled
    # first, so by the order the catchments' water arrives, and that follows
    # the routing the lakes are solved on: lakes and channels traded the way
    # out between solves. Poured again with each body leaving by one way out,
    # the outflow is the same whatever fills first. A body keeps the way out
    # it was given in the solve before (``exits``) while the lake it leaves
    # from is still one of its lakes; a new body takes the first of its
    # lakes' paths out (``_body_exits``).
    fills = set(fills)  # hollows a body fills before its water leaves (``passed_by``)
    standing: dict = {}  # the plan the standing pour was made with
    remembered = dict(exits or {})  # every way out a body has held
    poured = designed(dict(exits)) if exits else None
    if poured is None:
        first = flood()
        members = final_pools(first[1])
    else:
        first, members, standing = poured
    received, full, events, ocean_spill = first
    for _attempt in range(LEVEL_BODY_POURS):
        # A lake keeps the way out it has held even where its body did not
        # form in the last pour: it overflows that way whenever it is joined
        # to that lake again (``flood``), so a body's lakes do not trade it.
        plan = dict(remembered)
        bodies = {group for group in members.values() if len(group) > 1}
        plan.update(_body_exits(geometry, bodies, spill_targets, land, owner, remembered))
        if plan == standing:
            break
        poured = designed(plan)
        if poured is None:
            break
        (received, full, events, ocean_spill), members, standing = poured
        remembered.update(standing)
    pool_of = pool_map(members)
    active = list(members)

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
    author_exchange = []
    solved = {} if memo is None else memo.setdefault('pools', {})
    for node_id in sorted(active):
        node = nodes[node_id - 1]
        group = members[node_id]
        subtree = (hierarchy.cells(node_id) if len(group) == 1 else
                   np.concatenate([hierarchy.cells(member) for member in group]))
        delivered = math.fsum(float(received[member]) for member in group)
        held_level = next((held[member][0] for member in group if member in held), None)
        incoming = transfer_in.get(node_id, 0.)
        outflow = transfer_out.get(node_id, 0.)
        # Everything the pool below is worked out from, besides the ground
        # and forcing the memo stands for.
        reading = (group, delivered, bool(full[node_id]), held_level, incoming, outflow,
                   np.packbits(dry[subtree]).tobytes())
        earlier = solved.get(node_id)
        if earlier is not None and earlier[0] == reading:
            _reading, pool, wet, shoreline, used, unresolved, exchange = earlier
            if wet.size:
                depth[wet] = pool.level_m - z[wet]
                pool_node[wet] = node_id
                wet_fraction[wet] = 1.
            if shoreline.size:
                wet_fraction[shoreline] = pool.shoreline_fraction
            pools.append(pool)
            consumed.append(used)
            unresolved_total.append(unresolved)
            if held_level is not None:
                author_exchange.append(exchange)
            continue
        shoreline = np.empty(0, dtype=np.int64)
        fraction = 0.
        unresolved = 0.
        if full[node_id]:
            level = float(node.spill_m)
            used = math.fsum(float(capacity[member]) for member in group)
        elif held_level is not None:
            level = held_level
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
        exchange = 0.
        if held_level is not None and not full[node_id]:
            used = evap + seep - rain + covered
            exchange = used - delivered
        inflow_total = delivered + outflow if full[node_id] else delivered
        # Water entering the subtree from its own terminals versus other pools.
        runoff_in = inflow_total - incoming - covered
        pool = Pool(
            node=node_id, level_m=level, full=bool(full[node_id]),
            cells=np.sort(wet), shoreline_cells=np.sort(shoreline),
            shoreline_fraction=float(fraction), wet_area_m2=wet_area,
            volume_m3=math.fsum((area[wet] * (level - z[wet])).tolist()),
            runoff_in_m3=runoff_in, transfer_in_m3=incoming, liquid_m3=rain,
            evaporation_m3=evap, seepage_m3=seep, outflow_m3=outflow,
            unresolved_m3=unresolved, pass_through=bool(dry[subtree].all()),
            members=group if len(group) > 1 else (), authored_level=held_level is not None,
            author_exchange_m3=exchange)
        residual = (pool.inflow_m3 + pool.liquid_m3 + exchange - pool.evaporation_m3
                    - pool.seepage_m3 - pool.outflow_m3 - pool.unresolved_m3)
        scale = max(pool.inflow_m3 + pool.liquid_m3, pool.evaporation_m3 + pool.seepage_m3, 1.)
        if abs(residual) > CLOSURE_TOLERANCE * scale:
            raise ValueError(f'Equilibrium pool {node_id} does not close its annual budget')
        if outflow and not pool.full:
            raise ValueError('Only full pools may spill')
        solved[node_id] = (reading, pool, wet, shoreline, used, unresolved, exchange)
        pools.append(pool)
        consumed.append(used)
        unresolved_total.append(unresolved)
        if held_level is not None:
            author_exchange.append(exchange)
    consumed_total = math.fsum(consumed)
    unresolved_sum = math.fsum(unresolved_total)
    exchange_total = math.fsum(author_exchange)
    closure = (total + exchange_total - ocean_runoff - ocean_spill
               - consumed_total - unresolved_sum)
    if abs(closure) > CLOSURE_TOLERANCE * max(total, abs(exchange_total), 1.):
        raise ValueError('Equilibrium does not conserve the delivered annual runoff')
    shape = geometry.elevation.shape
    for array in (depth, pool_node, wet_fraction, pool_of):
        array.setflags(write=False)
    return LakeEquilibrium(
        tuple(pools), tuple(transfers), depth.reshape(shape), pool_node.reshape(shape),
        wet_fraction.reshape(shape), total, ocean_runoff, ocean_spill,
        consumed_total, unresolved_sum, pool_of, exits=remembered,
        fills=frozenset(fills))
