"""The moisture solve stops when the air has settled, starts warm, and solves windows.

Packet: docs/scientific-evidence/climate-algorithms-2026-10-16.
"""
from dataclasses import replace

import numpy as np
import pytest

from world import climate as climate_module
from world.climate import (Climate, MOISTURE_AVERAGE_STEPS, moisture_state_frames,
                           moisture_states_from_frames)
from world.climate_window import ClimateBoundary, ClimateWindow, MoistureCrop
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


def _closure(climate):
    return climate.moisture_provenance["closure_relative"]


@pytest.fixture(scope="module")
def settled():
    grid, cfg, elevation, land = _world()
    return grid, cfg, elevation, land, _solve(grid, cfg, elevation, land)


def test_a_solve_stops_once_the_air_has_settled(settled):
    grid, cfg, elevation, land, climate = settled
    for season in climate.seasons.values():
        solve = season["moisture_solve"][0]
        assert solve["settled_at_step"] is not None
        assert solve["steps"] < cfg.moisture_iterations
        assert solve["counted_steps"] == MOISTURE_AVERAGE_STEPS
        assert solve["steps"] == solve["settled_at_step"] + MOISTURE_AVERAGE_STEPS
        assert solve["last_cycle_change"] < climate_module.MOISTURE_SETTLE_TOLERANCE
    assert _closure(climate) <= 1e-8
    assert climate.moisture_provenance["precip_calibration_scale"] == climate.precip_scale


def test_a_solve_that_runs_out_of_steps_counts_its_last_ones():
    grid, cfg, elevation, land = _world(iterations=60)
    climate = _solve(grid, cfg, elevation, land)
    for season in climate.seasons.values():
        solve = season["moisture_solve"][0]
        assert solve["settled_at_step"] is None
        assert solve["steps"] == 60
        assert solve["counted_steps"] == MOISTURE_AVERAGE_STEPS
    assert _closure(climate) <= 1e-8


def test_a_warm_start_settles_sooner_on_the_same_world(settled):
    grid, cfg, elevation, land, cold = settled
    warm = _solve(grid, cfg, elevation, land, warm_start=cold.moisture_states())
    for name in cold.seasons:
        assert (warm.seasons[name]["moisture_solve"][0]["steps"]
                < cold.seasons[name]["moisture_solve"][0]["steps"])
        assert warm.seasons[name]["moisture_solve"][0]["warm_start"]
    # The same settled climate, whichever air it started from.
    gap = np.abs(warm.precip_annual - cold.precip_annual)
    assert float(gap.mean()) < 0.01 * float(cold.precip_annual.mean())
    assert _closure(warm) <= 1e-8


def test_season_workers_do_not_change_a_settled_solve(settled):
    grid, cfg, elevation, land, serial = settled
    with worker_limit(4):
        parallel = Climate(grid, cfg, elevation, land).run()
    for name in serial.seasons:
        assert (serial.seasons[name]["precip_raw"].tobytes()
                == parallel.seasons[name]["precip_raw"].tobytes())


def _boundary(climate, **extra):
    seasons = {name: {"moisture_state": climate.moisture_states()[name], **{
        key: season[key] for key in extra.get("fields", ())}}
        for name, season in climate.seasons.items()}
    return ClimateBoundary(seasons=seasons, precip_scale=climate.precip_scale)


def test_a_window_over_the_whole_planet_is_the_warm_planet_solve(settled):
    """The crop, its carrier and its kernel graph change nothing by themselves."""
    grid, cfg, elevation, land, cold = settled
    warm = _solve(grid, cfg, elevation, land, warm_start=cold.moisture_states())
    boundary = ClimateBoundary(
        seasons={name: {"moisture_state": cold.moisture_states()[name]}
                 for name in cold.seasons}, precip_scale=warm.precip_scale)
    window = _solve(grid, cfg, elevation, land,
                    window=ClimateWindow((0, grid.h), (0, grid.w)), boundary=boundary)
    for name in cold.seasons:
        assert (window.seasons[name]["precip_raw"].tobytes()
                == warm.seasons[name]["precip_raw"].tobytes())
    assert window.precip_annual.tobytes() == warm.precip_annual.tobytes()


