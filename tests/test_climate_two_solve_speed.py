"""A build's two climate solves, faster and otherwise as they were.

The soil hand-over runs its two years side by side, the storm wander's noise
is drawn by the season workers, and a warm-started solve steps ahead along
its slowest mode. Packet: docs/scientific-evidence/climate-settle-ahead-2026-10-23.
"""
from dataclasses import replace

import numpy as np
import pytest

from world import climate as climate_module
from world import soil_water
from world.climate import (Climate, MOISTURE_EXTRAPOLATION_RATE,
                           MOISTURE_SETTLE_TOLERANCE, STORM_WANDER_THREAD_CELLS)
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


def test_the_storm_wander_drawn_by_workers_is_the_serial_one():
    grid = Grid(256, 128, CONFIG.radius_km)
    assert grid.w * grid.h >= STORM_WANDER_THREAD_CELLS
    cfg = replace(CONFIG, width=256, height=128, seed=5)
    elevation = np.zeros((128, 256))
    serial = Climate(grid, cfg, elevation, elevation > 0.0)._storm_wander(1)
    drawn = Climate(grid, cfg, elevation, elevation > 0.0)._storm_wander(4)
    assert len(drawn) == len(serial) == 6
    for (pe, pn), (qe, qn) in zip(serial, drawn):
        assert pe.tobytes() == qe.tobytes() and pn.tobytes() == qn.tobytes()


def test_the_hand_over_years_side_by_side_are_the_serial_ones(first):
    grid, cfg, _elevation, land, climate = first
    interception = soil_water.canopy_interception(cfg, climate.precip_annual,
                                                  climate.temp_annual)
    # Both years grow the first year's forest (the wetter year's response is
    # the soil's, not the cover's).
    forest = np.zeros(land.shape)
    forest[land] = soil_water.forest_share(cfg, climate, land)
    water = soil_water.solve(grid, cfg, climate, land, interception=interception,
                             forest=forest)
    wetter = soil_water.solve(grid, cfg, soil_water._rained_on(
        climate, 1.0 + soil_water.RAIN_RESPONSE_STEP), land, interception=interception,
        forest=forest)
    serial = soil_water.land_evaporation(water, climate, wetter)
    handed = soil_water.climate_evaporation(grid, cfg, climate, land)
    for name, season in serial["seasons"].items():
        for key, value in season.items():
            assert value.tobytes() == handed["seasons"][name][key].tobytes(), (name, key)


def _total(field):
    return float(np.sum(field))


def test_a_steady_drift_is_stepped_to_where_it_ends():
    rng = np.random.default_rng(3)
    mode = {"ocean": rng.random((8, 16)), "recycled": rng.random((8, 16))}
    limit = {"ocean": np.full((8, 16), 2.0), "recycled": np.full((8, 16), 1.0)}
    rate = 0.65

    def air(cycle):
        return {key: limit[key] - mode[key] * rate ** cycle for key in limit}

    def total_q(tracers):
        return sum(tracers.values())

    earlier, before, now = air(3), air(4), air(5)
    ahead, drift = Climate._settle_ahead(
        now, before, total_q(now) - total_q(before),
        total_q(before) - total_q(earlier), _total)
    assert drift is None
    for key in limit:
        np.testing.assert_allclose(ahead[key], limit[key], rtol=1e-12)


@pytest.mark.parametrize("case", ["first cycle", "turned", "too fast", "too slow"])
def test_a_drift_that_is_not_one_slow_mode_is_left_to_settle(case):
    rng = np.random.default_rng(4)
    shape = (8, 16)
    before = {"ocean": rng.random(shape) + 1.0}
    last = rng.normal(size=shape)
    low, high = MOISTURE_EXTRAPOLATION_RATE
    drift = {"first cycle": last * 0.6, "turned": rng.normal(size=shape),
             "too fast": last * (low * 0.5), "too slow": last * (high + 0.5 * (1 - high))}[case]
    now = {"ocean": before["ocean"] + drift}
    ahead, kept = Climate._settle_ahead(now, before, drift,
                                        None if case == "first cycle" else last, _total)
    assert ahead is None
    assert kept is drift


def test_a_warm_solve_handed_the_soil_settles_sooner_and_where_it_did(first, monkeypatch):
    grid, cfg, elevation, land, cold = first
    evaporation = soil_water.climate_evaporation(grid, cfg, cold, land)
    ahead = _solve(grid, cfg, elevation, land, warm_start=cold.moisture_states(),
                   land_evaporation=evaporation)
    monkeypatch.setattr(climate_module, "MOISTURE_EXTRAPOLATION_ALIGNMENT", 2.0)
    plain = _solve(grid, cfg, elevation, land, warm_start=cold.moisture_states(),
                   land_evaporation=evaporation)
    sooner = 0
    for name in cold.seasons:
        stepped = ahead.seasons[name]["moisture_solve"][0]
        settled = plain.seasons[name]["moisture_solve"][0]
        # Rain is still only counted once a whole unaltered cycle has settled.
        assert stepped["settled_at_step"] is not None
        assert stepped["last_cycle_change"] < MOISTURE_SETTLE_TOLERANCE
        assert stepped["steps"] <= settled["steps"]
        sooner += stepped["steps"] < settled["steps"]
    assert sooner >= 1
    area = np.broadcast_to(grid.cell_area_km2, land.shape)
    gap = np.abs(ahead.precip_annual - plain.precip_annual)
    assert float((gap * area).sum() / (plain.precip_annual * area).sum()) < 2e-3
    assert ahead.moisture_provenance["closure_relative"] <= 1e-8


