"""The compiled moisture step is NumPy's, bit for bit, in a whole climate solve."""
from dataclasses import replace

import numpy as np
import pytest

from world import rain_kernel
from world.climate import Climate
from world.config import CONFIG
from world.soil_water import climate_evaporation
from world.sphere import Grid, Noise3D

pytestmark = pytest.mark.skipif(not rain_kernel.available(),
                                reason="the compiled moisture step is not built here")


def _two_solves(width=97, height=49):
    """A build's two solves: the first, then the final one warm-started from
    its air and fed its soil's evaporation (the land-store path)."""
    cfg = replace(CONFIG, width=width, height=height, seed=7, moisture_iterations=18,
                  current_iterations=40, climate_samples_per_year=4)
    grid = Grid(width, height, cfg.radius_km)
    elevation = Noise3D(cfg.seed).fbm(grid.xyz, 4) * 4000.0
    elevation = np.where(np.abs(elevation) < 400.0, elevation * 0.3 - 600.0, elevation)
    first = Climate(Grid(width, height, cfg.radius_km), cfg, elevation, elevation > 0.0)
    first.run()
    final = Climate(Grid(width, height, cfg.radius_km), cfg, elevation, elevation > 0.0)
    final.run(warm_start=first.moisture_states(),
              land_evaporation=climate_evaporation(first.g, cfg, first, first.land))
    return first, final


def _flat(prefix, value, out):
    if isinstance(value, np.ndarray):
        out[prefix] = (value.dtype.str, value.shape, value.tobytes())
    elif isinstance(value, dict):
        for key, item in value.items():
            _flat(f"{prefix}.{key}", item, out)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _flat(f"{prefix}[{index}]", item, out)
    elif isinstance(value, float):
        out[prefix] = np.float64(value).tobytes()
    else:
        out[prefix] = repr(value)


def _fields(model):
    out = {}
    for name, value in vars(model).items():
        if name not in {"cfg", "g", "_noise", "_trace_grid", "execution_workers", "orbit"}:
            _flat(name, value, out)
    return {key: value for key, value in out.items() if "seconds" not in key}


def test_a_climate_solved_with_the_kernel_is_numpys(monkeypatch):
    used = []
    original = rain_kernel.Step.rain

    def counted(self, *args):
        rained = original(self, *args)
        used.append((rained is not None, self._land_store is not None))
        return rained

    monkeypatch.setattr(rain_kernel.Step, "rain", counted)
    compiled = _two_solves()
    # Both solves, the final one with the soil's store, took the kernel.
    assert used and all(taken for taken, _store in used)
    assert any(store for _taken, store in used)
    monkeypatch.setattr(rain_kernel, "_load", lambda: None)
    reference = _two_solves()
    for got, want in zip(compiled, reference):
        got_fields, want_fields = _fields(got), _fields(want)
        assert got_fields.keys() == want_fields.keys()
        assert [key for key in got_fields if got_fields[key] != want_fields[key]] == []


def test_the_library_passes_its_self_check():
    assert rain_kernel.self_check() is None


def test_planes_the_kernel_cannot_read_take_the_numpy_step():
    shape = (6, 9)
    area = np.ones(shape)
    planes = dict(qsat_sea=np.ones(shape), sea_uptake=np.ones(shape),
                  base_lift=np.ones(shape), qsat_cap=np.ones(shape),
                  front_capacity=np.ones(shape), storm_lift=np.ones(shape),
                  slope_lift=np.ones(shape), land_recycle=np.ones(shape))
    ice = dict(iced=np.array([3, 1]), ice_qsat=np.ones(2), ice_rate=np.ones(2))
    # Sea ice out of order, a float32 plane and a strided one are refused.
    assert rain_kernel.Step.prepare(area, land_store=None, rate=1.0, **planes, **ice) is None
    ice["iced"] = np.array([1, 3])
    assert rain_kernel.Step.prepare(
        area, land_store=None, rate=1.0, **{**planes, "qsat_cap": np.ones(shape, np.float32)},
        **ice) is None
    step = rain_kernel.Step.prepare(area, land_store=None, rate=1.0, **planes, **ice)
    assert step is not None
    strided = np.ones((6, 18))[:, ::2]
    tracers = [np.ones(shape) for _ in range(3)]
    sources = [np.zeros(shape) for _ in range(3)]
    assert step.rain(strided, tracers, sources, np.zeros(shape), np.zeros(shape),
                     np.zeros(shape), 1.0, 0.0) is None
    # Nothing was touched on the way out.
    assert all(np.all(source == 0.0) for source in sources)
    assert step.summed([strided]) is None


def test_the_zero_test_answers_as_np_any_does():
    assert not rain_kernel.any_nonzero(np.zeros(1000))
    assert rain_kernel.any_nonzero(np.array([0.0, -0.0, np.nan]))
    assert rain_kernel.any_nonzero(np.array([0.0, 1e-300]))
    assert not rain_kernel.any_nonzero(np.array([0.0, -0.0]))
    assert rain_kernel.any_nonzero(np.ones((4, 4))[:, ::2])


@pytest.mark.parametrize("threads", ["1", "3", "8"])
def test_the_step_split_into_bands_is_the_same(monkeypatch, threads):
    monkeypatch.setenv("ATLAS_TRANSPORT_THREADS", threads)
    assert rain_kernel.self_check() is None


