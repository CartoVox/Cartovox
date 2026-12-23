"""Evidence-based correspondence must not treat generated list IDs as identity."""
import copy
import json
import pytest
from world.rebuild_continuity import compare


def summary(points):
    return {'cradles':[{'lat':lat,'lon':lon,'kind':'city','port':False} for name,lat,lon in points],
            'secondary_centres':[], 'towns':[], 'names':{'cities':{f'C{i}':p[0] for i,p in enumerate(points,1)}}}


def route(ends=('C1','C2'), geometry=None, **changes):
    props={'id':'road_1','type':'Road','name':'Road','endpoints':list(ends),'route_class':'spur','length_km':100.0,**changes}
    return {'type':'Feature','properties':props,'geometry':geometry or {'type':'LineString','coordinates':[[0,0],[1,0]]}}


def report(tmp_path,old,new,old_routes=(),new_routes=(),radius=6100):
    a=tmp_path/'before';b=tmp_path/'after';a.mkdir(exist_ok=True);b.mkdir(exist_ok=True)
    (a/'world_config.json').write_text(json.dumps({'radius_km':radius}))
    for folder,features in [(a,old_routes),(b,new_routes)]:
        if features is not None: (folder/'world_features.geojson').write_text(json.dumps({'features':list(features)}))
    return compare(a,b,old,new)


def places(value): return [row for row in value['rows'] if row['category']=='settlement']
def routes(value): return [row for row in value['rows'] if row['category']=='route']


def test_reordering_matches_sites_and_remaps_route_endpoints(tmp_path):
    old=summary([('Alpha',0,0),('Beta',0,1)]);new=summary([('Beta',0,1),('Alpha',0,0)])
    result=report(tmp_path,old,new,[route()], [route(('C2','C1'),id='road_99')])
    assert all(row['status']=='unchanged' for row in result['rows'])
    assert places(result)[0]['before']['id']!=places(result)[0]['after']['id']
    assert len(routes(result))==1


def test_same_id_at_unrelated_location_is_never_identity(tmp_path):
    value=report(tmp_path,summary([('Alpha',0,0)]),summary([('Beta',60,80)]))
    assert value['counts']=={'original_only':1,'rebuilt_only':1}


def test_unique_nearby_name_is_tentative_and_propagates_to_route(tmp_path):
    old=summary([('Alpha',0,0),('Beta',0,1)]);new=summary([('Alpha',0,.1),('Beta',0,1)])
    result=report(tmp_path,old,new,[route()],[route(length_km=100.1)])
    moved=next(row for row in places(result) if row['status']=='possible')
    assert moved['distance_km']==pytest.approx(10.647,abs=.001)
    assert routes(result)[0]['status']=='possible'
    assert 'Saved length changed' in routes(result)[0]['changes']
    assert routes(result)[0]['length_delta_km']==.1


def test_same_site_rename_and_port_change_are_visible(tmp_path):
    old=summary([('Old',0,0)]);new=summary([('New',0,0)]);new['cradles'][0]['port']=True
    row=places(report(tmp_path,old,new))[0]
    assert row['status']=='changed' and row['changes']==['Name changed','Port status changed']


def test_duplicate_names_never_create_nearby_pairs(tmp_path):
    old=summary([('Twin',0,0),('Twin',0,1)]);new=summary([('Twin',0,.1),('Twin',0,1.1)])
    assert report(tmp_path,old,new)['counts']=={'original_only':2,'rebuilt_only':2}


def test_duplicate_locations_are_not_paired_by_array_order(tmp_path):
    old=summary([('Twin',0,0),('Twin',0,0)]);new=copy.deepcopy(old)
    assert report(tmp_path,old,new)['counts']=={'original_only':2,'rebuilt_only':2}


def test_far_names_and_unknown_radius_do_not_get_false_movement(tmp_path):
    old=summary([('Same',0,0)]);new=summary([('Same',0,20)])
    assert report(tmp_path,old,new)['counts']=={'original_only':1,'rebuilt_only':1}
    new['cradles'][0]['lon']=.1
    assert report(tmp_path,old,new,radius=None)['counts']=={'original_only':1,'rebuilt_only':1}


def test_antimeridian_distance_uses_saved_planet_radius(tmp_path):
    row=places(report(tmp_path,summary([('Same',0,179.9)]),summary([('Same',0,-179.9)]),radius=1000))[0]
    assert row['status']=='possible' and row['distance_km']==pytest.approx(3.491,abs=.001)