def test_a_first_solve_is_not_stepped_ahead(first, monkeypatch):
    grid, cfg, elevation, land, cold = first
    monkeypatch.setattr(climate_module, "MOISTURE_EXTRAPOLATION_ALIGNMENT", 2.0)
    plain = _solve(grid, cfg, elevation, land)
    for name in cold.seasons:
        assert cold.seasons[name]["precip_raw"].tobytes() == plain.seasons[name]["precip_raw"].tobytes()


def test_released_accounting_leaves_every_season_field_the_world_reads():
    """Once nothing solves from a climate again its moisture accounting goes;
    what the peoples and the publishing half read of a season stays."""
    from world.stage_checkpoint import SEASON_READ
    grid, cfg, elevation, land = _world(iterations=40)
    climate = _solve(grid, cfg, elevation, land)
    kept = {name: {key: season[key] for key in SEASON_READ if key in season}
            for name, season in climate.seasons.items()}
    assert all(season.get("moisture_state") for season in climate.seasons.values())
    climate.release_moisture_accounting()
    for name, season in climate.seasons.items():
        assert not set(Climate.MOISTURE_ACCOUNTING) & set(season)
        assert {key: season[key] for key in SEASON_READ if key in season} == kept[name]
    assert climate._last_moisture_diagnostic is None
    assert not hasattr(climate, "_last_moisture_state")


def test_settled_soil_solve_counts_one_whole_cycle_at_full_season_weight(first):
    grid, cfg, elevation, land, cold = first
    inputs = dict(warm_start=cold.moisture_states(),
                  land_evaporation=soil_water.climate_evaporation(grid, cfg, cold, land))
    fast = _solve(grid, cfg, elevation, land, **inputs)
    with worker_limit(1):
        full = Climate(grid, cfg, elevation, land, counted_steps=36).run(**inputs)
    for name in fast.seasons:
        solve = fast.seasons[name]["moisture_solve"][0]
        reference = full.seasons[name]["moisture_solve"][0]
        assert solve["counted_steps"] == 6
        assert solve["steps"] == solve["settled_at_step"] + 6
        assert solve["last_cycle_change"] < solve["settle_tolerance"]
        assert solve["represented_steps"] == reference["counted_steps"] == 36
        assert solve["steps"] <= reference["steps"] - 30
        raw = fast.seasons[name]["precip_raw"]
        previous = full.seasons[name]["precip_raw"]
        assert abs(raw.sum() / previous.sum() - 1) < .01
    assert np.corrcoef(fast.precip_annual[land], full.precip_annual[land])[0, 1] > .999
    assert fast.moisture_provenance["closure_relative"] < 1e-8


@pytest.mark.parametrize("width", [181, 384])
def test_batched_surface_transport_matches_the_reference_at_coasts_and_poles(width, monkeypatch):
    from world import grid_kernel, transport_kernel

    if not hasattr(transport_kernel._load(), "cvx_surface_v1"):
        pytest.skip("batched surface transport is not built")
    grid, cfg, elevation, land = _world(width, width // 2)
    model = Climate(grid, cfg, elevation, land)
    rng = np.random.default_rng(42)
    u, v = rng.normal(size=(2, *land.shape))
    sst = rng.uniform(-2, 32, size=land.shape)
    model.current_gyre_share = rng.random(land.shape)
    model._open_ocean_geometry = lambda: (np.ones(land.shape), None, True)

    def run():
        return (model.current_sst_anomaly(u, v, sst),
                model._marine_inflow_tracer(u * 10, v * 10, sst, None, 1.))

    native = grid_kernel.surface_equilibrium
    steps = []

    def checked(*args, **kwargs):
        value = native(*args, **kwargs)
        assert value is not None
        steps.append(args[3])
        return value

    monkeypatch.setattr(grid_kernel, "surface_equilibrium", checked)
    got = run()
    assert len(steps) == 2
    monkeypatch.setattr(grid_kernel, "surface_equilibrium", lambda *a, **kw: None)
    for actual, expected in zip(got, run()):
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-9)


def test_calm_surface_stops_at_the_first_batch(monkeypatch):
    from world import grid_kernel, progress, transport_kernel

    if not hasattr(transport_kernel._load(), "cvx_surface_v1"):
        pytest.skip("batched surface transport is not built")
    grid, cfg, elevation, land = _world()
    calm = np.zeros_like(elevation)
    sample = Climate(grid, cfg, elevation, land)._advection_sampler(calm, calm, 30000.)
    batches = []
    monkeypatch.setattr(progress, "active_check", lambda: batches.append(1))
    state = grid_kernel.surface_equilibrium(sample, calm, ~land, 90, sea=(~land, .1, .9))
    np.testing.assert_array_equal(state, calm)
    assert len(batches) == 1
