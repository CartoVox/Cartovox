"""Eligibility must precede sparse port ranking, with native path evidence."""
from dataclasses import replace
import numpy as np
import pytest
from tests.test_native_transport import example, saved
from world.transport_integrity import native_route_issues
from world.reference_worlds import separated_harbour_basins
from world.transport_facts import validate_transport_source


def separated_ports(radius=1000.):
    fields = separated_harbour_basins(64,32).fields
    land = fields['land']
    places = [tuple(np.argwhere(fields['port_role'] == n)[0]) for n in range(1,7)]
    return example(land, places, port_max_coast_km=1., radius=radius)


@pytest.mark.parametrize('radius', [320.,1000.,6100.])
def test_nearer_other_water_ports_do_not_hide_reachable_port(tmp_path, radius):
    settle, names = separated_ports(radius)
    settle.build_sea_lanes()
    assert ['C1','C4'] in settle.sea_lane_roles
    source = saved(tmp_path, settle, names)
    assert native_route_issues(source, settle.land, settle.hyd.lake)[0] == []
    assert source['settlement']['sea_network_model'] == 3
    index = settle.sea_lane_roles.index(['C1','C4'])
    path = settle.sea_lanes[index]
    a,b = settle.sea_lane_access[index]
    assert np.all(path[a:len(path)-b,0] == 8)


def test_removed_nearest_ports_do_not_hide_next_eligible_connection():
    land = np.ones((32,64), bool); land[7] = False
    settle, _ = example(land, [(8,c) for c in [2,3,4,10,11,12]], port_max_coast_km=1.)
    settle.route_feature_changes = {('sea_lane', ('C1', role)):
        {'id': 'remove-'+role, 'action':'remove', 'feature_type':'sea_lane',
         'feature_roles':['C1',role]} for role in ('C2','C3')}
    settle.route_edit_counts = {}
    settle.build_sea_lanes()
    edges = {tuple(sorted(pair)) for pair in settle.sea_lane_roles}
    assert ('C1','C2') not in edges and ('C1','C3') not in edges
    assert ('C1','C4') in edges
    assert settle.route_edit_counts == {'remove-C2':1,'remove-C3':1}


def test_isolated_zone_is_preserved_before_port_ranking():
    settle, _ = separated_ports()
    settle.zones = ([settle.g.xyz[9,8], settle.g.xyz[9,24]], [True,False])
    settle.build_sea_lanes()
    assert ['C1','C4'] not in settle.sea_lane_roles


def test_endpoint_link_limit_is_preserved():
    settle, _ = separated_ports()
    a,b = settle.g.xyz[9,8],settle.g.xyz[9,24]
    km = np.arccos(np.clip(a@b,-1.,1.))*settle.g.radius_km
    settle.cfg = replace(settle.cfg, sea_lane_max_km=km-.01)
    settle.build_sea_lanes()
    assert ['C1','C4'] not in settle.sea_lane_roles


def test_disabled_generated_lanes_stay_disabled():
    settle, _ = separated_ports()
    settle.cfg = replace(settle.cfg, build_sea_lanes=False)
    settle.build_sea_lanes()
    assert settle.sea_lanes == []


@pytest.mark.parametrize('offset', [0,31,57])
def test_longitude_seam_preserves_eligible_connections_and_native_paths(tmp_path, offset):
    fields = separated_harbour_basins(64,32).fields
    roles = np.roll(fields['port_role'], offset, axis=1)
    land = np.roll(fields['land'], offset, axis=1)
    places = [tuple(np.argwhere(roles == n)[0]) for n in range(1,7)]
    settle,names = example(land,places,port_max_coast_km=1.)
    settle.build_sea_lanes()
    assert ['C1','C4'] in settle.sea_lane_roles
    source = saved(tmp_path,settle,names)
    assert native_route_issues(source,land,settle.hyd.lake)[0] == []
    first = [(p.copy(), list(e), list(a)) for p,e,a in zip(
        settle.sea_lanes,settle.sea_lane_roles,settle.sea_lane_access)]
    settle.build_sea_lanes()
    assert len(first) == len(settle.sea_lanes)
    for (path,roles,access),p,e,a in zip(first,settle.sea_lanes,settle.sea_lane_roles,settle.sea_lane_access):
        assert np.array_equal(path,p) and roles == e and access == a


