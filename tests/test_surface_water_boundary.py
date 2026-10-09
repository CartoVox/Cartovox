"""Ocean water level, rather than seabed depth, controls coastal drainage."""
import numpy as np
import pytest

from world.depression_hierarchy import build_hierarchy, native_drainage
from world.depression_paths import validate_spill_transfer
from world.depression_storage import StorageGeometry, fill_surface_water
from world.sphere import Grid
from world.surface_water_boundary import OceanBoundaryError, surface_heads


def coast():
    grid = Grid(12, 6, 100.)
    grid.cell_area_km2[:] = 1e-6
    z = np.full((6, 12), 20.)
    land = np.ones(z.shape, bool)
    land[2, 2] = False; z[2, 2] = -1.
    z[3, 3] = 10.; z[3, 4] = 1.
    return grid, z, land


def test_bathymetry_cannot_redirect_land_runoff_or_change_lake_storage():
    grid, z, land = coast()
    shallow = StorageGeometry(grid, z, land)
    z[~land] = -10000.
    deep = StorageGeometry(grid, z, land)
    # At this cell an orthogonal downhill land edge is steeper than the
    # diagonal drop to sea level. A deep seabed must not win that comparison.
    assert shallow.flow.receiver[3, 3] == 3*grid.w+4
    np.testing.assert_array_equal(deep.flow.receiver, shallow.flow.receiver)
    np.testing.assert_array_equal(deep.hierarchy.owner, shallow.hierarchy.owner)
    source = np.zeros(z.shape); source[3, 3] = 5.
    a, b = shallow.fill(source), deep.fill(source)
    np.testing.assert_array_equal(a.depth_m, b.depth_m)
    assert a.retained_m3 == b.retained_m3 == 5.
    assert a.ocean_m3 == b.ocean_m3 == 0.
    assert not deep.surface_heads.flags.writeable
    assert deep.elevation[2, 2] == -10000.
    assert deep.surface_heads[2, 2] == 0.


def test_explicit_vertical_datum_preserves_geometry_routes_storage_and_spills():
    grid, z, land = coast()
    a = StorageGeometry(grid, z, land)
    b = StorageGeometry(grid, z+1000000., land, ocean_level_m=1000000.)
    np.testing.assert_array_equal(a.flow.receiver, b.flow.receiver)
    source = np.zeros(z.shape); source[3, 4] = 100.
    first = a.fill(source, record_spills=True)
    moved = b.fill(source, record_spills=True)
    np.testing.assert_array_equal(first.depth_m, moved.depth_m)
    assert first.ocean_m3 == moved.ocean_m3
    assert first.spills and moved.spills
    for transfer in moved.spills:
        validate_spill_transfer(b, transfer)


@pytest.mark.parametrize('entry', [surface_heads, native_drainage, build_hierarchy, StorageGeometry])
def test_exposed_below_sea_land_is_rejected_without_changing_authored_ground(entry):
    grid, z, land = coast(); z[3, 3] = -2.
    before = z.copy(); mask = land.copy()
    with pytest.raises(OceanBoundaryError, match='inundation') as caught:
        entry(grid, z, land)
    assert caught.value.cells == (3*grid.w+3,)
    np.testing.assert_array_equal(z, before)
    np.testing.assert_array_equal(land, mask)


def test_below_sea_interior_basin_stays_authored_and_fills_to_its_real_rim():
    grid, z, land = coast()
    z[3, 4] = -5.
    geometry = StorageGeometry(grid, z, land)
    source = np.zeros(z.shape); source[3, 4] = 3.
    result = geometry.fill(source)
    assert result.depth_m[3, 4] == 3.
    assert geometry.elevation[3, 4] == -5.
    assert result.retained_m3 == 3. and result.ocean_m3 == 0.


def test_ocean_ground_cannot_exceed_its_declared_water_surface():
    grid, z, land = coast(); z[2, 2] = 1.
    with pytest.raises(OceanBoundaryError, match='Ocean ground') as caught:
        StorageGeometry(grid, z, land)
    assert caught.value.cells == (2*grid.w+2,)


@pytest.mark.parametrize('level', [np.nan, np.inf, -np.inf, True, [0.], None])
def test_bad_ocean_head_is_not_inferred_or_clamped(level):
    grid, z, land = coast()
    with pytest.raises(ValueError, match='finite scalar'):
        StorageGeometry(grid, z, land, ocean_level_m=level)


def test_all_land_world_below_declared_sea_still_has_no_ocean_outlet():
    grid = Grid(12, 6, 100.); grid.cell_area_km2[:] = 1e-6
    z = np.full((6, 12), -5.); land = np.ones(z.shape, bool)
    result = fill_surface_water(grid, z, land, np.ones(z.shape), ocean_level_m=20.)
    np.testing.assert_array_equal(result.depth_m, 1.)
    assert result.ocean_m3 == 0.


@pytest.mark.parametrize('column', [0, 11])
def test_below_sea_land_exposure_checks_longitude_seam(column):
    grid, z, land = coast()
    land[:] = True; z[:] = 20.
    land[3, column] = False; z[3, column] = -1.
    other = 11 if column == 0 else 0
    z[3, other] = -2.
    with pytest.raises(OceanBoundaryError) as caught:
        StorageGeometry(grid, z, land)
    assert caught.value.cells == (3*grid.w+other,)


@pytest.mark.parametrize('width,ocean_column', [(12, 6), (13, 6), (13, 7)])
def test_below_sea_land_exposure_checks_reciprocal_polar_edges(width, ocean_column):
    grid = Grid(width, 7, 100.)
    z = np.full((7, width), 20.); land = np.ones(z.shape, bool)
    land[0, ocean_column] = False; z[0, ocean_column] = -1.; z[0, 0] = -2.
    with pytest.raises(OceanBoundaryError) as caught:
        StorageGeometry(grid, z, land)
    assert caught.value.cells == (0,)
