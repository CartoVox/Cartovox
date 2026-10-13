"""Reusing flow geometry must preserve rainfall, tracers and interpolation."""
from dataclasses import replace
import weakref

import numpy as np
import pytest

from world.climate import Climate
from world.config import CONFIG
from world.sphere import Grid


def reference_advection(grid, field, u, v, dt):
    """Independent 2-D version of the original per-field interpolation."""
    h, w = grid.h, grid.w
    dx = np.clip(u * dt / (grid.dlon_km * 1000.0), -w * .25, w * .25)
    dy = np.clip(-v * dt / (grid.dlat_km * 1000.0), -h * .25, h * .25)
    rows, cols = np.meshgrid(np.arange(h), np.arange(w), indexing='ij')
    x = cols.astype(np.float64) - dx
    y = np.clip(rows.astype(np.float64) - dy, 0.0, h - 1.0)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0
    x0 %= w
    x1 = (x0 + 1) % w
    y0 = np.clip(y0, 0, h - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    return (field[y0, x0] * (1-fx) * (1-fy)
            + field[y0, x1] * fx * (1-fy)
            + field[y1, x0] * (1-fx) * fy
            + field[y1, x1] * fx * fy)


@pytest.mark.parametrize('shape', [(16, 32), (19, 37), (1, 2)])
@pytest.mark.parametrize('dtype', [np.float32, np.float64])
def test_sampler_matches_reference_at_seams_poles_and_extreme_flows(shape, dtype):
    h, w = shape
    climate = Climate.__new__(Climate)
    climate.g = Grid(w, h, CONFIG.radius_km)
    rng = np.random.default_rng(4751)
    u, v = [rng.normal(0, 25, shape).astype(dtype) for _ in range(2)]
    fields = [rng.normal(size=(h, w*2)).astype(dtype)[:, ::2] for _ in range(4)]
    for dt in (0.0, 3e4, 2e9):
        sample = climate._advection_sampler(u, v, dt)
        for field in fields:
            np.testing.assert_array_equal(sample(field), reference_advection(
                climate.g, field, u, v, dt))


def test_sampler_wraps_longitude_and_clamps_polar_rows():
    climate = Climate.__new__(Climate)
    grid = climate.g = Grid(32, 16, CONFIG.radius_km)
    field = np.arange(grid.h * grid.w, dtype=float).reshape(grid.h, grid.w)
    sample = climate._advection_sampler(
        grid.dlon_km * 1000, np.full(field.shape, grid.dlat_km * 1000), 1.0)
    expected = np.roll(field[np.minimum(np.arange(grid.h)+1, grid.h-1)], 1, axis=1)
    np.testing.assert_array_equal(sample(field), expected)


def fixture(terrain, wander, iterations=7):
    grid = Grid(32, 16, CONFIG.radius_km)
    y, x = np.indices((grid.h, grid.w))
    land = ((x >= 10) & (x < 27) if terrain == 'mixed'
            else np.full(x.shape, terrain == 'land'))
    elev = np.where(land, 300 + 1700*np.exp(-((x-20)/2)**2), -3200)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, seed=4751,
                  moisture_iterations=iterations, storm_wander_ms=wander,
                  current_iterations=3, sst_advect_iterations=5)
    climate = Climate(grid, cfg, elev, land)
    u = 8 + 2*np.sin(y/3)
    v = 3*np.cos(x/4)
    temp = 24 - abs(grid.lat2d_deg)/3
    return climate, (u, v, temp, np.where(land, 0, temp))


def test_seasonal_rainfall_receives_finite_ocean_temperatures(monkeypatch):
    climate, _args = fixture('mixed', 0.0, iterations=2)
    original = climate.precipitation
    samples = []

    def observed(u, v, temperature, sst, **kwargs):
        assert np.isfinite(sst).all()
        assert not sst[climate.land].any()
        np.testing.assert_array_equal(sst[climate.ocean], temperature[climate.ocean])
        samples.append(1)
        return original(u, v, temperature, sst, **kwargs)

    monkeypatch.setattr(climate, 'precipitation', observed)
    # This probe closes over the original instance's diagnostic. Seasonal
    # workers copy instances, so observe this one serially; parallel output
    # equality is exercised independently by the kernel-neutrality tests.
    from world.generation_performance import worker_limit
    with worker_limit(1):
        climate.run()
    assert samples
    assert np.isfinite(climate.precip_annual).all()


@pytest.mark.parametrize('terrain', ['mixed', 'ocean', 'land'])
@pytest.mark.parametrize('wander', [0.0, 3.2])
def test_rainfall_and_source_budgets_remain_exact_with_one_sampler_per_step(
        terrain, wander, monkeypatch):
    climate, args = fixture(terrain, wander)
    reference, _ = fixture(terrain, wander)
    original = climate._moisture_advection_sampler
    calls, samplers = [], []
    def prepare(*flow):
        sample = original(*flow)
        field_calls = []
        calls.append(field_calls)
        def observed(field):
            field_calls.append(1)
            return sample(field)
        samplers.append(weakref.ref(observed))
        return observed
    monkeypatch.setattr(climate, '_moisture_advection_sampler', prepare)

    np.testing.assert_array_equal(climate.precipitation(*args),
                                  reference.precipitation(*args))
    actual = climate._last_moisture_diagnostic
    expected = reference._last_moisture_diagnostic
    assert actual['budget'] == expected['budget']
    for source in ('ocean', 'recycled', 'unresolved'):
        np.testing.assert_array_equal(actual['source_precip_raw'][source],
                                      expected['source_precip_raw'][source])
    states = len(climate._storm_wander()) if wander else 1
    assert len(calls) == min(states, climate.cfg.moisture_iterations)
    nonzero_sources = {"mixed": 2, "ocean": 1, "land": 0}[terrain]
    assert sum(map(len, calls)) <= nonzero_sources*(climate.cfg.moisture_iterations-1)
    if terrain != "land":
        assert sum(map(len, calls)) >= climate.cfg.moisture_iterations-1
    assert all(ref() is None for ref in samplers)  # Cache expires with this season call.


@pytest.mark.parametrize('iterations', [0, 5])
def test_sst_reuses_fixed_currents_and_coast_mask(iterations, monkeypatch):
    climate, (u, v, temp, _) = fixture('mixed', 0)
    climate.cfg = replace(climate.cfg, sst_advect_iterations=iterations)
    original = climate._advection_sampler
    built, sampled = [], []
    def prepare(*flow):
        built.append(1)
        sampler = original(*flow)
        def sample(field):
            sampled.append(1)
            return sampler(field)
        return sample
    monkeypatch.setattr(climate, '_advection_sampler', prepare)
    assert np.isfinite(climate.current_sst_anomaly(u/10, v/10, temp)).all()
    assert len(built) == (1 if iterations else 0)
    assert len(sampled) == (iterations+1 if iterations else 0)


def test_zero_moisture_steps_do_not_prepare_unused_geometry(monkeypatch):
    climate, args = fixture('mixed', 0, iterations=0)
    def unexpected(*_args):
        pytest.fail('No advection should be prepared without a transport step')
    monkeypatch.setattr(climate, '_advection_sampler', unexpected)
    assert not climate.precipitation(*args).any()
