"""The compiled ground readings are NumPy's, bit for bit (world/ground_kernel.py)."""
import contextlib

import numpy as np
import pytest

from world import dune_fields, ground_kernel
from world.coastal_erosion import _components, _roots
from world.sea_basins import water_components
from world.sphere import Grid, Noise3D, jump_flood_distance
from world.surface_flow import forest_layers, split_drainage

pytestmark = pytest.mark.skipif(not ground_kernel.available(),
                                reason="the compiled ground readings are not built here")


def _bits(a, b):
    a, b = np.asarray(a), np.asarray(b)
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


@contextlib.contextmanager
def _reference():
    from world import grid_kernel
    with ground_kernel.numpy_only(), grid_kernel.numpy_only():
        yield


def _continents(grid, seed, share):
    """A mask shaped like a world's land: fractal noise cut at a quantile."""
    field = Noise3D(seed).fbm(grid.xyz, 6, 1.6)
    return field > np.quantile(field, 1.0 - share)


@pytest.mark.parametrize("w,h", [(48, 24), (97, 31), (360, 180), (720, 360)])
def test_distance_transform_is_numpys(w, h):
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(w * h)
    labels = rng.integers(0, 50, (h, w))
    masks = [rng.random((h, w)) < 0.003, rng.random((h, w)) < 0.4,
             _continents(grid, w, 0.3), ~_continents(grid, h, 0.3),
             np.ones((h, w), dtype=bool)]
    single = np.zeros((h, w), dtype=bool)
    single[h // 3, w - 1] = True
    masks.append(single)
    for mask in masks:
        for given in (None, labels):
            compiled = jump_flood_distance(grid, mask, given)
            with _reference():
                reference = jump_flood_distance(grid, mask, given)
            assert all(_bits(a, b) for a, b in zip(compiled, reference))
    assert ground_kernel.nearest_columns(masks[1][:3]) is not None


def test_einsum_rounding_is_known_here():
    # This NumPy's dot products agree with one of the kernel's roundings;
    # if a future NumPy agrees with none the distances fall back, but the
    # test should say so rather than let the speed quietly go.
    assert ground_kernel.einsum_mode() in (0, 1, 2)


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_dune_bilinear_is_numpys(dtype):
    rng = np.random.default_rng(3)
    field = rng.normal(size=(180, 360)).astype(dtype)
    field[5, :4] = [-0.0, 0.0, 1.0, -1.0]
    rows = np.r_[rng.uniform(-3.0, 183.0, 40_000), 0.0, -0.0, 179.0, 179.5, 5.0]
    cols = np.r_[rng.uniform(-900.0, 900.0, 40_000), -0.0, 0.0, 359.0, 359.99, -1.0]
    compiled = dune_fields._bilinear(field, rows, cols)
    with _reference():
        reference = dune_fields._bilinear(field, rows, cols)
    assert ground_kernel.bilinear(field, rows, cols) is not None
    assert _bits(compiled, reference)
    # Broadcast planes, as the wandering samples read them.
    grid_rows = np.arange(180, dtype=float)[:, None] + rng.normal(0, 2, (180, 360))
    grid_cols = np.arange(360, dtype=float)[None, :] + rng.normal(0, 2, (180, 360))
    compiled = dune_fields._bilinear(field, np.clip(grid_rows, 0, 179.0), grid_cols)
    with _reference():
        reference = dune_fields._bilinear(field, np.clip(grid_rows, 0, 179.0), grid_cols)
    assert _bits(compiled, reference)


@pytest.mark.parametrize("w,h", [(360, 180), (720, 360)])
def test_dune_carry_is_numpys(w, h):
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(w)
    land = _continents(grid, 11, 0.35)
    source = np.where(land & (rng.random((h, w)) < 0.2), rng.random((h, w)), 0.0)
    east, north = rng.normal(0.0, 3.0, (2, h, w))
    east[:4, :10] = 0.0
    north[:4, :10] = 0.0
    for passable in (land, np.ones((h, w), dtype=bool)):
        compiled = dune_fields.carry(grid, source, passable, east, north)
        with _reference():
            reference = dune_fields.carry(grid, source, passable, east, north)
        assert _bits(compiled, reference)
    # A source with a negative zero is refused, and NumPy answers.
    signed = source.copy()
    signed[0, 0] = -0.0
    assert ground_kernel.carry(signed, land, land, source, source, 0.9, 3) is None
    compiled = dune_fields.carry(grid, signed, land, east, north)
    with _reference():
        reference = dune_fields.carry(grid, signed, land, east, north)
    assert _bits(compiled, reference)


@pytest.mark.parametrize("w,h", [(48, 24), (97, 31), (720, 360)])
def test_water_bodies_are_numpys(w, h):
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(h)
    for water in (rng.random((h, w)) < 0.55, ~_continents(grid, 5, 0.3),
                  np.ones((h, w), dtype=bool), rng.random((h, w)) < 0.05):
        compiled = water_components(grid, water)
        with _reference():
            reference = water_components(grid, water)
        assert all(_bits(a, b) for a, b in zip(compiled, reference))


def test_coast_roots_are_numpys():
    rng = np.random.default_rng(9)
    for n, m in ((1, 0), (50, 30), (20_000, 15_000)):
        u = rng.integers(0, n, m)
        v = rng.integers(0, n, m)
        compiled = _roots(n, u, v)
        with _reference():
            reference = _roots(n, u, v)
        assert _bits(compiled, reference)
    mask = rng.random((90, 180)) < 0.5
    compiled = _components(mask)
    with _reference():
        reference = _components(mask)
    assert _bits(compiled, reference)


def _forest(rng, n, branch_share):
    down = np.arange(n) + rng.integers(1, 40, n)
    down = np.where((down < n) & (rng.random(n) < 0.97), down, -1)
    cells = np.flatnonzero((down >= 0) & (rng.random(n) < branch_share))
    targets = np.minimum(cells + rng.integers(1, 30, cells.size), n - 1)
    keep = targets != down[cells]
    cells, targets = cells[keep], targets[keep]
    return down, (cells, targets, np.full(cells.size, 0.3))


@pytest.mark.parametrize("n", [0, 1, 500, 60_000])
def test_forest_layers_are_numpys(n):
    rng = np.random.default_rng(n)
    down, branches = _forest(rng, n, 0.05)
    for given in (None, branches):
        compiled = forest_layers(down, given)
        with _reference():
            reference = forest_layers(down, given)
        assert len(compiled) == len(reference)
        assert all(_bits(a, b) for a, b in zip(compiled, reference))


def test_forest_layers_still_find_a_cycle():
    down = np.array([1, 2, 0, -1])
    with pytest.raises(ValueError, match="cycle"):
        forest_layers(down)
    with _reference(), pytest.raises(ValueError, match="cycle"):
        forest_layers(down)


@pytest.mark.parametrize("w,h", [(96, 48), (360, 180)])
def test_split_drainage_is_numpys(w, h):
    grid = Grid(w, h, 6371.0)
    noise = Noise3D(w + h)
    elevation = noise.fbm(grid.xyz, 6, 1.7) * 3000.0
    elevation[h // 2, : w // 4] = np.round(elevation[h // 2, : w // 4], -3)
    land = elevation > 0.0
    compiled = split_drainage(grid, elevation, land)
    with _reference():
        reference = split_drainage(grid, elevation, land)
    import dataclasses
    for name in (item.name for item in dataclasses.fields(compiled)):
        assert _bits(getattr(compiled, name), getattr(reference, name)), name


def test_self_check_passes():
    assert ground_kernel.self_check() is None


def test_delta_plains_measure_only_low_flat_land():
    # The whole-grid formula the low-flat subset replaced, cell for cell.
    from world.biomes import DELTA_PLAIN_MAX_ELEVATION_M, DELTA_PLAIN_MAX_SLOPE, _delta_plains
    grid = Grid(360, 180, 6371.0)
    rng = np.random.default_rng(4)
    land = _continents(grid, 2, 0.35)
    elev = rng.uniform(-50.0, 120.0, land.shape)
    slope = rng.uniform(0.0, 0.004, land.shape)
    deltas = [{"row": int(r), "col": int(c), "reach_km": float(k)}
              for r, c, k in zip(rng.integers(0, 180, 40), rng.integers(0, 360, 40),
                                 rng.uniform(0.0, 600.0, 40))]
    lat, lon = np.radians(grid.lat2d_deg), np.radians(grid.lon2d_deg)
    near = land & (elev < DELTA_PLAIN_MAX_ELEVATION_M) & (slope < DELTA_PLAIN_MAX_SLOPE)
    expected = np.zeros(land.shape, dtype=bool)
    for delta in deltas:
        lat0, lon0 = lat[delta["row"], delta["col"]], lon[delta["row"], delta["col"]]
        cos_angle = (np.sin(lat) * np.sin(lat0)
                     + np.cos(lat) * np.cos(lat0) * np.cos(lon - lon0))
        distance = 6371.0 * np.arccos(np.clip(cos_angle, -1.0, 1.0))
        expected |= near & (distance <= delta["reach_km"])
    assert expected.any()
    assert np.array_equal(_delta_plains(grid, land, elev, slope, deltas), expected)


@pytest.mark.parametrize("w,h", [(97, 31), (360, 180)])
def test_biome_smoothing_is_numpys(w, h):
    from world.biomes import BIOMES, smooth_biome_boundaries
    grid = Grid(w, h, 6371.0)
    rng = np.random.default_rng(w)
    # Patchy classes with plenty of lone cells, over land and water ids.
    coarse = rng.integers(0, len(BIOMES) + 2, (h // 3 + 1, w // 3 + 1))
    biome = np.repeat(np.repeat(coarse, 3, axis=0), 3, axis=1)[:h, :w]
    lone = rng.random((h, w)) < 0.2
    biome = np.where(lone, rng.integers(0, len(BIOMES), (h, w)), biome).astype(np.int16)
    mutable = rng.random((h, w)) < 0.9
    polar = np.abs(grid.lat2d_deg) > 55.0
    for given in (None, polar):
        for passes in (0, 1, 3):
            compiled = smooth_biome_boundaries(grid, biome, mutable, passes, given)
            with _reference():
                reference = smooth_biome_boundaries(grid, biome, mutable, passes, given)
            assert _bits(compiled, reference)


@pytest.mark.parametrize("spin", [1.0, -1.0])
def test_east_coast_storm_sweeps_are_numpys(spin):
    from types import SimpleNamespace
    from world.climate import Climate
    grid = Grid(360, 180, 6371.0)
    rng = np.random.default_rng(int(spin + 5))
    land = _continents(grid, 8, 0.3)
    host = SimpleNamespace(g=grid, cfg=SimpleNamespace(hadley_edge_deg=30.0),
                           ocean=~land, land=land, spin=spin,
                           orbit=SimpleNamespace(obliquity_deg=23.4),
                           belt_lat_deg=grid.lat2d_deg)
    anomaly = rng.normal(0.0, 3.0, land.shape)
    for decl in (0.3, -0.3):
        compiled = Climate._east_coast_storms(host, anomaly, decl)
        with _reference():
            reference = Climate._east_coast_storms(host, anomaly, decl)
        assert _bits(compiled, reference)
    warm = np.maximum(anomaly, 0.0)
    keep = np.full(180, 0.97)
    assert ground_kernel.storm_sweeps(warm, keep, keep, ~land, int(spin)) is not None
    warm[3, 3] = -0.0
    assert ground_kernel.storm_sweeps(warm, keep, keep, ~land, int(spin)) is None
