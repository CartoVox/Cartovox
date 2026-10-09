"""Actual nested pools must share event time and finite water accounting."""
import numpy as np
import pytest
from world.sphere import Grid
from world.depression_storage import StorageGeometry
from world.coupled_lake_storage import advance_coupled_storage
from tests.test_lake_losses import flat,bowls


def run(g,depth=0.,**kwargs):
    forcing=dict(runoff_m3=0.,rain_m=0.,evaporation_m=0.,seepage_m=0.);forcing.update(kwargs)
    return advance_coupled_storage(g,depth,**forcing,record_spills=True)


def budget(g,result,forcing=None):
    assert result.relative_closure<1e-10
    measured=np.sum(result.depth_m.ravel()*g.areas)
    assert measured==pytest.approx(result.final_storage_m3,rel=1e-12,abs=1e-8)
    assert result.final_storage_m3==pytest.approx(result.initial_storage_m3+result.runoff_m3+result.direct_rain_m3-result.evaporation_m3-result.seepage_m3-result.ocean_m3,rel=1e-10,abs=1e-8)
    replay=g.fill(np.zeros(g.land.shape),initial_depth_m=result.depth_m)
    np.testing.assert_allclose(replay.depth_m,result.depth_m,rtol=1e-12,atol=1e-8)
    assert ((result.wet_time_fraction>=0)&(result.wet_time_fraction<=1+1e-12)).all()
    if forcing is not None:
        wet=result.wet_time_fraction
        expected=dict(runoff_m3=np.sum(np.asarray(forcing['runoff_m3'])*(1-wet)),
            direct_rain_m3=np.sum(np.asarray(forcing['rain_m'])*g.areas.reshape(wet.shape)*wet),
            evaporation_m3=np.sum(np.asarray(forcing['evaporation_m'])*g.areas.reshape(wet.shape)*wet),
            seepage_m3=np.sum(np.asarray(forcing['seepage_m'])*g.areas.reshape(wet.shape)*wet))
        for name,value in expected.items():
            assert getattr(result,name)==pytest.approx(value,rel=1e-10,abs=1e-8)


def test_initial_rain_replaces_runoff_and_concurrent_losses_balance():
    g=flat();r=run(g,2.,runoff_m3=100.,rain_m=1.,evaporation_m=.25,seepage_m=.25)
    np.testing.assert_allclose(r.depth_m,2.5)
    assert r.runoff_m3==0 and r.direct_rain_m3==18 and r.final_storage_m3==45
    assert r.evaporation_m3==r.seepage_m3==4.5
    budget(g,r)


def test_dry_shoreline_stays_balanced_without_a_whole_step_wet_dry_cycle():
    g=flat();evap=np.zeros(g.land.shape);evap[:,:3]=100.
    r=run(g,runoff_m3=.4,rain_m=.4,evaporation_m=evap)
    assert not r.depth_m.any() and r.events==1
    # Fractional wet occupation balances dry runoff against wet rainfall/loss.
    assert np.all(r.wet_time_fraction>0)
    budget(g,r)


def test_native_hierarchy_join_fills_sibling_before_parent_rises():
    from world.reference_worlds import connected_storage_basins
    reference=connected_storage_basins()
    grid=Grid(16,8,100.);grid.cell_area_km2[:]=1e-6
    g=StorageGeometry(grid,reference.fields['elevation'],reference.fields['land'])
    source=reference.fields['join_runoff_m3']
    r=run(g,runoff_m3=source)
    budget(g,r)
    # Left capacity16 at t=.4, right capacity12 fills at t=.7, then
    # the connected12cell pool rises from saddle5 to level6.
    assert len(r.spills)==1
    assert r.spills[0].start_fraction==pytest.approx(.4)
    assert r.spills[0].end_fraction==pytest.approx(.7)
    assert r.spills[0].transfer.volume_m3==pytest.approx(12.)
    assert r.spills[0].transfer.channel_at_start.receiver_kind=='dry_pit'
    assert r.spills[0].channel_at_end.receiving_head_m==pytest.approx(5.)
    np.testing.assert_allclose(r.depth_m[3:5,5:7],5.)
    np.testing.assert_allclose(r.depth_m[3:5,9:11],4.)
    np.testing.assert_allclose(r.depth_m[3:5,7:9],1.)
    assert r.final_storage_m3==pytest.approx(40.)


