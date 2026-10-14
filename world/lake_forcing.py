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
    liquid_source: str = 'unpartitioned-precipitation-reference'


def prepare_storage_cycle(geometry, *, season_names, season_weights,
                          runoff_seasonal_mm, precipitation_rate_mm_year,
                          temperature_c, lake_evaporation_scale,
                          lake_seepage_mm_year, steps_per_season=1,
                          surface_liquid_seasonal_mm=None) -> StorageCycle:
    """Snapshot native fields and convert seasonal forcing to finite steps.

    No spatial interpolation or implicit annual fallback is allowed. Seasonal
    rates are held constant within each season; subdivisions preserve totals.
    Rain on existing water replaces land runoff in ``advance_storage``. All
    water precipitation is liquid in the legacy reference mode. A supplied
    surface_liquid_seasonal_mm replaces that input with seasonal rain-and-melt
    depths already duration weighted. Atmospheric rain still determines the
    existing aridity/seepage heuristic. Neither mode models lake ice/energy.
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
    liquid = None
    if surface_liquid_seasonal_mm is not None:
        liquid = np.asarray(surface_liquid_seasonal_mm, dtype=float)
        if (liquid.shape != expected or not np.isfinite(liquid).all() or (liquid < 0).any()
                or np.any(liquid[:, ~geometry.land])):
            raise ValueError('Seasonal liquid input must be finite nonnegative native land-only depths')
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
            'rain_m': (rain[index]*duration/1000. if liquid is None
                       else liquid[index]/(1000.*steps_per_season)),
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
    return StorageCycle(names, tuple(float(w) for w in weights), steps_per_season, tuple(steps),
                        'unpartitioned-precipitation-reference' if liquid is None
                        else 'rain-plus-shared-degree-day-snowmelt')


def prepare_hydrology_storage_cycle(geometry, hydrology, *, steps_per_season=1) -> StorageCycle:
    """Bridge actual production sources to the finite storage integration.

    Requires the same native terrain/land/cell metric and the actual model2
    snow/source records. Sealed runoff schema1 supplies full prompt-drain liquid;
    unmarked legacy objects retain sealed source exclusion. Direct liquid input
    is a separate water-footprint source. Finite StorageGeometry does not replay
    the annual solver's authored dry-hollow pass-through constraints. No old
    lake mask, invented starting pool, interpolation
    or unpartitioned cold-rain fallback is used. This prepares inputs, not a
    claim that storage/spill/public-graph integration is complete.
    """
    if (not np.array_equal(geometry.elevation, hydrology.elev)
            or not np.array_equal(geometry.land, hydrology.land)
            or not np.array_equal(geometry.areas.reshape(geometry.land.shape),
                                  np.asarray(hydrology.g.cell_area_km2) * 1e6)):
        raise ValueError('Finite storage requires the exact production terrain, land and cell metric')
    if (type(getattr(hydrology, 'surface_liquid_schema', None)) is not int
            or hydrology.surface_liquid_schema != 1
            or type(getattr(hydrology, 'snow_model_version', None)) is not int
            or hydrology.snow_model_version != 2):
        raise ValueError('Finite storage requires recorded production rain/snowmelt source schema1 and snow2')
    names = tuple(hydrology.discharge_season_names)
    if names != tuple(hydrology.surface_liquid_season_names):
        raise ValueError('Production runoff and liquid-input seasons disagree')
    climate = hydrology.climate
    if climate is not None and getattr(climate, 'seasons', None):
        if names != tuple(climate.seasons):
            raise ValueError('Production storage and climate seasons disagree')
        rain = np.stack([climate.seasons[name]['precip_mm'] for name in names])
        temperature = np.stack([climate.seasons[name]['temperature'] for name in names])
        weights = np.asarray(climate.season_weights, dtype=float)
        if not np.isfinite(weights).all() or (weights <= 0).any():
            raise ValueError('Production climate durations must be finite and positive')
        weights = weights / weights.sum()
        if not np.array_equal(weights, hydrology.discharge_season_weights):
            raise ValueError('Production runoff and climate durations disagree')
    else:
        if names != ('annual',):
            raise ValueError('Missing native seasonal climate for finite storage')
        rain = np.asarray(hydrology.precip)[None]
        temperature = np.asarray(hydrology.temp)[None]
    liquid = np.asarray(hydrology.surface_liquid_seasonal_mm, dtype=float)
    annual = np.asarray(hydrology.surface_liquid_annual_mm, dtype=float)
    surplus = np.asarray(hydrology.snow_accumulation_mm_yr, dtype=float)
    shape = geometry.land.shape
    if (liquid.shape != (len(names), *shape) or annual.shape != shape or surplus.shape != shape
            or not np.isfinite(liquid).all() or not np.isfinite(annual).all()
            or not np.isfinite(surplus).all() or (liquid < 0).any() or (annual < 0).any()
            or (surplus < 0).any() or np.any(liquid[:, ~geometry.land])
            or np.any(annual[~geometry.land]) or np.any(surplus[~geometry.land])):
        raise ValueError('Production liquid/snow source records are malformed')
    atmosphere = np.tensordot(hydrology.discharge_season_weights, rain, axes=1)
    def precision(value):
        # Production checkpoints compact these depths to float32. Bound the
        # actual retained dtype's quantization rather than interpreting it as
        # an exact float64 source (or relaxing the storage convergence rule).
        data = np.asarray(value)
        return np.abs(np.spacing(data)).astype(float) if data.dtype.kind == 'f' else np.zeros(data.shape)
    arithmetic = 64 * np.finfo(float).eps * np.maximum(1., atmosphere)
    annual_error = precision(hydrology.surface_liquid_annual_mm)
    seasonal_error = precision(hydrology.surface_liquid_seasonal_mm).sum(axis=0)
    atmosphere_error = np.tensordot(hydrology.discharge_season_weights, precision(rain), axes=1)
    if (np.any(np.abs(liquid.sum(axis=0) - annual) > annual_error + seasonal_error + arithmetic)
            or np.any((np.abs(annual + surplus - atmosphere) > annual_error
                       + precision(hydrology.snow_accumulation_mm_yr) + atmosphere_error + arithmetic)
                      & geometry.land)):
        raise ValueError('Production liquid source does not close with seasonal precipitation and snow')
    runoff = np.asarray(hydrology.runoff_seasonal_mm)
    source = np.asarray(hydrology.land, dtype=bool)
    if hydrology.sealed is not None:
        sealed = np.asarray(hydrology.sealed)
        if sealed.shape != shape or sealed.dtype.kind != 'b':
            raise ValueError('Production runoff exclusion mask is malformed')
        # Unmarked resolved/checkpoint worlds retain their historical source
        # exclusion. Rebuilt sealed-runoff model 1 worlds route drain water.
        schema = getattr(hydrology, 'sealed_runoff_schema', None)
        if schema is not None and (isinstance(schema, (bool, np.bool_))
                or not isinstance(schema, (int, np.integer)) or int(schema) != 1):
            raise ValueError('Unsupported sealed runoff model')
        if schema is None:
            source = source & ~sealed
    if runoff.shape != (len(names), *shape) or not np.isfinite(runoff).all() or (runoff < 0).any():
        raise ValueError('Production seasonal runoff is malformed')
    if np.any(runoff[:, ~geometry.land]):
        raise ValueError('Production terrestrial runoff cannot originate in ocean')
    return prepare_storage_cycle(geometry, season_names=names,
        season_weights=hydrology.discharge_season_weights,
        runoff_seasonal_mm=np.where(source[None], runoff, 0.),
        precipitation_rate_mm_year=rain, temperature_c=temperature,
        lake_evaporation_scale=hydrology.cfg.lake_evaporation_scale,
        lake_seepage_mm_year=hydrology.cfg.lake_seepage_mm_yr,
        steps_per_season=steps_per_season, surface_liquid_seasonal_mm=liquid)
