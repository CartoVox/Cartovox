"""The flat world's climate proper (world/flat_climate.py, world/flat_currents.py,
world/flat_solve.py; docs/design/flat-worlds.md P3)."""

import math

import numpy as np
import pytest

from world import flat_climate as fc
from world import flat_currents
from world.config import PlanetConfig
from world.flat_solve import bicgstab, stencil
from world.planar_grid import PlanarGrid


def test_bicgstab_solves_each_row_of_a_batch_on_its_own():
    st = stencil(12, 16, wraps=False)
    rng = np.random.default_rng(3)
    diag = 4.5 + rng.random((3, st.n))
    off = np.where(st.missing, 0.0, -1.0)[:, None, :] * np.ones((4, 3, st.n))
    x_true = rng.standard_normal((3, st.n))
    b = st.matvec(diag, off, x_true)
    x, residual, _iterations = bicgstab(st, diag, off, b, tol=1e-10)
    assert np.allclose(x, x_true, atol=1e-7)
    assert residual.max() < 1e-9
    # Complex systems (the energy balance's harmonics) too.
    diag_c = diag + 1j * rng.random((3, st.n))
    b_c = st.matvec(diag_c, off.astype(complex), x_true)
    x_c, _r, _i = bicgstab(st, diag_c, off.astype(complex), b_c, tol=1e-10)
    assert np.allclose(x_c, x_true, atol=1e-7)


def test_label_four_numbers_the_seas_largest_first_and_joins_a_torus():
    mask = np.zeros((6, 10), dtype=bool)
    mask[:, :2] = True
    mask[:, -1] = True
    mask[2:4, 4:7] = True
    plain = fc.label_four(mask, wraps=False)
    assert plain.max() == 3 and (plain[:, :2] == 1).all()
    wrapped = fc.label_four(mask, wraps=True)
    assert wrapped.max() == 2 and wrapped[0, -1] == wrapped[0, 0] == 1


def _basin(f0):
    grid = PlanarGrid(120, 80, 50.0, edge="sea")
    cg = fc.climate_grid(grid)
    land = np.zeros((grid.h, grid.w))
    land[:, :5] = land[:, -5:] = land[:5] = land[-5:] = 1.0
    share = cg.down(land)
    # Westerlies in the north, easterlies in the south: one gyre.
    y = cg.grid.y2d_km
    u = np.repeat((-8.0 * np.cos(np.pi * y / cg.grid.height_km))[None], 12, 0)
    beta = abs(f0) * flat_currents.BETA_SHARE / (cg.grid.height_km * 500.0)
    return flat_currents.solve(cg, 1.0 - share, u, np.zeros_like(u), f0, beta), cg


def test_a_still_world_turns_a_symmetric_gyre_and_a_spinning_one_crowds_it_west():
    still, cg = _basin(0.0)
    speeds = flat_currents.boundary_speeds(still, cg.grid)
    assert speeds["west_ms"] == pytest.approx(speeds["east_ms"], rel=0.05)
    assert math.isinf(still.boundary_km)
    spinning, cg = _basin(1.0e-4)
    speeds = flat_currents.boundary_speeds(spinning, cg.grid)
    assert speeds["west_ms"] > 4.0 * speeds["east_ms"]
    row = cg.grid.h // 2
    assert int(np.argmax(np.abs(spinning.psi[row]))) < cg.grid.w // 4
    assert spinning.residual < 1e-5


def test_the_spin_latitude_is_zero_on_a_still_world_and_grows_north_on_a_spinning_one():
    still, radius = fc.spin_latitude({"flat_wind_turn_deg": 0, "flat_height_km": 4000}, 8)
    assert np.allclose(still, 0.0) and radius == pytest.approx(4000.0 / math.pi)
    spun, _radius = fc.spin_latitude({"flat_wind_turn_deg": 30, "flat_height_km": 4000}, 8)
    assert (np.diff(spun) < 0).all() and spun.min() > 0.0
    torus, _radius = fc.spin_latitude({"flat_wind_turn_deg": 30, "flat_edge": "wrap"}, 8)
    assert np.allclose(torus, torus[0])


