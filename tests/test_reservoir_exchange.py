"""Independent reservoir budgets, shoreline occupation and exact event times."""
import numpy as np
import pytest
from world.reservoir_exchange import exchange_reservoir


def test_unrepresentable_pinned_share_fails_instead_of_losing_real_source():
    with pytest.raises(ValueError, match='float64 share range'):
        exchange_reservoir([0.], [1.], initial_storage_m3=0.,
                           runoff_m3=1e308, evaporation_m=np.nextafter(0., 1.))


def test_balanced_rain_and_evaporation_at_full_outlet_do_not_create_overflow():
    result=exchange_reservoir([0.,0.],[1.,1.],initial_storage_m3=2.,
        rain_m=1.,evaporation_m=1.,spill_level_m=1.)
    assert result.final_storage_m3==2. and result.outflow_m3==0.
    assert result.rain_m3==result.evaporation_m3==2.
    assert result.relative_closure==0.


def test_only_net_inflow_spills_and_losses_are_not_applied_after_overflow():
    result=exchange_reservoir([0.,0.],[1.,1.],initial_storage_m3=2.,
        rain_m=3.,evaporation_m=1.,seepage_m=.5,spill_level_m=1.)
    assert result.outflow_m3==3. and result.final_storage_m3==2.
    assert result.rain_m3==6. and result.evaporation_m3==2. and result.seepage_m3==1.


def test_opposing_shoreline_rates_have_conservative_fractional_wet_occupation():
    # Below the shelf,1m3runoff raises the lake; above it,2m3evaporation
    # lowers it. A third of the interval is wet at the shelf, so input=loss.
    result=exchange_reservoir([0.,1.],[1.,1.],initial_storage_m3=1.,
        runoff_m3=[0.,1.],evaporation_m=[0.,2.])
    assert result.level_m==1. and result.final_storage_m3==1.
    np.testing.assert_allclose(result.wet_time_fraction,[1.,1/3])
    assert result.runoff_m3==pytest.approx(2/3)
    assert result.evaporation_m3==pytest.approx(2/3)
    assert result.relative_closure<1e-15


def test_dry_start_uses_fractional_input_without_inventing_permanent_water():
    result=exchange_reservoir([0.],[1.],initial_storage_m3=0.,
        runoff_m3=2.,rain_m=1.,evaporation_m=3.)
    assert result.level_m==0. and result.final_storage_m3==0.
    assert result.wet_time_fraction[0]==.5
    assert result.runoff_m3==1. and result.rain_m3==.5 and result.evaporation_m3==1.5


def test_rain_cannot_start_a_dry_basin_when_dry_runoff_and_external_input_are_zero():
    result=exchange_reservoir([0.],[1.],initial_storage_m3=0.,rain_m=10.)
    assert result.final_storage_m3==result.rain_m3==0.
    assert result.wet_time_fraction[0]==0.


def test_filling_and_drying_track_actual_wet_time():
    result=exchange_reservoir([0.,1.],[1.,1.],initial_storage_m3=.5,
        external_inflow_m3=1.)
    assert result.level_m==1.25 and result.final_storage_m3==1.5
    np.testing.assert_array_equal(result.wet_time_fraction,[1.,.5])
    dried=exchange_reservoir([0.],[1.],initial_storage_m3=.5,evaporation_m=2.)
    assert dried.final_storage_m3==0. and dried.evaporation_m3==.5
    assert dried.wet_time_fraction[0]==.25


@pytest.mark.parametrize('changes',[
    dict(ground_m=[]),dict(area_m2=[0.]),dict(initial_storage_m3=-1.),
    dict(initial_storage_m3=2.,spill_level_m=1.),dict(runoff_m3=-1.),
    dict(rain_m=np.nan),dict(seepage_m=[1.,2.]),dict(spill_level_m=-1.),
    dict(spill_level_m=np.inf),dict(external_inflow_m3=np.inf),
    dict(area_m2=[2.],rain_m=1e308),
    dict(initial_storage_m3=1e308,rain_m=1e308,evaporation_m=1e308),
])
def test_invalid_geometry_state_and_rates_are_rejected(changes):
    args=dict(ground_m=[0.],area_m2=[1.],initial_storage_m3=0.)
    args.update(changes)
    with pytest.raises(ValueError):exchange_reservoir(**args)


