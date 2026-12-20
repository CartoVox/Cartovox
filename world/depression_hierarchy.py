"""Nested storage geometry on the actual spherical terrain.

Unlike connected components of an ocean-filled surface, this height sweep
retains the smaller bowls and the saddles where they join. Equal-height
plateaus enter as a unit, so a flat floor does not acquire artificial pits.
This is geometry only: no terrain changes, runoff losses or assumed lake level.
See docs/scientific-evidence/world-trust-depression-hierarchy-2026-10-09/.
"""
from __future__ import annotations

from array import array as typed_array
from collections.abc import Sequence
from dataclasses import dataclass, field
import math
import operator

import numpy as np

from . import flood_kernel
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


class SpillJunctions(Sequence):
    """The compiled sweep's junctions, each a :class:`SpillJunction` when read.

    A Full world's sweep closes about half a million junctions and its lakes
    name a few thousand; making every record up front took longer than the
    sweep itself (PERF-S7c). The records are the ones the Python sweep makes,
    value for value, and compare equal to a tuple of them.
    """
    __slots__ = ("_level", "_start", "_contact")

    def __init__(self, level, start, contact):
        self._level = np.asarray(level, dtype=np.float64)
        self._start = np.asarray(start, dtype=np.int64)
        self._contact = np.asarray(contact, dtype=np.int64).reshape(-1, 3)
        for array in (self._level, self._start, self._contact):
            array.setflags(write=False)

    def __len__(self):
        return int(self._level.size)

    def _record(self, index):
        begin, end = int(self._start[index]), int(self._start[index + 1])
        return SpillJunction(float(self._level[index]),
                             tuple(tuple(row) for row in self._contact[begin:end].tolist()))

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(self._record(j) for j in range(*index.indices(len(self))))
        index = operator.index(index)
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError("junction index out of range")
        return self._record(index)

    def __iter__(self):
        for index in range(len(self)):
            yield self._record(index)

    def __eq__(self, other):
        if isinstance(other, SpillJunctions):
            return (np.array_equal(self._level, other._level)
                    and np.array_equal(self._start, other._start)
                    and np.array_equal(self._contact, other._contact))
        if isinstance(other, (tuple, list)):
            return len(self) == len(other) and all(a == b for a, b in zip(self, other))
        return NotImplemented

    __hash__ = None

    def __repr__(self):
        return f"SpillJunctions({len(self)})"


@dataclass(frozen=True)
class DepressionHierarchy:
    nodes: tuple[Depression, ...]  # node id i is nodes[i-1]; 0 is not a lake
    owner: np.ndarray  # own-cell partition, not cumulative subtree membership
    junctions: Sequence[SpillJunction]  # a tuple, or SpillJunctions from the compiled sweep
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


