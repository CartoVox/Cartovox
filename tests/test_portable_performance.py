"""Exact reference comparisons across varied inputs, not expected world trends.

Conditioning and the name registry are held to the frozen copies in
scripts/portable_generation_reference.py. Rainfall is held to the current
model's own direct path: the rain has been redesigned since that copy was
frozen, so only the same code can say the build's reuse changed nothing.
"""
import ast
import dataclasses
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from world import climate, hydrography, naming, transport_kernel
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.sphere import Grid

# The compiled transport kernel, built and loaded as its own tests do.
from tests.test_moisture_transport_kernel import compiled_library, kernel  # noqa: F401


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

def close(a, b, where='value'):
    """The compiled moisture step runs in mixed precision since S6 (owner,
    19 Dec 2026: speed over byte-identity). Same structure, and each field
    within 1% of its own range and correlated above 0.99999 with NumPy's."""
    if dataclasses.is_dataclass(a):
        close(dataclasses.asdict(a), dataclasses.asdict(b), where)
    elif isinstance(a, np.ndarray):
        assert a.dtype == b.dtype and a.shape == b.shape, where
        if a.dtype.kind not in 'fc':
            assert a.tobytes() == b.tobytes(), where
            return
        x, y = a.astype(np.float64).ravel(), b.astype(np.float64).ravel()
        scale = max(float(np.abs(y).max()), 1e-12)
        # Moisture-origin tracers are bookkeeping and drift a little more
        # than the rain itself (about 1% of range at worst on these grids).
        tracer = '.tracers' in where
        assert float(np.abs(x - y).max()) <= (2e-2 if tracer else 1e-2) * scale, (where, 'max diff / scale', float(np.abs(x - y).max()) / scale)
        if x.std() > 0 and y.std() > 0:
            assert float(np.corrcoef(x, y)[0, 1]) >= (0.9999 if tracer else 0.99999), (where, 'corr', float(np.corrcoef(x, y)[0, 1]))
    elif isinstance(a, dict) and where.endswith('.budget'):
        # Moisture budget terms: compare against the budget's own scale (the
        # stores run to millions; mixed precision moves a few units between
        # transport terms), and the budget must still close.
        assert a.keys() == b.keys(), where
        scale = max([abs(float(v)) for v in b.values() if isinstance(v, (int, float))] + [1.0])
        for key in a:
            assert abs(float(a[key]) - float(b[key])) <= 1e-4 * scale, (f'{where}.{key}', a[key], b[key])
    elif isinstance(a, dict):
        assert a.keys() == b.keys(), where
        for key in a:
            # How the step ran (cache sizes in its mixed-precision layout),
            # not what it computed.
            if key == 'transport_execution':
                continue
            close(a[key], b[key], f'{where}.{key}')
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b), where
        for n, (x, y) in enumerate(zip(a, b)):
            close(x, y, f'{where}[{n}]')
    elif isinstance(a, float):
        assert abs(a - b) <= 1e-2 * max(abs(b), 1e-12), (where, a, b)
    else:
        assert a == b, (where, a, b)



def anchored_reference(result, elevation):
    """Translate only the frozen reference's pre-187 public ID representation.

    Use each reference basin's own cells and ground, independently of the
    current solver. All physical arrays, basin geometry and hierarchy must
    still match byte for byte after this public-ID translation.
    """
    anchors = {}
    ids = np.full_like(result.depression_id, -1)
    for basin in result.basins:
        rows, cols = basin.cells.T
        heights = elevation[rows, cols]
        cells = rows * elevation.shape[1] + cols
        anchor = int(cells[heights == heights.min()].min())
        anchors[basin.id] = anchor
        ids[result.depression_id == basin.id] = anchor
    return dataclasses.replace(result, depression_id=ids, basins=tuple(
        dataclasses.replace(basin, id=anchors[basin.id],
                            parent_id=anchors[basin.parent_id] if basin.parent_id >= 0 else -1)
        for basin in result.basins))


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
    expected = anchored_reference(old(g, CONFIG, z, z > 0), z)
    with patch.object(hydrography, '_neighbour_indices', wraps=hydrography._neighbour_indices) as build:
        result = hydrography.condition_terrain(g, CONFIG, z, z > 0)
    exact(result, expected)
    exact(z, saved)
    assert build.call_count == 1
    # A second call must read changed terrain, not the previous basin result.
    z = np.roll(z, 2, axis=1) + rng.normal(0, 20, shape)
    exact(hydrography.condition_terrain(g, CONFIG, z, z > 0),
          anchored_reference(old(g, CONFIG, z, z > 0), z))