def test_equal_height_groups_and_input_order_do_not_change_exchange():
    z=np.array([0.,1.,1.,2.]);area=np.array([1.,2.,3.,4.]);rain=np.array([1.,2.,3.,4.])
    original=z.copy();kwargs=dict(initial_storage_m3=1.,runoff_m3=1.,evaporation_m=5.)
    result=exchange_reservoir(z,area,rain_m=rain,**kwargs)
    order=np.array([2,0,3,1]);other=exchange_reservoir(z[order],area[order],rain_m=rain[order],**kwargs)
    np.testing.assert_allclose(other.depth_m,result.depth_m[order],atol=1e-14)
    np.testing.assert_allclose(other.wet_time_fraction,result.wet_time_fraction[order],atol=1e-14)
    np.testing.assert_array_equal(z,original)
    assert not result.depth_m.flags.writeable and not result.wet_time_fraction.flags.writeable


def test_full_native_reservoir_volume_can_be_reused_without_exceeding_its_own_capacity():
    z=[102.0886001586914,111.46324920654297,102.61064910888672,117.30043029785156]
    area=[525427608.1923335,525427608.1923335,523349262.8147719,523349262.8147719]
    ceiling=120.1153564453125
    first=exchange_reservoir(z,area,initial_storage_m3=0.,external_inflow_m3=1e12,spill_level_m=ceiling)
    second=exchange_reservoir(z,area,initial_storage_m3=first.final_storage_m3,spill_level_m=ceiling)
    assert second.final_storage_m3==first.final_storage_m3
    np.testing.assert_array_equal(second.depth_m,first.depth_m)


@pytest.mark.parametrize('seed',range(100))
def test_exchange_subdivision_and_occupation_replay(seed):
    rng=np.random.default_rng(seed);z=rng.integers(0,8,12).astype(float)
    area=rng.uniform(.5,3.,12);ceiling=9.;capacity=float(np.sum((ceiling-z)*area))
    initial=rng.random()*capacity
    rates=dict(external_inflow_m3=float(rng.uniform(0,20)),runoff_m3=rng.uniform(0,5,12),
        rain_m=rng.uniform(0,5,12),evaporation_m=rng.uniform(0,5,12),seepage_m=rng.uniform(0,2,12))
    whole=exchange_reservoir(z,area,initial_storage_m3=initial,spill_level_m=ceiling,**rates)
    halved={k:v/2 for k,v in rates.items()}
    first=exchange_reservoir(z,area,initial_storage_m3=initial,spill_level_m=ceiling,**halved)
    second=exchange_reservoir(z,area,initial_storage_m3=first.final_storage_m3,spill_level_m=ceiling,**halved)
    assert whole.final_storage_m3==pytest.approx(second.final_storage_m3,rel=1e-11,abs=1e-11)
    for name in ('external_inflow_m3','runoff_m3','rain_m3','evaporation_m3','seepage_m3','outflow_m3'):
        assert getattr(whole,name)==pytest.approx(getattr(first,name)+getattr(second,name),rel=1e-11,abs=1e-11)
    np.testing.assert_allclose(whole.wet_time_fraction,(first.wet_time_fraction+second.wet_time_fraction)/2,atol=1e-11)
    f=whole.wet_time_fraction
    assert np.all((f>=0)&(f<=1+1e-15))
    assert whole.runoff_m3==pytest.approx(np.sum((1-f)*rates['runoff_m3']),abs=1e-11)
    for rate,name in [('rain_m','rain_m3'),('evaporation_m','evaporation_m3'),('seepage_m','seepage_m3')]:
        assert getattr(whole,name)==pytest.approx(np.sum(f*area*rates[rate]),abs=1e-11)
    assert whole.relative_closure<1e-12
