"""Native production-to-finite-storage sources, state boundaries and exclusions."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from world.coupled_lake_storage import advance_coupled_storage
from world.depression_storage import StorageGeometry
from world.hydrology import Hydrology
from world.lake_forcing import prepare_hydrology_storage_cycle, prepare_storage_cycle
from world.lake_storage import spin_up_storage
from world.sphere import Grid


def production(*, seasonal=False, cold=False, sealed=False):
    cfg = replace(CONFIG, width=12, height=6, radius_km=20., erosion_passes=0)
    grid = Grid(12, 6, 20.)
    z = np.full((6, 12), 1000.)
    z[:, 0] = -10.; z[:, 1] = 500.; z[3, 5] = 100.
    land = z > 0
    climate = None
    if seasonal:
        climate = SimpleNamespace(season_weights=np.array([.1, .2, .3, .4]), seasons={
            name: {'precip_mm': np.full(z.shape, rain), 'temperature': np.full(z.shape, temp)}
            for name, rain, temp in zip(cfg.seasons, (1000., 20., 40., 100.), (-20., 20., 20., 20.))})
    hyd = Hydrology(grid, cfg, z, land, np.full(z.shape, 1000.),
                    np.full(z.shape, -20. if cold else 15.), climate=climate,
                    sealed=land.copy() if sealed else None).run()
    return grid, hyd, StorageGeometry(grid, hyd.elev, hyd.land)


def test_finite_cycle_retains_thaw_timing_and_weights_once():
    _, hyd, geometry = production(seasonal=True)
    before = hyd.surface_liquid_seasonal_mm.copy()
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    assert cycle.liquid_source == 'rain-plus-shared-degree-day-snowmelt'
    for index, depth in enumerate((0., 104., 12., 40.)):
        np.testing.assert_allclose(cycle.steps[index]['rain_m'][hyd.land], depth / 1000.)
        np.testing.assert_allclose(cycle.steps[index]['runoff_m3'],
                                   hyd.runoff_seasonal_mm[index] * geometry.areas.reshape(hyd.land.shape) / 1000.)
    np.testing.assert_array_equal(hyd.surface_liquid_seasonal_mm, before)


def test_frozen_precipitation_cannot_keep_a_finite_liquid_pool_alive():
    _, hyd, geometry = production(cold=True)
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    assert not cycle.steps[0]['rain_m'].any() and not cycle.steps[0]['runoff_m3'].any()
    empty = spin_up_storage(geometry, cycle.steps, max_cycles=1, advance_step=advance_coupled_storage)
    assert not empty.depth_m.any()
    assert empty.converged and empty.steps[0].final_storage_m3 == 0.
    initial = np.zeros(hyd.land.shape); initial[3, 5] = .01
    result = advance_coupled_storage(geometry, initial, **cycle.steps[0], record_spills=True)
    assert not result.depth_m.any() and result.direct_rain_m3 == 0. and result.ocean_m3 == 0.
    assert result.evaporation_m3 + result.seepage_m3 == pytest.approx(result.initial_storage_m3)
    assert result.relative_closure < 1e-12
    legacy = prepare_storage_cycle(geometry, season_names=('annual',), season_weights=(1.,),
        runoff_seasonal_mm=hyd.runoff_seasonal_mm,
        precipitation_rate_mm_year=hyd.precip[None], temperature_c=hyd.temp[None],
        lake_evaporation_scale=hyd.cfg.lake_evaporation_scale,
        lake_seepage_mm_year=hyd.cfg.lake_seepage_mm_yr)
    old = advance_coupled_storage(geometry, initial, **legacy.steps[0])
    assert old.depth_m[3, 5] > initial[3, 5]
    assert legacy.liquid_source == 'unpartitioned-precipitation-reference'


def test_subdivision_preserves_liquid_and_runoff_without_mutating_caller():
    _, hyd, geometry = production(seasonal=True)
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    fine = prepare_hydrology_storage_cycle(geometry, hyd, steps_per_season=7)
    for season in range(4):
        for key in cycle.steps[season]:
            np.testing.assert_allclose(sum(step[key] for step in fine.steps[season * 7:(season + 1) * 7]),
                                       cycle.steps[season][key], rtol=1e-14, atol=1e-14)
    snapshots = [step['rain_m'].copy() for step in cycle.steps]
    hyd.surface_liquid_seasonal_mm[:] = 0.
    for step, expected in zip(cycle.steps, snapshots):
        np.testing.assert_array_equal(step['rain_m'], expected)
        with pytest.raises(ValueError):
            step['rain_m'][3, 5] = 0.


def test_checkpoint_precision_is_bounded_by_retained_dtypes_not_float64_claims():
    _, hyd, geometry = production(seasonal=True)
    for name in ('surface_liquid_seasonal_mm', 'surface_liquid_annual_mm', 'snow_accumulation_mm_yr'):
        setattr(hyd, name, getattr(hyd, name).astype(np.float32))
    # One annual ULP can be explained by the independent retained source totals.
    hyd.surface_liquid_annual_mm[3, 5] = np.nextafter(hyd.surface_liquid_annual_mm[3, 5], np.float32(np.inf))
    assert prepare_hydrology_storage_cycle(geometry, hyd).liquid_source == 'rain-plus-shared-degree-day-snowmelt'
    hyd.surface_liquid_annual_mm[3, 5] += .1
    with pytest.raises(ValueError, match='does not close'):
        prepare_hydrology_storage_cycle(geometry, hyd)


def test_unmarked_in_place_rounding_cannot_be_mistaken_for_exact_live_sources():
    from world.stage_checkpoint import _round_to_archive
    _, hyd, geometry = production(seasonal=True)
    hyd.climate.seasons['midwinter']['precip_mm'] *= 1.0000135
    hyd._seasonal_runoff()
    assert prepare_hydrology_storage_cycle(geometry, hyd).liquid_source == 'rain-plus-shared-degree-day-snowmelt'
    for name in ('surface_liquid_seasonal_mm', 'surface_liquid_annual_mm', 'snow_accumulation_mm_yr'):
        _round_to_archive(getattr(hyd, name))
    for season in hyd.climate.seasons.values():
        _round_to_archive(season['precip_mm'])
    assert hyd.surface_liquid_annual_mm.dtype == np.float64
    with pytest.raises(ValueError, match='does not close'):
        prepare_hydrology_storage_cycle(geometry, hyd)


def test_sealed_drains_supply_runoff_and_the_same_direct_input():
    _, hyd, geometry = production(sealed=True)
    assert hyd.runoff_seasonal_mm.any()
    cycle = prepare_hydrology_storage_cycle(geometry, hyd)
    np.testing.assert_allclose(cycle.steps[0]['runoff_m3'],
                               hyd.runoff_seasonal_mm[0] * geometry.areas.reshape(hyd.land.shape) / 1000.)
    np.testing.assert_allclose(cycle.steps[0]['rain_m'][hyd.land], 1.)


@pytest.mark.parametrize('mode', ['ground', 'land', 'area', 'legacy', 'snow', 'names',
                                  'durations', 'annual', 'surplus', 'shape', 'ocean', 'sealed', 'runoff'])
def test_bridge_rejects_mismatched_or_missing_native_sources(mode):
    _, hyd, geometry = production(seasonal=True)
    if mode == 'ground':
        hyd.elev = hyd.elev.copy(); hyd.elev[3, 5] += 1.
    elif mode == 'land':
        hyd.land = hyd.land.copy(); hyd.land[3, 5] = False
    elif mode == 'area':
        hyd.g.cell_area_km2[3, 5] *= 2.
    elif mode == 'legacy':
        del hyd.surface_liquid_schema
    elif mode == 'snow':
        hyd.snow_model_version = 1
    elif mode == 'names':
        hyd.surface_liquid_season_names = ('annual',)
    elif mode == 'durations':
        hyd.discharge_season_weights = np.full(4, .25)
    elif mode == 'annual':
        hyd.surface_liquid_annual_mm[3, 5] += 1.
    elif mode == 'surplus':
        hyd.snow_accumulation_mm_yr[3, 5] += 1.
    elif mode == 'shape':
        hyd.surface_liquid_seasonal_mm = np.zeros((4, 3, 6))
    elif mode == 'ocean':
        hyd.surface_liquid_seasonal_mm[0, 0, 0] = 1.
    elif mode == 'sealed':
        hyd.sealed = np.zeros(hyd.land.shape, int)
    elif mode == 'runoff':
        hyd.runoff_seasonal_mm[0, 0, 0] = 1.
    with pytest.raises(ValueError):
        prepare_hydrology_storage_cycle(geometry, hyd)


def test_only_potential_lake_cells_need_penman_but_runoff_still_comes_from_everywhere():
    _, hyd, geometry = production(seasonal=True)
    cells = geometry.hierarchy.owner > 0
    assert cells.any() and (geometry.land & ~cells).any()
    for season in hyd.climate.seasons.values():
        season["wind_u"], season["wind_v"] = np.indices(cells.shape, dtype=np.float32)
    full = prepare_hydrology_storage_cycle(geometry, hyd)
    trial = prepare_hydrology_storage_cycle(geometry, hyd, evaporation_cells=cells)
    for step, reference in zip(trial.steps, full.steps):
        for key, values in reference.items():
            expected = np.where(cells, values, 0.) if key == "evaporation_m" else values
            np.testing.assert_array_equal(step[key], expected)


def test_runoff_and_soil_share_one_snow_cycle_on_land(monkeypatch):
    from world import snow_cycle
    original = snow_cycle.minimum_snow_cycle
    sizes = []

    def record(snowfall, capacity):
        sizes.append(snowfall.shape)
        return original(snowfall, capacity)

    monkeypatch.setattr(snow_cycle, "minimum_snow_cycle", record)
    _, water, _ = production(seasonal=True)
    assert sizes == [(4, water.land.sum())]
    for field in (water.snowpack_mm, water.surface_liquid_seasonal_mm,
                  water.snow_reflection_seasonal_fraction):
        assert not field[..., ~water.land].any()
