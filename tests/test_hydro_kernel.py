"""The compiled hydrology fields (world/hydro_kernel.py) against the NumPy."""

import numpy as np
import pytest

from world import channel_wander as cw
from world import hydro_kernel as hk
from world.sphere import Grid

compiled = pytest.mark.skipif(not hk.available(), reason="the compiled library is not built here")


def _ground(h=90, w=180, seed=4):
    rng = np.random.default_rng(seed)
    z = rng.normal(0.0, 30.0, (h, w)).cumsum(axis=1) * 0.1
    land = rng.random((h, w)) < 0.7
    z[3, 3] = np.nan
    return z, land


@compiled
@pytest.mark.parametrize("wraps_x,wraps_y", [(True, False), (False, False), (True, True), (False, True)])
@pytest.mark.parametrize("radius", [1, 8, 120])
def test_valley_widths_are_exactly_the_numpys(wraps_x, wraps_y, radius):
    z, land = _ground()
    with hk.python_only():
        reference = cw.valley_width_field(z, land, 28.0, max_radius=radius,
                                          wraps_x=wraps_x, wraps_y=wraps_y)
    native = cw.valley_width_field(z, land, 28.0, max_radius=radius,
                                   wraps_x=wraps_x, wraps_y=wraps_y)
    assert native.dtype == reference.dtype == np.float32
    np.testing.assert_array_equal(native, reference)


@compiled
def test_waves_agree_with_the_numpy():
    grid = Grid(240, 120, 6371.0)
    points = np.asarray(grid.xyz).reshape(-1, 3) * grid.radius_km
    for stream in (0, 1):
        with hk.python_only():
            reference = cw.wander_at(points, 55.0, 822666382, stream)
        native = cw.wander_at(points, 55.0, 822666382, stream)
        np.testing.assert_allclose(native, reference, rtol=0.0, atol=1e-12)
    with hk.python_only():
        reference = cw.flat_grain(points, 55.0, 7)
    np.testing.assert_allclose(cw.flat_grain(points, 55.0, 7), reference, rtol=0.0, atol=1e-12)


def test_without_the_library_the_numpy_runs(monkeypatch):
    monkeypatch.setenv(hk.ENV, "0")
    assert hk.waves(np.zeros((4, 3)), np.ones((1, 3)), np.ones(1), np.zeros(1)) is None
    assert hk.valley_width(np.zeros((2, 2)), np.ones((2, 2), bool), 1.0, 1, True, False) is None
    assert "NumPy" in hk.summary()
    z, land = _ground(20, 40)
    width = cw.valley_width_field(z, land, 28.0)
    assert width.shape == z.shape and width[~land].max() == 0.0


def test_the_flat_grain_is_drawn_once_a_grid():
    grid = Grid(120, 60, 6371.0)
    first = cw._grid_flat_grain(grid, 333.0, 5)
    assert cw._grid_flat_grain(grid, 333.0, 5) is first
    assert not first.flags.writeable
    points = np.asarray(grid.xyz).reshape(-1, 3) * grid.radius_km
    np.testing.assert_allclose(first, cw.flat_grain(points, 333.0, 5), rtol=0.0, atol=1e-12)


@compiled
def test_the_soil_year_agrees_with_the_numpy_cell_by_cell():
    from world import soil_water as sw
    rng = np.random.default_rng(1)
    liquid = rng.gamma(0.8, 150.0, (4, 30, 40))
    liquid[:, :2] = 0.0
    pet = rng.gamma(2.0, 120.0, (4, 30, 40))
    capacity = rng.uniform(20.0, 300.0, (30, 40))
    years_numpy = np.zeros((30, 40), dtype=np.int64)
    years_native = np.zeros((30, 40), dtype=np.int64)
    with hk.python_only():
        reference = sw.bucket(liquid, pet, capacity, cell_years=years_numpy)
    native = sw.bucket(liquid, pet, capacity, cell_years=years_native)
    for ours, theirs in zip(native[:4], reference[:4]):
        assert ours.shape == theirs.shape
        np.testing.assert_allclose(ours, theirs, rtol=1e-9, atol=1e-9)
    assert native[4] == reference[4]
    np.testing.assert_array_equal(years_native, years_numpy)


