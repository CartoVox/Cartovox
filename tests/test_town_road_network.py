"""Ordinary towns participate without replacing the inter-city backbone."""
from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest

from tests.test_native_transport import example, saved
from world.transport_integrity import native_route_issues


def population(settle, major_count):
    rows=settle.civ.cradles
    settle.civ=SimpleNamespace(cradles=rows[:major_count],secondary=[],towns=rows[major_count:])
    return {'cities':{**{f'C{i+1}':f'Capital {i+1}' for i in range(major_count)},
                      **{f't{i+1}':f'Town {i+1}' for i in range(len(rows)-major_count)}}}


def linked(ends): return {x for pair in ends for x in pair}


def test_towns_get_real_tracks_and_city_backbone_survives(tmp_path):
    land=np.ones((24,48),bool)
    places=[(12,5),(12,22),(12,6),(12,7),(12,21),(12,20)]
    settle,_=example(land,places); names=population(settle,2)
    settle.build_routes()
    assert linked(settle.road_ends)==set(names['cities'])
    assert ['C1','C2'] in settle.road_ends
    # Ranks follow traffic (world/road_network.ranks_by_traffic), not tiers.
    assert set(settle.road_class)<={'trunk','spur','track'} and len(settle.road_class)==len(settle.roads)
    issues,_=native_route_issues(saved(tmp_path,settle,names),land,settle.hyd.lake)
    assert not issues
    original=[p.copy() for p in settle.roads]; ends=settle.road_ends[:]
    settle.build_routes()
    assert settle.road_ends==ends
    for a,b in zip(original,settle.roads): np.testing.assert_array_equal(a,b)


def test_town_only_clusters_connect_on_reachable_ground():
    land=np.ones((24,48),bool)
    settle,_=example(land,[(12,5),(12,6),(12,7),(12,20),(12,21),(12,22)])
    names=population(settle,0); settle.build_routes()
    assert linked(settle.road_ends)==set(names['cities'])
    from world.scientific_validation import route_connectivity
    result=route_connectivity(list(names['cities']),settle.road_ends)
    assert result.status=='pass'


def test_nearer_islands_do_not_hide_reachable_town_neighbour():
    land=np.zeros((16,32),bool); land[8,2:16]=True
    land[6,3]=land[6,5]=land[6,7]=True
    settle,_=example(land,[(8,3),(6,3),(6,5),(6,7),(8,15)])
    population(settle,0); settle.build_routes()
    assert ['t1','t5'] in settle.road_ends
    assert not (linked(settle.road_ends)&{'t2','t3','t4'})


def test_disabled_generation_and_removed_town_pair_are_respected():
    land=np.ones((12,24),bool)
    settle,_=example(land,[(6,3),(6,5)],build_roads=False); population(settle,0)
    settle.build_routes(); assert not settle.roads
    settle.cfg=replace(settle.cfg,build_roads=True)
    settle.route_feature_changes={('road',('t1','t2')):{'id':'edit_remove','action':'remove','feature_type':'road'}}
    settle.route_edit_counts={}
    settle.build_routes(); assert not settle.roads
    assert settle.route_edit_counts['edit_remove']==1


def test_short_link_bound_is_not_bypassed_by_network_completion():
    land=np.ones((12,24),bool)
    settle,_=example(land,[(6,3),(6,14)],road_max_link_km=10.)
    population(settle,0); settle.build_routes(); assert not settle.roads


def test_kept_town_link_can_exceed_generated_distance_limit():
    land=np.ones((12,24),bool)
    settle,_=example(land,[(6,3),(6,14)],road_max_link_km=10.)
    population(settle,0)
    settle.route_feature_changes={('road',('t1','t2')):{'id':'edit_keep','action':'keep',
        'feature_type':'road','feature_roles':['t1','t2']}}
    settle.build_routes(); assert settle.road_ends==[['t1','t2']]


def test_sparse_planner_matches_independent_eligible_graph_connectivity():
    from world.road_network import candidate_pairs
    rng=np.random.default_rng(731)
    for size in (2,12,40):
        xyz=rng.normal(size=(size,3));xyz/=np.linalg.norm(xyz,axis=1)[:,None]
        labels=rng.integers(0,4,size=size); removed={(0,1)}
        edges=candidate_pairs(xyz,labels,major_count=min(4,size),radius_km=1000.,max_link_km=1300.,removed=removed)
        expected=[]
        for a in range(size):
            for b in range(a+1,size):
                km=1000*np.arccos(np.clip(np.dot(xyz[a],xyz[b]),-1,1))
                if labels[a]>0 and labels[a]==labels[b] and km<=1300 and (a,b) not in removed:
                    expected.append((a,b))
        def components(edges):
            graph=[{i} for i in range(size)]
            for a,b in edges: graph[a].add(b);graph[b].add(a)
            result=[]
            for i in range(size):
                seen={i}; todo=[i]
                while todo:
                    for j in graph[todo.pop()]-seen: seen.add(j);todo.append(j)
                result.append(seen)
            return result
        assert set(edges)<=set(expected)
        assert components(edges)==components(expected)
        assert edges==candidate_pairs(xyz,labels,major_count=min(4,size),radius_km=1000.,max_link_km=1300.,removed=removed)


@pytest.mark.parametrize('count',[0,1])
def test_no_road_needed_without_two_distinct_places(count):
    from world.road_network import candidate_pairs
    xyz=np.array([[1.,0.,0.] for _ in range(count)]).reshape(-1,3)
    assert candidate_pairs(xyz,np.ones(count,int),major_count=count,radius_km=1000.,max_link_km=100.)==[]


def test_coincident_and_impassable_nodes_do_not_invent_zero_length_roads():
    from world.road_network import candidate_pairs
    assert candidate_pairs([[1,0,0],[1,0,0],[0,1,0]],[1,1,0],major_count=0,radius_km=1000.,max_link_km=10000.)==[]


def test_road_network_policy_is_retained_with_native_source(tmp_path):
    land=np.ones((12,24),bool)
    settle,_=example(land,[(6,3),(6,5)]); names=population(settle,0)
    settle.build_routes()
    source=saved(tmp_path,settle,names)
    assert source['settlement']['routing_model']==1
    assert source['settlement']['road_network_model']==2
    assert source['settlement']['road_ends']==[['t1','t2']]