def test_heterogeneous_losses_split_at_saddle_on_same_clock():
    g=bowls();source=np.zeros(g.land.shape);source[3,5]=40.
    depth=g.fill(source).depth_m;evap=np.zeros(g.land.shape);evap[3:5,5:7]=6.
    r=run(g,depth,evaporation_m=evap)
    np.testing.assert_allclose(r.depth_m[3:5,5:7],1.)
    np.testing.assert_allclose(r.depth_m[3:5,9:11],3.)
    assert r.evaporation_m3==pytest.approx(24.) and r.final_storage_m3==pytest.approx(16.)
    budget(g,r)


@pytest.mark.parametrize('seed',range(25))
def test_nested_random_terrain_budget_and_subdivision(seed):
    grid=Grid(13,7,100.);grid.cell_area_km2[:]=1e-6;rng=np.random.default_rng(seed)
    z=rng.integers(0,9,(7,13)).astype(float);land=rng.random(z.shape)>.12;z[~land]=-1.
    g=StorageGeometry(grid,z,land)
    depth=g.fill(np.where(land,rng.random(z.shape)*10.,0.)).depth_m
    kwargs=dict(runoff_m3=np.where(land,rng.random(z.shape)*10.,0.),rain_m=rng.random(z.shape)*4.,evaporation_m=rng.random(z.shape)*7.,seepage_m=rng.random(z.shape))
    whole=run(g,depth,**kwargs)
    first=run(g,depth,**{k:v/2 for k,v in kwargs.items()})
    second=run(g,first.depth_m,**{k:v/2 for k,v in kwargs.items()})
    for result in (whole,first,second):budget(g,result)
    np.testing.assert_allclose(second.depth_m,whole.depth_m,rtol=1e-10,atol=1e-9)
    for name in ('runoff_m3','direct_rain_m3','evaporation_m3','seepage_m3','ocean_m3'):
        assert getattr(whole,name)==pytest.approx(getattr(first,name)+getattr(second,name),rel=1e-10,abs=1e-8)


@pytest.mark.parametrize('seed',range(100))
@pytest.mark.parametrize('initial',['empty','wet'])
def test_continuous_nested_heads_agree_under_four_subintervals(seed,initial):
    grid=Grid(13,7,100.);grid.cell_area_km2[:]=1e-6;rng=np.random.default_rng(2800+seed)
    z=rng.uniform(0,9,(7,13));land=rng.random(z.shape)>.12;z[~land]=-1.
    g=StorageGeometry(grid,z,land)
    depth=np.zeros(z.shape) if initial=='empty' else g.fill(np.where(land,rng.random(z.shape)*10.,0.)).depth_m
    kwargs=dict(runoff_m3=np.where(land,rng.random(z.shape)*10.,0.),rain_m=rng.random(z.shape)*4.,evaporation_m=rng.random(z.shape)*7.,seepage_m=rng.random(z.shape))
    whole=run(g,depth,**kwargs);budget(g,whole,kwargs)
    state=depth;totals={name:0. for name in ('runoff_m3','direct_rain_m3','evaporation_m3','seepage_m3','ocean_m3')}
    wet=np.zeros(z.shape)
    for _ in range(4):
        step=run(g,state,**{k:v/4 for k,v in kwargs.items()});budget(g,step,{k:v/4 for k,v in kwargs.items()});state=step.depth_m
        wet+=step.wet_time_fraction/4
        for name in totals:totals[name]+=getattr(step,name)
    np.testing.assert_allclose(state,whole.depth_m,rtol=1e-10,atol=1e-9)
    np.testing.assert_allclose(wet,whole.wet_time_fraction,rtol=1e-10,atol=1e-9)
    for name,total in totals.items():assert getattr(whole,name)==pytest.approx(total,rel=1e-10,abs=1e-8)