def test_a_window_keeps_the_saved_world_outside_it(settled):
    grid, cfg, elevation, land, cold = settled
    rows, cols = (12, 22), (60, 82)          # across the date line
    edited = elevation.copy()
    edited[15:19, [64, 65, 66, 67]] += 1500.0
    boundary = _boundary(cold, fields=("precip_raw", "temperature", "wind_u", "wind_v"))
    local = _solve(grid, cfg, edited, edited > 0.0,
                   window=ClimateWindow(rows, cols), boundary=boundary)
    inside = np.zeros(grid.lat2d.shape, dtype=bool)
    inside[rows[0]:rows[1], np.arange(*cols) % grid.w] = True
    for name, season in local.seasons.items():
        saved = cold.seasons[name]
        np.testing.assert_array_equal(season["precip_raw"][~inside],
                                      saved["precip_raw"][~inside])
        np.testing.assert_array_equal(season["wind_u"][~inside], saved["wind_u"][~inside])
        np.testing.assert_array_equal(season["temperature"][~inside],
                                      saved["temperature"][~inside])
        assert season["moisture_solve"][0]["window"]["rows"] == list(rows)
        assert season["moisture_solve"][0]["warm_start"]
    # The raised ground rains more on its windward side, inside the window.
    assert float(np.abs(local.precip_annual - cold.precip_annual)[inside].max()) > 1.0
    assert local.precip_scale == cold.precip_scale
    assert local.moisture_provenance["window"]["cols"] == list(cols)
    assert _closure(local) <= 1e-8


def test_a_window_needs_the_saved_air():
    grid, cfg, elevation, land = _world(iterations=8)
    with pytest.raises(ValueError):
        Climate(grid, cfg, elevation, land).run(window=ClimateWindow((2, 6), (2, 9)))
    with pytest.raises(ValueError):
        Climate(grid, cfg, elevation, land).run(
            window=ClimateWindow((2, 6), (2, 9)),
            boundary=ClimateBoundary(seasons={}, precip_scale=1.0))
    with pytest.raises(ValueError):
        ClimateWindow((5, 5), (0, 3)).validate(grid.h, grid.w)


def test_polar_windows_are_solved_on_whole_rows():
    grid = Grid(72, 36, CONFIG.radius_km)
    crop = MoistureCrop(grid, ClimateWindow((0, 4), (10, 14)), 5)
    assert len(crop.cols) == grid.w
    assert int(crop.interior.sum()) == 4 * 4
    middle = MoistureCrop(grid, ClimateWindow((15, 20), (10, 14)), 5)
    assert len(middle.cols) == 4 + 2 * 5


def test_the_saved_air_round_trips_through_the_archive_frames(settled):
    grid, cfg, elevation, land, climate = settled
    frames = moisture_state_frames(climate)
    assert sorted(frames) == sorted(
        f"season_{name}_moisture_{tracer}" for name in cfg.seasons
        for tracer in ("ocean", "recycled"))
    assert all(frame.dtype == np.float16 and frame.shape == (18, 36)
               for frame in frames.values())
    phases = {name: season["moisture_solve"][0]["end_phase"]
              for name, season in climate.seasons.items()}
    states = moisture_states_from_frames(frames, elevation.shape, cfg.seasons, phases)
    for name in cfg.seasons:
        state = states[name][0]
        assert state["phase"] == phases[name]
        saved = climate.moisture_states()[name][0]["tracers"]["ocean"]
        assert state["tracers"]["ocean"].shape == saved.shape
        assert abs(float(state["tracers"]["ocean"].mean()) - float(saved.mean())) \
            < 0.02 * float(saved.mean())
