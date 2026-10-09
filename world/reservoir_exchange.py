"""Event-based exchange for one connected reservoir with a fixed outlet.

Forcing totals refer to a unit time interval. Wet/dry cells change forcing at
their ground heights. A shoreline with opposing one-sided rates has fractional
wet occupation, derived from zero net storage change, rather than an arbitrary
whole-step state. This primitive does not compose merging basins or spill
networks; it is groundwork for the replacement seasonal storage reference.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .depression_storage import _water_level
from .progress import checkpoint


@dataclass(frozen=True)
class ExchangeSegment:
    start_fraction: float
    end_fraction: float
    start_level_m: float
    end_level_m: float
    external_inflow_m3: float
    runoff_m3: float
    rain_m3: float
    evaporation_m3: float
    seepage_m3: float
    outflow_m3: float


@dataclass(frozen=True)
class ReservoirExchange:
    level_m: float
    depth_m: np.ndarray
    wet_time_fraction: np.ndarray
    initial_storage_m3: float
    final_storage_m3: float
    external_inflow_m3: float
    runoff_m3: float
    rain_m3: float
    evaporation_m3: float
    seepage_m3: float
    outflow_m3: float
    relative_closure: float
    events: int
    segments: tuple[ExchangeSegment, ...] | None = None


def exchange_reservoir(ground_m, area_m2, *, initial_storage_m3,
                       external_inflow_m3=0., runoff_m3=0., rain_m=0.,
                       evaporation_m=0., seepage_m=0., spill_level_m=None,
                       record_segments=False):
    """Exchange water on a connected basin's hypsometry under constant rates.

    Every dry-cell runoff input must drain into this reservoir. External input
    excludes these cells and is held constant throughout the interval. A null
    outlet means closed storage. Geometry cannot merge/split during this call;
    callers must stop at such an event and compose the next reservoir state.
    """
    ground = np.asarray(ground_m, dtype=float)
    if ground.ndim != 1 or not ground.size or not np.isfinite(ground).all():
        raise ValueError('Reservoir ground must be a finite nonempty one-dimensional array')

    def field(value, name, positive=False):
        try:
            array = np.broadcast_to(np.asarray(value, dtype=float), ground.shape)
        except (ValueError, TypeError) as error:
            raise ValueError(f'{name} must match reservoir cells') from error
        if (not np.isfinite(array).all() or (array < 0).any()
                or (positive and (array <= 0).any())):
            raise ValueError(f'{name} must be finite and '+('positive' if positive else 'nonnegative'))
        return array

    area = field(area_m2, 'Reservoir area', True)
    inputs = np.asarray([initial_storage_m3, external_inflow_m3], dtype=float)
    if inputs.shape != (2,) or not np.isfinite(inputs).all() or (inputs < 0).any():
        raise ValueError('Initial storage and external inflow must be finite nonnegative scalars')
    initial, external = map(float, inputs)
    ceiling = None if spill_level_m is None else float(spill_level_m)
    if ceiling is not None and (not math.isfinite(ceiling) or np.any(ground > ceiling)):
        raise ValueError('Reservoir outlet must be finite and at or above its ground cells')
    order = np.argsort(ground, kind='stable'); z = ground[order]; areas = area[order]
    with np.errstate(over='raise', invalid='raise'):
        try:
            runoff = field(runoff_m3, 'Reservoir runoff')[order]
            rates = np.stack([runoff, field(rain_m, 'Reservoir rain')[order]*areas,
                              field(evaporation_m, 'Reservoir evaporation')[order]*areas,
                              field(seepage_m, 'Reservoir seepage')[order]*areas])
            cumulative = np.pad(np.cumsum(rates, axis=1), ((0,0),(1,0)))
            area_sum = np.r_[0., np.cumsum(areas)]
            capacity = math.inf if ceiling is None else math.fsum((ceiling-z)*areas)
        except (FloatingPointError, OverflowError) as error:
            raise ValueError('Reservoir exchange exceeds finite numeric range') from error
    if initial > capacity:
        raise ValueError('Initial storage exceeds the reservoir outlet capacity')
    # Reusing an exactly full state must begin at the outlet, not one ulp
    # below it after inverting the hypsometry in a different summation order.
    level = ceiling if ceiling is not None and initial == capacity else _water_level(z, areas, initial, ceiling)
    remaining = 1.; wet_time = np.zeros(z.size); fluxes = []; outflows = []
    events = 0
    segments = [] if record_segments else None

    def record(elapsed, start_level, end_level, values, outflow=0.):
        if segments is None:
            return
        start = segments[-1].end_fraction if segments else 0.
        end = 1. if elapsed == remaining else start+elapsed
        if end <= start:
            raise ValueError('Reservoir event duration is below the clock resolution')
        segments.append(ExchangeSegment(float(start), float(end), float(start_level),
            float(end_level), float(external*elapsed),
            *(float(v*elapsed) for v in values), float(outflow)))

    def flux(wet_count):
        values = cumulative[:, wet_count].copy()
        values[0] = cumulative[0, -1]-values[0]
        try:
            net = math.fsum((external, values[0], values[1], -values[2], -values[3]))
        except OverflowError as error:
            raise ValueError('Reservoir net flux exceeds finite numeric range') from error
        if not math.isfinite(net):
            raise ValueError('Reservoir net flux exceeds finite numeric range')
        return values, net

    while remaining > 0:
        checkpoint(); events += 1
        below = int(np.searchsorted(z, level, side='left'))
        above = int(np.searchsorted(z, level, side='right'))
        values, net = flux(below)
        if ceiling is not None and level >= ceiling and net >= 0:
            record(remaining, level, level, values, net*remaining)
            wet_time[:below] += remaining
            fluxes.append(values*remaining); outflows.append(net*remaining)
            remaining = 0.; break
        if above > below and net > 0:
            upper, upper_net = flux(above)
            if upper_net < 0:
                # At this shelf, neither permanently dry nor permanently wet
                # is self-consistent. The wet-time share balances its fluxes.
                scale = max(net, -upper_net)
                share = (net/scale)/(net/scale-upper_net/scale)
                wet_time[:below] += remaining
                wet_time[below:above] += share*remaining
                record(remaining, level, level, values*(1.-share)+upper*share)
                fluxes.append((values*(1.-share)+upper*share)*remaining)
                remaining = 0.; break
            below = above; values = upper; net = upper_net
        if net == 0:
            record(remaining, level, level, values)
            wet_time[:below] += remaining
            fluxes.append(values*remaining)
            remaining = 0.; break
        if below == 0:
            raise ValueError('A dry reservoir cannot have a negative water balance')
        if net > 0:
            boundary = float(z[below]) if below < z.size else math.inf
            if ceiling is not None:
                boundary = min(boundary, ceiling)
        else:
            boundary = float(z[below-1])
        speed = net/area_sum[below]
        time_to_boundary = (boundary-level)/speed
        elapsed = min(remaining, time_to_boundary)
        wet_time[:below] += elapsed; fluxes.append(values*elapsed)
        next_level = boundary if time_to_boundary <= remaining else level+speed*elapsed
        record(elapsed, level, next_level, values)
        level = next_level
        if not math.isfinite(level):
            raise ValueError('Reservoir level exceeds finite numeric range')
        remaining = max(0., remaining-elapsed)
    depth = np.maximum(level-ground, 0.)
    occupation = np.empty_like(wet_time); occupation[order] = wet_time
    try:
        with np.errstate(over='raise', invalid='raise'):
            final = math.fsum(depth*area)
        totals = [math.fsum(float(row[i]) for row in fluxes) for i in range(4)]
        outflow = math.fsum(outflows)
        supplied = math.fsum((initial, external, totals[0], totals[1]))
        residual = math.fsum((initial, external, totals[0], totals[1],
                              -totals[2], -totals[3], -outflow, -final))
    except (OverflowError, FloatingPointError) as error:
        raise ValueError('Reservoir budget exceeds finite numeric range') from error
    relative = abs(residual)/max(supplied, 1.)
    if not math.isfinite(final) or not math.isfinite(relative):
        raise ValueError('Reservoir budget exceeds finite numeric range')
    depth.setflags(write=False); occupation.setflags(write=False)
    return ReservoirExchange(level, depth, occupation, initial, final, external,
                             *totals, outflow, relative, events,
                             tuple(segments) if segments is not None else None)