def test_ocean_only_and_true_dry_catchments_have_no_created_storage_losses():
    grid=Grid(6,3,100.);grid.cell_area_km2[:]=1e-6
    for land in (np.zeros((3,6),bool),np.ones((3,6),bool)):
        g=StorageGeometry(grid,np.zeros(land.shape),land)
        r=run(g,rain_m=100.,evaporation_m=100.,seepage_m=100.)
        assert r.final_storage_m3==r.direct_rain_m3==r.evaporation_m3==r.seepage_m3==0.
        assert not r.depth_m.any();budget(g,r)


def test_bad_sources_cannot_mutate_geometry_or_existing_water():
    g=flat();depth=np.full(g.land.shape,2.);before=depth.copy();ground=g.elevation.copy()
    for bad in (-1.,np.nan,np.ones((2,2))):
        with pytest.raises(ValueError):run(g,depth,rain_m=bad)
    run(g,depth,evaporation_m=1.)
    np.testing.assert_array_equal(depth,before);np.testing.assert_array_equal(g.elevation,ground)


def test_spinup_uses_shared_clock_without_inferring_a_permanent_lake():
    from world.lake_storage import spin_up_storage
    g=flat();evap=np.zeros(g.land.shape);evap[:,:3]=100.
    forcing=dict(runoff_m3=.4,rain_m=.4,evaporation_m=evap,seepage_m=0.)
    result=spin_up_storage(g,[forcing],max_cycles=4,advance_step=advance_coupled_storage)
    assert result.converged and result.cycles==1 and not result.depth_m.any()
    assert (result.steps[0].wet_time_fraction>0).all()
    growing=spin_up_storage(g,[dict(runoff_m3=1.,rain_m=1.,evaporation_m=0.,seepage_m=0.)],max_cycles=4,advance_step=advance_coupled_storage)
    assert not growing.converged and growing.maximum_cycle_change_m==pytest.approx(1.)
    with pytest.raises(ValueError,match='callable'):spin_up_storage(g,[forcing],advance_step=False)


@pytest.mark.parametrize('bound',[0,-1,True,1.5])
def test_invalid_event_bounds_fail_before_integration(bound):
    g=flat()
    with pytest.raises(ValueError,match='event bound'):
        advance_coupled_storage(g,0.,runoff_m3=0.,rain_m=0.,evaporation_m=0.,seepage_m=0.,max_events=bound)


def test_three_way_tied_saddle_with_competing_full_pool_losses():
    grid=Grid(18,10,100.);grid.cell_area_km2[:]=1e-6
    z=np.full((10,18),-10.);land=np.zeros(z.shape,bool);land[1:9,2:15]=True
    z[land]=9.;z[2:8,4:13]=5.;z[2:4,4:6]=1.;z[2:4,9:11]=2.;z[5:7,6:8]=3.
    g=StorageGeometry(grid,z,land);depth=np.zeros(z.shape)
    depth[2:4,4:6]=4.;depth[2:4,9:11]=3.
    source=np.zeros(z.shape);source[2,3]=84.
    evap=np.zeros(z.shape);evap[2:4,4:6]=10.;evap[2:4,9:11]=1.
    forcing=dict(runoff_m3=source,rain_m=0.,evaporation_m=evap,seepage_m=0.)
    whole=run(g,depth,**forcing);budget(g,whole,forcing)
    first=run(g,depth,**{k:v/2 for k,v in forcing.items()})
    second=run(g,first.depth_m,**{k:v/2 for k,v in forcing.items()})
    np.testing.assert_allclose(second.depth_m,whole.depth_m,atol=1e-10,rtol=1e-10)
    assert whole.spills
    from world.depression_paths import validate_spill_transfer
    for event in whole.spills:
        validate_spill_transfer(g,event.transfer)
        assert event.start_fraction<event.end_fraction