def test_a_window_solved_with_the_kernel_is_numpys(monkeypatch):
    """A local rebuild's window: cropped planes, interior totals, held edges."""
    from test_climate_settled_solve import _boundary, _solve, _world
    from world import transport_kernel
    from world.climate_window import ClimateWindow

    grid, cfg, elevation, land = _world(iterations=60)
    cold = _solve(grid, cfg, elevation, land)
    edited = elevation.copy()
    edited[15:19, [64, 65, 66, 67]] += 1500.0
    boundary = _boundary(cold, fields=("precip_raw", "temperature", "wind_u", "wind_v"))
    window = ClimateWindow((12, 22), (60, 82))     # across the date line
    used = []
    original = rain_kernel.Step.rain

    def checked(self, *args):
        result = original(self, *args)
        used.append(result is not None)
        return result

    monkeypatch.setattr(rain_kernel.Step, "rain", checked)
    compiled = _solve(grid, cfg, edited, edited > 0.0, window=window, boundary=boundary)
    assert used and all(used), (sum(used), len(used))
    monkeypatch.setattr(rain_kernel, "_load", lambda: None)
    monkeypatch.setattr(transport_kernel, "EXCHANGE_MIN_CELLS", 10 ** 9)
    reference = _solve(grid, cfg, edited, edited > 0.0, window=window, boundary=boundary)
    got, want = _fields(compiled), _fields(reference)
    assert got.keys() == want.keys()
    assert [key for key in got if got[key] != want[key]] == []


def test_native_weather_carries_both_sources_and_closes_the_ledger(monkeypatch):
    from world import transport_kernel as tk

    if not hasattr(tk._load(), "cvx_weather_step_v1"):
        pytest.skip("whole-step transport is not built")
    monkeypatch.setattr(tk, "MIN_CELLS", 1)
    used = []
    advance = tk.WeatherStep.advance

    def checked(step, *args):
        result = advance(step, *args)
        used.append((result is not None, step.fixed[11] is not None))
        return result

    monkeypatch.setattr(tk.WeatherStep, "advance", checked)
    fast = _two_solves()
    assert used and all(ok for ok, _ in used) and any(store for _, store in used)
    monkeypatch.setattr(tk.WeatherStep, "prepare", lambda *args: None)
    for got, want in zip(fast, _two_solves()):
        assert np.corrcoef(got.precip_annual.ravel(), want.precip_annual.ravel())[0, 1] > .99999
        for season in got.seasons.values():
            assert np.all(season["precip_raw"] >= 0)
        ledger = got._last_moisture_diagnostic["budget"]
        assert abs(ledger["closure_residual"]) < ledger["precipitation"] * 1e-10
        assert abs(ledger["numerical_transport_adjustment"]) < ledger["precipitation"] * 1e-5


def test_worker_team_keeps_the_same_rain_across_band_boundaries(monkeypatch):
    from world import transport_kernel as tk

    if not hasattr(tk._load(), "cvx_weather_step_v1"):
        pytest.skip("whole-step transport is not built")
    monkeypatch.setattr(tk, "MIN_CELLS", 1)
    w, h = 288, 144
    cfg = replace(CONFIG, width=w, height=h, seed=47, moisture_iterations=6,
                  storm_wander_ms=0.)
    grid = Grid(w, h, cfg.radius_km)
    elevation = Noise3D(cfg.seed).fbm(grid.xyz, 3) * 2000.
    temp = np.full_like(elevation, 19.)
    winds = 11*np.cos(grid.lat2d), 7*np.sin(grid.lon2d)
    taken = []
    advance = tk.WeatherStep.advance

    def checked(step, *args):
        result = advance(step, *args)
        assert result is not None
        taken.append(tk.threads())
        return result

    monkeypatch.setattr(tk.WeatherStep, "advance", checked)

    def solve(n):
        monkeypatch.setenv("ATLAS_TRANSPORT_THREADS", str(n))
        climate = Climate(grid, cfg, elevation, elevation > 0.)
        return climate.precipitation(*winds, temp, temp)

    np.testing.assert_array_equal(solve(1), solve(3))
    assert set(taken) == {1, 3}


def test_compact_weather_can_decline_after_the_first_wander_state(monkeypatch):
    """Decline after committing one step. The second carrier must be
    rebuilt, and the reference mixer must be available for the rest."""
    from world import transport_kernel as tk

    if not hasattr(tk._load(), "cvx_weather_step_v1"):
        pytest.skip("whole-step transport is not built")
    monkeypatch.setattr(tk, "MIN_CELLS", 1)
    advance = tk.WeatherStep.advance
    declined = []

    def decline_second(step, carrier, *args):
        assert not hasattr(carrier, "flow")
        if getattr(step, "seen", False):
            declined.append(True)
            return None
        step.seen = True
        result = advance(step, carrier, *args)
        assert result is not None
        return result

    monkeypatch.setattr(tk.WeatherStep, "advance", decline_second)
    recovered = _two_solves()
    assert len(declined) == sum(len(c.seasons) for c in recovered)
    monkeypatch.setattr(tk.WeatherStep, "prepare", lambda *args: None)
    for got, want in zip(recovered, _two_solves()):
        np.testing.assert_allclose(got.precip_annual, want.precip_annual, rtol=1e-4, atol=1e-3)
        assert got.moisture_provenance["closure_relative"] < 1e-8
