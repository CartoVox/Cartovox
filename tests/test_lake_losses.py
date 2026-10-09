"""Analytical recession, split-pool isolation and autonomous time refinement."""
import numpy as np
import pytest

from world.sphere import Grid
from world.depression_storage import StorageGeometry
from world.lake_losses import lose_pool_water


def flat():
    grid=Grid(6,3,100.);grid.cell_area_km2[:]=1e-6
    return StorageGeometry(grid,np.zeros((3,6)),np.ones((3,6),bool))


def bowls():
    grid=Grid(16,8,100.);grid.cell_area_km2[:]=1e-6
    z=np.full((8,16),-10.);land=np.zeros(z.shape,bool);land[1:7,3:13]=True
    z[land]=9.;z[3:5,5:7]=1.;z[3:5,9:11]=2.;z[3:5,7:9]=5.
    return StorageGeometry(grid,z,land)


def check_budget(geometry, before, result):
    initial=float(np.sum(before.ravel()*geometry.areas))
    final=float(np.sum(result.depth_m.ravel()*geometry.areas))
    assert initial==pytest.approx(final+result.evaporation_m3+result.seepage_m3,rel=1e-11,abs=1e-8)
    assert (result.depth_m>=0).all()
    assert np.all(result.depth_m<=before+1e-10)
    # The result must still be a valid collection of level pools.
    replay=geometry.fill(np.zeros(geometry.land.shape),initial_depth_m=result.depth_m)
    np.testing.assert_allclose(replay.depth_m,result.depth_m,atol=1e-8,rtol=1e-12)


def test_connected_lake_replenishes_evaporating_cells_until_empty():
    g=flat();depth=np.full(g.land.shape,2.);evap=np.zeros(g.land.shape);evap[:,:3]=100.
    result=lose_pool_water(g,depth,evaporation_m=evap,seepage_m=0.)
    assert result.evaporation_m3==36. and result.final_storage_m3==0.
    assert not result.depth_m.any()
    check_budget(g,depth,result)


def test_competing_losses_stop_together_when_the_pool_drains():
    g=flat();depth=np.full(g.land.shape,2.)
    result=lose_pool_water(g,depth,evaporation_m=3.,seepage_m=1.)
    assert result.evaporation_m3==27. and result.seepage_m3==9.
    assert result.final_storage_m3==0.
    check_budget(g,depth,result)


def test_saddle_splits_receding_pool_and_protects_child_without_losses():
    g=bowls();source=np.zeros(g.land.shape);source[3,5]=40.
    depth=g.fill(source).depth_m  # shared level6m:12m3above the saddle
    evap=np.zeros(g.land.shape);evap[3:5,5:7]=6.
    result=lose_pool_water(g,depth,evaporation_m=evap,seepage_m=0.)
    # First0.5step removes12m3from the whole pool. The remaining0.5step
    # removes12m3only from the left child. The right child stays at level5m.
    np.testing.assert_allclose(result.depth_m[3:5,5:7],1.)
    np.testing.assert_allclose(result.depth_m[3:5,9:11],3.)
    assert not result.depth_m[3:5,7:9].any()
    assert result.evaporation_m3==24. and result.final_storage_m3==16.
    check_budget(g,depth,result)


def test_loss_stops_at_dry_shelf_without_borrowing_a_deeper_cells_water():
    grid=Grid(6,3,100.);grid.cell_area_km2[:]=1e-6
    z=np.zeros((3,6));z[:,3:]=1.;g=StorageGeometry(grid,z,np.ones(z.shape,bool))
    depth=2.-z;evap=np.where(z==1.,10.,0.)
    result=lose_pool_water(g,depth,evaporation_m=evap,seepage_m=0.)
    np.testing.assert_array_equal(result.depth_m,np.where(z==0.,1.,0.))
    assert result.evaporation_m3==18. and result.final_storage_m3==9.
    check_budget(g,depth,result)


@pytest.mark.parametrize('seed',range(40))
def test_nested_losses_conserve_water_and_agree_under_time_subdivision(seed):
    grid=Grid(13,7,100.);grid.cell_area_km2[:]=1e-6;rng=np.random.default_rng(seed)
    z=rng.integers(0,9,(7,13)).astype(float);land=rng.random(z.shape)>.12;z[~land]=-1.
    g=StorageGeometry(grid,z,land);depth=g.fill(np.where(land,rng.random(z.shape)*10.,0.)).depth_m
    before=depth.copy();evap=rng.random(z.shape)*10.;seep=rng.random(z.shape)*2.
    whole=lose_pool_water(g,depth,evaporation_m=evap,seepage_m=seep)
    first=lose_pool_water(g,depth,evaporation_m=evap/2,seepage_m=seep/2)
    second=lose_pool_water(g,first.depth_m,evaporation_m=evap/2,seepage_m=seep/2)
    check_budget(g,depth,whole)
    np.testing.assert_allclose(second.depth_m,whole.depth_m,atol=1e-10,rtol=1e-11)
    assert whole.evaporation_m3==pytest.approx(first.evaporation_m3+second.evaporation_m3,rel=1e-11,abs=1e-8)
    assert whole.seepage_m3==pytest.approx(first.seepage_m3+second.seepage_m3,rel=1e-11,abs=1e-8)
    np.testing.assert_array_equal(depth,before)


def test_zero_losses_preserve_pool_and_invalid_inputs_fail():
    g=flat();depth=np.full(g.land.shape,2.)
    result=lose_pool_water(g,depth,evaporation_m=0.,seepage_m=0.)
    np.testing.assert_array_equal(result.depth_m,depth)
    for invalid in (np.nan,-1.,np.ones((2,2))):
        with pytest.raises(ValueError):lose_pool_water(g,depth,evaporation_m=invalid,seepage_m=0.)


def test_pool_rate_overflow_is_rejected_instead_of_losing_water_silently():
    g=flat();depth=np.full(g.land.shape,2.)
    with pytest.raises(ValueError,match='finite numeric range'):
        lose_pool_water(g,depth,evaporation_m=1e308,seepage_m=0.)


def test_empty_ocean_and_dry_land_have_no_lake_losses():
    grid=Grid(6,3,100.)
    for land in (np.zeros((3,6),bool),np.ones((3,6),bool)):
        g=StorageGeometry(grid,np.zeros(land.shape),land)
        result=lose_pool_water(g,np.zeros(land.shape),evaporation_m=10.,seepage_m=10.)
        assert result.evaporation_m3==result.seepage_m3==result.final_storage_m3==0.
        assert not result.depth_m.any()
