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
