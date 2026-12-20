"""Conservative split flow on actual terrain, with genuine pit terminals.

The gradient/45-degree bracketing follows the production D-infinity-style
approximation. Only physically descending brackets survive; native D8/flat
routing supplies the fallback. Ocean head is its water surface, not seabed.
Production rivers, discharge and lakes take one of the two branches per cell
(the channel forest, world/settled_water.py) and accumulate on it with
``forest_accumulate``; the split itself feeds the finite storage reference.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np

from .depression_hierarchy import native_drainage
from .surface_water_boundary import surface_heads
from .surface_topology import heading_sectors, neighbours, step_lengths_m
from .progress import checkpoint


@dataclass(frozen=True)
class SplitDrainage:
    receiver_a: np.ndarray
    receiver_b: np.ndarray
    fraction_a: np.ndarray
    fraction_b: np.ndarray
    order: np.ndarray
    max_slope_m_m: np.ndarray
    angle_rad: np.ndarray
    _layer_cells: np.ndarray = field(repr=False)
    _layer_offsets: np.ndarray = field(repr=False)

    def accumulate(self, sources, *, stop_mask=None):
        """Accumulate nonnegative extensive quantities; optional leading batches.

        Units are those of the caller (m3, m2, ...); no time/area conversion is
        implicit. Inputs and cached geometry remain untouched on every call.
        Ocean sources stay at the absorbing boundary rather than re-enter land.
        An optional native boolean stop mask retains incoming water at those
        cells. It changes accumulation only, never the cached terrain graph.
        """
        values = np.asarray(sources, dtype=float)
        shape = self.receiver_a.shape
        if (values.ndim < 2 or values.shape[-2:] != shape
                or not np.isfinite(values).all() or (values < 0).any()):
            raise ValueError('Flow sources must be finite nonnegative values on the native grid')
        result = values.reshape(-1, self.receiver_a.size).copy()
        stopped = None
        if stop_mask is not None:
            stopped = np.asarray(stop_mask)
            if stopped.shape != shape or stopped.dtype.kind != 'b':
                raise ValueError('Flow stop mask must be boolean on the native grid')
            stopped = stopped.ravel()
        edges = [(self.receiver_a.ravel(), self.fraction_a.ravel()),
                 (self.receiver_b.ravel(), self.fraction_b.ravel())]
        with np.errstate(over='raise', invalid='raise'):
            try:
                for index, (start, end) in enumerate(zip(self._layer_offsets[:-1], self._layer_offsets[1:])):
                    if not index % 128:
                        checkpoint()
                    cells = self._layer_cells[start:end]
                    for receivers, fractions in edges:
                        active = fractions[cells] > 0
                        if stopped is not None:
                            active &= ~stopped[cells]
                        selected = cells[active]
                        np.add.at(result, (slice(None), receivers[selected]),
                                  result[:, selected] * fractions[selected])
            except FloatingPointError as error:
                raise ValueError('Accumulated surface flow exceeds finite numeric range') from error
        return result.reshape(values.shape)


def split_drainage(grid, elevation, land, *, ocean_level_m=0., native=None,
                   redirect=None, bifurcations=None, turn=None, adjacent=None):
    """Build immutable actual-ground routing; native may reuse this grid's forest.

    ``redirect`` is ``(cells, receivers)``: cells on a line the author says
    carries a river send all their water to the next cell of the line
    (world/river_inclusion.py). Those edges are checked below like every
    other, so a redirect can never climb or run against a flat's order.

    ``bifurcations`` is a delta's distributary plan (``cells``,
    ``receiver_a``/``fraction_a``, ``receiver_b``/``fraction_b``, from
    world/delta_building.py): those cells send their water down the stated
    branches in the stated shares, which sum to one. They are checked below
    like every other edge.

    ``turn`` turns each cell's heading by that many eighths of a circle
    before the two neighbours bracketing it are taken (the erosion passes,
    world/erosion_flow.py). Only descending brackets survive, as without it.
    """
    heads = surface_heads(grid, elevation, land, ocean_level_m)
    native = native if native is not None else native_drainage(
        grid, elevation, land, ocean_level_m=ocean_level_m, adjacent=adjacent)
    shape = heads.shape; count = heads.size
    adjacent = neighbours(grid) if adjacent is None else adjacent
    step = step_lengths_m(grid, adjacent)
    height = heads.ravel(); land_flat = np.asarray(land).ravel()
    land_cells = np.flatnonzero(land_flat)
    land_height = height[land_cells]
    max_slope = np.zeros(count)
    steepest = np.zeros(land_cells.size)
    for neighbour, distance in zip(adjacent, step):
        length = np.broadcast_to(distance, height.shape)[land_cells]
        slope = (land_height - height[neighbour[land_cells]]) / np.maximum(length, 1e-9)
        np.maximum(steepest, slope, out=steepest)
    max_slope[land_cells] = steepest
    de, dn = grid.gradient(heads)
    # Bracketed by the neighbours that actually lie either side of the
    # heading on the ground (GR4, world/surface_topology.heading_sectors).
    sector = heading_sectors(grid, de, dn).ravel()[land_cells]
    if turn is not None:
        sector += np.broadcast_to(np.asarray(turn, dtype=float).ravel(), height.shape)[land_cells]
    lower = np.floor(sector)
    first = lower.astype(int) % 8
    targets = np.vstack((adjacent[first, land_cells], adjacent[(first+1) % 8, land_cells]))
    fraction = sector - lower
    shares = np.where(height[targets] < land_height, np.vstack((1-fraction, fraction)), 0.)
    total = shares.sum(axis=0)
    np.divide(shares, total, out=shares, where=total > 0)
    fallback = total <= 0
    targets[0, fallback] = native.receiver.ravel()[land_cells[fallback]]
    shares[0, fallback] = targets[0, fallback] >= 0
    receivers = np.full((2, count), -1, dtype=np.int64)
    weights = np.zeros((2, count))
    receivers[:, land_cells] = targets
    weights[:, land_cells] = shares
    cells = np.arange(count)
    if redirect is not None:
        lines, targets = redirect
        receivers[0, lines] = targets
        weights[0, lines] = 1.
        weights[1, lines] = 0.
    if bifurcations is not None and len(bifurcations["cells"]):
        split = np.asarray(bifurcations["cells"], dtype=np.int64)
        shares = np.vstack((bifurcations["fraction_a"], bifurcations["fraction_b"]))
        if (not np.isfinite(shares).all() or (shares < 0).any()
                or not np.allclose(shares.sum(axis=0), 1.0, rtol=0., atol=1e-12)):
            raise ValueError('A distributary split must share all of its water')
        receivers[0, split] = bifurcations["receiver_a"]
        receivers[1, split] = bifurcations["receiver_b"]
        weights[:, split] = shares
    receivers[weights <= 0] = -1
    # The reported direction follows the retained branches, not an invalid
    # gradient direction that was discarded at a rim or replaced on a flat.
    lat = grid.lat2d.ravel(); lon = grid.lon2d.ravel()
    routed = np.flatnonzero((weights > 0).any(axis=0))
    target = np.maximum(receivers[:, routed], 0)
    delta_lon = lon[target] - lon[routed]
    east = np.sin(delta_lon)*np.cos(lat[target])
    north = (np.cos(lat[routed])*np.sin(lat[target])
             - np.sin(lat[routed])*np.cos(lat[target])*np.cos(delta_lon))
    length = np.maximum(np.hypot(east, north), 1e-30)
    live_weights = weights[:, routed]
    angle = np.zeros(count)
    angle[routed] = np.mod(np.arctan2(np.sum(live_weights*east/length, axis=0),
                                      np.sum(live_weights*north/length, axis=0)), 2*np.pi)
    angle = angle.reshape(shape)

    # Prove the reused order for every live branch, including native flat
    # fallback. A wrong external forest cannot silently corrupt accumulation.
    order = np.asarray(native.order, dtype=np.int64).copy()
    # A permutation of the cells: every index in range, each exactly once
    # (counted, not sorted: PERF-S7c).
    if (order.shape != (count,) or (count and (order.min() < 0 or order.max() >= count))
            or not np.all(np.bincount(order, minlength=count) == 1)):
        raise ValueError('Native flow order must contain every cell exactly once')
    rank = np.empty(count, dtype=np.int64); rank[order] = cells
    for receiver, weight in zip(receivers, weights):
        active = weight > 0; source = cells[active]; target = receiver[active]
        if ((target < 0).any() or (target >= count).any()
                or np.any(height[target] > height[source])
                or np.any(rank[target] <= rank[source])
                or not np.all(np.any(adjacent[:, source] == target[None, :], axis=0))):
            raise ValueError('Every live flow edge must descend actual ground or an ordered native flat')

    # Cells in one layer cannot feed one another. NumPy's indexed scatter
    # handles their shared downstream destinations without losing contributions.
    # A cell's layer is its longest path from a cell nothing drains into:
    # peeled a round at a time (Kahn), each round one vectorised step.
    live = weights > 0
    indegree = np.bincount(receivers[live], minlength=count)
    frontier = routed[indegree[routed] == 0]
    # The same peeling, compiled (world/ground_kernel.py): a live edge is
    # exactly a receiver >= 0 here, as the line above that cleared the rest
    # made it.
    from . import ground_kernel
    peeled = ground_kernel.layers(receivers, frontier)
    if peeled is not None:
        level = peeled[0]
        checkpoint()
    else:
        level = np.zeros(count, dtype=np.int64)
        depth = 0
        while frontier.size:
            if not depth % 128:
                checkpoint()
            level[frontier] = depth
            targets = receivers[:, frontier][live[:, frontier]]
            if not targets.size:
                break
            np.subtract.at(indegree, targets, 1)
            targets = np.unique(targets)
            frontier = targets[indegree[targets] == 0]
            depth += 1
    counted = ground_kernel.by_level(routed, level)
    if counted is not None:
        layer_cells = counted[0]
    else:
        layer_cells = routed[np.argsort(level[routed], kind='stable')]
    offsets = np.r_[0, np.flatnonzero(np.diff(level[layer_cells]))+1, len(layer_cells)]
    max_slope = max_slope.reshape(shape)
    arrays = [receivers[0].reshape(shape), receivers[1].reshape(shape),
              weights[0].reshape(shape), weights[1].reshape(shape), order,
              max_slope, angle, layer_cells, offsets]
    for value in arrays:
        value.setflags(write=False)
    return SplitDrainage(*arrays)


def forest_layers(down, branches=None):
    """Contributor-before-receiver layers of a one-receiver forest (-1: none).

    ``branches`` is ``(cells, targets, shares)``: the few cells (a delta's
    distributary branches) that also send a share of their water to a
    second cell. Raises on a cycle. Cells in one layer never feed one
    another, so an indexed scatter per layer moves every contribution
    exactly once.
    """
    down = np.asarray(down, dtype=np.int64).ravel()
    valid = down >= 0
    indegree = np.bincount(down[valid], minlength=down.size)
    second = np.full(down.size, -1, dtype=np.int64)
    if branches is not None and len(branches[0]):
        second[np.asarray(branches[0], dtype=np.int64)] = branches[1]
        indegree += np.bincount(second[second >= 0], minlength=down.size)
    frontier = np.flatnonzero(indegree == 0)
    # The same layers, compiled (world/ground_kernel.py): each is the cells
    # of one round, ascending, as np.unique leaves a frontier.
    from . import ground_kernel
    peeled = ground_kernel.layers(np.vstack((down, second)), frontier)
    if peeled is not None:
        level, seen = peeled
        if seen != down.size:
            raise ValueError('Channel routing contains a cycle')
        counted = ground_kernel.by_level(np.arange(down.size, dtype=np.int64), level)
        if counted is not None:
            cells, starts = counted
            return [cells[starts[k]:starts[k + 1]] for k in range(starts.size - 1)]
    layers = []
    seen = 0
    while frontier.size:
        layers.append(frontier)
        seen += frontier.size
        targets = np.concatenate((down[frontier], second[frontier]))
        targets = targets[targets >= 0]
        if not targets.size:
            break
        np.subtract.at(indegree, targets, 1)
        unique = np.unique(targets)
        frontier = unique[indegree[unique] == 0]
    if seen != down.size:
        raise ValueError('Channel routing contains a cycle')
    return layers


def forest_accumulate(down, sources, *, stop=None, layers=None, branches=None):
    """Accumulate nonnegative sources (leading batches allowed) along ``down``.

    Each cell hands everything it holds to its one receiver, except that a
    branch cell (``branches`` = ``(cells, targets, shares)``) hands its
    share to the second cell and the rest on; a cell with no receiver, or
    one in the boolean ``stop`` mask, keeps what arrives. Units are the
    caller's. ``layers`` may reuse ``forest_layers(down, branches)``.
    """
    down = np.asarray(down, dtype=np.int64).ravel()
    values = np.asarray(sources, dtype=float)
    result = values.reshape(-1, down.size).copy()
    passes = down >= 0
    if stop is not None:
        passes &= ~np.asarray(stop, dtype=bool).ravel()
    second = np.full(down.size, -1, dtype=np.int64)
    share = np.zeros(down.size)
    if branches is not None and len(branches[0]):
        cells = np.asarray(branches[0], dtype=np.int64)
        second[cells] = branches[1]
        share[cells] = branches[2]
    if layers is None:
        layers = forest_layers(down, branches)
    _accumulate_forest(result, down, second, share, passes, layers)
    return result.reshape(values.shape)


def _accumulate_forest(result, down, second, share, passes, layers, within=None):
    """Scatter in canonical order, optionally rebuilding selected receivers.

    A selected receiver still needs contributions from unselected tributaries.
    Capture the whole layer before either scatter, just as in the full solve.
    """
    for index, layer in enumerate(layers):
        if not index % 128:
            checkpoint()
        cells = layer[passes[layer]]
        if within is not None:
            sends = within[down[cells]]
            branched = second[cells] >= 0
            sends[branched] |= within[second[cells[branched]]]
            cells = cells[sends]
            if not cells.size:
                continue
        held = result[:, cells]
        split = second[cells] >= 0
        primary = slice(None) if within is None else within[down[cells]]
        np.add.at(result, (slice(None), down[cells[primary]]),
                  held[:, primary] * (1. - share[cells[primary]]))
        if within is not None:
            split[split] &= within[second[cells[split]]]
        if split.any():
            np.add.at(result, (slice(None), second[cells[split]]), held[:, split] * share[cells[split]])
