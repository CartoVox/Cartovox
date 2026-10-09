"""Conservative seasonal snow and a minimum climatological starting store.

Water equivalent is in mm. Snowfall is added before degree-day melt. There is
no snow cap, ice conversion or invented sink. A snowfall surplus remains solid
storage; it cannot be called a repeating annual snowpack.
"""
from dataclasses import dataclass
import numpy as np

MODEL_VERSION = 2


@dataclass(frozen=True)
class SnowStep:
    initial_storage_mm: np.ndarray
    final_storage_mm: np.ndarray
    melt_mm: np.ndarray


@dataclass(frozen=True)
class SnowCycle(SnowStep):
    accumulation_mm_year: np.ndarray


def _inputs(snowfall_mm, melt_capacity_mm):
    snow = np.array(snowfall_mm, dtype=float, copy=True)
    capacity = np.array(melt_capacity_mm, dtype=float, copy=True)
    if (snow.ndim < 1 or not snow.shape[0] or capacity.shape != snow.shape
            or not np.isfinite(snow).all() or not np.isfinite(capacity).all()
            or (snow < 0).any() or (capacity < 0).any()):
        raise ValueError('Snowfall and melt capacity must be finite nonnegative matching seasonal depths')
    return snow, capacity


def _advance(snow, capacity, initial):
    storage = initial.copy()
    melt = np.empty_like(snow)
    with np.errstate(over='ignore', invalid='ignore'):
        for index, (inflow, potential) in enumerate(zip(snow, capacity)):
            charged = storage + inflow
            melt[index] = np.minimum(charged, potential)
            storage = charged - melt[index]
    if not np.isfinite(storage).all() or not np.isfinite(melt).all():
        raise ValueError('Seasonal snow exceeded finite numeric range')
    return storage, melt


def advance_snow(snowfall_mm, melt_capacity_mm, initial_storage_mm=0.):
    """Replay one finite sequence from an explicit starting store, without a cap."""
    snow, capacity = _inputs(snowfall_mm, melt_capacity_mm)
    initial = np.asarray(initial_storage_mm, dtype=float)
    if initial.shape == ():
        initial = np.full(snow.shape[1:], float(initial))
    elif initial.shape != snow.shape[1:]:
        raise ValueError('Initial snow must match the spatial grid')
    else:
        initial = initial.copy()
    if not np.isfinite(initial).all() or (initial < 0).any():
        raise ValueError('Initial snow must be finite and nonnegative')
    final, melt = _advance(snow, capacity, initial)
    for value in (initial, final, melt):
        value.setflags(write=False)
    return SnowStep(initial, final, melt)


def minimum_snow_cycle(snowfall_mm, melt_capacity_mm):
    """Initialize the limiting seasonal melt without arbitrary warm-up years.

    For d_i=snowfall_i-capacity_i, the annual map is F(S)=max(S+A,B),
    A=sum(d_i), B=F(0). If A<=0, B is the least repeating start. If A>0,
    no finite repeating state exists: start at the smallest store that can
    supply every season's melt capacity, max(0,-min(prefix_sum(d_i))). The
    resulting year's surplus A remains in final storage and is reported.
    This does not estimate accumulated ice age, glacier mass or ice flow.
    """
    snow, capacity = _inputs(snowfall_mm, melt_capacity_mm)
    empty_end, _ = _advance(snow, capacity, np.zeros(snow.shape[1:]))
    with np.errstate(over='ignore', invalid='ignore'):
        prefixes = np.cumsum(snow - capacity, axis=0)
        annual = prefixes[-1]
        minimum = np.maximum(-prefixes.min(axis=0), 0.)
        initial = np.where(annual > 0., minimum, empty_end)
    if not np.isfinite(prefixes).all() or not np.isfinite(initial).all():
        raise ValueError('Climatological snow exceeded finite numeric range')
    final, melt = _advance(snow, capacity, initial)
    accumulation = np.maximum(annual, 0.)
    for value in (initial, final, melt, accumulation):
        value.setflags(write=False)
    return SnowCycle(initial, final, melt, accumulation)
