"""Actual-ground split flow: independent DAG and extensive-quantity oracles."""
from dataclasses import replace
import numpy as np
import pytest
from world.sphere import Grid
from world.surface_flow import split_drainage
from world.surface_topology import neighbours, heading_sectors
from world.depression_storage import StorageGeometry
from world.depression_hierarchy import native_drainage


def sequential(flow,source):
    out=source.ravel().copy()
    for cell in flow.order:
        for receiver,weight in [(flow.receiver_a,flow.fraction_a),(flow.receiver_b,flow.fraction_b)]:
            target=receiver.ravel()[cell];share=weight.ravel()[cell]
            if share>0:out[target]+=out[cell]*share
    return out.reshape(source.shape)


def check_edges(grid,z,land,flow):
    heads=np.where(land,z,0.).ravel();nb=neighbours(grid)
    rank=np.empty(z.size,int);rank[flow.order]=np.arange(z.size)
    fractions=flow.fraction_a+flow.fraction_b
    assert np.all((fractions==0)|np.isclose(fractions,1.,rtol=0,atol=2e-16))
    assert not fractions[~land].any()
    for recv,weight in [(flow.receiver_a,flow.fraction_a),(flow.receiver_b,flow.fraction_b)]:
        src=np.flatnonzero(weight.ravel()>0);dst=recv.ravel()[src]
        assert np.all(heads[dst]<=heads[src])
        assert np.all(rank[dst]>rank[src])
        assert np.all(np.any(nb[:,src]==dst,axis=0))
    return fractions==0


@pytest.mark.parametrize('width',[12,13])
@pytest.mark.parametrize('seed',range(15))
def test_split_flow_is_acyclic_downhill_conservative_and_matches_sequential(width,seed):
    grid=Grid(width,7,100.)
    rng=np.random.default_rng(seed);z=rng.integers(0,20,(7,width)).astype(float)
    land=rng.random(z.shape)>.15;z[~land]=-5.
    original=z.copy();flow=split_drainage(grid,z,land);sink=check_edges(grid,z,land,flow)
    water=rng.random(z.shape);before=water.copy();result=flow.accumulate(water)
    np.testing.assert_allclose(result,sequential(flow,water),rtol=1e-13,atol=1e-13)
    assert result[sink].sum()==pytest.approx(water.sum(),rel=2e-14)
    np.testing.assert_array_equal(z,original);np.testing.assert_array_equal(water,before)
    assert not flow.receiver_a.flags.writeable and not flow.fraction_a.flags.writeable
    batched=flow.accumulate(np.stack([water,water*7.]))
    np.testing.assert_allclose(batched[0],result,rtol=1e-13,atol=1e-13)
    np.testing.assert_allclose(batched[1],result*7.,rtol=1e-13,atol=1e-13)
    result[:]=0
    np.testing.assert_allclose(flow.accumulate(water),batched[0],rtol=1e-13,atol=1e-13)


@pytest.mark.parametrize('row', [6, 1])
def test_sloping_plane_splits_between_the_neighbours_either_side_on_the_ground(row):
    # GR4: the pair is the two neighbours whose true bearings bracket the
    # ground heading, the share by angle between them; row 1 is at 67.5 S,
    # where a cell is far from square and 45-degree sectors chose wrongly.
    grid=Grid(24,12,100.);y,x=np.indices((12,24));z=1000.-x*3.-y
    land=np.ones(z.shape,bool);flow=split_drainage(grid,z,land)
    r,c=row,10;east,north=grid.gradient(z)
    theta=np.mod(np.arctan2(-east[r,c],-north[r,c]),2*np.pi)
    w=float(np.asarray(grid.dlon_km)[r,c]);h=float(grid.dlat_km)
    offsets=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))
    bearings=[np.mod(np.arctan2(dx*w,-dy*h),2*np.pi) for dx,dy in offsets]
    k=next(k for k in range(8)
           if np.mod(theta-bearings[k],2*np.pi)<np.mod(bearings[(k+1)%8]-bearings[k],2*np.pi))
    fraction=np.mod(theta-bearings[k],2*np.pi)/np.mod(bearings[(k+1)%8]-bearings[k],2*np.pi)
    index=np.arange(z.size).reshape(z.shape)
    first=index[(r+offsets[k][1])%12,(c+offsets[k][0])%24]
    second=index[(r+offsets[(k+1)%8][1])%12,(c+offsets[(k+1)%8][0])%24]
    assert 0<fraction<1
    assert (flow.receiver_a[r,c],flow.receiver_b[r,c])==(first,second)
    assert flow.fraction_b[r,c]==pytest.approx(fraction)
    assert flow.fraction_a[r,c]==pytest.approx(1-fraction)