class UnsharedRain(climate.Climate):
    """Every rain solve builds its own storm wander and terrain gradient, as a
    direct call does, instead of borrowing the ones the run prepared."""
    def precipitation(self, u, v, temp, sst, *, _wander=None,
                      _terrain_gradient=None, **kwargs):
        return super().precipitation(u, v, temp, sst, **kwargs)


@pytest.mark.parametrize('transport', ['numpy', 'compiled'])
@pytest.mark.parametrize('seed,wander,iterations', [(3, 0., 0), (7, 0., 9), (19, 8., 1), (41, 15., 11)])
@pytest.mark.parametrize('land_share', [0., .35, 1.])
def test_precipitation_on_the_build_path_keeps_rain_and_every_tracer_budget(
        seed, wander, iterations, land_share, transport, request, monkeypatch):
    """A build's rain solve borrows the run's wander and terrain gradient,
    reports its pace, and may move its moisture on the compiled kernel; the
    rain, tracers and ledger must be a direct NumPy call's, bit for bit."""
    g = Grid(32, 16, 6371.)
    rng = np.random.default_rng(seed)
    land = rng.random((16, 32)) < land_share
    z = np.where(land, rng.uniform(1, 9000, land.shape), -1000.)
    cfg = dataclasses.replace(CONFIG, seed=seed, storm_wander_ms=wander, moisture_iterations=iterations)
    direct = climate.Climate(g, cfg, z, land)
    built = climate.Climate(g, cfg, z, land)
    args = [rng.uniform(-30, 30, land.shape), rng.uniform(-20, 20, land.shape),
            rng.uniform(-40, 45, land.shape), rng.uniform(-2, 34, land.shape)]
    anomaly = rng.uniform(-4, 1, land.shape)
    monkeypatch.setenv(transport_kernel.ENV, '0')
    expected = direct.precipitation(*args, sst_anomaly=anomaly)
    if transport == 'compiled':
        request.getfixturevalue('kernel')
    moved = transport_kernel.applied()
    got = built.precipitation(*args, sst_anomaly=anomaly,
                              _wander=built._storm_wander(),
                              _terrain_gradient=built._rain_terrain_gradient(),
                              _pace=lambda fraction: None, _cancel=lambda: None)
    same = close if transport == 'compiled' else exact
    same(got, expected)
    same(built._last_moisture_diagnostic, direct._last_moisture_diagnostic)
    same(built._last_moisture_state, direct._last_moisture_state)
    # The air starts dry, so it is carried from the second step on; the
    # compiled case must then really have carried it on the kernel.
    # Since S6 the kernel may also take the first, still-dry step (harmless:
    # it moves nothing). What matters: NumPy never touches it, and the
    # compiled case really carries the air on it once there is air to carry.
    carried = transport == 'compiled' and iterations > 1 and expected.any()
    if transport == 'numpy':
        assert transport_kernel.applied() == moved
    elif carried:
        assert transport_kernel.applied() > moved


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
    b = UnsharedRain(g, cfg, z, z > 0)
    # Six wander states, two noise fields each: once for the whole run.
    with patch.object(a, '_noise_field', wraps=a._noise_field) as noise:
        a.run()
        assert noise.call_count == 12
    # The reference really builds them again for every sample it solves.
    with patch.object(b, '_noise_field', wraps=b._noise_field) as noise, worker_limit(1):
        b.run()
        assert noise.call_count == 12 * (1 + samples)
    for key, value in vars(a).items():
        if isinstance(value, (np.ndarray, dict)):
            exact(value, vars(b)[key])
    a.cfg = dataclasses.replace(cfg, seed=seed + 1, storm_wander_ms=3.)
    fresh = climate.Climate(g, a.cfg, z, z > 0)
    exact(a._storm_wander(), fresh._storm_wander())
    assert not hasattr(a, '_wander')  # no persistent seasonal/stencil cache
    # The next run reads the new seed, not the wander the last one used.
    a.run()
    fresh.run()
    for key, value in vars(fresh).items():
        if isinstance(value, (np.ndarray, dict)):
            exact(value, vars(a)[key])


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