def _cfg(**kw):
    values = dict(width=120, height=60, world_shape="flat", seed=5)
    values.update(kw)
    return PlanetConfig(**values)


def test_the_energy_balance_keeps_the_worlds_heat_and_the_sea_lags_and_damps():
    grid = PlanarGrid(40, 24, 150.0)
    cg = fc.climate_grid(grid)
    month = np.arange(12)[:, None, None]
    # A uniform year-round sun with a seasonal swing: the sea and land
    # halves see the same forcing.
    sun = 342.0 + 40.0 * np.cos(2.0 * np.pi * (month + 0.5) / 12.0) * np.ones((12, 24, 40))
    land = np.zeros((24, 40))
    land[:, 20:] = 1.0
    balance = fc.energy_balance(cg, _cfg(), sun, land)
    air = balance.air.reshape(12, 24, 40)
    # No ice at these warmths: the year's mean is the radiative balance's.
    expected = (342.0 * (1.0 - fc.ALBEDO) - fc.OLR_A) / fc.OLR_B
    assert air.mean() == pytest.approx(expected, abs=0.05)
    land_t = balance.land.reshape(12, 24, 40)[:, 12, 35]
    sea_t = balance.sea.reshape(12, 24, 40)[:, 12, 5]
    assert np.ptp(land_t) > 3.0 * np.ptp(sea_t)
    # The sea's warmest month comes later than the land's.
    assert (int(np.argmax(sea_t)) - int(np.argmax(land_t))) % 12 >= 1


def test_the_carried_heat_moves_warmth_without_making_any():
    grid = PlanarGrid(30, 20, 100.0)
    psi = np.zeros((20, 30))
    psi[4:16, 4:26] = np.sin(np.linspace(0, np.pi, 12))[:, None] * np.sin(
        np.linspace(0, np.pi, 22))[None, :] * 1.0e7
    coefficients = fc._carried_heat(grid, psi, np.zeros((20, 30)))
    st = stencil(20, 30, False)
    diag = np.maximum(coefficients, 0.0).sum(axis=0)[None, :]
    off = np.minimum(coefficients, 0.0)[:, None, :]
    # Every cell's out equals its in (rows sum to 0), and the heat leaving
    # one cell is the heat arriving at the next (columns sum to 0).
    ones = np.ones((1, st.n))
    assert np.allclose(st.matvec(diag, off, ones), 0.0, atol=1e-9 * diag.max())
    rng = np.random.default_rng(1)
    field = rng.random((1, st.n))
    assert st.matvec(diag, off, field).sum() == pytest.approx(0.0, abs=1e-6 * diag.max())


def _rain_shadow_world():
    grid = PlanarGrid(90, 40, 40.0)
    land = np.zeros((40, 90), dtype=bool)
    land[:, 40:] = True
    x = np.arange(90)
    ridge = 2500.0 * np.exp(-((x - 60) / 4.0) ** 2)
    elevation = np.where(land, 100.0 + ridge[None, :], -2000.0)
    cg = fc.climate_grid(grid)
    air = np.full((12, cg.grid.h, cg.grid.w), 18.0)
    u = np.full(air.shape, 8.0)
    v = np.zeros(air.shape)
    share = cg.down(land.astype(float))
    ground = cg.down(np.where(land, elevation, 0.0))
    return grid, cg, land, elevation, air, u, v, share, ground


def test_moisture_rains_what_evaporates_and_a_range_casts_a_shadow():
    grid, cg, land, elevation, air, u, v, share, ground = _rain_shadow_world()
    moist = fc.moisture(cg, air, u, v, share, ground, np.zeros(air.shape))
    budget = moist.budget
    assert budget["rain_mm_year"] == pytest.approx(budget["evaporation_mm_year"], rel=0.02)
    rain = fc.fine_rain(cg, moist, u, v, (np.zeros(u.shape), np.zeros(u.shape)), elevation)
    annual = rain.mean(axis=0)
    windward = annual[:, 50:57].mean()
    lee = annual[:, 64:72].mean()
    assert windward > 1.5 * lee


