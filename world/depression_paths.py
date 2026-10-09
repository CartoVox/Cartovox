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
class SpillTransfer:
    path: SpillPath
    volume_m3: float
    source_storage_m3: float


def spill_paths(geometry, node_id):
    """Nearest contacts across a connected saddle, then actual native drainage."""
    hierarchy = geometry.hierarchy
    if not 1 <= node_id <= len(hierarchy.nodes):
        raise ValueError('Unknown spill source pool')
    node = hierarchy.nodes[node_id-1]
    if node.spill_m is None or node.junction < 0:
        raise ValueError('A terminal pool has no surface spill path')
    junction = hierarchy.junctions[node.junction]
    contacts = [(inside, plateau) for other, inside, plateau in junction.contacts
                if other != node_id]
    wanted = {plateau for _, plateau in contacts}
    distance = {node.spill_to: 0}; predecessor = {}; queue = [node.spill_to]
    z, land = geometry.elevation.ravel(), geometry.land.ravel()
    for cell in queue:
        if wanted <= distance.keys():
            break
        for other in geometry.adjacent[:, cell]:
            other = int(other)
            if other not in distance and land[other] and z[other] == junction.level_m:
                distance[other] = distance[cell]+1
                predecessor[other] = cell; queue.append(other)
    if not wanted <= distance.keys():
        raise ValueError('Spill contacts must share a connected saddle plateau')
    routes = []
    receiver = geometry.flow.receiver.ravel()
    for inside, plateau in sorted(contacts, key=lambda edge: (distance[edge[1]], edge)):
        crest = [plateau]
        while crest[-1] != node.spill_to:
            crest.append(predecessor[crest[-1]])
        cells = [node.spill_from, *reversed(crest)]
        crest_end = len(cells)-1
        cells.append(inside)
        while receiver[cells[-1]] >= 0:
            cells.append(int(receiver[cells[-1]]))
        routes.append(SpillPath(node_id, cells[-1], float(node.spill_m), tuple(cells), crest_end))
    return tuple(routes)


def validate_spill_transfer(geometry, transfer):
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
    if (cells.ndim != 1 or cells.size < 3 or cells.dtype.kind not in 'iu'
            or (cells < 0).any() or (cells >= geometry.elevation.size).any()
            or not 1 <= path.crest_end < cells.size-1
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
