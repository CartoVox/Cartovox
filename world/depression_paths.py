"""Actual cell paths for overflow from full reference depression pools.

The spill head applies through the crest, including the source cell submerged
in the full pool. Subsequent cells follow native descending/flat drainage to
the receiving pit; that tail may enter an existing lake. A channel consumer
must stop its dry river geometry at the receiving water surface, not draw the
entire pit path as a dry river. Travel time and hydraulic backwater are absent.
These are finite-volume transfers, not flow rates or dry uphill river edges.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SpillPath:
    source_pool: int
    terminal: int
    head_m: float
    cells: tuple[int, ...]
    crest_end: int


@dataclass(frozen=True)
class SpillChannel:
    """Channel geometry at one receiving-water state, not interval discharge.

    Source cells cross the full source pool and crest. Dry cells begin at the
    crest and stop before receiving water; inlet_fraction interpolates ground
    along inlet_edge (0=last dry centre, 1=first wet centre). This is sampled
    terrain interpolation, not a subgrid shoreline survey.
    """
    source_cells: tuple[int, ...]
    dry_cells: tuple[int, ...]
    receiver_kind: str
    receiving_pool: int | None
    receiving_head_m: float | None
    inlet_edge: tuple[int, int] | None
    inlet_fraction: float | None


@dataclass(frozen=True)
class SpillTransfer:
    path: SpillPath
    volume_m3: float
    source_storage_m3: float
    channel_at_start: SpillChannel | None = None


def _saddle_contacts(node, junction, land, z, adjacent):
    """Walk the equal-height saddle to each receiving side."""
    contacts = [(inside, plateau) for other, inside, plateau in junction.contacts
                if other != node.id]
    wanted = {plateau for _, plateau in contacts}
    distance = {node.spill_to: 0}; predecessor = {}; queue = [node.spill_to]
    for cell in queue:
        if wanted <= distance.keys():
            break
        for other in adjacent[:, cell]:
            other = int(other)
            if other not in distance and land[other] and z[other] == junction.level_m:
                distance[other] = distance[cell]+1
                predecessor[other] = cell; queue.append(other)
    if not wanted <= distance.keys():
        raise ValueError('Spill contacts must share a connected saddle plateau')
    for inside, plateau in sorted(contacts, key=lambda edge: (distance[edge[1]], edge)):
        crest = [plateau]
        while crest[-1] != node.spill_to:
            crest.append(predecessor[crest[-1]])
        yield tuple(reversed(crest)), inside


def _plateau_contacts(geometry, node, junction):
    """Walk the equal-height saddle to each distinct lower basin it borders.

    ``junction.contacts`` keeps only one edge per union-find component at the
    height sweep's merge, which discards contacts to other child hollows of an
    already-merged parent pool or external drainage. Scanning every lower edge
    off the connected saddle plateau up to the recorded contacts' reach lets
    overflow drop into the child hollow it actually reaches and descends into.
    """
    hierarchy = geometry.hierarchy
    nodes = hierarchy.nodes
    owner = hierarchy.owner.ravel()
    land = geometry.land.ravel()
    z = geometry.elevation.ravel()
    heads = geometry.surface_heads.ravel()
    adjacent = geometry.adjacent
    receiver = geometry.flow.receiver.ravel()
    terminal = geometry.terminal
    level = junction.level_m
    node_id = node.id

    def in_node(cell):
        cur = int(owner[cell])
        while cur > 0 and cur != node_id:
            cur = nodes[cur - 1].parent
        return cur == node_id

    recorded = [(inside, plateau) for other, inside, plateau in junction.contacts
                if other != node_id]
    wanted = {plateau for _, plateau in recorded}
    distance = {node.spill_to: 0}
    predecessor = {}
    queue = [node.spill_to]
    max_dist = None
    best = {}

    for cell in queue:
        dist = distance[cell]
        if max_dist is None and wanted <= distance.keys():
            max_dist = max(distance[p] for p in wanted)
        if max_dist is not None and dist > max_dist:
            break
        recv = int(receiver[cell])
        for other in adjacent[:, cell]:
            other = int(other)
            if land[other] and z[other] == level:
                if other not in distance and (max_dist is None or dist < max_dist):
                    distance[other] = dist + 1
                    predecessor[other] = cell
                    queue.append(other)
            elif (not land[other] and heads[other] <= level) or (
                    land[other] and z[other] < level and not in_node(other)):
                term = int(terminal[other])
                if land[term] and in_node(term):
                    continue
                dest = int(owner[term]) if land[term] else 0
                rank = (dist, 0 if recv == other else 1, other, cell)
                prev = best.get(dest)
                if prev is None or rank < prev[0]:
                    best[dest] = (rank, other, cell)

    if not wanted <= distance.keys():
        raise ValueError('Spill contacts must share a connected saddle plateau')
    for _rank, inside, plateau in sorted(best.values(), key=lambda item: item[0]):
        crest = [plateau]
        while crest[-1] != node.spill_to:
            crest.append(predecessor[crest[-1]])
        yield tuple(reversed(crest)), inside


def spill_paths(geometry, node_id):
    """Nearest contacts across a connected saddle, then actual native drainage."""
    hierarchy = geometry.hierarchy
    if not 1 <= node_id <= len(hierarchy.nodes):
        raise ValueError('Unknown spill source pool')
    node = hierarchy.nodes[node_id-1]
    if node.spill_m is None or node.junction < 0:
        raise ValueError('A terminal pool has no surface spill path')
    junction = hierarchy.junctions[node.junction]
    z = geometry.elevation.ravel()
    routes = []
    receiver = geometry.flow.receiver.ravel()
    lines = getattr(geometry, 'channel_inclusion', None)
    if lines is not None:
        # A line the author says carries a river, running down out of this
        # pool from its saddle, is the way its overflow leaves: offered
        # first. Its next cell lies below the saddle outside this pool, so
        # its descent ends in another pool or the sea (world/river_inclusion.py).
        step = int(lines.target[node.spill_to])
        if (step >= 0 and z[step] < junction.level_m
                and not np.any(hierarchy.cells(node_id) == step)):
            cells = [node.spill_from, node.spill_to, step]
            while receiver[cells[-1]] >= 0:
                cells.append(int(receiver[cells[-1]]))
            routes.append(SpillPath(node_id, cells[-1], float(node.spill_m), tuple(cells), 1))
    outfalls = getattr(geometry, "outfall_crests", {})
    if node_id in outfalls:
        saddles = outfalls[node_id]
    else:
        saddles = [((node.spill_from, *crest, inside), len(crest))
                   for crest, inside in _plateau_contacts(geometry, node, junction)]
    for saddle, crest_end in saddles:
        cells = list(saddle)
        while receiver[cells[-1]] >= 0:
            cells.append(int(receiver[cells[-1]]))
        routes.append(SpillPath(node_id, cells[-1], float(node.spill_m), tuple(cells), crest_end))
    return tuple(routes)


def _validate_spill_path(geometry, transfer):
    """Independently check edge geometry, surface heads and the claimed full pool.

    This is a local transfer check, not independent replay of a seasonal world
    budget. It does not call the path builder or trust its cached destinations.
    """
    path = transfer.path; hierarchy = geometry.hierarchy
    if not 1 <= path.source_pool <= len(hierarchy.nodes):
        raise ValueError('Unknown spill source pool')
    node = hierarchy.nodes[path.source_pool-1]
    if (node.spill_m is None or not np.isfinite(path.head_m)
            or path.head_m != node.spill_m):
        raise ValueError('Spill head must equal the source pool saddle')
    if (not np.isfinite(transfer.volume_m3) or transfer.volume_m3 <= 0
            or not np.isfinite(transfer.source_storage_m3)
            or not np.isclose(transfer.source_storage_m3, node.capacity_m3, rtol=1e-12, atol=1e-8)):
        raise ValueError('Spill requires positive finite water and a full source pool')
    cells = np.asarray(path.cells)
    # At a storm outfall the bank can itself be a natural pit. The
    # recorded crest then ends exactly at the receiving cell.
    outfall = (path.cells, path.crest_end) in getattr(
        geometry, "outfall_crests", {}).get(node.id, ())
    if (cells.ndim != 1 or cells.size < 2 or cells.dtype.kind not in 'iu'
            or (cells < 0).any() or (cells >= geometry.elevation.size).any()
            or not 1 <= path.crest_end <= cells.size-1
            or (path.crest_end == cells.size-1 and not outfall)
            or cells[0] != node.spill_from or cells[1] != node.spill_to
            or cells[-1] != path.terminal):
        raise ValueError('Spill path must connect the recorded edge to its terminal')
    if len(set(path.cells)) != len(path.cells):
        raise ValueError('Spill path cannot revisit a cell')
    if not np.all(np.any(geometry.adjacent[:, cells[:-1]] == cells[None, 1:], axis=0)):
        raise ValueError('Spill path cannot jump across non-neighbouring cells')
    z = geometry.elevation.ravel(); land = geometry.land.ravel()
    if (not land[cells[:-1]].all() or z[cells[0]] > path.head_m
            or not np.all(z[cells[1:path.crest_end+1]] == path.head_m)):
        raise ValueError('Spill source and crest must share the declared water head')
    downstream = cells[path.crest_end:]
    if np.any(np.diff(geometry.surface_heads.ravel()[downstream]) > 0):
        raise ValueError('A dry spill path cannot climb ground or ocean head after its crest')
    receiver = geometry.flow.receiver.ravel()
    tail = cells[path.crest_end+1:]
    if (receiver[path.terminal] >= 0
            or not np.array_equal(receiver[tail[:-1]], tail[1:])):
        raise ValueError('Spill tail must follow native drainage to a real terminal')


def spill_channel(geometry, transfer, *, receiving_pool=None, receiving_head_m=None):
    """Clip a validated spill tail at a prescribed connected receiving pool.

    Callers supply the receiver's actual head at the observation time. This
    helper does not evolve the pool or assume the head remains fixed through a
    finite transfer. A land receiver requires its active hierarchy pool/head;
    an ocean receiver uses the geometry's prescribed ocean surface.
    """
    _validate_spill_path(geometry, transfer)
    path = transfer.path
    z = geometry.elevation.ravel(); land = geometry.land.ravel()
    cells = np.asarray(path.cells)
    if not land[path.terminal]:
        if receiving_pool is not None or receiving_head_m is not None:
            raise ValueError('Ocean inlet uses the prescribed ocean surface')
        head = geometry.ocean_level_m
        wet = ~land[cells]
        kind = 'ocean'
    else:
        if (isinstance(receiving_pool, (bool, np.bool_))
                or not isinstance(receiving_pool, (int, np.integer))
                or not 1 <= receiving_pool <= len(geometry.hierarchy.nodes)):
            raise ValueError('Land inlet requires an active receiving pool')
        node = geometry.hierarchy.nodes[receiving_pool-1]
        members = geometry.hierarchy.cells(receiving_pool)
        if (receiving_head_m is None or np.ndim(receiving_head_m) != 0
                or isinstance(receiving_head_m, (bool, np.bool_))):
            raise ValueError('Receiving head must be a finite pool level')
        head = float(receiving_head_m)
        if (not np.isfinite(head) or head < np.min(z[members])
                or (node.children and head < node.birth_m)
                or (node.spill_m is not None and head > node.spill_m)):
            raise ValueError('Receiving head must lie within its active pool')
        if path.terminal not in members:
            raise ValueError('Receiving pool must contain the spill terminal')
        wet = np.isin(cells, members) & (z[cells] < head)
        kind = 'lake'
    if head > path.head_m:
        raise ValueError('Receiving water causes unsupported spill backwater')
    tail_wet = np.flatnonzero(wet[path.crest_end+1:])
    source = path.cells[:path.crest_end+1]
    if not tail_wet.size:
        return SpillChannel(source, path.cells[path.crest_end:], 'dry_pit',
                            int(receiving_pool), None, None, None)
    index = int(tail_wet[0])+path.crest_end+1
    first, second = path.cells[index-1:index+1]
    if z[first] < head or z[second] > head:
        raise ValueError('Inlet edge must bracket the receiving surface')
    difference = z[first]-z[second]
    # Coincident ocean/land samples at the prescribed datum meet at the dry
    # endpoint. Lake samples are strictly submerged, so have nonzero slope.
    fraction = float((z[first]-head)/difference) if difference > 0 else 0.
    return SpillChannel(source, path.cells[path.crest_end:index], kind,
                        int(receiving_pool) if receiving_pool is not None else None,
                        float(head), (first, second), fraction)


def validate_spill_transfer(geometry, transfer):
    """Check path/budget evidence and any recorded channel snapshot.

    Channel replay verifies the interpretation of its declared receiving head;
    only the storage integrator can establish that head's time provenance.
    """
    _validate_spill_path(geometry, transfer)
    channel = transfer.channel_at_start
    if channel is None:
        return
    args = {}
    if channel.receiver_kind != 'ocean':
        pool = channel.receiving_pool
        if (isinstance(pool, (bool, np.bool_)) or not isinstance(pool, (int, np.integer))
                or not 1 <= pool <= len(geometry.hierarchy.nodes)):
            raise ValueError('Channel snapshot requires a valid receiving pool')
        head = channel.receiving_head_m
        if channel.receiver_kind == 'dry_pit':
            head = float(np.min(geometry.elevation.ravel()[geometry.hierarchy.cells(pool)]))
        args = dict(receiving_pool=pool, receiving_head_m=head)
    expected = spill_channel(geometry, transfer, **args)
    if channel != expected:
        raise ValueError('Channel snapshot does not match its receiving surface')
