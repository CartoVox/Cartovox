"""Pause and compose reservoir exchange on an exact shared saddle clock."""
import math

import numpy as np
import pytest

from world.reservoir_exchange import exchange_reservoir
from world.reference_worlds import closed_bowl


def test_rising_saddle_is_a_time_event_not_an_unbounded_reservoir_run():
    result=exchange_reservoir([0.],[2.],initial_storage_m3=0.,
        external_inflow_m3=4.,stop_level_m=.5,record_segments=True)
    assert result.level_m==.5 and result.elapsed_fraction==.25
    assert result.stop_reached and result.final_storage_m3==1.
    assert result.external_inflow_m3==1. and result.outflow_m3==0.
    assert result.segments[-1].end_fraction==.25
    assert result.relative_closure==0.


def test_falling_saddle_stops_before_children_recede_independently():
    merged=exchange_reservoir([0.,0.],[1.,1.],initial_storage_m3=4.,
        evaporation_m=[1.,3.],stop_level_m=.5,record_segments=True)
    assert merged.elapsed_fraction==.75 and merged.final_storage_m3==1.
    assert merged.evaporation_m3==3. and merged.stop_reached
    remaining=1.-merged.elapsed_fraction
    children=[exchange_reservoir([0.],[1.],initial_storage_m3=.5,
                  evaporation_m=rate*remaining) for rate in (1.,3.)]
    assert children[0].final_storage_m3==.25
    assert children[1].final_storage_m3==0.
    assert merged.initial_storage_m3==math.fsum([c.final_storage_m3+c.evaporation_m3 for c in children])+merged.evaporation_m3
    np.testing.assert_array_equal(merged.wet_time_fraction,[.75,.75])


def test_equal_head_join_cancels_internal_transfer_before_rising_as_one_pool():
    # Left begins full at the shared0.5m saddle. Its2m3/unit external supply
    # first fills the right bowl, then the two rise together for the remainder.
    receiving=exchange_reservoir([0.],[1.],initial_storage_m3=0.,
        external_inflow_m3=2.,stop_level_m=.5)
    duration=receiving.elapsed_fraction
    donor=exchange_reservoir([0.],[1.],initial_storage_m3=.5,
        external_inflow_m3=2.*duration,spill_level_m=.5)
    assert duration==.25 and donor.outflow_m3==receiving.external_inflow_m3==.5
    merged=exchange_reservoir([0.,0.],[1.,1.],
        initial_storage_m3=donor.final_storage_m3+receiving.final_storage_m3,
        external_inflow_m3=2.*(1.-duration))
    assert merged.level_m==1.25 and merged.final_storage_m3==2.5
    assert merged.final_storage_m3==.5+donor.external_inflow_m3+merged.external_inflow_m3


def test_stop_at_initial_head_reports_zero_time_without_flux_or_repeated_events():
    result=exchange_reservoir([0.],[2.],initial_storage_m3=1.,external_inflow_m3=100.,
        stop_level_m=.5,record_segments=True)
    assert result.elapsed_fraction==0. and result.stop_reached
    assert result.initial_storage_m3==result.final_storage_m3==1.
    assert result.events==0 and result.segments==()
    assert result.external_inflow_m3==result.outflow_m3==0.
    np.testing.assert_array_equal(result.wet_time_fraction,[0.])


@pytest.mark.parametrize('target', [.5, 2.])
def test_unreachable_stop_does_not_claim_a_level_event(target):
    result=exchange_reservoir([0.],[1.],initial_storage_m3=1.,rain_m=1.,evaporation_m=1.,stop_level_m=target)
    assert not result.stop_reached and result.elapsed_fraction==1.
    assert result.final_storage_m3==1.


def test_stop_exactly_at_interval_end_still_identifies_the_geometry_event():
    result=exchange_reservoir([0.],[1.],initial_storage_m3=0.,external_inflow_m3=1.,stop_level_m=1.)
    assert result.elapsed_fraction==1. and result.stop_reached


def test_pinned_shoreline_does_not_skip_a_later_unreachable_saddle():
    result=exchange_reservoir([0.,1.],[1.,1.],initial_storage_m3=1.,
        runoff_m3=[0.,1.],evaporation_m=[0.,2.],stop_level_m=2.)
    assert result.level_m==1. and not result.stop_reached
    np.testing.assert_allclose(result.wet_time_fraction,[1.,1/3])


def test_stop_at_outlet_excludes_later_overflow_until_the_caller_resumes():
    result=exchange_reservoir([0.],[1.],initial_storage_m3=0.,external_inflow_m3=4.,
        spill_level_m=1.,stop_level_m=1.)
    assert result.elapsed_fraction==.25 and result.outflow_m3==0.
    rest=exchange_reservoir([0.],[1.],initial_storage_m3=result.final_storage_m3,
        external_inflow_m3=4.*(1.-result.elapsed_fraction),spill_level_m=1.)
    assert rest.outflow_m3==3.


