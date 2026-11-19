"""Hydrologic terrain conditioning and basin topology.

This module contains the graph work beneath :mod:`world.hydrology`.  It is
deliberately independent from river styling and worldbook output: the same
conditioned surface and basin records must drive accumulation, lakes, exported
data, health checks, and every renderer.

The generated planet has no rectangular DEM edge.  Ocean cells are therefore
the drainage boundary and longitude/polar connectivity comes from ``Grid``'s
own neighbour implementation.
"""

from __future__ import annotations

from array import array as typed_array
from dataclasses import dataclass, field, replace
import heapq

import numpy as np

from . import flood_kernel
from .analysis import label_components


@dataclass(frozen=True)
class DepressionBasin:
    """A topographic depression and its lowest connection downstream."""

    id: int
    cells: np.ndarray
    area_km2: float
    pit: int
    spill_cell: int
    outlet_cell: int
    pit_elevation_m: float
    spill_elevation_m: float
    maximum_depth_m: float
    mean_depth_m: float
    conditioning: str
    parent_id: int = -1
    repair_proposal: str | None = None


@dataclass(frozen=True)
class LakeNode:
    """A solved standing-water body in the drainage graph."""

    id: int
    basin_id: int
    cells: np.ndarray
    regime: str
    hydrologically_open: bool
    level_m: float
    area_km2: float
    volume_km3: float
    maximum_depth_m: float
    pit: int
    spill_cell: int
    outlet_cell: int
    inflow_m3yr: float
    precipitation_m3yr: float
    evaporation_m3yr: float
    seepage_m3yr: float
    outflow_m3yr: float
    seasonal_outflow_m3yr: tuple[float, ...]
    storage_change_m3yr: float
    residence_time_years: float
    routing: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ConditioningResult:
    """Terrain fields and graph metadata produced by Priority-Flood."""

    filled_elevation: np.ndarray
    routing_elevation: np.ndarray
    depression_depth: np.ndarray
    depression_id: np.ndarray
    flood_parent: np.ndarray
    flat_distance: np.ndarray
    basins: tuple[DepressionBasin, ...]
    diagnostics: dict


def _neighbour_indices(grid) -> np.ndarray:
    indices = np.arange(grid.h * grid.w, dtype=np.int64).reshape(grid.h, grid.w)
    return grid.neighbors8(indices).reshape(8, -1)


def _coastal_land(grid, land: np.ndarray) -> np.ndarray:
    return land & (~grid.neighbors8(land).all(axis=0))


