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

#: Open water reflects little of the sun (Allen et al. 1998, FAO-56: 0.06
#: for water against 0.23 for the reference crop).
WATER_ALBEDO = 0.06
#: Penman's wind function for open water, mm a day per kPa of vapour
#: deficit, ``6.43 (1 + 0.536 u2)`` (Shuttleworth 1993, Handbook of
#: Hydrology ch. 4; Penman 1948).
WIND_FUNCTION = (6.43, 0.536)
#: The climate's surface wind is read at 10 m; the wind function wants it
#: at 2 m (FAO-56 eq. 47 for a smooth surface: 4.87 / ln(67.8 z - 5.42)).
WIND_AT_2M = 0.748
WIND_RANGE_MS = (0.5, 10.0)
#: MJ per kg of water evaporated.
LATENT_HEAT_MJ_KG = 2.45
#: The two terms' shares, fitted on six fresh lakes from their seasonal
#: climate (Lake Mead, the Caspian, Lake Chad, Lake Eyre at 0.7 of its pan,
#: Victoria, Superior). The radiation term reads the cloud from the rain, so
#: it over-reads the sun on open water; a big lake also moistens its own air.
RADIATION_SHARE = 0.64
DRYING_SHARE = 0.86
#: A lake's surface sits between this season's air temperature and the last
#: one's: its heat store lags it by about half a season.
SURFACE_LAG = 0.5
#: Air cooler than the first temperature starts to sit nearer saturation and
#: under more cloud; by the second it is as humid and grey as rainy air.
COOL_AIR_C = (22.0, 5.0)
#: Wind where a season carries no solved wind.
DEFAULT_WIND_MS = 3.5


def open_water_evaporation(insolation, temperature, rain_mm_year, wind_ms, seconds,
                           surface_pressure_bar=1.0):
    """Penman's open-water evaporation, mm over each season.

    Arrays are ``(season, cells)``: the season's daily-mean sunlight at the
    top of the atmosphere (W/m2), air temperature, rain as mm a year (which
    sets the cloud and the air's humidity, as the soil's demand reads them,
    world/soil_water.py) and surface wind speed; ``seconds`` is each
    season's length. Radiation drives the equilibrium part and the vapour
    deficit of dry, windy air the rest, so a desert lake evaporates two or
    three times what a cloudy humid one does at the same temperature. Ice
    covers a lake as its air freezes (the soil's thaw ramp). Calibrated on
    Earth's lakes in docs/scientific-evidence/humid-basin-outlets-2026-10-23.
    """
    from .soil_water import (ANGSTROM_A, ANGSTROM_B, CLOUD_RAIN_MM, CLOUD_SHARE,
                             HUMIDITY_SHARE, STEFAN_BOLTZMANN, _smoothstep,
                             SATURATION_FLOOR_C, saturation_vapour_pressure, thaw)
    air = np.clip(np.asarray(temperature, dtype=float), -60.0, 60.0)
    # The water lags the air by its heat store: its surface is between this
    # season's air and the last one's.
    t = (1.0 - SURFACE_LAG) * air + SURFACE_LAG * np.roll(air, 1, axis=0)
    wet = _smoothstep(*CLOUD_RAIN_MM, np.asarray(rain_mm_year, dtype=float))
    # Cool air sits nearer saturation and under more cloud: a dry steppe's
    # winter is grey and humid, its summer clear and dry, where a hot
    # desert's air is dry and clear all year.
    wet = wet + (1.0 - wet) * _smoothstep(COOL_AIR_C[0], COOL_AIR_C[1], air)
    sunshine = 1.0 - (CLOUD_SHARE[0] + (CLOUD_SHARE[1] - CLOUD_SHARE[0]) * wet)
    clear = ANGSTROM_A + ANGSTROM_B * sunshine
    saturated = saturation_vapour_pressure(t)
    humidity = HUMIDITY_SHARE[0] + (HUMIDITY_SHARE[1] - HUMIDITY_SHARE[0]) * wet
    vapour = humidity * saturation_vapour_pressure(air)
    shortwave = (1.0 - WATER_ALBEDO) * clear * np.asarray(insolation, dtype=float)
    longwave = (STEFAN_BOLTZMANN * (t + 273.15) ** 4 * (0.34 - 0.14 * np.sqrt(vapour))
                * (1.35 * clear / (ANGSTROM_A + ANGSTROM_B) - 0.35))
    radiation = (shortwave - longwave) * 0.0864           # MJ m-2 day-1
    slope = 4098.0 * saturated / (np.maximum(t, SATURATION_FLOOR_C) + 237.3) ** 2
    gamma = 0.0665 * float(surface_pressure_bar)
    wind = np.clip(np.asarray(wind_ms, dtype=float) * WIND_AT_2M, *WIND_RANGE_MS)
    drying = WIND_FUNCTION[0] * (1.0 + WIND_FUNCTION[1] * wind) * (saturated - vapour)
    daily = ((RADIATION_SHARE * slope * radiation + DRYING_SHARE * gamma * drying)
             / ((slope + gamma) * LATENT_HEAT_MJ_KG))
    seconds = np.asarray(seconds, dtype=float).reshape(
        np.shape(seconds) + (1,) * (daily.ndim - np.ndim(seconds)))
    return thaw(t) * np.maximum(daily, 0.0) * seconds / 86400.0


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
                          surface_liquid_seasonal_mm=None,
                          open_water_mm_year=None) -> StorageCycle:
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
        # The season's open-water evaporation where the climate gave one
        # (Penman, :func:`open_water_evaporation`), else the temperature rule.
        evaporation_rate = (np.asarray(open_water_mm_year[index], dtype=float)
                            if open_water_mm_year is not None else
                            np.maximum(220., 520.+32.*np.maximum(temperature[index], 0.)))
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


