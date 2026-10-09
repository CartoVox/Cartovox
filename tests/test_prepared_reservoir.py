"""Snapshot preparation must preserve units, dynamic events and caller ownership."""
import numpy as np
import pytest
from world.reservoir_exchange import _PreparedReservoir,exchange_reservoir


def prepare(ground,area,**kwargs):
    forcing=dict(runoff_m3=0.,rain_m=0.,evaporation_m=0.,seepage_m=0.);forcing.update(kwargs)
    return _PreparedReservoir(ground,area,**forcing)


def test_prepared_snapshot_ignores_later_terrain_area_and_forcing_edits():
    ground=np.array([5.,1.,2.]);area=np.array([3.,1.,2.]);rain=np.ones(3)
    reservoir=prepare(ground,area,rain_m=rain,evaporation_m=.25)
    ground[:]=-100.;area[:]=100.;rain[:]=100.
    result=reservoir.advance(initial_storage_m3=4.,initial_level_m=3.,duration=.5,record_segments=True)
    np.testing.assert_allclose(result.depth_m,[0.,2.375,1.375])
    np.testing.assert_array_equal(result.wet_time_fraction,[0.,1.,1.])
    assert result.rain_m3==1.5 and result.evaporation_m3==.375
    assert result.final_storage_m3==pytest.approx(5.125)
    assert result.relative_closure<1e-15
    for value in (reservoir.ground,reservoir.area,reservoir.z,reservoir.areas,reservoir.fields,reservoir.area_sum):
        assert not value.flags.writeable


def test_prepared_dynamic_inflow_and_saddle_pause_keep_original_interval_units():
    reservoir=prepare([1.,2.,5.],[1.,2.,3.])
    still=reservoir.advance(initial_storage_m3=4.,initial_level_m=3.)
    assert still.level_m==3. and still.final_storage_m3==4.
    paused=reservoir.advance(initial_storage_m3=4.,initial_level_m=3.,external_inflow_m3=20.,duration=.5,stop_level_m=5.,record_segments=True)
    assert paused.stop_reached and paused.level_m==5.
    assert paused.elapsed_fraction==pytest.approx(.6)
    assert paused.external_inflow_m3==pytest.approx(6.)
    assert paused.final_storage_m3==pytest.approx(10.)
    assert paused.relative_closure<1e-15


@pytest.mark.parametrize('seed',range(50))
@pytest.mark.parametrize('duration',[.001,.3,1.])
def test_duration_scaling_preserves_exact_standalone_arithmetic(seed,duration):
    rng=np.random.default_rng(seed+1700);ground=rng.uniform(-4,9,11);area=rng.uniform(.1,100,11)
    forcing=dict(runoff_m3=rng.uniform(0,20,11),rain_m=rng.uniform(0,3,11),evaporation_m=rng.uniform(0,4,11),seepage_m=rng.uniform(0,1,11))
    reservoir=prepare(ground,area,spill_level_m=10.,**forcing)
    initial=float(np.sum(np.maximum(6.-ground,0)*area));external=float(rng.uniform(0,50))
    prepared=reservoir.advance(initial_storage_m3=initial,external_inflow_m3=external,duration=duration,record_segments=True)
    plain=exchange_reservoir(ground,area,initial_storage_m3=initial,external_inflow_m3=external*duration,spill_level_m=10.,record_segments=True,**{k:v*duration for k,v in forcing.items()})
    assert repr(prepared)==repr(plain)
    np.testing.assert_array_equal(prepared.depth_m,plain.depth_m)
    np.testing.assert_array_equal(prepared.wet_time_fraction,plain.wet_time_fraction)


@pytest.mark.parametrize('state',[dict(initial_storage_m3=-1.),dict(initial_storage_m3=np.nan),dict(initial_storage_m3=100.),dict(initial_storage_m3=4.,initial_level_m=4.),dict(initial_storage_m3=4.,external_inflow_m3=-1.),dict(initial_storage_m3=4.,duration=-1.),dict(initial_storage_m3=4.,duration=np.inf),dict(initial_storage_m3=4.,stop_level_m=[3.])])
def test_preparation_never_bypasses_dynamic_state_validation(state):
    reservoir=prepare([1.,2.,5.],[1.,2.,3.],spill_level_m=5.)
    with pytest.raises(ValueError):reservoir.advance(**state)