@pytest.mark.parametrize('target',[True,False,[],[1.],'1',np.nan,np.inf,-1.,3.])
def test_invalid_stop_levels_are_rejected(target):
    with pytest.raises(ValueError,match='stop level'):
        exchange_reservoir([0.],[1.],initial_storage_m3=0.,spill_level_m=2.,stop_level_m=target)


def test_tiny_first_event_keeps_a_positive_clock_below_unit_interval_roundoff():
    result=exchange_reservoir([0.],[1.],initial_storage_m3=0.,external_inflow_m3=1.,
        stop_level_m=1e-20,record_segments=True)
    assert result.elapsed_fraction==result.segments[-1].end_fraction==1e-20
    assert result.external_inflow_m3==result.final_storage_m3==1e-20


@pytest.mark.parametrize('seed',range(100))
def test_partial_exchange_replays_fluxes_and_resumes_the_same_final_state(seed):
    rng=np.random.default_rng(seed)
    z=rng.integers(0,8,12).astype(float);areas=rng.uniform(.5,3.,12)
    initial=rng.uniform(0,10);target=float(z.min()+rng.uniform(.1,8.))
    rates=dict(external_inflow_m3=float(rng.uniform(0,30)),runoff_m3=rng.uniform(0,10,12),
        rain_m=rng.uniform(0,5,12),evaporation_m=rng.uniform(0,5,12),seepage_m=rng.uniform(0,2,12))
    whole=exchange_reservoir(z,areas,initial_storage_m3=initial,**rates)
    part=exchange_reservoir(z,areas,initial_storage_m3=initial,stop_level_m=target,record_segments=True,**rates)
    time=part.elapsed_fraction
    rest=exchange_reservoir(z,areas,initial_storage_m3=part.final_storage_m3,
        **{k:v*(1-time) for k,v in rates.items()})
    np.testing.assert_allclose(whole.depth_m,rest.depth_m,atol=1e-11,rtol=1e-11)
    for key in ('external_inflow_m3','runoff_m3','rain_m3','evaporation_m3','seepage_m3','outflow_m3'):
        assert getattr(whole,key)==pytest.approx(getattr(part,key)+getattr(rest,key),rel=1e-11,abs=1e-11)
    f=part.wet_time_fraction
    assert np.all((f>=0)&(f<=time+1e-15))
    assert part.runoff_m3==pytest.approx(np.sum((time-f)*rates['runoff_m3']),abs=1e-11)
    for source,actual in [('rain_m','rain_m3'),('evaporation_m','evaporation_m3'),('seepage_m','seepage_m3')]:
        assert getattr(part,actual)==pytest.approx(np.sum(f*areas*rates[source]),abs=1e-11)
    if part.segments:
        assert part.segments[-1].end_fraction==pytest.approx(time,abs=1e-15)
    assert part.relative_closure<1e-12


def test_closed_bowl_reference_reaches_prescribed_saddle_capacity_exactly():
    reference=closed_bowl(17,9)
    z=reference.fields['elevation'].ravel()
    saddle=float((z.max()+z.min())/2.)
    capacity=float(np.maximum(saddle-z,0.).sum())
    result=exchange_reservoir(z,np.ones(z.size),initial_storage_m3=0.,
        external_inflow_m3=capacity*4,stop_level_m=saddle)
    assert result.level_m==saddle and result.elapsed_fraction==pytest.approx(.25,abs=1e-15)
    assert result.final_storage_m3==pytest.approx(capacity,abs=1e-10)


def test_exact_initial_shoreline_head_survives_storage_reinversion():
    # Noninteger ground used to return a shelf minus one ulp from its exact
    # volume, repeatedly scheduling the same tiny event in a shared clock.
    ground=np.array([.07,.13,.4593130217384449])
    area=np.array([1.,2.,3.]);level=ground[-1]
    volume=float(np.sum(np.maximum(level-ground,0)*area))
    first=exchange_reservoir(ground,area,initial_storage_m3=volume,initial_level_m=level,
        external_inflow_m3=1.,rain_m=0.,evaporation_m=0.,record_segments=True)
    assert first.segments[0].start_level_m==level
    assert first.elapsed_fraction==1.
    assert first.level_m>level
    with pytest.raises(ValueError,match='disagrees'):
        exchange_reservoir(ground,area,initial_storage_m3=volume*2,initial_level_m=level)


@pytest.mark.parametrize('bad',[True,'1',[1.],np.nan,np.inf,-1.])
def test_bad_initial_head_cannot_override_storage_evidence(bad):
    with pytest.raises(ValueError):
        exchange_reservoir([0.],[1.],initial_storage_m3=1.,initial_level_m=bad)


def test_tiny_initial_storage_cannot_be_erased_by_an_absolute_head_tolerance():
    with pytest.raises(ValueError,match='disagrees'):
        exchange_reservoir([0.],[1.],initial_storage_m3=1e-20,initial_level_m=0.)