@pytest.mark.parametrize('width,height', [(24,10),(65,33),(128,64)])
def test_named_reference_keeps_two_distinct_reachable_waters(width,height):
    from world.transport_routing import NativeRouter
    fields = separated_harbour_basins(width,height).fields
    places = [tuple(np.argwhere(fields['port_role'] == n)[0]) for n in range(1,7)]
    settle,_ = example(fields['land'],places,port_max_coast_km=1.)
    marine = NativeRouter(~settle.land,settle.g.radius_km)
    shore = NativeRouter(settle.land,settle.g.radius_km)
    access = [set(shore.shore_access(p,marine.labels,shore.vertical)) for p in places]
    assert len(set(marine.labels[marine.mask])) == 2
    assert access[0] == access[3] and len(access[0]) == 1
    assert not access[0] & access[1] and access[1] == access[2] == access[4] == access[5]
    settle.build_sea_lanes()
    assert ['C1','C4'] in settle.sea_lane_roles


@pytest.mark.parametrize('value', [True,False,None,0,4,1.,'1',[],{}])
def test_unknown_or_malformed_network_marker_is_rejected(tmp_path,value):
    settle,names = separated_ports()
    settle.build_sea_lanes()
    source = saved(tmp_path,settle,names)
    source['settlement']['sea_network_model'] = value
    with pytest.raises(ValueError,match='sea-lane network model'):
        validate_transport_source(source)


@pytest.mark.parametrize('model', [1,2])
def test_source_saved_by_an_earlier_lane_rule_stays_readable(tmp_path,model):
    # Models 1 and 2 chose their lanes by older rules; the lanes are as legal.
    settle,names = separated_ports()
    settle.build_sea_lanes()
    source = saved(tmp_path,settle,names)
    source['settlement']['sea_network_model'] = model
    assert validate_transport_source(source) == source


def test_old_source_without_network_marker_stays_readable(tmp_path):
    settle,names = separated_ports()
    settle.build_sea_lanes()
    source = saved(tmp_path,settle,names)
    del source['settlement']['sea_network_model']
    assert validate_transport_source(source) == source


def test_retained_disabled_generation_author_lane_has_its_provenance(tmp_path):
    settle,names = separated_ports()
    settle.cfg = replace(settle.cfg,build_sea_lanes=False)
    cells = [(9,8),(8,8),(8,24),(9,24)]
    settle.author_sea_lanes = [{'id':'author-lane','feature_type':'sea_lane',
        'points':[[float(settle.g.lon_deg[c]),float(settle.g.lat_deg[r])] for r,c in cells]}]
    settle.build_sea_lanes()
    assert len(settle.sea_lanes) == 1 and settle.sea_lane_drawn == ['author-lane']
    source = saved(tmp_path,settle,names)
    issues,counts = native_route_issues(source,settle.land,settle.hyd.lake)
    assert issues == [] and counts['authored'] == 1 and counts['generated'] == 0


def test_policy_identity_survives_checkpoint_attribute_selection():
    from world.stage_checkpoint import _cut, _restore_stage
    from world.settlement import Settlements
    settle,_ = separated_ports()
    settle.build_sea_lanes()
    kept,dropped = _cut(settle,set())
    assert kept['sea_network_model'] == 3 and 'sea_network_model' not in dropped
    restored = _restore_stage(Settlements,dropped)
    restored.__dict__.update(kept)
    assert restored.sea_network_model == 3


def test_port_can_reach_more_than_one_waterway(tmp_path):
    fields = separated_harbour_basins(64,32).fields
    settle,names = example(fields['land'],[(9,8),(10,24)],port_max_coast_km=400.)
    settle.build_sea_lanes()
    assert settle.sea_lane_roles == [['C1','C2']]
    source = saved(tmp_path,settle,names)
    assert native_route_issues(source,settle.land,settle.hyd.lake)[0] == []
