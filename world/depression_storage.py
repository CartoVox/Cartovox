"""Conservative finite-volume filling of a nested terrain hierarchy.

This reference solver starts with empty depressions. Input is a finite volume
of surface water in m3 per cell, not rainfall rate or an equilibrium lake level.
Native downhill flow feeds pits; a full child spills into unfilled siblings
before their parent can rise. Transfers enter through actual saddle contacts;
equal-distance ties use stable cell indices, not the deepest unrelated bowl.
It does not yet replace the seasonal Hydrology solver or exported river graph.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .depression_hierarchy import build_hierarchy, native_drainage
from .surface_topology import neighbours


@dataclass(frozen=True)
class StorageResult:
    depth_m: np.ndarray
    ocean_m3: float
    retained_m3: float
    source_m3: float


def _water_level(heights, areas, volume, ceiling):
    """Invert V(h)=sum(area*max(h-z,0)), using relative heights for stability."""
    order = np.argsort(heights, kind='stable')
    ground = np.asarray(heights)[order]
    area = np.asarray(areas)[order]
    base = ground[0]
    offsets = ground - base
    cumulative_area = np.cumsum(area)
    moment = np.cumsum(area * offsets)
    volumes_at_steps = offsets * cumulative_area - moment
    index = min(int(np.searchsorted(volumes_at_steps, volume, side='right')) - 1,
                len(ground) - 1)
    index = max(index, 0)
    level = float(base + (volume + moment[index]) / cumulative_area[index])
    return min(level, ceiling) if ceiling is not None else level


class StorageGeometry:
    """One immutable terrain snapshot reused for repeated storage calculations.

    Caller arrays are copied; changing a world requires constructing another
    geometry. Only terrain-derived spill destinations are memoized, never water.
    """
    def __init__(self, grid, elevation, land):
        self.elevation = np.array(elevation, dtype=float, copy=True)
        self.land = np.array(land, copy=True)
        self.hierarchy = build_hierarchy(grid, self.elevation, self.land)
        self.flow = native_drainage(grid, self.elevation, self.land)
        self.areas = np.array(grid.cell_area_km2, dtype=float, copy=True).ravel()*1e6
        self.adjacent = neighbours(grid)
        self.terminal = np.arange(self.elevation.size)
        receiver = self.flow.receiver.ravel()
        for cell in reversed(self.flow.order):
            if receiver[cell] >= 0:
                self.terminal[cell] = self.terminal[receiver[cell]]
        for cell in np.flatnonzero(self.land.ravel() & (receiver < 0)):
            node_id = int(self.hierarchy.owner.ravel()[cell])
            if not node_id or self.hierarchy.nodes[node_id - 1].children:
                raise ValueError('A native sink must belong to a leaf depression')
        self.terminal_node = self.hierarchy.owner.ravel()[self.terminal]
        self._targets = {}
        for array in (self.elevation, self.land, self.areas, self.adjacent,
                      self.terminal, self.terminal_node):
            array.setflags(write=False)

    def fill(self, water_m3) -> StorageResult:
        return _fill(self, water_m3)


def fill_surface_water(grid, elevation, land, water_m3) -> StorageResult:
    """Route one finite pulse; use StorageGeometry for repeated fixed terrain."""
    return StorageGeometry(grid, elevation, land).fill(water_m3)


def _fill(geometry, water_m3):
    z, mask = geometry.elevation, geometry.land
    source = np.asarray(water_m3, dtype=float)
    if (source.shape != z.shape or not np.isfinite(source).all()
            or (source < 0).any()):
        raise ValueError('Surface-water input must be finite nonnegative m3 per cell')
    hierarchy = geometry.hierarchy
    count = len(hierarchy.nodes)
    # Group each source by its actual native terminal once. This is the same
    # conservative routing sum without a Python walk of every cell per season.
    direct = np.bincount(geometry.terminal_node, weights=source.ravel(), minlength=count+1)
    ocean = float(direct[0]); direct[0] = 0.
    stored = np.zeros(count + 1)
    extra = np.zeros(count + 1)
    full = np.zeros(count + 1, dtype=bool)
    capacities = np.array([0.] + [n.capacity_m3 if n.capacity_m3 is not None
                                 else math.inf for n in hierarchy.nodes])
    terminal, adjacent, targets = geometry.terminal, geometry.adjacent, geometry._targets

    def spill_targets(node_id):
        """Nearest actual entries across this node's equal-height saddle."""
        if node_id in targets:
            return targets[node_id]
        node = hierarchy.nodes[node_id - 1]
        junction = hierarchy.junctions[node.junction]
        contacts = [(inside, plateau) for other, inside, plateau in junction.contacts
                    if other != node_id]
        wanted = {plateau for _, plateau in contacts}
        distance = {node.spill_to: 0}; queue = [node.spill_to]
        for cell in queue:
            if wanted <= distance.keys():
                break
            for other in adjacent[:, cell]:
                other = int(other)
                if (other not in distance and mask.ravel()[other]
                        and z.ravel()[other] == junction.level_m):
                    distance[other] = distance[cell]+1; queue.append(other)
        if not wanted <= distance.keys():
            raise ValueError('Spill contacts must share a connected saddle plateau')
        entries = sorted(contacts, key=lambda edge: (distance[edge[1]], edge))
        targets[node_id] = tuple(int(terminal[inside]) for inside, _ in entries)
        return targets[node_id]

    def active_pool(node_id):
        # Full children may share a rising parent, including zero-height
        # intermediate joins. Climb iteratively, without recursion limits.
        while hierarchy.nodes[node_id - 1].parent > 0:
            parent = hierarchy.nodes[node_id - 1].parent
            if not all(full[c] for c in hierarchy.nodes[parent - 1].children):
                break
            node_id = parent
        return node_id

    for leaf in np.flatnonzero(direct):
        current = int(leaf); volume = float(direct[leaf]); visited = set()
        while volume > 0:
            current = active_pool(current)
            node = hierarchy.nodes[current - 1]
            room = max(0., capacities[current] - stored[current])
            accepted = min(volume, room)
            if accepted > 0:
                extra[current] += accepted
                ancestor = current
                while ancestor > 0:
                    stored[ancestor] += accepted
                    ancestor = hierarchy.nodes[ancestor - 1].parent
                volume -= accepted
                visited.clear()
            if accepted >= room:
                full[current] = True
            if volume <= 0:
                break
            merged = active_pool(current)
            if merged != current:
                current = merged
                continue
            visited.add(current)
            destination = None
            for target in spill_targets(current):
                if not mask.ravel()[target]:
                    ocean += volume; volume = 0.; break
                target_id = active_pool(int(hierarchy.owner.ravel()[target]))
                if target_id not in visited:
                    destination = target_id; break
            if volume <= 0:
                break
            if destination is None:
                raise ValueError('Full basins have no reachable unvisited spill destination')
            current = destination

    depth = np.zeros(z.size)
    areas = geometry.areas
    pending = [n.id for n in hierarchy.nodes if n.parent <= 0]
    while pending:
        current = pending.pop(); node = hierarchy.nodes[current - 1]
        if stored[current] <= 0:
            continue
        if extra[current] <= 0 and node.children:
            pending.extend(node.children)
            continue
        cells = hierarchy.cells(current)
        level = _water_level(z.ravel()[cells], areas[cells], stored[current], node.spill_m)
        depth[cells] = np.maximum(level - z.ravel()[cells], 0.)
    retained = math.fsum(stored[n.id] for n in hierarchy.nodes if n.parent <= 0)
    depth = depth.reshape(z.shape); depth.setflags(write=False)
    return StorageResult(depth, ocean, retained, float(source.sum()))