def prepare_hydrology_storage_cycle(geometry, hydrology, *, steps_per_season=1,
                                    evaporation_cells=None) -> StorageCycle:
    """Bridge actual production sources to the finite storage integration.

    Requires the same native terrain/land/cell metric and the actual model2
    snow/source records. Sealed runoff schema1 supplies full prompt-drain liquid
    from built ground like any other land. Direct liquid input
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
        open_water = lake_evaporation(hydrology.g, hydrology.cfg, climate, names, rain,
                                      temperature, cells=evaporation_cells)
    else:
        open_water = None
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
        # Built ground routes its drain water (sealed runoff model 1).
        schema = getattr(hydrology, 'sealed_runoff_schema', None)
        if schema is not None and (isinstance(schema, (bool, np.bool_))
                or not isinstance(schema, (int, np.integer)) or int(schema) != 1):
            raise ValueError('Unsupported sealed runoff model')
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
        steps_per_season=steps_per_season, surface_liquid_seasonal_mm=liquid,
        open_water_mm_year=open_water)


def lake_evaporation(grid, cfg, climate, names, rain, temperature, *, cells=None):
    """Each season's open-water evaporation as mm a year.

    When supplied, evaluate only on ``cells`` and return zero elsewhere.

    The season's sunlight and the solved surface wind (a calm 3.5 m/s where
    a season carries none) feed :func:`open_water_evaporation`.
    """
    from .soil_water import season_insolation
    seasons = climate.seasons
    shape = np.shape(rain)
    if cells is None:
        cells = np.ones(shape[1:], dtype=bool)
    else:
        cells = np.asarray(cells, dtype=bool).reshape(shape[1:])
    declination = [float(seasons[name].get('declination_deg', 0.0)) for name in names]
    insolation = season_insolation(grid, cfg, climate, declination, cells)
    wind = np.stack([
        np.hypot(np.asarray(seasons[name]['wind_u'])[cells].astype(float),
                 np.asarray(seasons[name]['wind_v'])[cells].astype(float))
        if 'wind_u' in seasons[name] and 'wind_v' in seasons[name]
        else np.full(insolation.shape[1:], DEFAULT_WIND_MS)
        for name in names])
    year = float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.
    result = np.zeros(shape, dtype=float)
    result[:, cells] = open_water_evaporation(
        insolation, temperature[:, cells], rain[:, cells], wind, year,
        float(getattr(cfg, 'surface_pressure_bar', 1.0)))
    return result
