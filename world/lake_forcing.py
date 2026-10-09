"""Explicit native seasonal forcing for the unintegrated storage reference.

Runoff is a per-season depth; climate rain is an annualised seasonal rate.
Confusing those units either applies orbital duration twice or not at all.
The loss laws below retain the existing hydrology's empirical coefficients,
evaluated per cell. This does not calibrate them or model lake ice/groundwater.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping

import numpy as np


@dataclass(frozen=True)
class StorageCycle:
    season_names: tuple[str, ...]
    season_weights: tuple[float, ...]
    steps_per_season: int
    steps: tuple[Mapping[str, np.ndarray], ...]


def prepare_storage_cycle(geometry, *, season_names, season_weights,
                          runoff_seasonal_mm, precipitation_rate_mm_year,
                          temperature_c, lake_evaporation_scale,
                          lake_seepage_mm_year, steps_per_season=1) -> StorageCycle:
    """Snapshot native fields and convert seasonal forcing to finite steps.

    No spatial interpolation or implicit annual fallback is allowed. Seasonal
    rates are held constant within each season; subdivisions preserve totals.
    Rain on existing water replaces land runoff in ``advance_storage``. All
    water precipitation is liquid here; frozen-lake stores are not represented.
    """
    names = tuple(season_names)
    if (not names or any(not isinstance(n, str) or not n.strip() for n in names)
            or len(set(names)) != len(names)):
        raise ValueError('Storage seasons need unique nonempty names')
    weights = np.asarray(season_weights, dtype=float)
    if (weights.shape != (len(names),) or not np.isfinite(weights).all()
            or (weights <= 0).any() or not np.isclose(weights.sum(), 1., rtol=0., atol=1e-12)):
        raise ValueError('Storage season weights must be positive and sum to one year')
    if (isinstance(steps_per_season, bool) or not isinstance(steps_per_season, int)
            or steps_per_season <= 0):
        raise ValueError('Storage subdivisions must be a positive integer')
    scales = np.asarray([lake_evaporation_scale, lake_seepage_mm_year], dtype=float)
    if scales.shape != (2,) or not np.isfinite(scales).all() or (scales < 0).any():
        raise ValueError('Storage loss scales must be finite nonnegative scalars')
    expected = (len(names), *geometry.land.shape)
    arrays = []
    for name, value, nonnegative in (
            ('Seasonal runoff', runoff_seasonal_mm, True),
            ('Seasonal precipitation rate', precipitation_rate_mm_year, True),
            ('Seasonal temperature', temperature_c, False)):
        values = np.asarray(value, dtype=float)
        if (values.shape != expected or not np.isfinite(values).all()
                or (nonnegative and (values < 0).any())):
            raise ValueError(f'{name} must be finite on the native season grid'
                             + (' and nonnegative' if nonnegative else ''))
        arrays.append(values)
    runoff, rain, temperature = arrays
    if np.any(runoff[:, ~geometry.land]):
        raise ValueError('Terrestrial seasonal runoff must be zero on ocean cells')
    area = geometry.areas.reshape(geometry.land.shape)
    annual_rain = np.tensordot(weights, rain, axes=1)
    seepage_rate = scales[1]*(.55 + .9*np.clip(1.-annual_rain/850., 0., 1.))
    steps = []
    for index, weight in enumerate(weights):
        duration = float(weight)/steps_per_season
        evaporation_rate = np.maximum(220., 520.+32.*np.maximum(temperature[index], 0.))
        step = {
            'runoff_m3': runoff[index]*area/(1000.*steps_per_season),
            'rain_m': rain[index]*duration/1000.,
            'evaporation_m': evaporation_rate*scales[0]*duration/1000.,
            'seepage_m': seepage_rate*duration/1000.,
        }
        for values in step.values():
            if not np.isfinite(values).all():
                raise ValueError('Seasonal storage conversion exceeded finite numeric range')
            values.setflags(write=False)
        # Immutable identical steps can share memory. Water state is never
        # cached here, and every value was allocated separately from the caller.
        steps.extend([MappingProxyType(step)]*steps_per_season)
    return StorageCycle(names, tuple(float(w) for w in weights), steps_per_season, tuple(steps))
