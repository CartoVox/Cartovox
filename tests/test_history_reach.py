"""Political reach must follow controlled paths, not global road membership."""
import copy
import json
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_history_transport import islands, parcel_of
from world.history_engine import Engine, RunParams
from world.history_ground import build_ground, gc_km, _cell_area_km2
from world.history_reach import graph, shortest_paths
from world.living_history import world_suitability


def archipelago(*, crossing=None):
    state = islands((50, 70, 100), category=crossing)
    state['arrays']['realm'][state['arrays']['land']] = 0
    state['lore']['realms'] = state['lore']['realms'][:1]
    ground = build_ground(state, state['seed'])
    return Engine(ground, state['seed'], RunParams(span=100))


def test_foreign_and_unclaimed_corridors_never_supply_a_discount_or_a_path():
    engine = archipelago()
    a,b,c = [parcel_of(engine.g)[f'C{i}'] for i in (1,2,3)]
    engine._add_road('Via a foreign island', [a,b,c], None, [], edge_km=[300.,400.])
    for owner in (1,-1):
        engine.owner[b] = owner
        engine.dirty(0)
        engine._refresh()
        assert np.isinf(engine.dcap[c])
        assert engine._road_components()[a] != engine._road_components()[c]
    engine.owner[b] = 0
    engine.dirty(0)
    engine._refresh()
    assert engine.dcap[c] == pytest.approx(.6*(300+400))
    assert engine._road_components()[a] == engine._road_components()[c]


def test_real_land_detour_and_relief_cost_replace_the_direct_chord():
    ground=SimpleNamespace(count=3, edge_cells={(0,1):1,(1,2):1},
        lat=np.array([0.,10.,0.]), lon=np.array([0.,0.,1.]), radius_km=6371.,rough=np.array([0.,.5,0.]))
    network=graph(ground,[])
    dist,_=shortest_paths(network,np.ones(3,bool),[0])
    chord=float(gc_km(0.,0.,0.,1.,6371.))
    assert dist[2] > 20*chord
    routes=[{'parcels':[0,1], 'edge_km':[1200.]}]
    road,_=shortest_paths(graph(ground,routes),np.ones(3,bool),[0])
    # Only the first edge is discounted, not the entire connected journey.
    assert road[2] == pytest.approx(.6*1200+network[1][1][1])


def test_a_curved_sea_lane_costs_its_recorded_length_and_local_access():
    state=islands((50,100),category='sea_lanes')
    state['arrays']['realm'][state['arrays']['land']]=0
    state['lore']['realms']=state['lore']['realms'][:1]
    line=state['routes'][0]['segments'][0]
    line.insert(1, [line[0][0],35.])
    line.insert(2, [line[-1][0],35.])
    ground=build_ground(state,state['seed'])
    model=Engine(ground,state['seed'],RunParams(span=100))
    a,b=[parcel_of(ground)[f'C{i}'] for i in (1,2)]
    route=ground.recorded_routes[0]
    assert model.dcap[b] == pytest.approx(.6*route['edge_km'][0])
    direct=float(gc_km(ground.lat[a],ground.lon[a],ground.lat[b],ground.lon[b],ground.radius_km))
    assert model.dcap[b] > .6*direct
    reverse=copy.deepcopy(state)
    reverse['routes'][0]['segments'][0].reverse()
    reverse['routes'][0]['endpoints'].reverse()
    again=build_ground(reverse,reverse['seed'])
    assert again.recorded_routes[0]['edge_km'] == pytest.approx(route['edge_km'])


def test_unreachable_seat_assignment_stays_unknown_and_owned():
    model=archipelago()
    a,b,c=[parcel_of(model.g)[f'C{i}'] for i in (1,2,3)]
    owner=model.owner.copy()
    assigned=model._nearest_seat(np.array([a,b,c]),[a,b])
    assert assigned.tolist()==[0,1,-1]
    np.testing.assert_array_equal(model.owner,owner)
    assert 'no controlled path' in str(model._unrest_causes(0,model._sums()))
    assert 'inf km' not in str(model._unrest_causes(0,model._sums()))


def test_isolated_small_population_has_bounded_proportional_stability_penalty():
    model=archipelago()
    a,b,c=[parcel_of(model.g)[f'C{i}'] for i in (1,2,3)]
    model.pop[:]=0
    model.pop[a]=10000
    model.pop[b]=model.pop[c]=1
    model._stability(0,model._sums())
    assert 0 < model.realms[0]['stretch'] < .001
    json.dumps(model.snapshot(),allow_nan=False)


def test_isolated_frontier_residents_can_defend_without_a_capital_path():
    state=islands((50,70,100),category='sea_lanes')
    state['arrays']['realm'][state['arrays']['realm']==2]=1
    state['lore']['realms']=state['lore']['realms'][:2]
    model=Engine(build_ground(state,state['seed']),state['seed'],RunParams(span=100))
    target=parcel_of(model.g)['C3']
    assert np.isinf(model.dcap[target]) and model.pop[target] > 0
    calls=[]
    model._fight=lambda *args,**kwargs:calls.append((args,kwargs))
    class Certain:
        def permutation(self,n):return np.arange(n)
        def random(self):return 0.
    model._wars(0,Certain(),model._sums())
    assert calls and all(args[5]>0 for args,_ in calls)


def test_suitability_is_the_actual_area_mean_not_inverse_capacity():
    state=islands((70,))
    land=state['arrays']['land']
    rows,cols=np.where(land)
    state['arrays']['suitability'][land]=np.where(cols%2,0.,1.)
    ground=build_ground(state,state['seed'])
    weights=_cell_area_km2(*land.shape,ground.radius_km)
    measured=world_suitability(ground)
    for p in range(ground.count):
        cells=ground.labels==p
        expected=np.average(state['arrays']['suitability'][cells],weights=weights[cells])
        assert measured[p] == pytest.approx(expected)
    old=np.clip((ground.capacity/ground.area/30.)**(1/1.6)+.08,0,1)
    assert np.max(old-measured) > .05


def test_zero_suitability_does_not_become_a_fictitious_floor():
    state=islands((70,))
    state['arrays']['suitability'][:]=0
    ground=build_ground(state,state['seed'])
    np.testing.assert_array_equal(world_suitability(ground),np.zeros(ground.count))


def test_rainfall_majority_claim_requires_a_majority():
    model=archipelago()
    model.g.seasonality[:]=.4  # peak fraction .45; less than half the annual rain
    assert 'majority' not in model._ground_cause(np.arange(model.P))['value']
    model.g.seasonality[:]=.6
    assert 'majority' in model._ground_cause(np.arange(model.P))['value']
