"""Directed dry-flow evidence and reaches on a verified finite water cycle.

Both native runoff branches and dry spill tails retain interval m3. Hydraulic
pool connectors stay in timed spill records; they are not fake uphill rivers.
Reaches stop at every join/split and retain per-edge discharge, not a uniform
flow assigned to the whole polyline. This is not a permanent-river forecast.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib

import numpy as np

from .finite_lake_catalogue import catalogue_water_cycle, FiniteLakeCatalogue


@dataclass(frozen=True)
class FiniteChannelReach:
    id: str  # exact geometry namespace + path checksum
    cells: np.ndarray
    edge_indices: np.ndarray
    upstream_reaches: tuple[int, ...]
    downstream_reaches: tuple[int, ...]  # bifurcations are not collapsed


@dataclass(frozen=True)
class FiniteChannelGraph:
    catalogue: FiniteLakeCatalogue
    edges: np.ndarray  # sorted native flat cell pairs, (E,2), int64
    runoff_volume_m3: np.ndarray  # elapsed substep x edge, float64
    spill_volume_m3: np.ndarray
    reaches: tuple[FiniteChannelReach, ...]
    recorded_array_bytes: int
    model_version: int = 1
    scope: str = ('Positive dry-flow edges during elapsed supplied intervals; '
                  'not all rivers, instantaneous discharge, permanence or future seasons. '
                  'Moving lake contacts and hydraulic transfers remain timed records.')

    def edge_discharge_m3s(self, interval):
        """Mean over this actual substep; never annualized or instantaneous."""
        if type(interval) is not int or not 0 <= interval < len(self.catalogue.recovery.frames):
            raise ValueError('Channel discharge needs an elapsed interval index')
        seconds = self.catalogue.recovery.frames[interval].duration_seconds
        with np.errstate(over='raise', invalid='raise', divide='raise'):
            try:
                rates = (self.runoff_volume_m3[interval] + self.spill_volume_m3[interval]) / seconds
            except FloatingPointError as error:
                raise ValueError('Channel discharge exceeds finite numeric range') from error
        rates.setflags(write=False)
        return rates


def _interval_edges(geometry, flow):
    """Gather actual positive branch volumes and retain duplicate-edge sums."""
    size = geometry.land.size; keys = []; volumes = []
    for values, receivers in ((flow.runoff_edge_a_m3, geometry.split_flow.receiver_a),
                              (flow.runoff_edge_b_m3, geometry.split_flow.receiver_b)):
        first = np.flatnonzero(values.ravel() > 0)
        second = receivers.ravel()[first]
        keys.append(first * size + second)
        volumes.append(values.ravel()[first])
    keys = np.concatenate(keys); volumes = np.concatenate(volumes)
    order = np.argsort(keys, kind='stable'); keys = keys[order]; volumes = volumes[order]
    unique, starts = np.unique(keys, return_index=True)
    amounts = np.add.reduceat(volumes, starts) if starts.size else np.empty(0, dtype='<f8')
    spill_keys = flow.spill_edges[:, 0] * size + flow.spill_edges[:, 1]
    return unique, amounts, spill_keys, flow.spill_edge_m3


def _reaches(edges, size, namespace):
    """Partition a DAG at every source, terminus, join and split."""
    first, second = edges.T
    incoming = np.bincount(second, minlength=size)
    outgoing = np.bincount(first, minlength=size)
    single = np.full(size, -1, dtype='<i8')
    single[first] = np.arange(len(edges))
    starts = np.flatnonzero((incoming[first] != 1) | (outgoing[first] != 1))
    visited = np.zeros(len(edges), dtype=bool); paths = []
    for start in starts:
        current = int(start); cells = [int(first[current])]; indices = []
        while True:
            if visited[current]:
                raise ValueError('Finite channel reach partition repeats an edge')
            visited[current] = True; indices.append(current)
            cell = int(second[current]); cells.append(cell)
            if incoming[cell] != 1 or outgoing[cell] != 1:
                break
            current = int(single[cell])
        path = np.asarray(cells, dtype='<i8'); ids = np.asarray(indices, dtype='<i8')
        path.setflags(write=False); ids.setflags(write=False)
        paths.append((path, ids))
    if not visited.all():
        raise ValueError('Finite channel edges do not form a complete acyclic reach partition')
    starts_at = {}; ends_at = {}
    for number, (cells, _) in enumerate(paths):
        starts_at.setdefault(int(cells[0]), []).append(number)
        ends_at.setdefault(int(cells[-1]), []).append(number)
    return tuple(FiniteChannelReach('channel:' + namespace + ':' + hashlib.sha256(cells.tobytes()).hexdigest(),
        cells, ids, tuple(ends_at.get(int(cells[0]), ())), tuple(starts_at.get(int(cells[-1]), ())))
        for cells, ids in paths)


def channel_graph_water_cycle(session, state, *, max_events=100000,
                              max_record_bytes=512 * 1024**2):
    """Compose observed lakes, elapsed flows and a shared native reach graph.

    Records include all positive hillslope/channel edges, leaving river display
    selection explicit. No threshold drops flow, largest-branch substitution,
    old filled-surface routing or annual proxy reach semantics enter here.
    End-of-interval lake paint must not be mistaken for interval-wide wetness.
    """
    catalogue = catalogue_water_cycle(session, state, max_events=max_events,
                                      max_record_bytes=max_record_bytes)
    geometry = session.geometry; size = geometry.land.size
    intervals = [_interval_edges(geometry, frame.water.channel_flow) for frame in catalogue.recovery.frames]
    keys = np.unique(np.concatenate([values for row in intervals for values in (row[0], row[2])])) if intervals else np.empty(0, dtype='<i8')
    count = len(keys); frames = len(intervals)
    # Exact matrix/edge payload plus lower bound on complete reach paths.
    minimum = catalogue.recorded_array_bytes + count * (16 + frames * 16 + 16)
    if minimum > max_record_bytes:
        raise ValueError('Finite channel graph arrays exceed the configured byte budget')
    edges = np.column_stack((keys // size, keys % size)).astype('<i8')
    runoff = np.zeros((frames, count), dtype='<f8'); spill = runoff.copy()
    for index, (runoff_keys, amounts, spill_keys, spill_amounts) in enumerate(intervals):
        runoff[index, np.searchsorted(keys, runoff_keys)] = amounts
        spill[index, np.searchsorted(keys, spill_keys)] = spill_amounts
    if edges.size:
        first, second = edges.T
        rank = np.empty(size, dtype='<i8'); rank[geometry.split_flow.order] = np.arange(size)
        if (np.any(first == second) or np.any(rank[first] >= rank[second])
                or np.any(geometry.surface_heads.ravel()[second] > geometry.surface_heads.ravel()[first])
                or not np.all(np.any(geometry.adjacent[:, first] == second, axis=0))):
            raise ValueError('Finite public dry-flow graph must descend adjacent native DAG edges')
    reaches = _reaches(edges, size, catalogue.geometry_sha256)
    recorded_bytes = catalogue.recorded_array_bytes + edges.nbytes + runoff.nbytes + spill.nbytes + sum(
        reach.cells.nbytes + reach.edge_indices.nbytes for reach in reaches)
    if recorded_bytes > max_record_bytes:
        raise ValueError('Finite channel graph arrays exceed the configured byte budget')
    if not np.isfinite(runoff).all() or not np.isfinite(spill).all():
        raise ValueError('Finite channel graph volumes exceed finite numeric range')
    for values in (edges, runoff, spill): values.setflags(write=False)
    session.validate(state)
    return FiniteChannelGraph(catalogue, edges, runoff, spill, reaches, recorded_bytes)
