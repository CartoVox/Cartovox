"""The climate's land evaporates what the soil does (world/soil_water.py, world/climate.py).

The seasons are solved in parallel, so none can carry a soil to the next; a
build's final solve takes the soil year of its first. Packet:
docs/scientific-evidence/land-evaporation-2026-10-16.
"""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import soil_water
from world.climate import Climate, LAND_RECYCLE_REFERENCE
from world.climate_window import ClimateBoundary, ClimateWindow
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.sphere import Grid, Noise3D


def _world(width=72, height=36, iterations=200, seed=11):
    grid = Grid(width, height, CONFIG.radius_km)
    elevation = Noise3D(seed).fbm(grid.xyz, 4) * 4000.0
    elevation = np.where(np.abs(elevation) < 400.0, elevation * 0.3 - 600.0, elevation)
    cfg = replace(CONFIG, width=width, height=height, seed=seed,
                  moisture_iterations=iterations, current_iterations=60,
                  climate_samples_per_year=4)
    return grid, cfg, elevation, elevation > 0.0


def _solve(grid, cfg, elevation, land, **kwargs):
    with worker_limit(1):
        return Climate(grid, cfg, elevation, land).run(**kwargs)


@pytest.fixture(scope="module")
def first():
    grid, cfg, elevation, land = _world()
    return grid, cfg, elevation, land, _solve(grid, cfg, elevation, land)


def test_on_the_first_solves_rain_the_climate_is_handed_the_soils_evaporation(first):
    grid, cfg, _elevation, land, climate = first
    evaporation = soil_water.climate_evaporation(grid, cfg, climate, land)
    water = soil_water.solve(grid, cfg, climate, land, interception=soil_water.canopy_interception(
        cfg, climate.precip_annual, climate.temp_annual))
    weights = np.asarray(climate.season_weights) / np.sum(climate.season_weights)
    assert evaporation["precip_scale"] == climate.precip_scale
    for index, name in enumerate(water.season_names):
        season = evaporation["seasons"][name]
        share = season["share"]
        assert np.all(np.isnan(share[~land]))
        assert np.all((share[land] >= 0.0) & (share[land] <= 1.0))
        # Of the rain the solve's steps made, before the saved rain's smoothing.
        rain = (np.maximum(climate.seasons[name]["precip_raw"], 0.0) * climate.precip_scale
                * weights[index])
        handed = share * rain + season["flux_mm"] * weights[index]
        np.testing.assert_allclose(handed[land], water.season("aet_mm", index)[land],
                                   rtol=1e-5, atol=1e-3)


def test_wet_ground_evaporates_what_the_sun_allows_and_dry_ground_what_it_gets():
    grid = Grid(24, 12, CONFIG.radius_km)
    land = np.ones((12, 24), bool)
    wet, dry = np.zeros((12, 24), bool), np.zeros((12, 24), bool)
    wet[5:7, :12], dry[5:7, 12:] = True, True  # the rows either side of the equator
    rain = np.where(wet, 3200.0, 150.0)
    seasons = {name: {"precip_mm": rain, "temperature": np.full((12, 24), 26.0),
                      "declination_deg": 0.0, "stellar_flux_wm2": 1361.0}
               for name in soil_water.SEASONS}
    climate = SimpleNamespace(seasons=seasons, season_weights=np.full(4, 0.25),
                              precip_annual=rain, temp_annual=np.full((12, 24), 26.0),
                              precip_scale=1.0)
    evaporation = soil_water.climate_evaporation(grid, CONFIG, climate, land)
    for season in evaporation["seasons"].values():
        # Rain beyond the demand runs off: more of it is barely evaporated.
        assert np.all(season["share"][wet] < 0.3)
        assert np.all(season["flux_mm"][wet] > 1000.0)
        # A desert's soil gives back the rain it gets, as it gets it.
        assert np.all(season["share"][dry] > 0.9)


@pytest.mark.parametrize("recycle", [LAND_RECYCLE_REFERENCE, LAND_RECYCLE_REFERENCE / 2])
def test_the_land_returns_the_store_it_is_given(first, recycle):
    grid, cfg, elevation, land, climate = first
    flux = 300.0
    given = {"seasons": {name: {"share": np.where(land, 0.0, np.nan).astype(np.float32),
                                "flux_mm": np.full(land.shape, flux, np.float32)}
                         for name in climate.seasons},
             "precip_scale": climate.precip_scale}
    solved = _solve(grid, replace(cfg, land_recycle=recycle), elevation, land,
                    land_evaporation=given)
    expected = (flux * recycle / LAND_RECYCLE_REFERENCE
                * solved.precip_scale / climate.precip_scale)
    np.testing.assert_allclose(solved.land_evapotranspiration_mm[land], expected, rtol=1e-9)
    assert np.all(solved.land_evapotranspiration_mm[~land] == 0.0)
    assert solved.moisture_provenance["closure_relative"] <= 1e-8
    assert solved.moisture_provenance["land_evaporation"] == "soil_water"
    assert climate.moisture_provenance["land_evaporation"] == "demand"


def test_the_final_solve_evaporates_what_its_soil_does(first):
    grid, cfg, elevation, land, climate = first
    evaporation = soil_water.climate_evaporation(grid, cfg, climate, land)
    final = _solve(grid, cfg, elevation, land, warm_start=climate.moisture_states(),
                   land_evaporation=evaporation)
    soil = soil_water.solve(grid, cfg, final, land, interception=soil_water.canopy_interception(
        cfg, final.precip_annual, final.temp_annual))
    area = np.broadcast_to(grid.cell_area_km2, land.shape)[land]

    def mean(field):
        return float(np.average(np.asarray(field)[land], weights=area))

    # The air and the ground agree on the land's evaporation, where the
    # first solve's demand did not.
    assert abs(mean(final.land_evapotranspiration_mm) / mean(soil.annual_aet_mm) - 1.0) < 0.05
    assert abs(mean(climate.land_evapotranspiration_mm) / mean(soil.annual_aet_mm) - 1.0) > 0.05
    assert final.moisture_provenance["closure_relative"] <= 1e-8


def test_a_whole_planet_window_is_the_planet_solve_with_the_same_soil(first):
    grid, cfg, elevation, land, cold = first
    evaporation = soil_water.climate_evaporation(grid, cfg, cold, land)
    warm = _solve(grid, cfg, elevation, land, warm_start=cold.moisture_states(),
                  land_evaporation=evaporation)
    boundary = ClimateBoundary(
        seasons={name: {"moisture_state": cold.moisture_states()[name]} for name in cold.seasons},
        precip_scale=evaporation["precip_scale"])
    window = _solve(grid, cfg, elevation, land, window=ClimateWindow((0, grid.h), (0, grid.w)),
                    boundary=boundary, land_evaporation=evaporation)
    for name in cold.seasons:
        assert (window.seasons[name]["precip_raw"].tobytes()
                == warm.seasons[name]["precip_raw"].tobytes())