def _priority_flood_core(grid, elevation: np.ndarray,
                         land: np.ndarray, *, neighbours=None
                         ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fill land depressions outward from the ocean using a stable min-heap.

    Returns the filled elevation and a parent pointer for every routed land
    cell.  Parent pointers form a loop-free forest leading to the ocean even on
    perfectly flat filled surfaces; later stages do not need to invent a biased
    epsilon slope to decide which side of a flat drains first.
    """

    z = np.asarray(elevation, dtype=np.float64)
    L = np.asarray(land, dtype=bool)
    n = grid.h * grid.w
    if neighbours is None:
        neighbours = _neighbour_indices(grid)
    zf = z.reshape(-1)
    landf = L.reshape(-1)
    filled = zf.copy()
    parent = np.full(n, -1, dtype=np.int64)
    flat_distance = np.zeros(n, dtype=np.int32)
    visited = ~landf.copy()
    heap: list[tuple[float, int]] = []

    coast = np.flatnonzero(_coastal_land(grid, L).reshape(-1))
    if coast.size == 0:
        # A physically invalid all-land planet still receives deterministic
        # drainage toward its global low point instead of hanging forever.
        coast = np.array([int(np.argmin(zf))], dtype=np.int64)
    if flood_kernel.available() and np.isfinite(zf).all():
        # The compiled flood (world/flood_kernel.py) is the loop below, and
        # the coast's way to the sea is the loop's, a column per coast cell:
        # argmin's first lowest ocean neighbour, in neighbour order.
        around = neighbours[:, coast]
        sea = ~landf[around]
        lowest = np.where(sea, zf[around], np.inf).argmin(axis=0)
        reaches = sea.any(axis=0)
        parent[coast[reaches]] = around[lowest[reaches], np.flatnonzero(reaches)]
        visited[coast] = True
        swept = flood_kernel.priority_flood(neighbours, zf, visited | ~landf, parent,
                                            flat_distance, coast)
        if swept is not None:
            filled, parent, flat_distance = swept
            return (filled.reshape(z.shape), parent.reshape(z.shape),
                    flat_distance.astype(np.int32).reshape(z.shape))
        parent[:] = -1
        visited = ~landf.copy()

    for cell in coast:
        cell = int(cell)
        visited[cell] = True
        ocean_neighbours = neighbours[:, cell][~landf[neighbours[:, cell]]]
        if ocean_neighbours.size:
            parent[cell] = int(ocean_neighbours[np.argmin(zf[ocean_neighbours])])
        heapq.heappush(heap, (float(zf[cell]), cell))

    # The flood visits every land cell once in Python: read and write flat
    # typed arrays (Python scalars, no NumPy scalar per access). Same heap,
    # same keys, same order as before.
    degree = neighbours.shape[0]
    adjacent_of = typed_array('q', np.ascontiguousarray(neighbours.T, dtype=np.int64).tobytes())
    heights = typed_array('d', np.ascontiguousarray(zf, dtype=np.float64).tobytes())
    raised = typed_array('d', heights)
    parents = typed_array('q', parent.tobytes())
    distance = typed_array('q', flat_distance.astype(np.int64).tobytes())
    blocked = bytearray((visited | ~landf).astype(np.uint8).tobytes())
    pop, push = heapq.heappop, heapq.heappush
    while heap:
        level, cell = pop(heap)
        base = cell * degree
        for neighbour in adjacent_of[base:base + degree]:
            if blocked[neighbour]:
                continue
            blocked[neighbour] = 1
            ground = heights[neighbour]
            next_level = max(ground, level)
            raised[neighbour] = next_level
            parents[neighbour] = cell
            distance[neighbour] = (
                distance[cell] + 1 if abs(next_level - level) <= 1e-12 else 0)
            push(heap, (next_level, neighbour))

    filled = np.frombuffer(raised, dtype=np.float64).copy()
    parent = np.frombuffer(parents, dtype=np.int64).copy()
    flat_distance = np.frombuffer(distance, dtype=np.int64).astype(np.int32)
    return (filled.reshape(z.shape), parent.reshape(z.shape),
            flat_distance.reshape(z.shape))


def priority_flood(grid, elevation: np.ndarray,
                   land: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Public compatibility wrapper returning filled terrain and parents."""

    filled, parent, _flat_distance = _priority_flood_core(
        grid, elevation, land)
    return filled, parent


def _spill_edge(grid, cells: np.ndarray, mask: np.ndarray | None,
                elevation: np.ndarray, filled: np.ndarray, *, neighbours=None,
                parent=None, flat_distance=None, labels=None, label=None,
                ) -> tuple[int, int, float]:
    """Return the lowest inside/outside edge connecting a depression onward.

    The depression is ``mask``, or the cells of ``labels`` equal to
    ``label``: read cell by cell, without a whole-map mask per depression.
    """

    if neighbours is None:
        neighbours = _neighbour_indices(grid)
    flat_mask = mask.reshape(-1) if mask is not None else None
    flat_labels = labels.reshape(-1) if mask is None else None
    z = elevation.reshape(-1)
    f = filled.reshape(-1)
    best = None
    for cell in cells:
        inside = int(cell[0]) * grid.w + int(cell[1])
        # A lake releases after every cell in its basin in the flow order.
        # The lowest Priority-Flood key's parent is outside the depression;
        # choosing a merely equal-height rim neighbour can route back into it.
        candidates = ([np.asarray(parent).reshape(-1)[inside]] if parent is not None
                      else neighbours[:, inside])
        for outside in candidates:
            outside = int(outside)
            if outside < 0 or (flat_mask[outside] if flat_mask is not None
                               else flat_labels[outside] == label):
                continue
            # Filled level is the hydraulic saddle; original relief breaks ties
            # in favour of the least terrain alteration.
            saddle = max(float(f[inside]), float(f[outside]))
            alteration = max(0.0, saddle - min(float(z[inside]), float(z[outside])))
            distance = int(np.asarray(flat_distance).reshape(-1)[inside]) if flat_distance is not None else 0
            candidate = (saddle, distance, alteration, inside, outside)
            if best is None or candidate < best:
                best = candidate
    if best is None:
        inside = int(cells[0, 0]) * grid.w + int(cells[0, 1])
        return inside, inside, float(f.reshape(-1)[inside])
    return best[3], best[4], best[0]


def _conditioning_kind(cfg, area_km2: float, depth_m: float,
                       breach_steps: int) -> str:
    if (area_km2 <= float(cfg.hydro_micro_depression_area_km2)
            and depth_m <= float(cfg.hydro_micro_depression_depth_m)):
        return "fill"
    if (depth_m <= float(cfg.hydro_breach_max_depth_m)
            and breach_steps <= int(cfg.hydro_breach_max_length_cells)):
        return "breach"
    return "preserve"


def condition_terrain(grid, cfg, elevation: np.ndarray,
                      land: np.ndarray, *, propose_repairs=False) -> ConditioningResult:
    """Inventory real depressions; recommendations are never completed repairs.

    Remaining hollows are retained basin candidates. Only the explicit terrain
    repair caller requests fill/breach recommendations; it must apply real
    bounded ground changes before they can disappear from the next inventory.
    The retained filled surface is a routing potential for the existing annual
    lake proxy, not proof of a physical dry channel or finite-volume lake.
    """

    z = np.asarray(elevation, dtype=np.float64)
    L = np.asarray(land, dtype=bool)
    # Topology depends only on this grid, never on basin shape or rainfall.
    # Keep the table local: a later call may use a different grid or terrain.
    neighbours = _neighbour_indices(grid)
    filled, parent, flat_distance = _priority_flood_core(
        grid, z, L, neighbours=neighbours)
    depth = np.where(L, np.maximum(filled - z, 0.0), 0.0)
    candidate = L & (depth > float(cfg.hydro_depression_epsilon_m))
    # Only each hollow's cells, id and area are read: their centroids and
    # extents were measured for nothing on every fill (0.3 s at Quick).
    labels, components = label_components(grid, candidate, min_area_km2=0.0, describe=False)
    # Component labels are temporary grouping indices. Published identities
    # belong to the ground, so a distant new hollow cannot renumber this one.
    depression_id = np.full(z.shape, -1, dtype=np.int32)
    basins: list[DepressionBasin] = []
    routing = filled.copy()
    parent_flat = parent.reshape(-1)

    for component in components:
        cells = np.asarray(component["cells"], dtype=np.int64)
        ys, xs = cells[:, 0], cells[:, 1]
        flat = ys * grid.w + xs
        local_depth = depth[ys, xs]
        # Keep the repair solver's established tie order; the public anchor
        # uses the smallest cell among equally low cells independently of it.
        pit = int(flat[np.argmin(z[ys, xs])])
        anchor = int(flat[z[ys, xs] == z[ys, xs].min()].min())
        spill_cell, outlet_cell, spill_elevation = _spill_edge(
            grid, cells, None, z, filled, labels=labels, label=int(component["id"]),
            neighbours=neighbours, parent=parent, flat_distance=flat_distance)
        depression_id[ys, xs] = anchor

        # The Priority-Flood parent chain is also the least-fill escape path.
        # Its length determines whether a shallow obstruction is best treated as
        # a breached channel or retained as a real basin.
        breach_steps = 0
        cursor = pit
        seen = set()
        component_flat = set(int(value) for value in flat)
        while cursor in component_flat and cursor not in seen and breach_steps < grid.h * grid.w:
            seen.add(cursor)
            cursor = int(parent_flat[cursor])
            breach_steps += 1
            if cursor < 0:
                break

        proposal = _conditioning_kind(
            cfg, float(component["area_km2"]), float(local_depth.max()), breach_steps)
        kind = proposal if propose_repairs else 'preserve'
        if kind == "fill":
            routing[ys, xs] = filled[ys, xs]
        elif kind == "breach":
            # A repair recommendation, available only to the terrain cutter.
            # Production water routing must not treat this as a completed cut.
            routing[ys, xs] = z[ys, xs]
        else:
            # Preserved depressions become lake/endoreic nodes.  Their filled
            # surface is retained only as a routing potential toward the saddle.
            routing[ys, xs] = filled[ys, xs]

        basins.append(DepressionBasin(
            id=anchor,
            cells=cells,
            area_km2=float(component["area_km2"]),
            pit=pit,
            spill_cell=int(spill_cell),
            outlet_cell=int(outlet_cell),
            pit_elevation_m=float(z.reshape(-1)[pit]),
            spill_elevation_m=float(spill_elevation),
            maximum_depth_m=float(local_depth.max()),
            mean_depth_m=float(np.average(
                local_depth, weights=grid.cell_area_km2[ys, xs])),
            conditioning=kind,
            repair_proposal=proposal,
        ))

    # Link nested/serial depressions by walking from each outlet along the
    # Priority-Flood forest until another depression or the ocean is reached.
    # This turns a collection of polygons into the basin hierarchy needed for
    # lake chains and upstream-to-downstream water balances.
    labels_flat = depression_id.reshape(-1)
    updated: list[DepressionBasin] = []
    for basin in basins:
        cursor = int(basin.outlet_cell)
        seen = set()
        parent_id = -1
        while cursor >= 0 and cursor not in seen:
            seen.add(cursor)
            label = int(labels_flat[cursor])
            if label >= 0 and label != basin.id:
                parent_id = label
                break
            if not L.reshape(-1)[cursor]:
                break
            cursor = int(parent_flat[cursor])
        updated.append(replace(basin, parent_id=parent_id))
    basins = updated

    counts = {kind: sum(b.conditioning == kind for b in basins)
              for kind in ("fill", "breach", "preserve")}
    diagnostics = {
        'model_version': 2,
        'mode': 'repair_proposals' if propose_repairs else 'remaining_depressions',
        'repair_candidates': {kind: sum(b.repair_proposal == kind for b in basins)
                              for kind in ('fill', 'breach', 'preserve')},
        "model": "priority-flood depression hierarchy",
        "depression_count": len(basins),
        "filled_micro_depressions": counts["fill"],
        "breached_depressions": counts["breach"],
        "preserved_basins": counts["preserve"],
        "maximum_fill_depth_m": round(float(depth.max()), 3),
        "conditioned_area_km2": round(float(grid.cell_area_km2[candidate].sum()), 1),
    }
    return ConditioningResult(
        filled_elevation=filled,
        routing_elevation=routing,
        depression_depth=depth,
        depression_id=depression_id,
        flood_parent=parent,
        flat_distance=flat_distance,
        basins=tuple(basins),
        diagnostics=diagnostics,
    )
