"""Nested storage geometry on the actual spherical terrain.

Unlike connected components of an ocean-filled surface, this height sweep
retains the smaller bowls and the saddles where they join. Equal-height
plateaus enter as a unit, so a flat floor does not acquire artificial pits.
This is geometry only: no terrain changes, runoff losses or assumed lake level.
See docs/scientific-evidence/world-trust-depression-hierarchy-2026-10-09/.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np

from .surface_topology import neighbours as surface_neighbours, step_lengths_m
from .surface_water_boundary import surface_heads


@dataclass(frozen=True)
class Depression:
    id: int
    children: tuple[int, ...]
    parent: int  # 0: ocean boundary; -1: a terminal all-land root
    pit: int
    birth_m: float
    spill_m: float | None
    spill_from: int
    spill_to: int
    area_m2: float
    capacity_m3: float | None
    junction: int


@dataclass(frozen=True)
class SpillJunction:
    level_m: float
    # Component node id (0 for external drainage), inside cell, plateau cell.
    contacts: tuple[tuple[int, int, int], ...]


@dataclass(frozen=True)
class DepressionHierarchy:
    nodes: tuple[Depression, ...]  # node id i is nodes[i-1]; 0 is not a lake
    owner: np.ndarray  # own-cell partition, not cumulative subtree membership
    junctions: tuple[SpillJunction, ...]
    _cell_order: np.ndarray = field(repr=False, compare=False)
    _start: np.ndarray = field(repr=False, compare=False)
    _stop: np.ndarray = field(repr=False, compare=False)

    def cells(self, node_id: int) -> np.ndarray:
        """Flat cell indices in this node and its descendants, without overlap."""
        if not 1 <= node_id <= len(self.nodes):
            raise ValueError('Unknown depression node')
        # A preorder interval contains exactly a node's descendants. Grouping
        # the cell partition once avoids scanning the whole planet per lake.
        return self._cell_order[self._start[node_id]:self._stop[node_id]]

    def ultimate_spill(self) -> np.ndarray:
        """Ocean escape height per depression cell; terminal roots use infinity.

        Non-depression/ocean cells have NaN: no additional storage is implied.
        """
        levels = np.full(len(self.nodes) + 1, np.nan)
        for node in reversed(self.nodes):
            levels[node.id] = (levels[node.parent] if node.parent > 0 else
                               math.inf if node.spill_m is None else node.spill_m)
        return levels[self.owner]


@dataclass(frozen=True)
class NativeDrainage:
    receiver: np.ndarray
    flat_distance: np.ndarray
    order: np.ndarray


def native_drainage(grid, elevation, land, *, ocean_level_m=0.) -> NativeDrainage:
    """Descend real terrain, cross flats to lower exits, stop in closed pits.

    Closed plateaus route to one deterministic sink; no uphill edge is invented
    to force an ocean outlet. The hierarchy must handle later ponding/spilling.
    This is a D8 reference routing forest, not the distributed annual solver.
    """
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(land)
    if (z.shape != (grid.h, grid.w) or mask.shape != z.shape or mask.dtype != bool
            or not z.size or not np.isfinite(z).all()):
        raise ValueError('Native drainage requires finite terrain and boolean land on one grid')
    # An outlet's hydraulic head is the ocean surface, not its bathymetry.
    heads = surface_heads(grid, z, mask, ocean_level_m)
    count = z.size; height = heads.ravel(); land_flat = mask.ravel()
    neighbours = surface_neighbours(grid)
    # Match the simulation's local D8 metric. Metres divided by metres; the
    # polar topology still comes from Grid, never rectangular edge wrapping.
    distance = step_lengths_m(grid, neighbours)
    drop = height[None, :] - height[neighbours]
    slope = np.where(drop > 0, drop / np.maximum(distance, 1e-9), -np.inf)
    direction = slope.argmax(axis=0)
    descending = np.isfinite(slope[direction, np.arange(count)]) & land_flat
    receiver = np.full(count, -1, dtype=np.int64)
    receiver[descending] = neighbours[direction[descending], np.flatnonzero(descending)]
    flat_distance = np.zeros(count, dtype=np.int32)
    seen = ~land_flat.copy()
    for start in np.flatnonzero(land_flat):
        start = int(start)
        if seen[start]:
            continue
        plateau = [start]; seen[start] = True
        for cell in plateau:
            for adjacent in neighbours[:, cell]:
                adjacent = int(adjacent)
                if not seen[adjacent] and height[adjacent] == height[start]:
                    seen[adjacent] = True; plateau.append(adjacent)
        exits = sorted(cell for cell in plateau if receiver[cell] >= 0)
        # An equal-height ocean cell is an open flat boundary as well.
        for cell in plateau:
            if receiver[cell] >= 0:
                continue
            ocean = [int(n) for n in neighbours[:, cell]
                     if not land_flat[n] and height[n] == height[cell]]
            if ocean:
                receiver[cell] = min(ocean); exits.append(cell)
        queue = sorted(exits) if exits else [min(plateau)]
        visited = set(queue)
        for cell in queue:
            for adjacent in neighbours[:, cell]:
                adjacent = int(adjacent)
                if (land_flat[adjacent] and height[adjacent] == height[start]
                        and adjacent not in visited):
                    visited.add(adjacent); queue.append(adjacent)
                    receiver[adjacent] = cell
                    flat_distance[adjacent] = flat_distance[cell] + 1
    order = np.lexsort((flat_distance, height))[::-1]
    order = np.r_[order[land_flat[order]], order[~land_flat[order]]]
    receiver = receiver.reshape(z.shape); flat_distance = flat_distance.reshape(z.shape)
    for array in (receiver, flat_distance, order):
        array.setflags(write=False)
    return NativeDrainage(receiver, flat_distance, order)


def build_hierarchy(grid, elevation, land, *, ocean_level_m=0.) -> DepressionHierarchy:
    """Build a merge forest, leaving supplied elevations and masks unchanged.

    Land enters in increasing actual elevation. Union-find tracks inundated
    components; tree nodes retain each component's identity before a merge.
    All non-land cells form one absorbing external boundary, as in the main
    world's ocean routing. Below-datum authored land is still land when enclosed
    behind a rim; exposed below-sea coastal land needs an inundation model.
    """
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(land)
    area = np.asarray(grid.cell_area_km2, dtype=float) * 1e6
    shape = (grid.h, grid.w)
    if (z.shape != shape or mask.shape != shape or mask.dtype != bool
            or not z.size or not np.isfinite(z).all()
            or area.shape != shape or not np.isfinite(area).all()
            or (area <= 0).any()):
        raise ValueError('Hierarchy requires finite terrain, boolean land and positive cell areas on one grid')
    surface_heads(grid, z, mask, ocean_level_m)  # shared fixed-boundary contract
    height = z.ravel(); land_flat = mask.ravel(); areas = area.ravel()
    count = height.size
    neighbours = surface_neighbours(grid)
    active = ~land_flat.copy()
    union = np.arange(count, dtype=np.int64)
    tree = np.zeros(count, dtype=np.int32)
    component_area = np.zeros(count)
    component_moment = np.zeros(count)
    owner = np.zeros(count, dtype=np.int32)
    records = []; junctions = []
    ocean = np.flatnonzero(~land_flat)
    if ocean.size:
        union[ocean] = ocean[0]

    def root(cell):
        while union[cell] != cell:
            union[cell] = union[union[cell]]
            cell = int(union[cell])
        return int(cell)

    def close(component, parent, level, edge, junction):
        node_id = int(tree[component])
        record = records[node_id - 1]
        # Moments are relative to this node's birth height, so a large datum
        # never subtracts two nearly equal planetary-scale absolute volumes.
        capacity = math.fsum(((level - record['birth_m']) * component_area[component],
                              -component_moment[component]))
        if capacity < -1e-10 * max(abs((level - record['birth_m']) * component_area[component]), 1.):
            raise ValueError('Negative depression storage')
        record.update(parent=parent, spill_m=level, spill_from=edge[0],
                      spill_to=edge[1], area_m2=float(component_area[component]),
                      capacity_m3=max(0., capacity), junction=junction)

    indices = np.flatnonzero(land_flat)
    indices = indices[np.argsort(height[indices], kind='stable')]
    for start in indices:
        start = int(start)
        if active[start]:
            continue
        level = float(height[start])
        plateau = [start]; active[start] = True
        contacts = {}
        for cell in plateau:
            for adjacent in neighbours[:, cell]:
                adjacent = int(adjacent)
                if land_flat[adjacent] and height[adjacent] == level:
                    if not active[adjacent]:
                        active[adjacent] = True
                        plateau.append(adjacent)
                elif active[adjacent]:
                    component = root(adjacent)
                    edge = (adjacent, cell)
                    contacts[component] = min(edge, contacts.get(component, edge))
        components = sorted(contacts)
        children = tuple(sorted(int(tree[c]) for c in components if tree[c]))
        drains = any(tree[c] == 0 for c in components)
        if drains:
            node_id = 0
        elif len(children) == 1:
            node_id = children[0]
        else:
            node_id = len(records) + 1
            pit = min((records[c - 1]['pit'] for c in children),
                      key=lambda cell: (height[cell], cell)) if children else min(plateau)
            records.append(dict(id=node_id, children=children, parent=-1, pit=pit,
                birth_m=level, spill_m=None, spill_from=-1, spill_to=-1,
                area_m2=0., capacity_m3=None, junction=-1))
        if drains or len(children) > 1:
            junction = len(junctions)
            junctions.append(SpillJunction(level, tuple(
                (int(tree[c]), *contacts[c]) for c in components)))
            for component in components:
                if tree[component]:
                    close(component, node_id, level, contacts[component], junction)
        # Reuse the largest existing root to keep union paths short. If ocean
        # is present, retain its representative and absorbing tree identity.
        representative = (next(c for c in components if tree[c] == 0) if drains else
                          max(components, key=lambda c: component_area[c]) if components else start)
        cells = np.asarray(plateau, dtype=np.int64)
        total_area = total_moment = 0.
        if node_id:
            birth = records[node_id - 1]['birth_m']
            total_area = math.fsum([float(areas[cells].sum())] +
                                  [float(component_area[c]) for c in components])
            total_moment = math.fsum([float((areas[cells] * (height[cells] - birth)).sum())] +
                [float(component_moment[c] + (records[int(tree[c]) - 1]['birth_m'] - birth)
                       * component_area[c]) for c in components])
        for component in components:
            union[component] = representative
        union[cells] = representative
        tree[representative] = node_id
        component_area[representative] = total_area
        component_moment[representative] = total_moment
        owner[cells] = node_id

    # Without an ocean, the final component is a genuine terminal reservoir.
    if not ocean.size:
        representative = root(0)
        records[int(tree[representative]) - 1]['area_m2'] = float(component_area[representative])
    # Separate plateaus can join the same component at the same height. A rim
    # visited before another plateau opens the spill has zero storage in that
    # child: assign it to the parent, independent of sweep tie order.
    spill = np.array([math.inf] + [r['spill_m'] if r['spill_m'] is not None
                                  else math.inf for r in records])
    parents = np.array([0] + [max(0, r['parent']) for r in records], dtype=np.int32)
    while True:
        rim = (owner > 0) & (height >= spill[owner])
        if not rim.any():
            break
        owner[rim] = parents[owner[rim]]
    own_area = np.bincount(owner, weights=areas, minlength=len(records) + 1)
    for record in records:  # children always precede their parent
        node_id = record['id']
        record['area_m2'] = float(own_area[node_id])
        if record['parent'] > 0:
            own_area[record['parent']] += own_area[node_id]
    entry = np.zeros(len(records)+1, dtype=np.int32)
    exit_index = entry.copy(); cursor = 0
    pending = [(r['id'], False) for r in reversed(records) if r['parent'] <= 0]
    while pending:
        node_id, finish = pending.pop()
        if finish:
            exit_index[node_id] = cursor
            continue
        entry[node_id] = cursor; cursor += 1
        pending.append((node_id, True))
        pending.extend((child, False) for child in reversed(records[node_id-1]['children']))
    entry[0] = len(records)
    labels = entry[owner]
    cell_order = np.argsort(labels, kind='stable')
    offsets = np.r_[0, np.cumsum(np.bincount(labels, minlength=len(records)+1))]
    starts = offsets[entry]; stops = offsets[exit_index]
    owner = owner.reshape(shape)
    for array in (owner, cell_order, starts, stops):
        array.setflags(write=False)
    return DepressionHierarchy(tuple(Depression(**row) for row in records), owner,
                               tuple(junctions), cell_order, starts, stops)
