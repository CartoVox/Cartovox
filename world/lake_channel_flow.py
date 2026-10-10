"""Dry channel volumes on the finite solver's actual shoreline clock.

Local runoff stops at receiving water or a genuine pit. Pool transfers remain
separate hydraulic connectors; only their dry descending tails become channel
edges. Volumes are interval totals in m3, not annual rates or river permanence.
This supplies the replacement graph adapter, not the production river catalogue.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .depression_paths import spill_channel


@dataclass(frozen=True)
class ChannelFlow:
    runoff_edge_a_m3: np.ndarray
    runoff_edge_b_m3: np.ndarray
    captured_runoff_m3: np.ndarray
    ocean_runoff_m3: np.ndarray
    pool_runoff_m3: np.ndarray
    spill_edges: np.ndarray
    spill_edge_m3: np.ndarray
    runoff_m3: float
    relative_closure: float


def validate_channel_flow(geometry, step, runoff_m3):
    """Replay cell budgets and dry edges without trusting recorder totals.

    Timed spill endpoints delimit constant-wet-footprint segments. Their
    midpoint therefore selects exactly the dry channel for positive elapsed
    time, including a receiver that is dry only at the starting instant.
    This validates recorded transient flow, not a periodic or production world.
    """
    flow = step.channel_flow
    if flow is None:
        raise ValueError('No finite channel flow was recorded')
    shape = geometry.land.shape
    fields = []
    for name in ('runoff_edge_a_m3', 'runoff_edge_b_m3', 'captured_runoff_m3', 'ocean_runoff_m3'):
        array = np.asarray(getattr(flow, name))
        if array.shape != shape or not np.isfinite(array).all() or (array < 0).any():
            raise ValueError('Recorded channel volumes must be finite nonnegative native fields')
        fields.append(array.ravel())
    edge_a, edge_b, captured, ocean = fields
    if np.any(captured[~geometry.land.ravel()]) or np.any(ocean[geometry.land.ravel()]):
        raise ValueError('Captured lake and ocean runoff must match their domains')
    source = np.broadcast_to(np.asarray(runoff_m3, dtype=float), shape)
    wet = np.asarray(step.wet_time_fraction)
    if (not np.isfinite(source).all() or (source < 0).any() or np.any(source[~geometry.land])
            or wet.shape != shape or not np.isfinite(wet).all()
            or (wet < 0).any() or (wet > 1. + 1e-12).any()):
        raise ValueError('Recorded channel source or wet occupation is malformed')
    accepted = getattr(step, 'runoff_source_m3', None)
    if accepted is None:
        local = (source * (1. - wet)).ravel()
    else:
        accepted = np.asarray(accepted)
        if (accepted.shape != shape or not np.isfinite(accepted).all()
                or (accepted < 0).any() or np.any(accepted[~geometry.land])
                or np.any(accepted > source * (1. + 1e-12))):
            raise ValueError('Recorded accepted runoff source is malformed')
        # Integrate dry source directly. Subtracting a near-one rounded wet
        # fraction invents or loses water when multiplied by a large runoff.
        local = accepted.ravel()
    incoming = np.zeros(local.size)
    for volume, receiver, fraction in ((edge_a, geometry.split_flow.receiver_a, geometry.split_flow.fraction_a),
                                      (edge_b, geometry.split_flow.receiver_b, geometry.split_flow.fraction_b)):
        targets = receiver.ravel()
        active = volume > 0
        if np.any((targets[active] < 0) | (fraction.ravel()[active] <= 0)):
            raise ValueError('Recorded runoff uses an absent native branch')
        ids = np.flatnonzero(active)
        if (np.any(geometry.surface_heads.ravel()[targets[ids]] > geometry.surface_heads.ravel()[ids])
                or not np.all(np.any(geometry.adjacent[:, ids] == targets[ids], axis=0))):
            raise ValueError('A dry runoff edge must descend native ground or a flat')
        np.add.at(incoming, targets[active], volume[active])
    residual = local + incoming - edge_a - edge_b - captured - ocean
    if (not np.isfinite(residual).all()
            or np.any(np.abs(residual) > 1e-10 * np.maximum(1., np.abs(local) + incoming))):
        raise ValueError('Recorded channel cell budgets disagree with wet-time sources')
    pools = np.asarray(flow.pool_runoff_m3)
    if (pools.shape != (len(geometry.hierarchy.nodes) + 1,) or not np.isfinite(pools).all()
            or (pools < 0).any() or pools[0] != 0
            or not math.isclose(math.fsum(pools), math.fsum(captured), rel_tol=1e-10, abs_tol=1e-8)):
        raise ValueError('Recorded pool input totals disagree with captured runoff')
    if (not math.isclose(math.fsum(local), step.runoff_m3, rel_tol=1e-10, abs_tol=1e-8)
            or flow.runoff_m3 != step.runoff_m3):
        raise ValueError('Recorded channel source total disagrees with the finite budget')
    expected = {}
    ocean_spill = 0.
    for event in step.spills:
        transfer = event.transfer; path = transfer.path
        if not 0 <= event.start_fraction < event.end_fraction <= 1 or not transfer.volume_m3 > 0:
            raise ValueError('Recorded spill clock or volume is malformed')
        tail = list(path.cells[path.crest_end:])
        start = transfer.channel_at_start
        if start.receiving_pool is None:
            covered = ~geometry.land.ravel()[tail]
            ocean_spill = math.fsum((ocean_spill, transfer.volume_m3))
        else:
            if event.receiving_start_head_m is None or event.receiving_end_head_m is None:
                raise ValueError('Recorded spill is missing receiving head provenance')
            head = event.receiving_start_head_m / 2. + event.receiving_end_head_m / 2.
            members = geometry.hierarchy.cells(start.receiving_pool)
            covered = np.isin(tail, members) & (geometry.elevation.ravel()[tail] < head)
        first_wet = np.flatnonzero(covered)
        if first_wet.size:
            tail = tail[:int(first_wet[0]) + 1]
        for first, second in zip(tail[:-1], tail[1:]):
            edge = (first, second)
            if (geometry.surface_heads.ravel()[second] > geometry.surface_heads.ravel()[first]
                    or second not in geometry.adjacent[:, first]):
                raise ValueError('A dry spill edge must descend native ground or a flat')
            expected[edge] = math.fsum((expected.get(edge, 0.), transfer.volume_m3))
    edges, volumes = np.asarray(flow.spill_edges), np.asarray(flow.spill_edge_m3)
    if (edges.shape != (len(expected), 2) or edges.dtype.kind not in 'iu'
            or volumes.shape != (len(expected),) or not np.isfinite(volumes).all()
            or (volumes <= 0).any() or list(map(tuple, edges)) != sorted(expected)):
        raise ValueError('Recorded dry spill graph disagrees with timed paths')
    if not np.allclose(volumes, [expected[key] for key in sorted(expected)], rtol=1e-12, atol=1e-8):
        raise ValueError('Recorded dry spill volumes disagree with timed transfers')
    if not math.isclose(math.fsum((math.fsum(ocean), ocean_spill)), step.ocean_m3, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError('Recorded boundary flow disagrees with the finite ocean budget')
    return {'runoff_m3': math.fsum(local), 'captured_runoff_m3': math.fsum(captured),
            'direct_ocean_runoff_m3': math.fsum(ocean), 'ocean_spill_m3': ocean_spill,
            'maximum_cell_residual_m3': float(np.abs(residual).max()),
            'dry_spill_edges': len(expected)}


class _PoolFlow:
    """A native split-flow subgraph, prepared once per active hierarchy node."""
    def __init__(self, geometry, cells, rank):
        self.cells = np.sort(cells)
        flow = geometry.split_flow
        self.order = np.argsort(rank[self.cells], kind='stable')
        self.edges = []
        for receiver, fraction in ((flow.receiver_a, flow.fraction_a),
                                   (flow.receiver_b, flow.fraction_b)):
            targets = receiver.ravel()[self.cells]
            shares = fraction.ravel()[self.cells]
            local = np.searchsorted(self.cells, targets)
            inside = (local < self.cells.size)
            inside &= self.cells[np.minimum(local, self.cells.size - 1)] == targets
            # A native dry branch from a depression must stay within its node.
            # A water-covered source can stop an otherwise outward edge.
            self.edges.append((local, shares, inside))

    def route(self, sources, wet):
        result = sources.copy()
        edges = [np.zeros(result.size), np.zeros(result.size)]
        for cell in self.order:
            if wet[cell]:
                continue
            for number, (targets, shares, inside) in enumerate(self.edges):
                if shares[cell] <= 0:
                    continue
                if not inside[cell]:
                    if result[cell] > 0:
                        raise ValueError('Dry runoff escapes the active pool geometry')
                    continue
                volume = result[cell] * shares[cell]
                edges[number][cell] = volume
                result[targets[cell]] += volume
        outgoing = edges[0] + edges[1]
        capture = np.where(wet | (outgoing == 0), result, 0.)
        return edges, capture


class _ChannelRecorder:
    """Integrate flow without changing the finite solver's physics or events."""
    def __init__(self, geometry, runoff):
        self.geometry = geometry
        self.runoff = runoff.reshape(geometry.land.shape)
        self.edges = [np.zeros(geometry.land.size), np.zeros(geometry.land.size)]
        self.capture = np.zeros(geometry.land.size)
        self.ocean = np.zeros(geometry.land.size)
        self.pools = np.zeros(len(geometry.hierarchy.nodes) + 1)
        self.prepared = {}
        self.rank = np.empty(geometry.land.size, dtype=np.int64)
        self.rank[geometry.split_flow.order] = np.arange(self.rank.size)

    def record(self, member, results, horizons, duration, external):
        geometry = self.geometry
        shape = geometry.land.shape
        flow = geometry.split_flow
        # First gather hillslope inputs at their first active-pool cell,
        # retaining their actual entry location rather than only pit totals.
        outside = np.where(member.reshape(shape) == 0, self.runoff, 0.)
        accumulated = flow.accumulate(outside, stop_mask=(member > 0).reshape(shape)).ravel()
        for number, fraction in enumerate((flow.fraction_a, flow.fraction_b)):
            self.edges[number] += np.where(member == 0, accumulated * fraction.ravel(), 0.) * duration
        land = geometry.land.ravel()
        self.ocean[~land] += accumulated[~land] * duration
        for node, result in results.items():
            if node not in self.prepared:
                self.prepared[node] = _PoolFlow(geometry, geometry.hierarchy.cells(node), self.rank)
            graph = self.prepared[node]
            cells = graph.cells
            entry = accumulated[cells]
            if not math.isclose(math.fsum(entry), external[node], rel_tol=1e-10, abs_tol=1e-8):
                raise ValueError('First shoreline entries disagree with the finite pool input')
            ground = geometry.elevation.ravel()[cells]
            local = self.runoff.ravel()[cells]
            for piece in result.segments:
                elapsed = (piece.end_fraction - piece.start_fraction) * horizons[node]
                level = (piece.start_level_m + piece.end_level_m) / 2.
                below = ground < level
                variants = [(below, 1.)]
                if piece.shelf_wet_fraction:
                    if piece.start_level_m != piece.end_level_m:
                        raise ValueError('Fractional wet occupation needs a stationary shoreline')
                    variants = [(below, piece.shelf_dry_fraction),
                                (ground <= level, piece.shelf_wet_fraction)]
                for wet, share in variants:
                    sources = np.where(wet, 0., local) + entry
                    edges, capture = graph.route(sources, wet)
                    scale = elapsed * share
                    for number in range(2):
                        self.edges[number][cells] += edges[number] * scale
                    self.capture[cells] += capture * scale
                    self.pools[node] += math.fsum(capture) * scale

    def finish(self, spills, expected_runoff):
        geometry = self.geometry
        dry_spill = {}
        for event in spills:
            start = event.transfer.channel_at_start
            args = {}
            if start.receiving_pool is not None:
                args['receiving_pool'] = start.receiving_pool
                if event.receiving_start_head_m is None or event.receiving_end_head_m is None:
                    raise ValueError('Timed dry flow requires the actual receiving heads')
                args['receiving_head_m'] = event.receiving_start_head_m / 2. + event.receiving_end_head_m / 2.
            channel = spill_channel(geometry, event.transfer, **args)
            path = list(channel.dry_cells)
            if channel.inlet_edge is not None:
                path.append(channel.inlet_edge[1])
            for source, target in zip(path[:-1], path[1:]):
                edge = (source, target)
                dry_spill[edge] = math.fsum((dry_spill.get(edge, 0.), event.transfer.volume_m3))
        captured = math.fsum(self.capture)
        ocean = math.fsum(self.ocean)
        relative = abs(math.fsum((captured, ocean, -expected_runoff))) / max(expected_runoff, 1.)
        if relative > 1e-10:
            raise ValueError('Recorded dry flow does not close with finite runoff sources')
        keys = sorted(dry_spill)
        edges = np.array(keys, dtype=np.int64).reshape(-1, 2)
        volumes = np.array([dry_spill[key] for key in keys])
        shape = geometry.land.shape
        arrays = [*(a.reshape(shape) for a in self.edges), self.capture.reshape(shape),
                  self.ocean.reshape(shape), self.pools, edges, volumes]
        for array in arrays:
            if not np.isfinite(array).all():
                raise ValueError('Recorded channel flow exceeds finite numeric range')
            array.setflags(write=False)
        return ChannelFlow(*arrays, expected_runoff, relative)