def native_drainage(grid, elevation, land, *, ocean_level_m=0., adjacent=None, paved=None) -> NativeDrainage:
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
    neighbours = surface_neighbours(grid) if adjacent is None else adjacent
    # Match the simulation's local D8 metric. Metres divided by metres; the
    # polar topology still comes from Grid, never rectangular edge wrapping.
    # A town's rain can descend onto the bank. The reciprocal plateau
    # walk remains inside each domain, seeded at its own outfalls.
    descent = neighbours
    if paved is not None:
        descent = np.where(paved, surface_neighbours(grid), neighbours)
    distance = step_lengths_m(grid, descent)
    # The same steepest descent compiled, exact (world/hydro_kernel.py).
    from . import hydro_kernel
    receiver = hydro_kernel.descent(descent, height, distance, land_flat)
    if receiver is not None:
        descending = receiver >= 0
    else:
        drop = height[None, :] - height[descent]
        slope = np.where(drop > 0, drop / np.maximum(distance, 1e-9), -np.inf)
        direction = slope.argmax(axis=0)
        descending = np.isfinite(slope[direction, np.arange(count)]) & land_flat
        receiver = np.full(count, -1, dtype=np.int64)
        receiver[descending] = descent[direction[descending], np.flatnonzero(descending)]
    if paved is not None:
        cells = np.flatnonzero(paved & ~descending)
        near = descent[:, cells]
        level_bank = ~paved[near] & (height[near] == height[cells])
        bank = np.where(level_bank, near, count).min(axis=0)
        found = bank < count
        receiver[cells[found]] = bank[found]
    flat_distance = np.zeros(count, dtype=np.int32)
    # A land cell with no equal-height land neighbour is a plateau of one:
    # it keeps its descent, or, with none, drains to its lowest-index
    # equal-height ocean neighbour. Only true flats are walked cell by cell.
    level_with = height[neighbours] == height[None, :]
    level_land = (level_with & land_flat[neighbours] & land_flat[None, :]
                  & (neighbours != np.arange(count)[None, :]))
    flat_land = level_land.any(axis=0)
    flat_land[neighbours[level_land]] = True
    lone = land_flat & ~flat_land & (receiver < 0)
    if lone.any():
        cells = np.flatnonzero(lone)
        shore = level_with[:, cells] & ~land_flat[neighbours[:, cells]]
        nearest = np.where(shore, neighbours[:, cells], count).min(axis=0)
        found = nearest < count
        receiver[cells[found]] = nearest[found]
    seen = ~flat_land
    # The compiled walk (world/flood_kernel.py) is the loop below.
    walked = flood_kernel.native_flats(neighbours, height, land_flat, flat_land,
                                       receiver, flat_distance)
    if walked is not None:
        receiver, flat_distance = walked
        flat_land = np.zeros_like(flat_land)
    for start in np.flatnonzero(flat_land):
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
    if paved is not None:
        order = np.r_[order[paved[order]], order[~paved[order]]]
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
    return _height_sweep(z.ravel(), mask.ravel(), area.ravel(), surface_neighbours(grid), shape)