def test_the_hydrology_source_exports_its_entry_points_on_windows():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "native" / "atlas_transport"
              / "atlas_hydrology.c").read_text()
    assert "#define CVH_EXPORT __declspec(dllexport)" in source
    assert f"#define CVX_HYDRO_VERSION {hk.VERSION}" in source
    for entry in ("int cvx_hydro_version(void)", "int cvx_hydro_waves(",
                  "int cvx_hydro_valley_width(", "int cvx_hydro_soil_bucket(",
                  "int cvx_hydro_headings(", "int cvx_hydro_snow_reflection(",
                  "int cvx_hydro_descent("):
        assert f"CVH_EXPORT {entry}" in source


@compiled
def test_headings_are_exactly_the_numpys():
    from world import surface_topology as st
    grid = Grid(240, 120, 6371.0)
    z = np.random.default_rng(2).normal(0.0, 300.0, (120, 240)).cumsum(axis=0)
    de, dn = grid.gradient(z)
    de[0, :5] = 0.0
    dn[0, :5] = 0.0
    with hk.python_only():
        reference = st.heading_sectors(grid, de, dn)
    np.testing.assert_array_equal(st.heading_sectors(grid, de, dn), reference)


def _bits(values):
    return np.ascontiguousarray(values, dtype=np.float64).view(np.uint64)


@compiled
def test_snow_reflection_is_exactly_the_numpys():
    from world.snow_reflection import seasonal_reflection
    rng = np.random.default_rng(7)
    shape = (4, 60, 90)
    snowfall = np.maximum(rng.normal(40.0, 80.0, shape), 0.0)
    capacity = np.maximum(rng.normal(60.0, 90.0, shape), 0.0)
    # Ties, no change, an empty store and stores across the 10-200 mm ramp.
    snowfall[:, :5] = capacity[:, :5]
    snowfall[:, 5:8] = 0.0
    capacity[:, 5:8] = 0.0
    initial = rng.choice([0.0, 10.0, 105.0, 200.0, 350.0], shape[1:])
    for start in (initial, 0.0):
        with hk.python_only():
            reference = seasonal_reflection(snowfall, capacity, start)
        native = seasonal_reflection(snowfall, capacity, start)
        assert not native.flags.writeable
        np.testing.assert_array_equal(_bits(native), _bits(reference))


@compiled
def test_snow_reflection_refuses_what_the_numpy_refuses():
    from world.snow_reflection import seasonal_reflection
    snowfall = np.ones((4, 3, 3))
    snowfall[2, 1, 1] = -1.0
    with pytest.raises(ValueError):
        seasonal_reflection(snowfall, np.ones((4, 3, 3)), 0.0)
    assert hk.snow_reflection(snowfall, np.ones((4, 3, 3)), 0.0) is None


@compiled
def test_native_drainage_is_exactly_the_numpys():
    from world.depression_hierarchy import native_drainage
    grid = Grid(240, 120, 6371.0)
    rng = np.random.default_rng(3)
    z = np.round(rng.normal(0.0, 40.0, (120, 240)).cumsum(axis=1), -1)
    land = z > 0.0
    with hk.python_only():
        reference = native_drainage(grid, z, land)
    native = native_drainage(grid, z, land)
    for field in ("receiver", "flat_distance", "order"):
        np.testing.assert_array_equal(getattr(native, field), getattr(reference, field))


def test_the_hierarchy_without_the_compiled_sweep_is_the_same(monkeypatch):
    from world import depression_hierarchy as dh, flood_kernel
    grid = Grid(120, 60, 6371.0)
    z = np.random.default_rng(5).normal(0.0, 50.0, (60, 120)).cumsum(axis=0)
    z = z - np.median(z)
    land = z > 0.0
    swept = dh.build_hierarchy(grid, z, land)
    monkeypatch.setattr(flood_kernel, "hierarchy_sweep", lambda *args: None)
    walked = dh.build_hierarchy(grid, z, land)
    np.testing.assert_array_equal(swept.owner, walked.owner)
    assert swept.nodes == walked.nodes
    assert swept.junctions == walked.junctions