def test_missing_groups_do_not_become_created_or_destroyed(tmp_path):
    old=summary([]);old.pop('cradles')
    result=report(tmp_path,old,summary([('New',0,0)]),old_routes=None)
    assert not result['rows'] and 'Capital' in result['missing_settlement_groups']
    assert result['routes_available'] is False


def test_reversed_and_reordered_multiline_geometry_is_unchanged(tmp_path):
    s=summary([('Alpha',0,0),('Beta',0,1)])
    geometry={'type':'MultiLineString','coordinates':[[[0,0],[1,0]],[[179,0],[180,0]]]}
    reversed_geometry={'type':'MultiLineString','coordinates':[[[-180,0],[179,0]],[[1,0],[0,0]]]}
    value=report(tmp_path,s,s,[route(geometry=geometry)],[route(geometry=reversed_geometry)])
    assert routes(value)[0]['status']=='unchanged'


def test_path_changes_and_parallel_route_ambiguity(tmp_path):
    s=summary([('Alpha',0,0),('Beta',0,1)])
    changed=route(geometry={'type':'LineString','coordinates':[[0,0],[.5,1],[1,0]]})
    assert routes(report(tmp_path,s,s,[route()],[changed]))[0]['changes']==['Saved path changed']
    value=report(tmp_path,s,s,[route(),route(id='road_2')],[route()])
    assert [row['status'] for row in routes(value)]==['original_only','original_only','rebuilt_only']


def test_missing_geometry_and_malformed_records_are_explicit(tmp_path):
    s=summary([('Alpha',0,0),('Beta',0,1)]);s['towns']=[None]
    bad=route();bad['geometry']={'type':'Polygon','coordinates':[]}
    value=report(tmp_path,s,s,[bad,route(endpoints=[])],[route()])
    assert routes(value)[0]['status']=='possible' and 'unavailable' in routes(value)[0]['basis']
    assert value['invalid_records']==3


def test_canonical_names_used_without_turning_positional_registry_id_into_identity(tmp_path):
    old=summary([('Generated',0,0)]);new=summary([('Different',0,.1)])
    for s in [old,new]: s['name_registry']={'records':[{'id':'cities:C1','type':'cities','feature_id':'C1','canonical':'Author name'}]}
    assert places(report(tmp_path,old,new))[0]['status']=='possible'


def test_unnamed_positional_ids_and_invalid_coordinates_cannot_match(tmp_path):
    old=summary([('',0,0)]);new=summary([('',0,.1)])
    assert report(tmp_path,old,new)['counts']=={'original_only':1,'rebuilt_only':1}
    old['cradles'][0]['lat']='bad'
    assert report(tmp_path,old,new)['counts']=={'original_only':1,'rebuilt_only':1}


@pytest.mark.parametrize("edge", ["sea", "wrap"])
def test_flat_distances_and_identity_respect_both_sheet_edges(tmp_path, edge):
    config = {"world_shape": "flat", "flat_width_km": 7200, "flat_height_km": 3600,
              "flat_edge": edge, "flat_outline": "rectangle"}
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    old = summary([("Corner", 88, -179), ("Rim", 0, 180)])
    new = summary([("Corner", -88, 179), ("Rim", 0, -180)])
    result = compare(tmp_path, tmp_path, old, new)
    if edge == "sea":
        assert result["counts"] == {"original_only": 2, "rebuilt_only": 2}
    else:
        assert result["counts"] == {"possible": 1, "unchanged": 1}
        moved = next(row for row in places(result) if row["status"] == "possible")
        assert moved["distance_km"] == pytest.approx((80**2 + 40**2)**0.5, abs=.001)


def test_a_disc_comparison_records_the_disc_not_only_the_hidden_globe(tmp_path):
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 871.723}))
    (tmp_path / "world.json").write_text(json.dumps({
        "region_world": {"shape": "disc", "region": "disc-home",
                         "disc": {"diameter_km": 2000, "rim_km": 1000,
                                  "globe_radius_km": 871.723, "rim_deg": 70}}}))
    result = compare(tmp_path, tmp_path, summary([("Alpha", 22, -35)]), summary([("Alpha", 22, -35)]))
    assert result["disc"]["rim_km"] == 1000
    assert result["disc"]["globe_radius_km"] == 871.723
    assert "sheet" not in result
