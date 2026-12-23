"""Conservative finite-volume filling of a nested terrain hierarchy.

This reference solver accepts empty or validated existing pools. Input is a
finite volume of new surface water in m3 per cell, not rainfall rate or an
equilibrium lake level. Existing standing water is not poured from empty again.
Native split flow feeds pits; a full child spills into unfilled siblings
before their parent can rise. Transfers enter through actual saddle contacts;
equal-distance ties use stable cell indices, not the deepest unrelated bowl.
It does not yet replace the seasonal Hydrology solver or exported river graph.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

import numpy as np

from .depression_hierarchy import build_hierarchy, native_drainage
from .surface_topology import neighbours
from .depression_paths import SpillTransfer, spill_paths, spill_channel
from .surface_water_boundary import surface_heads


@dataclass(frozen=True)
class StorageResult:
    depth_m: np.ndarray
    ocean_m3: float
    retained_m3: float
    source_m3: float
    initial_storage_m3: float = 0.
    spills: tuple[SpillTransfer, ...] | None = None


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
    def __init__(self, grid, elevation, land, *, ocean_level_m=0., channel_inclusion=None,
                 distributaries=None, swing_seed=None, sealed=None, channel_receivers=None,
                 line_downstream=None):
        from .finite_water_inputs import snapshot_grid
        self.grid_inputs = snapshot_grid(grid)
        self.elevation = np.array(elevation, dtype=float, copy=True)
        self.land = np.array(land, copy=True)
        self.surface_heads = surface_heads(grid, self.elevation, self.land, ocean_level_m)
        self.ocean_level_m = float(ocean_level_m)
        adjacent = neighbours(grid)
        self.adjacent = adjacent
        basin_edges = adjacent
        self.sealed = None
        paved = None
        if sealed is not None:
            footprint = np.asarray(sealed, dtype=bool)
            if footprint.shape != self.land.shape:
                raise ValueError("Built drainage needs a footprint on the terrain grid")
            footprint = footprint & self.land
            if footprint.any():
                footprint.setflags(write=False)
                self.sealed = footprint
                paved = footprint.ravel()
        if paved is not None:
            cell = np.arange(paved.size)
            # A river or rising natural lake cannot enter the storm drains.
            # Lake saddles require reciprocal edges. The discharge forest
            # additionally lets rain falling on pavement leave at its edge.
            land_cells = self.land.ravel()
            wall = (paved != paved[adjacent]) & land_cells & land_cells[adjacent]
            basin_edges = np.where(wall, cell, adjacent)
            self.adjacent = np.where(~paved & paved[adjacent], cell, adjacent)
            from .drain_outfalls import drainage_hierarchy
            self.hierarchy, self.outfall_crests = drainage_hierarchy(
                self.elevation, self.land, np.asarray(grid.cell_area_km2) * 1e6,
                paved, adjacent, basin_edges)
        else:
            self.hierarchy = build_hierarchy(grid, self.elevation, self.land,
                                             ocean_level_m=ocean_level_m)
        self.flow = native_drainage(grid, self.elevation, self.land,
                                    ocean_level_m=ocean_level_m, adjacent=basin_edges,
                                    paved=paved)
        if swing_seed is not None:
            # The world's own relief the terrain does not carry swings the
            # native courses on even ground as it swings the channels
            # (world/channel_wander.py), so a lake's overflow, which leaves
            # along them, wanders as its rivers do. A flat's cells still
            # step nearer its way out; sinks and the native order hold.
            from .channel_wander import swing_channels
            swung = swing_channels(grid, self.surface_heads, self.land, self.adjacent,
                                   int(swing_seed), self.flow.receiver.ravel(),
                                   flat_distance=self.flow.flat_distance)
            # A course on the shore enters the sea there, as the channels do
            # (settled_water._shore_mouths): nine in ten of the river cells
            # still running along a shore were a lake's overflow course.
            from .settled_water import _shore_mouths
            from .surface_topology import step_lengths_m
            adjacent = self.adjacent
            swung = _shore_mouths(swung, self.land.ravel(), self.surface_heads, adjacent,
                                  step_lengths_m(grid, adjacent),
                                  np.zeros(swung.size, dtype=bool))
            swung = swung.reshape(np.shape(self.flow.receiver))
            swung.setflags(write=False)
            self.flow = replace(self.flow, receiver=swung)
        # Lines the author says carry a river take their cells' water along
        # them wherever it need not climb; both forests follow the line, so
        # the lakes, spills and discharge solved on this geometry agree.
        self.channel_inclusion = None
        redirect = None
        if channel_inclusion is not None and np.any(channel_inclusion):
            from .river_inclusion import route_lines
            if paved is not None:
                channel_inclusion = np.asarray(channel_inclusion) & ~paved.reshape(self.land.shape)
            self.flow, self.channel_inclusion = route_lines(
                grid, self.surface_heads, self.land, self.flow, channel_inclusion, receivers=channel_receivers,
                downstream=line_downstream)
            redirect = self.channel_inclusion.redirect
        from .surface_flow import split_drainage
        # A built delta's distributaries split the river's water over its fan
        # in exact shares (world/delta_building.py). The native forest has one
        # receiver per cell, so it follows each channel and, at a branch, the
        # trunk: a lake's overflow, which leaves along native paths, then runs
        # down the river to its delta rather than straight to the nearest
        # shore. Every such edge descends, so the native order still holds.
        if distributaries is not None and len(distributaries["cells"]):
            routed = np.array(self.flow.receiver, copy=True).ravel()
            routed[np.asarray(distributaries["cells"], dtype=np.int64)] = \
                distributaries["receiver_a"]
            routed = routed.reshape(np.shape(self.flow.receiver))
            routed.setflags(write=False)
            self.flow = replace(self.flow, receiver=routed)
        self.split_flow = split_drainage(grid, self.elevation, self.land,
                                        ocean_level_m=ocean_level_m, native=self.flow,
                                        redirect=redirect, bifurcations=distributaries,
                                        adjacent=self.adjacent)
        self.areas = np.array(grid.cell_area_km2, dtype=float, copy=True).ravel()*1e6
        # Each cell's native sink, by pointer jumping: every pass doubles how
        # far down the forest each cell's pointer reaches.
        receiver = self.flow.receiver.ravel()
        self.terminal = np.where(receiver >= 0, receiver, np.arange(self.elevation.size))
        while True:
            jumped = self.terminal[self.terminal]
            if np.array_equal(jumped, self.terminal):
                break
            self.terminal = jumped
        for cell in np.flatnonzero(self.land.ravel() & (receiver < 0)):
            node_id = int(self.hierarchy.owner.ravel()[cell])
            if not node_id or self.hierarchy.nodes[node_id - 1].children:
                raise ValueError('A native sink must belong to a leaf depression')
        self.terminal_node = self.hierarchy.owner.ravel()[self.terminal]
        # These are canonical D8 spill destinations, not exclusive hillslope
        # catchments: split_flow may deliver to more than one terminal.
        self._sinks = np.flatnonzero(self.flow.receiver.ravel() < 0)
        self._routes = {}
        for array in (self.elevation, self.land, self.areas, self.adjacent,
                      self.terminal, self.terminal_node, self._sinks):
            array.setflags(write=False)

    def spill_routes(self, node_id):
        if node_id not in self._routes:
            self._routes[node_id] = spill_paths(self, node_id)
        return self._routes[node_id]

    def fill(self, water_m3, *, initial_depth_m=None, record_spills=False) -> StorageResult:
        return _fill(self, water_m3, initial_depth_m, record_spills)


def fill_surface_water(grid, elevation, land, water_m3, *, ocean_level_m=0.) -> StorageResult:
    """Route one finite pulse; use StorageGeometry for repeated fixed terrain."""
    return StorageGeometry(grid, elevation, land, ocean_level_m=ocean_level_m).fill(water_m3)


def _initial_storage(geometry, depth):
    """Recover vertical storage strata without re-routing existing water."""
    hierarchy = geometry.hierarchy; z = geometry.elevation.ravel()
    initial = np.asarray(depth, dtype=float)
    if (initial.shape != geometry.elevation.shape or not np.isfinite(initial).all()
            or (initial < 0).any()
            or np.any(initial[hierarchy.owner == 0])):
        raise ValueError('Initial standing water must be finite and contained in depression cells')
    surface = z+initial.ravel()
    if not np.isfinite(surface).all():
        raise ValueError('Initial standing water exceeds finite surface height')
    try:
        with np.errstate(over='raise', invalid='raise'):
            initial_volume = float(np.sum(initial.ravel()*geometry.areas))
    except FloatingPointError as error:
        raise ValueError('Initial standing water exceeds finite storage volume') from error
    stored = np.zeros(len(hierarchy.nodes)+1); extra = stored.copy()
    for node in hierarchy.nodes:
        cells = hierarchy.cells(node.id)
        head = surface[cells] if node.spill_m is None else np.minimum(surface[cells], node.spill_m)
        stored[node.id] = np.sum(geometry.areas[cells]*np.maximum(head-z[cells], 0.))
        extra[node.id] = np.sum(geometry.areas[cells]*np.maximum(head-np.maximum(z[cells], node.birth_m), 0.))
    rebuilt = _paint_depth(geometry, stored, extra)
    # This is an in-memory float64 contract. Do not silently normalize a
    # malformed saved float32 lake into a different physical initial state.
    if not np.allclose(rebuilt, initial, rtol=1e-12, atol=1e-8):
        raise ValueError('Initial standing water must form level pools below their outlets')
    return stored, extra, initial_volume


def _fill(geometry, water_m3, initial_depth_m=None, record_spills=False):
    z, mask = geometry.elevation, geometry.land
    source = np.asarray(water_m3, dtype=float)
    if (source.shape != z.shape or not np.isfinite(source).all()
            or (source < 0).any()):
        raise ValueError('Surface-water input must be finite nonnegative m3 per cell')
    try:
        with np.errstate(over='raise', invalid='raise'):
            source_volume = float(source.sum())
    except FloatingPointError as error:
        raise ValueError('Total surface-water input must be finite') from error
    hierarchy = geometry.hierarchy
    count = len(hierarchy.nodes)
    # A hillslope may feed two real receivers. Accumulate both branches before
    # grouping their terminal volumes; the D8 winner is only a canonical path,
    # not the catchment of every drop. Existing water still initializes strata
    # separately below and is not poured through this source graph again.
    accumulated = geometry.split_flow.accumulate(source).ravel()
    direct = np.bincount(hierarchy.owner.ravel()[geometry._sinks],
                        weights=accumulated[geometry._sinks], minlength=count+1)
    ocean = float(direct[0]); direct[0] = 0.
    initial_volume = 0.
    stored = np.zeros(count + 1); extra = np.zeros(count + 1)
    if initial_depth_m is not None:
        stored, extra, initial_volume = _initial_storage(geometry, initial_depth_m)
    if not math.isfinite(initial_volume+source_volume):
        raise ValueError('Combined initial storage and new water must be finite')
    capacities = np.array([0.] + [n.capacity_m3 if n.capacity_m3 is not None
                                 else math.inf for n in hierarchy.nodes])
    full = np.zeros(count+1, dtype=bool)
    finite = np.isfinite(capacities)
    full[finite] = capacities[finite]-stored[finite] <= (
        32*np.finfo(float).eps*np.maximum(capacities[finite], 1.))
    transfers = [] if record_spills else None

    def active_pool(node_id):
        # Full children may share a rising parent, including zero-height
        # intermediate joins. Climb iteratively, without recursion limits.
        while hierarchy.nodes[node_id - 1].parent > 0:
            parent = hierarchy.nodes[node_id - 1].parent
            if not all(full[c] for c in hierarchy.nodes[parent - 1].children):
                break
            node_id = parent
        return node_id

    def record_transfer(path, volume, source_storage, receiving_pool=None):
        if transfers is None:
            return
        event = SpillTransfer(path, volume, source_storage)
        args = {}
        if receiving_pool is not None:
            node = hierarchy.nodes[receiving_pool-1]
            cells = hierarchy.cells(receiving_pool)
            # Use the exact topological state already established by filling.
            # Inverting a zero-height full join can return birth minus one ulp.
            if full[receiving_pool] and node.spill_m is not None:
                head = node.spill_m
            elif node.children and extra[receiving_pool] <= 0:
                head = node.birth_m
            else:
                head = _water_level(z.ravel()[cells], geometry.areas[cells],
                                    stored[receiving_pool], node.spill_m)
            args = dict(receiving_pool=receiving_pool, receiving_head_m=head)
        channel = spill_channel(geometry, event, **args)
        transfers.append(replace(event, channel_at_start=channel))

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
            for path in geometry.spill_routes(current):
                target = path.terminal
                if not mask.ravel()[target]:
                    record_transfer(path, volume, float(stored[current]))
                    ocean += volume; volume = 0.; break
                target_id = active_pool(int(hierarchy.owner.ravel()[target]))
                if target_id not in visited:
                    record_transfer(path, volume, float(stored[current]), target_id)
                    destination = target_id; break
            if volume <= 0:
                break
            if destination is None:
                raise ValueError('Full basins have no reachable unvisited spill destination')
            current = destination

    depth = _paint_depth(geometry, stored, extra)
    retained = math.fsum(stored[n.id] for n in hierarchy.nodes if n.parent <= 0)
    return StorageResult(depth, ocean, retained, source_volume, initial_volume,
                         tuple(transfers) if transfers is not None else None)


def _paint_depth(geometry, stored, extra):
    z, hierarchy = geometry.elevation, geometry.hierarchy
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
    depth = depth.reshape(z.shape); depth.setflags(write=False)
    return depth