def _height_sweep(height, land_flat, areas, neighbours, shape):
    count = height.size
    # The sweep visits every land cell once in Python, so its state lives in
    # flat typed arrays (Python scalars on access, no NumPy scalar per read).
    # Same arithmetic, same order, same results as whole-array bookkeeping.
    degree = neighbours.shape[0]
    active = bytearray((~land_flat).astype(np.uint8).tobytes())
    records = []; junctions = []
    ocean = np.flatnonzero(~land_flat)
    # Every cell its own component, and the whole sea one.
    joined = np.arange(count, dtype=np.int64)
    if ocean.size:
        joined[ocean] = int(ocean[0])
    union = typed_array('q', joined.tobytes())

    def root(cell):
        while union[cell] != cell:
            union[cell] = union[union[cell]]
            cell = union[cell]
        return cell

    def close(component, parent, level, edge, junction):
        node_id = tree[component]
        record = records[node_id - 1]
        # Moments are relative to this node's birth height, so a large datum
        # never subtracts two nearly equal planetary-scale absolute volumes.
        capacity = math.fsum(((level - record['birth_m']) * component_area[component],
                              -component_moment[component]))
        if capacity < -1e-10 * max(abs((level - record['birth_m']) * component_area[component]), 1.):
            raise ValueError('Negative depression storage')
        record.update(parent=parent, spill_m=level, spill_from=edge[0],
                      spill_to=edge[1], area_m2=component_area[component],
                      capacity_m3=max(0., capacity), junction=junction)

    indices = np.flatnonzero(land_flat)
    indices = indices[np.argsort(height[indices], kind='stable')]
    # The compiled sweep (world/flood_kernel.py) is the loop below, from the
    # same starting state; it hands back the state the loop leaves.
    swept = flood_kernel.hierarchy_sweep(
        neighbours, height, areas, land_flat, indices,
        np.frombuffer(union, dtype=np.int64), np.frombuffer(active, dtype=np.uint8))
    if swept is not None:
        records, junction_rows, union_after, tree_after, area_after, owned_after = swept
        junctions = SpillJunctions(*junction_rows)
        union = typed_array('q', union_after.tobytes())
        tree = typed_array('q', tree_after.tobytes())
        component_area = typed_array('d', area_after.tobytes())
        owned = typed_array('q', owned_after.tobytes())
        indices = indices[:0]
    else:
        # Only the loop below reads these (PERF-S7c: the neighbour table
        # alone is a quarter of a gigabyte at Full).
        adjacent_of = typed_array('q', np.ascontiguousarray(neighbours.T, dtype=np.int64).tobytes())
        heights = typed_array('d', np.ascontiguousarray(height, dtype=np.float64).tobytes())
        component_moment = typed_array('d', bytes(8 * count))
        cell_area = typed_array('d', np.ascontiguousarray(areas, dtype=np.float64).tobytes())
        is_land = land_flat.astype(np.uint8).tobytes()
        tree = typed_array('q', bytes(8 * count))
        component_area = typed_array('d', bytes(8 * count))
        owned = typed_array('q', bytes(8 * count))
    for start in indices.tolist():
        if active[start]:
            continue
        level = heights[start]
        plateau = [start]; active[start] = 1
        contacts = {}
        for cell in plateau:
            base = cell * degree
            for adjacent in adjacent_of[base:base + degree]:
                if is_land[adjacent] and heights[adjacent] == level:
                    if not active[adjacent]:
                        active[adjacent] = 1
                        plateau.append(adjacent)
                elif active[adjacent]:
                    component = root(adjacent)
                    edge = (adjacent, cell)
                    contacts[component] = min(edge, contacts.get(component, edge))
        components = sorted(contacts)
        children = tuple(sorted(tree[c] for c in components if tree[c]))
        drains = any(tree[c] == 0 for c in components)
        if drains:
            node_id = 0
        elif len(children) == 1:
            node_id = children[0]
        else:
            node_id = len(records) + 1
            pit = min((records[c - 1]['pit'] for c in children),
                      key=lambda cell: (heights[cell], cell)) if children else min(plateau)
            records.append(dict(id=node_id, children=children, parent=-1, pit=pit,
                birth_m=level, spill_m=None, spill_from=-1, spill_to=-1,
                area_m2=0., capacity_m3=None, junction=-1))
        if drains or len(children) > 1:
            junction = len(junctions)
            junctions.append(SpillJunction(level, tuple(
                (tree[c], *contacts[c]) for c in components)))
            for component in components:
                if tree[component]:
                    close(component, node_id, level, contacts[component], junction)
        # Reuse the largest existing root to keep union paths short. If ocean
        # is present, retain its representative and absorbing tree identity.
        representative = (next(c for c in components if tree[c] == 0) if drains else
                          max(components, key=lambda c: component_area[c]) if components else start)
        total_area = total_moment = 0.
        if node_id:
            birth = records[node_id - 1]['birth_m']
            if len(plateau) == 1:
                # A NumPy sum of one value adds it to zero.
                own_area = 0. + cell_area[start]
                own_moment = 0. + cell_area[start] * (heights[start] - birth)
            else:
                cells = np.asarray(plateau, dtype=np.int64)
                own_area = float(areas[cells].sum())
                own_moment = float((areas[cells] * (height[cells] - birth)).sum())
            total_area = math.fsum([own_area] + [component_area[c] for c in components])
            total_moment = math.fsum([own_moment] +
                [component_moment[c] + (records[tree[c] - 1]['birth_m'] - birth)
                 * component_area[c] for c in components])
        for component in components:
            union[component] = representative
        for cell in plateau:
            union[cell] = representative
            owned[cell] = node_id
        tree[representative] = node_id
        component_area[representative] = total_area
        component_moment[representative] = total_moment
    owner = np.frombuffer(owned, dtype=np.int64).astype(np.int32)

    # Without an ocean, the final component is a genuine terminal reservoir.
    if not ocean.size:
        representative = root(0)
        records[tree[representative] - 1]['area_m2'] = component_area[representative]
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
    physical_count = math.prod(shape)
    if owner[physical_count:].any():
        raise ValueError("A storm drain outlet cannot own stored water")
    owner = owner[:physical_count]
    own_area = np.bincount(owner, weights=areas[:physical_count], minlength=len(records) + 1)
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
                               junctions if isinstance(junctions, SpillJunctions)
                               else tuple(junctions), cell_order, starts, stops)
