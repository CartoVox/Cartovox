"""Shared-clock exchange on the actual nested depression geometry.

This replacement reference integrates simultaneous sources, losses and spill
rates. Full siblings join, receding connected pools split at their birth saddle,
and each pool integrates its shoreline events under the shared topology clock. It does not replace
production Hydrology, model water travel time, ice or returned groundwater.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import numpy as np

from .depression_storage import _initial_storage, _water_level
from .depression_paths import SpillTransfer, SpillChannel, spill_channel
from .reservoir_exchange import _PreparedReservoir
from .progress import checkpoint
from .lake_channel_flow import ChannelFlow, _ChannelRecorder


@dataclass(frozen=True)
class TimedSpill:
    start_fraction: float
    end_fraction: float
    transfer: SpillTransfer
    channel_at_end: SpillChannel
    receiving_start_head_m: float | None = None
    receiving_end_head_m: float | None = None


@dataclass(frozen=True)
class CoupledWaterStep:
    depth_m: np.ndarray
    wet_time_fraction: np.ndarray
    initial_storage_m3: float
    runoff_m3: float
    direct_rain_m3: float
    evaporation_m3: float
    seepage_m3: float
    ocean_m3: float
    final_storage_m3: float
    relative_closure: float
    events: int
    spills: tuple[TimedSpill, ...] | None = None
    channel_flow: ChannelFlow | None = None
    runoff_source_m3: np.ndarray | None = None


def _sum(values):
    try:
        result = math.fsum(values)
    except OverflowError as error:
        raise ValueError('Coupled water budget exceeds finite numeric range') from error
    if not math.isfinite(result):
        raise ValueError('Coupled water budget exceeds finite numeric range')
    return result


def advance_coupled_storage(geometry, initial_depth_m, *, runoff_m3, rain_m,
                            evaporation_m, seepage_m, record_spills=False, max_events=100000,
                            record_channel_flow=False):
    """Integrate constant original-interval forcing, stopping at every event.

    Inputs have the existing storage units: runoff m3/cell, rain/evaporation/
    seepage metres over a normalized interval. Positive spill is contemporaneous
    net water, never initial standing storage. Dry runoff follows native split
    flow; wet rain replaces it. Native contact order defines tied spill choices.
    record_channel_flow retains hillslope/shoreline interval volumes and timed
    spills together, without changing the clock or promoting a public river.
    """
    if (isinstance(max_events,(bool,np.bool_)) or not isinstance(max_events,(int,np.integer))
            or max_events <= 0):
        raise ValueError('Coupled storage needs a positive integer event bound')
    shape = geometry.land.shape
    def field(value, name):
        try:
            result = np.broadcast_to(np.asarray(value, dtype=float), shape).copy()
        except (TypeError, ValueError) as error:
            raise ValueError(f'{name} must match the coupled storage grid') from error
        if not np.isfinite(result).all() or (result < 0).any():
            raise ValueError(f'{name} must be finite and nonnegative')
        return result
    depth = field(initial_depth_m, 'Initial depth')
    runoff = field(runoff_m3, 'Runoff volume').ravel()
    rain = field(rain_m, 'Rain depth').ravel()
    evap = field(evaporation_m, 'Evaporation depth').ravel()
    seep = field(seepage_m, 'Seepage depth').ravel()
    if np.any(runoff[~geometry.land.ravel()]):
        raise ValueError('Terrestrial runoff requires land cells')
    stored, extra, initial = _initial_storage(geometry, depth)
    hierarchy = geometry.hierarchy; nodes = hierarchy.nodes
    z = geometry.elevation.ravel(); area = geometry.areas
    # Finite capacities are computed with the same hypsometry as exchange,
    # not the sweep's differently ordered moments.
    cells_cache = {}; capacity = {}; birth_volume = {};prepared = {}
    def cells(node_id):
        if node_id not in cells_cache:cells_cache[node_id] = hierarchy.cells(node_id)
        return cells_cache[node_id]
    def volume_at(node_id, level):
        ids = cells(node_id)
        return _sum(area[ids]*np.maximum(level-z[ids], 0.))
    for node in nodes:
        capacity[node.id] = math.inf if node.spill_m is None else volume_at(node.id,node.spill_m)
        birth_volume[node.id] = volume_at(node.id,node.birth_m)
    active = {}
    pending = [n.id for n in nodes if n.parent <= 0]
    while pending:
        n = pending.pop(); node = nodes[n-1]
        if node.children and extra[n] <= 0:pending.extend(node.children)
        else:active[n] = float(stored[n])
    for n in active:
        if (math.isfinite(capacity[n]) and abs(active[n]-capacity[n]) <=
                32*np.finfo(float).eps*max(capacity[n],1.)):
            active[n] = capacity[n]
    levels = {}
    wet_time = np.zeros(z.size)
    budgets = [[] for _ in range(5)]  # runoff, rain, evaporation, seepage, ocean
    raw_spills = [] if record_spills or record_channel_flow else None
    channel_recorder = _ChannelRecorder(geometry, runoff) if record_channel_flow else None
    runoff_source = np.zeros(z.size) if record_channel_flow else None
    last_spill = {};full_exchange = {};stationary_exchange = {}
    elapsed = 0.; event_count = 0

    def head(n):
        if n in levels:return levels[n]
        if active[n] == capacity[n] and nodes[n-1].spill_m is not None:
            return nodes[n-1].spill_m
        return _water_level(z[cells(n)],area[cells(n)],active[n],nodes[n-1].spill_m)

    def merge_full_children():
        # Parent ids follow their children; one ascending pass also handles
        # nested zero-height joins. Exact boundary states are established below.
        for node in nodes:
            if (node.children and all(c in active and active[c] == capacity[c] for c in node.children)):
                for child in node.children:
                    active.pop(child);levels.pop(child,None)
                active[node.id] = birth_volume[node.id];levels[node.id] = node.birth_m

    def context():
        member = np.zeros(z.size,np.int32)
        for n in active:member[cells(n)] = n
        # Outside active pool geometry is still dry. Its hillslope input can
        # branch, but cannot bypass a wet pool to a different terminal: descent
        # from a depression's cells remains in that depression's subtree.
        external_source = np.where(member == 0,runoff,0.).reshape(shape)
        accumulated = geometry.split_flow.accumulate(external_source).ravel()
        sink_members = member[geometry._sinks]
        direct = np.bincount(sink_members,weights=accumulated[geometry._sinks],minlength=len(nodes)+1)
        external = {n:float(direct[n]) for n in active}
        ocean_rate = float(direct[0])
        return member,external,ocean_rate,float(external_source.sum())

    def reservoir(n):
        if n not in prepared:
            ids = cells(n)
            prepared[n] = _PreparedReservoir(z[ids],area[ids],runoff_m3=runoff[ids],
                rain_m=rain[ids],evaporation_m=evap[ids],seepage_m=seep[ids],
                spill_level_m=nodes[n-1].spill_m)
        return prepared[n]

    def exchange(n, external, duration, stop=None):
        def scale(unit):
            fields = ('external_inflow_m3','runoff_m3','rain_m3','evaporation_m3','seepage_m3','outflow_m3')
            totals = {key:getattr(unit,key)*duration for key in fields}
            residual = _sum((unit.initial_storage_m3,totals['external_inflow_m3'],totals['runoff_m3'],
                totals['rain_m3'],-totals['evaporation_m3'],-totals['seepage_m3'],-totals['outflow_m3'],-unit.final_storage_m3))
            supply = _sum((unit.initial_storage_m3,totals['external_inflow_m3'],totals['runoff_m3'],totals['rain_m3']))
            piece = replace(unit.segments[0],**totals)
            return replace(unit,relative_closure=abs(residual)/max(supply,1.),segments=(piece,),**totals)

        # Only a full, non-receding pool has a constant wet footprint and
        # outlet rate throughout this interval. Cache its immutable unit-rate
        # result against exact incoming forcing, scoped to this one step. A
        # requested lower saddle cannot be reached by a stationary full pool.
        if n in full and net[n] >= 0 and stop != nodes[n-1].spill_m:
            cached = full_exchange.get(n)
            if cached is None or cached[0] != external:
                unit = reservoir(n).advance(initial_storage_m3=active[n],external_inflow_m3=external,
                    initial_level_m=levels.get(n),
                    record_segments=True)
                full_exchange[n] = (external,unit)
            else:unit = cached[1]
            if unit.level_m == nodes[n-1].spill_m:
                return scale(unit)
        # An empty/pinned pool may likewise have a stationary shoreline. Reuse
        # only a complete unit interval that independently demonstrated one
        # constant segment and exactly unchanged storage. Incoming flow, storage
        # or known head changes invalidate it; no approximate equilibrium test.
        cached = stationary_exchange.get(n)
        if cached is not None:
            forcing,unit = cached
            if (external == forcing and active[n] == unit.initial_storage_m3
                    and levels.get(n,unit.level_m) == unit.level_m and stop != unit.level_m):
                return scale(unit)
        result = reservoir(n).advance(initial_storage_m3=active[n],external_inflow_m3=external,
            initial_level_m=levels.get(n),stop_level_m=stop,duration=duration,record_segments=True)
        if (duration == 1. and not result.stop_reached and len(result.segments) == 1
                and result.initial_storage_m3 == result.final_storage_m3
                and result.segments[0].start_level_m == result.segments[0].end_level_m):
            stationary_exchange[n] = (external,result)
        return result

    while elapsed < 1.:
        checkpoint()
        if event_count >= max_events:
            raise ValueError(f'Coupled storage event bound reached at interval fraction {elapsed}')
        merge_full_children()
        # A pool exactly at its birth may be rising, pinned or separating.
        # Compute timed incoming spill before deciding: local losses alone do
        # not establish that a receiving connected pool must split.
        while True:
            member, external, direct_ocean, dry_runoff = context()
            full = {n for n in active if math.isfinite(capacity[n]) and active[n] == capacity[n]}
            incoming = {n:0. for n in active}; outgoing = {n:0. for n in active}
            net = {}
            for n in full:
                ids = cells(n); wet = z[ids] < nodes[n-1].spill_m
                net[n] = _sum((external[n],_sum(runoff[ids][~wet]),
                    _sum(area[ids][wet]*rain[ids][wet]),-_sum(area[ids][wet]*evap[ids][wet]),
                    -_sum(area[ids][wet]*seep[ids][wet])))
            routes = []; boundary_rate = direct_ocean
            # Route signed full-pool balances. A full receiving pool consumes
            # supply against its simultaneous loss before passing the remainder.
            # Empty/lower pools accept incoming rate, not a whole-interval pulse.
            for source in sorted(full):
                rate = max(0.,net[source]); net[source] -= rate
                current = source; visited = set()
                while rate > 0:
                    visited.add(current); destination = None
                    for path in geometry.spill_routes(current):
                        target = int(member[path.terminal])
                        if target == 0:
                            destination = (path,0);break
                        if target not in visited:
                            destination = (path,target);break
                    if destination is None:
                        raise ValueError('Full coupled pools have no unvisited spill destination')
                    path,target = destination
                    routes.append((current,target,path,rate))
                    outgoing[current] += rate
                    if target == 0:
                        boundary_rate += rate;break
                    incoming[target] += rate
                    if target not in full:break
                    deficit = max(0.,-net[target]); accepted = min(rate,deficit)
                    net[target] += accepted; rate -= accepted
                    current = target
            # Do not immediately rejoin a separating saddle at this same clock.
            # After positive elapsed time at least one child has receded.
            separating = []
            for n in active:
                node = nodes[n-1]
                if node.children and active[n] == birth_volume[n]:
                    forecast = exchange(n,external[n]+incoming[n],1.)
                    if forecast.segments[0].end_level_m < node.birth_m:separating.append(n)
            if not separating:break
            for n in separating:
                active.pop(n);levels.pop(n,None)
                for child in nodes[n-1].children:
                    active[child] = capacity[child];levels[child] = nodes[child-1].spill_m
        remaining = 1.-elapsed
        forecasts = {}
        for n in active:
            node = nodes[n-1]; stop = node.birth_m if node.children and active[n] > birth_volume[n] else None
            forecasts[n] = exchange(n,external[n]+incoming[n],remaining,stop)
        # Internal shoreline changes only this reservoir's local exchange.
        # Global rescheduling is needed when geometry changes or a new outlet
        # starts spilling, not at every independent cell-height crossing.
        boundaries = {}
        for n,forecast in forecasts.items():
            node = nodes[n-1]; fraction = 1.; target = None
            if forecast.stop_reached:
                fraction = forecast.elapsed_fraction;target = node.birth_m
            elif node.spill_m is not None:
                for segment in forecast.segments:
                    if segment.start_level_m != node.spill_m and segment.end_level_m == node.spill_m:
                        fraction = segment.end_fraction;target = node.spill_m;break
            boundaries[n] = (fraction,target)
        first_end = min([value[0] for value in boundaries.values()]+[1.])
        duration = remaining*first_end
        end = 1. if first_end == 1. else elapsed+duration
        if not end > elapsed:
            raise ValueError('Coupled event duration is below the clock resolution')
        results = {};horizons = {}
        for n,forecast in forecasts.items():
            fraction,target = boundaries[n]
            if fraction == first_end and target is not None:
                # Use the original horizon to stop at the exact first boundary.
                result = exchange(n,external[n]+incoming[n],remaining,target)
            else:
                result = exchange(n,external[n]+incoming[n],duration)
            results[n] = result;levels[n] = result.level_m
            horizons[n] = remaining if result.stop_reached else duration
            # Inverting volume later must preserve a known exact topological
            # level. Capacity at a boundary uses the same arithmetic as input.
            if result.level_m == nodes[n-1].spill_m:active[n] = capacity[n]
            elif nodes[n-1].children and result.level_m == nodes[n-1].birth_m:active[n] = birth_volume[n]
            else:active[n] = result.final_storage_m3
            wet_time[cells(n)] += result.wet_time_fraction*horizons[n]
            if runoff_source is not None:
                runoff_source[cells(n)] += runoff[cells(n)]*result.dry_time_fraction*horizons[n]
            for i,key in enumerate(('runoff_m3','rain_m3','evaporation_m3','seepage_m3')):
                budgets[i].append(getattr(result,key))
            if not math.isclose(result.outflow_m3,outgoing[n]*duration,rel_tol=1e-11,abs_tol=1e-8):
                raise ValueError('Timed pool outflow disagrees with routed net spill')
        budgets[0].append(dry_runoff*duration);budgets[4].append(boundary_rate*duration)
        if channel_recorder is not None:
            runoff_source[member == 0] += runoff[member == 0]*duration
            channel_recorder.record(member, results, horizons, duration, external)
        if raw_spills is not None:
            for source,target,path,rate in routes:
                recipient = target if target else source
                # Clip the receiving shoreline at each of its own exact local
                # segments. Other pools' independent shelves need no new trace.
                for piece in results[recipient].segments:
                    start = elapsed+piece.start_fraction*horizons[recipient]
                    stop = end if piece.end_fraction == results[recipient].elapsed_fraction else elapsed+piece.end_fraction*horizons[recipient]
                    if not stop > start:
                        raise ValueError('Timed spill segment is below the clock resolution')
                    key = (path,target)
                    stationary = target == 0 or piece.start_level_m == piece.end_level_m
                    previous = last_spill.get(key)
                    if (stationary and previous is not None and previous['stationary']
                            and previous['end'] == start and previous['rate'] == rate
                            and (target == 0 or previous['end_head'] == piece.start_level_m)):
                        previous['end'] = stop
                        previous['volume'] = _sum((previous['volume'],rate*(stop-start)))
                    else:
                        row = dict(source=source,target=target,path=path,rate=rate,start=start,end=stop,
                            volume=rate*(stop-start),start_head=piece.start_level_m,end_head=piece.end_level_m,stationary=stationary)
                        raw_spills.append(row);last_spill[key] = row
        elapsed = end;event_count += 1
    result_depth = np.zeros(z.size)
    for n in active:
        level = head(n);result_depth[cells(n)] = np.maximum(level-z[cells(n)],0.)
    final = _sum(result_depth*area)
    runoff_total,rain_total,evap_total,seep_total,ocean_total = (_sum(values) for values in budgets)
    residual = _sum((initial,runoff_total,rain_total,-evap_total,-seep_total,-ocean_total,-final))
    relative = abs(residual)/max(_sum((initial,runoff_total,rain_total)),1.)
    result_depth = result_depth.reshape(shape);wet_time = wet_time.reshape(shape)
    result_depth.setflags(write=False);wet_time.setflags(write=False)
    spills = None
    if raw_spills is not None:
        spills = []
        for row in sorted(raw_spills,key=lambda r:(r['start'],r['source'],r['target'],r['end'])):
            target = row['target'];transfer = SpillTransfer(row['path'],row['volume'],capacity[row['source']])
            start_args = {} if target == 0 else dict(receiving_pool=target,receiving_head_m=row['start_head'])
            end_args = {} if target == 0 else dict(receiving_pool=target,receiving_head_m=row['end_head'])
            transfer = replace(transfer,channel_at_start=spill_channel(geometry,transfer,**start_args))
            spills.append(TimedSpill(row['start'],row['end'],transfer,spill_channel(geometry,transfer,**end_args),
                row['start_head'] if target else None,row['end_head'] if target else None))
    spills = tuple(spills) if spills is not None else None
    channel_flow = channel_recorder.finish(spills, runoff_total) if channel_recorder is not None else None
    if runoff_source is not None:
        runoff_source = runoff_source.reshape(shape);runoff_source.setflags(write=False)
    return CoupledWaterStep(result_depth,wet_time,initial,runoff_total,rain_total,evap_total,seep_total,
        ocean_total,final,relative,event_count,spills,channel_flow,runoff_source)
