"""Exact reference comparisons across varied inputs, not expected world trends."""
import ast
import dataclasses
from pathlib import Path
from types import MethodType
from unittest.mock import patch

import numpy as np
import pytest

from world import climate, hydrography, naming
from world.config import CONFIG
from world.sphere import Grid


def reference(module, *names):
    source = Path(__file__).resolve().parents[1] / 'scripts' / 'portable_generation_reference.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    namespace = dict(vars(module))
    exec(compile(ast.Module(body=body, type_ignores=[]), str(source), 'exec'), namespace)
    return namespace[names[-1]]


def exact(a, b):
    if dataclasses.is_dataclass(a):
        exact(dataclasses.asdict(a), dataclasses.asdict(b))
    elif isinstance(a, np.ndarray):
        assert a.dtype == b.dtype and a.shape == b.shape
        assert a.tobytes() == b.tobytes()
    elif isinstance(a, dict):
        assert a.keys() == b.keys()
        for key in a:
            exact(a[key], b[key])
    elif isinstance(a, (tuple, list)):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            exact(x, y)
    else:
        assert a == b


@pytest.mark.parametrize('shape', [(9, 17), (16, 32), (21, 24)])
@pytest.mark.parametrize('kind', ['noise', 'flat', 'ocean', 'land', 'seam'])
def test_conditioning_matches_reference_for_every_field_and_basin(shape, kind):
    h, w = shape
    g = Grid(w, h, 3900.)
    rng = np.random.default_rng(h * w)
    z = rng.normal(100, 900, shape)
    if kind == 'flat':
        z[:] = 500
        z[0] = -100
        z[3:6, 3:6] = 20
    elif kind == 'ocean':
        z[:] = -200
    elif kind == 'land':
        z = np.abs(z) + 1
    elif kind == 'seam':
        z[:] = -100
        z[1:-1, :3] = z[1:-1, -3:] = 500
        z[3:6, :2] = z[3:6, -2:] = 10
    old = reference(hydrography, '_priority_flood_core', '_spill_edge', 'condition_terrain')
    saved = z.copy()
    expected = old(g, CONFIG, z, z > 0)
    with patch.object(hydrography, '_neighbour_indices', wraps=hydrography._neighbour_indices) as build:
        result = hydrography.condition_terrain(g, CONFIG, z, z > 0)
    exact(result, expected)
    exact(z, saved)
    assert build.call_count == 1
    # A second call must read changed terrain, not the previous basin result.
    z = np.roll(z, 2, axis=1) + rng.normal(0, 20, shape)
    exact(hydrography.condition_terrain(g, CONFIG, z, z > 0), old(g, CONFIG, z, z > 0))


@pytest.mark.parametrize('seed,wander,iterations', [(3, 0., 0), (7, 0., 9), (19, 8., 1), (41, 15., 11)])
@pytest.mark.parametrize('land_share', [0., .35, 1.])
def test_precipitation_keeps_rain_and_every_tracer_budget(seed, wander, iterations, land_share):
    g = Grid(32, 16, 6371.)
    rng = np.random.default_rng(seed)
    land = rng.random((16, 32)) < land_share
    z = np.where(land, rng.uniform(1, 9000, land.shape), -1000.)
    cfg = dataclasses.replace(CONFIG, seed=seed, storm_wander_ms=wander, moisture_iterations=iterations)
    a = climate.Climate(g, cfg, z, land)
    b = climate.Climate(g, cfg, z, land)
    b.precipitation = MethodType(reference(climate, 'precipitation'), b)
    args = [rng.uniform(-30, 30, land.shape), rng.uniform(-20, 20, land.shape),
            rng.uniform(-40, 45, land.shape), rng.uniform(-2, 34, land.shape)]
    exact(a.precipitation(*args), b.precipitation(*args))
    exact(a._last_moisture_diagnostic, b._last_moisture_diagnostic)


@pytest.mark.parametrize('seed,samples', [(1, 4), (47, 8), (908, 12)])
def test_full_climate_run_reuses_only_seeded_noise_and_rebuilds_next_run(seed, samples):
    radius = {1: 2000., 47: 6371., 908: 14000.}[seed]
    g = Grid(32, 16, radius)
    rng = np.random.default_rng(seed)
    z = rng.normal(-100, 1800, (16, 32))
    cfg = dataclasses.replace(CONFIG, seed=seed, moisture_iterations=5,
                              current_iterations=5, sst_advect_iterations=3,
                              climate_samples_per_year=samples, radius_km=radius,
                              orbital_eccentricity={1:0.,47:.2,908:.6}[seed],
                              day_length_hours={1:8.,47:26.,908:90.}[seed])
    a = climate.Climate(g, cfg, z, z > 0)
    b = climate.Climate(g, cfg, z, z > 0)
    old = reference(climate, 'precipitation')
    b.precipitation = lambda u,v,t,s,**kw: old(b,u,v,t,s)
    with patch.object(a, '_noise_field', wraps=a._noise_field) as noise:
        a.run()
        assert noise.call_count == 12
    b.run()
    for key, value in vars(a).items():
        if isinstance(value, (np.ndarray, dict)):
            exact(value, vars(b)[key])
    a.cfg = dataclasses.replace(cfg, seed=seed + 1, storm_wander_ms=3.)
    fresh = climate.Climate(g, a.cfg, z, z > 0)
    exact(a._storm_wander(), fresh._storm_wander())
    assert not hasattr(a, '_wander')  # no persistent seasonal/stencil cache


def test_registry_keeps_exact_conflicts_alternatives_locks_and_order():
    old = reference(naming, 'build_name_registry')
    # Similar names, long common prefixes, Unicode, empty phonetic keys, and
    # widely differing lengths exercise both threshold and same-opening rules.
    words = ['Thara', 'Tara', 'Tharra', 'Pharos', 'Faros', 'Álven', 'Alven',
             'Stonebridge', 'Stonebrook', '123', '!!!', 'A', 'Aeolianthunder',
             'Kharak', 'Gharak', 'Raven', 'Haven', 'The Sea of X']
    for seed in (2, 31, 909):
        named = {'world': 'Test', 'rivers': {str(i): word for i, word in enumerate(words)}}
        choices = {'entities': {'rivers:0': {'selected': 'Tara', 'locked': True},
                                'rivers:1': {'selected': 'Tara', 'locked': True}}, 'banned': []}
        exact(naming.build_name_registry(named, seed, choices), old(named, seed, choices))