def test_exhausted_event_bound_never_returns_a_partial_world_as_finished():
    g=bowls();source=np.zeros(g.land.shape);source[2,5]=40.
    with pytest.raises(ValueError,match='event bound reached'):
        advance_coupled_storage(g,0.,runoff_m3=source,rain_m=0.,evaporation_m=0.,seepage_m=0.,max_events=1)


@pytest.mark.parametrize('seed',range(20))
def test_spill_recording_cannot_change_physical_water_or_occupation(seed):
    grid=Grid(13,7,100.);grid.cell_area_km2[:]=1e-6;rng=np.random.default_rng(seed+4500)
    z=rng.integers(0,9,(7,13)).astype(float);land=rng.random(z.shape)>.12;z[~land]=-1.
    g=StorageGeometry(grid,z,land)
    depth=g.fill(np.where(land,rng.random(z.shape)*10.,0.)).depth_m
    kwargs=dict(runoff_m3=np.where(land,rng.random(z.shape)*30.,0.),rain_m=rng.random(z.shape)*4.,evaporation_m=rng.random(z.shape)*7.,seepage_m=rng.random(z.shape))
    recorded=run(g,depth,**kwargs)
    plain=advance_coupled_storage(g,depth,**kwargs)
    assert plain.spills is None
    for name in ('depth_m','wet_time_fraction'):
        np.testing.assert_array_equal(getattr(recorded,name),getattr(plain,name))
    for name in ('initial_storage_m3','runoff_m3','direct_rain_m3','evaporation_m3','seepage_m3','ocean_m3','final_storage_m3','relative_closure','events'):
        assert getattr(recorded,name)==getattr(plain,name)


def test_stationary_receiver_updates_when_new_spill_arrives():
    g=bowls();source=np.zeros(g.land.shape);source[2,5]=40.
    evap=np.zeros(g.land.shape);evap[3:5,9:11]=100.
    result=run(g,runoff_m3=source,evaporation_m=evap)
    # The right pit has no incoming water before t=.4. Afterward its dry
    # influx is40m3/interval, against400m3/interval if its four cells are wet.
    # It stays empty, but occupies the wet boundary for0.6*0.1 of the interval.
    np.testing.assert_allclose(result.depth_m[3:5,5:7],4.)
    assert not result.depth_m[3:5,9:11].any()
    np.testing.assert_allclose(result.wet_time_fraction[3:5,9:11],.06)
    assert result.evaporation_m3==pytest.approx(24.)
    assert result.final_storage_m3==pytest.approx(16.)
    assert len(result.spills)==1
    assert result.spills[0].start_fraction==pytest.approx(.4)
    assert result.spills[0].transfer.volume_m3==pytest.approx(24.)
    budget(g,result)


def test_full_parent_does_not_pause_at_unreachable_lower_saddle():
    g=bowls();source=np.zeros(g.land.shape);source[2,5]=100.
    initial=g.fill(source).depth_m
    assert initial[3,5]==8.
    source[2,5]=20.
    result=run(g,initial,runoff_m3=source)
    np.testing.assert_array_equal(result.depth_m,initial)
    assert result.ocean_m3==pytest.approx(20.) and result.events==1
    assert result.final_storage_m3==pytest.approx(76.)
    budget(g,result)


def test_stationary_water_does_not_reuse_forcing_from_another_call():
    g=flat();evap=np.full(g.land.shape,100.)
    pinned=run(g,runoff_m3=.4,rain_m=.4,evaporation_m=evap)
    rising=run(g,runoff_m3=.4,rain_m=.4)
    assert not pinned.depth_m.any()
    np.testing.assert_allclose(pinned.wet_time_fraction,.004)
    np.testing.assert_allclose(rising.depth_m,.4)
    budget(g,pinned);budget(g,rising)
