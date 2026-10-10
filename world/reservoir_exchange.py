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
    # For a stationary tied-height shelf, all its cells share this wet-time
    # fraction. Below-shelf cells stay wet; above-shelf cells stay dry.
    shelf_wet_fraction: float = 0.
    shelf_dry_fraction: float = 1.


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
    elapsed_fraction: float = 1.
    stop_reached: bool = False
    dry_time_fraction: np.ndarray | None = None


def exchange_reservoir(ground_m, area_m2, *, initial_storage_m3,
                       external_inflow_m3=0., runoff_m3=0., rain_m=0.,
                       evaporation_m=0., seepage_m=0., spill_level_m=None,
                       record_segments=False, stop_level_m=None, initial_level_m=None):
    """Exchange water on a connected basin's hypsometry under constant rates.

    Every dry-cell runoff input must drain into this reservoir. External input
    excludes these cells and is held constant throughout the interval. A null
    outlet means closed storage. Geometry cannot merge/split during this call;
    callers must stop at such an event and compose the next reservoir state.

    ``stop_level_m`` pauses at the first arrival at that level, including an
    initial equality. Forcing remains per original unit interval; flux totals
    and wet occupation cover only ``elapsed_fraction``. The caller owns the
    topology change and the remaining time, not an invented equilibrium.
    ``initial_level_m`` can retain a known exact event level when re-inverting
    its storage would round across a shoreline. Its hypsometric volume must
    agree with initial storage to float64 roundoff; it cannot repair a bad state.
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
    stop = None
    if stop_level_m is not None:
        value = np.asarray(stop_level_m)
        if value.shape != () or value.dtype.kind not in 'iuf':
            raise ValueError('Reservoir stop level must be a finite scalar within its storage range')
        stop = float(value)
        if (not math.isfinite(stop) or stop < float(ground.min())
                or (ceiling is not None and stop > ceiling)):
            raise ValueError('Reservoir stop level must be a finite scalar within its storage range')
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
    return _advance_reservoir(ground,area,z,areas,order,cumulative,area_sum,capacity,
        initial,external,ceiling,stop,record_segments,initial_level_m)


class _PreparedReservoir:
    """One immutable geometry/forcing snapshot for repeated reference events.

    Duration scales each original per-cell field before area multiplication
    and prefix sums, preserving the standalone primitive's arithmetic order.
    Water state, incoming flow and stop levels are validated on every advance.
    Nothing is reused across a new forcing snapshot or changed terrain.
    """
    def __init__(self, ground_m, area_m2, *, runoff_m3, rain_m,
                 evaporation_m, seepage_m, spill_level_m=None):
        ground = np.array(ground_m,dtype=float,copy=True)
        if ground.ndim != 1 or not ground.size or not np.isfinite(ground).all():
            raise ValueError('Reservoir ground must be a finite nonempty one-dimensional array')
        def field(value,name,positive=False):
            try:
                array = np.broadcast_to(np.asarray(value,dtype=float),ground.shape).copy()
            except (ValueError,TypeError) as error:
                raise ValueError(f'{name} must match reservoir cells') from error
            if (not np.isfinite(array).all() or (array < 0).any()
                    or (positive and (array <= 0).any())):
                raise ValueError(f'{name} must be finite and '+('positive' if positive else 'nonnegative'))
            return array
        area = field(area_m2,'Reservoir area',True)
        ceiling = None if spill_level_m is None else float(spill_level_m)
        if ceiling is not None and (not math.isfinite(ceiling) or np.any(ground > ceiling)):
            raise ValueError('Reservoir outlet must be finite and at or above its ground cells')
        order = np.argsort(ground,kind='stable');z = ground[order];areas = area[order]
        fields = tuple(field(value,name)[order] for value,name in (
            (runoff_m3,'Reservoir runoff'),(rain_m,'Reservoir rain'),
            (evaporation_m,'Reservoir evaporation'),(seepage_m,'Reservoir seepage')))
        with np.errstate(over='raise',invalid='raise'):
            try:
                area_sum = np.r_[0.,np.cumsum(areas)]
                capacity = math.inf if ceiling is None else math.fsum((ceiling-z)*areas)
            except (FloatingPointError,OverflowError) as error:
                raise ValueError('Reservoir exchange exceeds finite numeric range') from error
        forcing = np.stack(fields)
        for array in (ground,area,order,z,areas,area_sum,forcing):array.setflags(write=False)
        self.ground,self.area,self.order,self.z,self.areas = ground,area,order,z,areas
        self.area_sum,self.capacity,self.ceiling,self.fields = area_sum,capacity,ceiling,forcing

    def advance(self, *, initial_storage_m3, external_inflow_m3=0., duration=1.,
                record_segments=False, stop_level_m=None, initial_level_m=None):
        inputs = np.asarray([initial_storage_m3,external_inflow_m3,duration],dtype=float)
        if inputs.shape != (3,) or not np.isfinite(inputs).all() or (inputs < 0).any():
            raise ValueError('Reservoir state, inflow and duration must be finite nonnegative scalars')
        initial,external,elapsed = map(float,inputs)
        stop = None
        if stop_level_m is not None:
            value = np.asarray(stop_level_m)
            if value.shape != () or value.dtype.kind not in 'iuf':
                raise ValueError('Reservoir stop level must be a finite scalar within its storage range')
            stop = float(value)
            if (not math.isfinite(stop) or stop < float(self.z[0])
                    or (self.ceiling is not None and stop > self.ceiling)):
                raise ValueError('Reservoir stop level must be a finite scalar within its storage range')
        with np.errstate(over='raise',invalid='raise'):
            try:
                rates = self.fields*elapsed
                rates[1:] *= self.areas
                cumulative = np.empty((4,self.z.size+1))
                cumulative[:,0] = 0.
                np.cumsum(rates,axis=1,out=cumulative[:,1:])
                applied_external = external*elapsed
                if not math.isfinite(applied_external):raise OverflowError
            except (FloatingPointError,OverflowError) as error:
                raise ValueError('Reservoir exchange exceeds finite numeric range') from error
        return _advance_reservoir(self.ground,self.area,self.z,self.areas,self.order,
            cumulative,self.area_sum,self.capacity,initial,applied_external,self.ceiling,
            stop,record_segments,initial_level_m)


def _advance_reservoir(ground,area,z,areas,order,cumulative,area_sum,capacity,
                       initial,external,ceiling,stop,record_segments,initial_level_m):
    """Shared dynamic water solve after validated preparation; no cached state."""
    if initial > capacity:
        raise ValueError('Initial storage exceeds the reservoir outlet capacity')
    # Reusing an exactly full state must begin at the outlet, not one ulp
    # below it after inverting the hypsometry in a different summation order.
    level = None
    if initial_level_m is not None:
        supplied_level = np.asarray(initial_level_m)
        if supplied_level.shape != () or supplied_level.dtype.kind not in 'iuf':
            raise ValueError('Initial reservoir level must be a finite scalar within its storage range')
        supplied_level = float(supplied_level)
        if (not math.isfinite(supplied_level) or supplied_level < float(ground.min())
                or (ceiling is not None and supplied_level > ceiling)):
            raise ValueError('Initial reservoir level must be a finite scalar within its storage range')
        with np.errstate(over='raise', invalid='raise'):
            try:
                expected = math.fsum(np.maximum(supplied_level-ground,0.)*area)
            except (FloatingPointError, OverflowError) as error:
                raise ValueError('Initial reservoir level exceeds finite storage range') from error
        if abs(expected-initial) > 32*np.finfo(float).eps*max(expected,initial,np.finfo(float).tiny):
            raise ValueError('Initial reservoir level disagrees with its storage volume')
        level = supplied_level
    else:
        level = ceiling if ceiling is not None and initial == capacity else _water_level(z,areas,initial,ceiling)
    remaining = 1.; wet_time = np.zeros(z.size); dry_time = np.zeros(z.size); fluxes = []; outflows = []
    events = 0
    segments = [] if record_segments else None
    durations = []
    stopped = stop is not None and level == stop

    def record(elapsed, start_level, end_level, values, outflow=0., shelf_wet_fraction=0., shelf_dry_fraction=1.):
        durations.append(elapsed)
        if segments is None:
            return
        start = segments[-1].end_fraction if segments else 0.
        end = 1. if elapsed == remaining else start+elapsed
        if end <= start:
            raise ValueError('Reservoir event duration is below the clock resolution')
        segments.append(ExchangeSegment(float(start), float(end), float(start_level),
            float(end_level), float(external*elapsed),
            *(float(v*elapsed) for v in values), float(outflow), float(shelf_wet_fraction), float(shelf_dry_fraction)))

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

    while remaining > 0 and not stopped:
        checkpoint(); events += 1
        below = int(np.searchsorted(z, level, side='left'))
        above = int(np.searchsorted(z, level, side='right'))
        values, net = flux(below)
        if ceiling is not None and level >= ceiling and net >= 0:
            record(remaining, level, level, values, net*remaining)
            wet_time[:below] += remaining
            dry_time[below:] += remaining
            fluxes.append(values*remaining); outflows.append(net*remaining)
            remaining = 0.; break
        if above > below and net > 0:
            upper, upper_net = flux(above)
            if upper_net <= 0:
                # At this shelf, neither permanently dry nor permanently wet
                # is self-consistent. The wet-time share balances its fluxes.
                scale = max(net, -upper_net)
                share = (net/scale)/(net/scale-upper_net/scale)
                dry_share = (-upper_net/scale)/(net/scale-upper_net/scale)
                if share == 0 or (upper_net < 0 and dry_share == 0):
                    raise ValueError('Reservoir wet/dry balance exceeds float64 share range')
                wet_time[:below] += remaining
                wet_time[below:above] += share*remaining
                dry_time[below:above] += dry_share*remaining
                dry_time[above:] += remaining
                record(remaining, level, level, values*dry_share+upper*share,
                       shelf_wet_fraction=share, shelf_dry_fraction=dry_share)
                fluxes.append((values*dry_share+upper*share)*remaining)
                remaining = 0.; break
            below = above; values = upper; net = upper_net
        if net == 0:
            record(remaining, level, level, values)
            wet_time[:below] += remaining
            dry_time[below:] += remaining
            fluxes.append(values*remaining)
            remaining = 0.; break
        if below == 0:
            raise ValueError('A dry reservoir cannot have a negative water balance')
        if net > 0:
            boundary = float(z[below]) if below < z.size else math.inf
            if ceiling is not None:
                boundary = min(boundary, ceiling)
            if stop is not None and stop > level:
                boundary = min(boundary, stop)
        else:
            boundary = float(z[below-1])
            if stop is not None and stop < level:
                boundary = max(boundary, stop)
        speed = net/area_sum[below]
        time_to_boundary = (boundary-level)/speed
        elapsed = min(remaining, time_to_boundary)
        wet_time[:below] += elapsed; dry_time[below:] += elapsed; fluxes.append(values*elapsed)
        next_level = boundary if time_to_boundary <= remaining else level+speed*elapsed
        record(elapsed, level, next_level, values)
        level = next_level
        if not math.isfinite(level):
            raise ValueError('Reservoir level exceeds finite numeric range')
        remaining = max(0., remaining-elapsed)
        stopped = stop is not None and level == stop
    depth = np.maximum(level-ground, 0.)
    occupation = np.empty_like(wet_time); occupation[order] = wet_time
    dry_occupation = np.empty_like(dry_time); dry_occupation[order] = dry_time
    try:
        with np.errstate(over='raise', invalid='raise'):
            final = math.fsum(depth*area)
        elapsed_fraction = 1. if remaining == 0 else math.fsum(durations)
        totals = [math.fsum(float(row[i]) for row in fluxes) for i in range(4)]
        outflow = math.fsum(outflows)
        applied_external = external*elapsed_fraction
        supplied = math.fsum((initial, applied_external, totals[0], totals[1]))
        residual = math.fsum((initial, applied_external, totals[0], totals[1],
                              -totals[2], -totals[3], -outflow, -final))
    except (OverflowError, FloatingPointError) as error:
        raise ValueError('Reservoir budget exceeds finite numeric range') from error
    relative = abs(residual)/max(supplied, 1.)
    if not math.isfinite(final) or not math.isfinite(relative):
        raise ValueError('Reservoir budget exceeds finite numeric range')
    depth.setflags(write=False); occupation.setflags(write=False); dry_occupation.setflags(write=False)
    return ReservoirExchange(level, depth, occupation, initial, final, applied_external,
                             *totals, outflow, relative, events,
                             tuple(segments) if segments is not None else None,
                             elapsed_fraction, stopped, dry_occupation)