def test_koppen_from_twelve_months():
    from world.koppen import KOPPEN_INDEX as K
    months = np.arange(12)
    hot = np.full(12, 27.0)
    wet = np.full(12, 250.0)
    seasonal = 15.0 + 10.0 * np.cos(2 * np.pi * (months - 6) / 12)
    summer = np.cos(2 * np.pi * (months - 6) / 12) > 0.1
    cases = {
        "Af": (hot, wet),
        "BWh": (hot, np.full(12, 5.0)),
        "ET": (np.full(12, 4.0), np.full(12, 40.0)),
        "Csa": (seasonal + 2.0, np.where(summer, 5.0, 110.0)),
        "Cfb": (seasonal - 4.0, np.full(12, 80.0)),
        "Dfc": (seasonal - 12.0, np.full(12, 50.0)),
    }
    t = np.stack([value[0] for value in cases.values()], axis=1)[:, :, None]
    p = np.stack([value[1] for value in cases.values()], axis=1)[:, :, None]
    land = np.ones((len(cases), 1), dtype=bool)
    classes, aridity = fc.koppen(t, p, land)
    assert [int(value) for value in classes[:, 0]] == [K[code] for code in cases]
    assert aridity[1, 0] < 0.5 < aridity[0, 0]


@pytest.mark.parametrize("sun", ["circling", "fixed", "twin"])
def test_the_climate_is_sane_for_each_sun(sun):
    from world.flat_sun import sunlight
    from world.flat_tectonics import build
    from world.planar_grid import planar_grid_for
    cfg = _cfg(flat_sun=sun, flat_wind_turn_deg=30.0)
    grid = planar_grid_for(cfg)
    tec = build(grid, cfg, np.random.default_rng(cfg.seed))
    clim = fc.simulate(grid, cfg, sunlight(grid, cfg), tec.elevation, tec.land)
    land = tec.land
    assert np.isfinite(clim.monthly_c).all() and np.isfinite(clim.rain_monthly_mm).all()
    assert (clim.rain_monthly_mm >= 0.0).all()
    assert -60.0 < clim.temperature_c[grid.inside].mean() < 40.0
    assert 100.0 < float(np.median(clim.precipitation_mm[land])) < 4000.0
    assert 0.5 < clim.measures["wind_ms"]["mean"] < 15.0
    assert (clim.koppen[land] >= 0).all() and (clim.koppen[~land] == -1).all()
    budget = clim.measures["moisture_budget"]
    assert budget["rain_mm_year"] == pytest.approx(budget["evaporation_mm_year"], rel=0.02)
    swing = np.ptp(clim.monthly_c, axis=0)
    if sun == "fixed":
        assert swing.max() < 0.5
    else:
        assert swing[land].mean() > swing[grid.inside & ~land].mean()
    # Currents run only at sea.
    assert not np.hypot(clim.current_e, clim.current_n)[land].any()


@pytest.mark.parametrize("edge", ["sea", "wrap"])
def test_a_stack_of_months_shifts_and_differentiates_as_each_month_does(edge):
    grid = PlanarGrid(9, 7, 10.0, edge=edge)
    stack = np.random.default_rng(2).random((3, 7, 9))
    for months, one in zip(grid.gradient(stack), zip(*(grid.gradient(m) for m in stack))):
        assert np.array_equal(months, np.stack(one))
    assert np.array_equal(grid.divergence(stack, stack),
                          np.stack([grid.divergence(m, m) for m in stack]))


def test_winds_turn_right_round_a_warm_low_on_a_world_spinning_clockwise():
    grid = PlanarGrid(60, 40, 100.0)
    air = (30.0 - np.hypot(grid.x2d_km, grid.y2d_km) / 200.0)[None]
    _pressure, u, v = fc.pressure_winds(grid, air, np.full((40, 60), 1.0e-4),
                                        np.zeros((40, 60)))
    # North of the low the air runs in toward it (south) and is turned to
    # its right (west): round the low the opposite way to the clock.
    assert u[0, 8, 30] < 0.0 and v[0, 8, 30] < 0.0
    _pressure, u, v = fc.pressure_winds(grid, air, np.zeros((40, 60)), np.zeros((40, 60)))
    assert abs(u[0, 8, 30]) < 0.2 * abs(v[0, 8, 30]) and v[0, 8, 30] < 0.0