def test_flat_closed_world_routes_to_one_real_pit_and_keeps_every_unit():
    grid=Grid(13,7,100.);z=np.ones((7,13));land=np.ones(z.shape,bool)
    flow=split_drainage(grid,z,land);sink=check_edges(grid,z,land,flow)
    assert sink.sum()==1
    accumulated=flow.accumulate(np.ones(z.shape))
    assert accumulated[sink][0]==z.size
    geometry=StorageGeometry(grid,z,land)
    result=geometry.fill(grid.cell_area_km2*1e6)
    np.testing.assert_allclose(result.depth_m,1.,rtol=1e-12)
    assert result.ocean_m3==0


def test_ocean_depth_does_not_change_surface_routes_or_accumulation():
    grid=Grid(16,8,100.);rng=np.random.default_rng(823)
    land=rng.random((8,16))>.2;z=np.where(land,rng.random(land.shape)*10.,-2.)
    a=split_drainage(grid,z,land);z[~land]=-8000.;b=split_drainage(grid,z,land)
    for key in ('receiver_a','receiver_b','fraction_a','fraction_b'):
        np.testing.assert_array_equal(getattr(a,key),getattr(b,key))
    np.testing.assert_array_equal(a.accumulate(np.ones(z.shape)),b.accumulate(np.ones(z.shape)))


@pytest.mark.parametrize('source',[np.full((7,12),np.nan),np.full((7,12),-1.),np.ones((4,5))])
def test_invalid_source_is_rejected(source):
    grid=Grid(12,7,100.);z=np.ones((7,12));flow=split_drainage(grid,z,np.ones(z.shape,bool))
    with pytest.raises(ValueError,match='sources'):
        flow.accumulate(source)


def test_overflow_is_reported_instead_of_returning_infinite_discharge():
    grid=Grid(12,7,100.);z=np.ones((7,12));flow=split_drainage(grid,z,np.ones(z.shape,bool))
    with pytest.raises(ValueError,match='finite numeric range'):
        flow.accumulate(np.full(z.shape,1e308))


def test_one_hillslope_pulse_fills_two_separate_pits_without_inventing_spills():
    grid=Grid(24,12,100.)
    z=np.full((12,24),1000.);land=np.ones(z.shape,bool)
    # One bracket turns northeast to the northern bowl; the other turns
    # southeast. Both paths terminate before either bowl reaches its rim.
    for (r,c),value in {(6,10):100.,(5,10):120.,(7,10):140.,(6,9):200.,
                        (6,11):80.,(5,11):60.,(7,11):0.,(4,12):0.}.items():
        z[r,c]=value
    geometry=StorageGeometry(grid,z,land)
    source=np.zeros(z.shape);source[6,10]=1000.
    east,north=grid.gradient(z)
    # The share by true bearing between the two neighbours (GR4).
    sector=heading_sectors(grid,east,north)[6,10]
    southern_share=sector-np.floor(sector)
    result=geometry.fill(source,record_spills=True)
    volumes=result.depth_m*grid.cell_area_km2*1e6
    assert volumes[4,12]==pytest.approx(1000.*(1-southern_share),rel=1e-12)
    assert volumes[7,11]==pytest.approx(1000.*southern_share,rel=1e-12)
    assert np.count_nonzero(volumes)==2
    assert result.retained_m3==pytest.approx(1000.,rel=1e-12)
    assert result.ocean_m3==0 and not result.spills


def test_direction_reports_retained_branch_bearing_on_flat_fallback():
    grid=Grid(13,7,100.);z=np.ones((7,13));land=np.ones(z.shape,bool)
    flow=split_drainage(grid,z,land)
    active=flow.fraction_a.ravel()>0
    target=flow.receiver_a.ravel()[active]
    lat=grid.lat2d.ravel();lon=grid.lon2d.ravel()
    delta=lon[target]-lon[active]
    bearing=np.mod(np.arctan2(np.sin(delta)*np.cos(lat[target]),
        np.cos(lat[active])*np.sin(lat[target])
        -np.sin(lat[active])*np.cos(lat[target])*np.cos(delta)),2*np.pi)
    np.testing.assert_allclose(flow.angle_rad.ravel()[active],bearing,atol=1e-14)


def test_reused_forest_rejects_missing_cells_and_reversed_flat_order():
    grid=Grid(13,7,100.);z=np.ones((7,13));land=np.ones(z.shape,bool)
    native=native_drainage(grid,z,land)
    with pytest.raises(ValueError,match='every cell'):
        split_drainage(grid,z,land,native=replace(native,order=native.order[:-1]))
    with pytest.raises(ValueError,match='ordered native flat'):
        split_drainage(grid,z,land,native=replace(native,order=native.order[::-1]))


def test_all_ocean_is_absorbing_and_batched_empty_sources_are_supported():
    grid=Grid(12,7,100.);z=np.full((7,12),-10.);land=np.zeros(z.shape,bool)
    flow=split_drainage(grid,z,land)
    np.testing.assert_array_equal(flow.accumulate(np.ones(z.shape)),1.)
    assert flow.accumulate(np.empty((0,*z.shape))).shape==(0,*z.shape)
    result=StorageGeometry(grid,z,land).fill(np.ones(z.shape))
    assert result.ocean_m3==z.size and result.retained_m3==0
