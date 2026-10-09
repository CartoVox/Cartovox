"""Decision-map reachability must retain the saved ground and transport canon."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.decision_maps import (border_trade_fields, maritime_accessibility_fields,
    _multi_source_land_days, _route_and_political_masks, _asset_mask)
from world.transport_facts import write_transport_source


def fields(land):
    shape = land.shape
    z = np.zeros(shape)
    return dict(land=land, lake=np.zeros(shape,bool), elevation=np.where(land,100.,-1000.),
        realm=np.where(land,0,-1), soil_rockiness=z,aridity=z+1.1,
        temp_coldest=z+5.,temp_warmest=z+25.,temp_annual=z+15.,
        resource_primary_id=np.where(land,1,0),resource_prospectivity=z+.5,
        current_u=z,current_v=z,wind_u=z,wind_v=z,ice_fraction=z,suitability=z+.5)


def port(root,cell,shape):
    r,c=cell; h,w=shape
    (root/'world_summary.json').write_text(json.dumps({'names':{'cities':{'C1':'Quay'}},
        'cradles':[{'row':r,'col':c,'lat':90-(r+.5)*180/h,'lon':-180+(c+.5)*360/w,
                    'port':True,'coast_distance_km':0.}]}))


def source(root,shape,path):
    grid=SimpleNamespace(w=shape[1],h=shape[0],radius_km=1000.)
    settle=SimpleNamespace(roads=[np.array(path)] if path else [],road_ends=[['C1','C2']] if path else [])
    write_transport_source(root,settle,grid,{'cities':{'C1':'A','C2':'B'}})


def test_diagonal_islands_do_not_gain_caravan_access():
    land=np.zeros((8,16),bool);land[3,3]=land[4,4]=True
    seeds=np.zeros_like(land);seeds[3,3]=True
    result=_multi_source_land_days(land,np.ones(land.shape),seeds,1000.)
    assert np.isinf(result[4,4])


def test_no_network_is_unavailable_not_a_ninety_day_journey():
    land=np.ones((8,16),bool)
    result=border_trade_fields(fields(land),radius_km=1000.)
    assert np.isnan(result['trade_network_access_days']).all()
    assert not result['road_port_connectivity'].any()


def test_lake_barriers_cannot_feed_a_disconnected_trade_network(tmp_path):
    land=np.ones((12,24),bool)
    data=fields(land);data['lake'][:,0]=data['lake'][:,12]=True
    source(tmp_path,land.shape,[(5,3),(5,4)])
    result=border_trade_fields(data,world_dir=str(tmp_path),radius_km=1000.)
    assert np.isfinite(result['trade_network_access_days'][5,5])
    assert np.isnan(result['trade_network_access_days'][5,18])
    assert result['road_port_connectivity'][5,18] == 0.
    assert np.isnan(result['trade_network_access_days'][data['lake']]).all()


def test_a_native_water_channel_remains_navigable(tmp_path):
    land=np.ones((250,500),bool);land[120,:]=False
    port(tmp_path,(120,10),land.shape)
    result=maritime_accessibility_fields(fields(land),world_dir=str(tmp_path),origin_id='C1',radius_km=1000.)
    assert np.isfinite(result['sailing_travel_days'][120]).all()
    assert np.isnan(result['sailing_travel_days'][land]).all()


def test_a_lake_is_not_a_sailing_origin(tmp_path):
    land=np.ones((12,24),bool);land[5,5]=False
    data=fields(land);data['lake'][5,5]=True
    port(tmp_path,(5,5),land.shape)
    with pytest.raises(ValueError,match='marine|shore|ocean'):
        maritime_accessibility_fields(data,world_dir=str(tmp_path),origin_id='C1',radius_km=1000.)


def test_native_roads_feed_both_decision_asset_masks_without_optional_vectors(tmp_path):
    shape=(12,24)
    path=[(5,3),(5,4),(5,5)]
    source(tmp_path,shape,path)
    road,_,_=_route_and_political_masks(str(tmp_path),shape)
    assets=_asset_mask(str(tmp_path),shape)
    assert all(road[c] and assets[c] for c in path)


def test_empty_modern_transport_cannot_revive_a_stale_vector_road(tmp_path):
    shape=(12,24)
    source(tmp_path,shape,[])
    (tmp_path/'world_features.geojson').write_text(json.dumps({'features':[
        {'geometry':{'type':'LineString','coordinates':[[-100,0],[0,0]]},'properties':{'type':'Road'}}]}))
    assert not _route_and_political_masks(str(tmp_path),shape)[0].any()
    assert not _asset_mask(str(tmp_path),shape).any()


def test_proxy_spread_uses_physical_distance_and_cannot_jump_a_blocked_corner():
    from world.decision_routing import spread_proxy
    from world.travel_geometry import TravelGrid
    mask=np.zeros((12,24),bool);mask[5,4:10]=True;mask[6,10]=True
    strength=np.zeros(mask.shape);strength[5,4]=.8
    result=spread_proxy(strength,mask,1000.,decay_km=350.)
    grid=TravelGrid(24,12,1000.)
    edge=grid.great_circle_km(grid.xyz[5,4],grid.xyz[5,5])
    assert result[5,5] == pytest.approx(.8*np.exp(-edge/350.))
    assert result[5,7] == pytest.approx(.8*np.exp(-edge*3/350.))
    assert result[6,10] == 0.


def test_native_access_tree_agrees_with_independent_pair_solutions():
    from world.travel_ground import _astar
    from world.travel_geometry import TravelGrid
    mask=np.ones((8,16),bool);mask[2:6,8]=False
    seeds=np.zeros_like(mask);seeds[2,5]=seeds[5,11]=True
    cost=np.random.default_rng(907).uniform(.5,3.,mask.shape)
    tree=_multi_source_land_days(mask,cost,seeds,1200.)
    grid=TravelGrid(16,8,1200.)
    for destination in ((1,1),(0,15),(4,5),(6,9)):
        expected=min(_astar(mask,cost,grid,source,destination)[1]/24.
            for source in ((2,5),(5,11)))
        assert tree[destination] == pytest.approx(expected,rel=1e-12)


def test_realm_corner_contacts_do_not_invent_a_shared_border():
    land=np.zeros((8,16),bool);land[3,3]=land[4,4]=True
    data=fields(land);data['realm'][4,4]=1
    result=border_trade_fields(data,radius_km=1000.)
    assert not result['border_crossing_proximity'][land].any()
    assert not result['resource_complementarity'][land].any()


def test_sailing_surface_cannot_cross_diagonal_water_contacts():
    from world.decision_routing import sailing_cost_surface
    mask=np.zeros((8,16),bool);mask[3,3]=mask[4,4]=True
    ones=np.ones(mask.shape);zeros=np.zeros(mask.shape)
    surface,*_=sailing_cost_surface(mask,ones,zeros,zeros,zeros,zeros,(3,3),'outbound',1000.)
    assert np.isinf(surface[4,4])


def test_scaled_access_keeps_unreachable_and_lake_cells_missing(tmp_path):
    from world.dynamic_map_fields import _resampled_fields
    land=np.ones((12,24),bool);data=fields(land)
    data['lake'][:,0]=data['lake'][:,12]=True
    source(tmp_path,land.shape,[(5,3),(5,4)])
    np.savez_compressed(tmp_path/'world_data.npz',**data)
    with np.load(tmp_path/'world_data.npz') as archive:
        scaled=_resampled_fields(archive,'border_trade',3,world_dir=str(tmp_path),variant_key='travel_days')
    values=scaled['trade_network_access_days']
    assert np.isnan(values[:,12*3:]).all()
    assert np.isnan(values[:,:3]).all()
    assert np.isfinite(values[5*3,5*3])


@pytest.mark.parametrize('view',['floodplain_exposure','border_trade','maritime_accessibility'])
def test_transport_source_changes_invalidate_decision_map_caches(tmp_path,view):
    from world.render_cache import view_revision
    before=view_revision(str(tmp_path),view)
    source(tmp_path,(12,24),[(5,3),(5,4)])
    assert view_revision(str(tmp_path),view) != before


@pytest.mark.parametrize('view,variant,component,maximum',[
    ('border_trade','travel_days','trade_network_access_days',None),
    ('maritime_accessibility','port_connection','coastal_port_connection',1.),
    ('maritime_accessibility','travel_days','sailing_travel_days',None),
])
def test_display_density_cannot_invent_negative_costs_or_excessive_indices(
        tmp_path,view,variant,component,maximum):
    from world.dynamic_map_fields import _resampled_fields
    from world.decision_maps import SEASONS
    land=np.ones((12,24),bool);land[:,:3]=False;data=fields(land)
    source(tmp_path,land.shape,[(5,c) for c in range(3,8)])
    port(tmp_path,(5,3),land.shape)
    for season in SEASONS:
        for key,base in [('temperature','temp_annual'),('wind_u','wind_u'),('wind_v','wind_v')]:
            data[f'season_{season}_{key}']=data[base]
    np.savez_compressed(tmp_path/'world_data.npz',**data)
    with np.load(tmp_path/'world_data.npz') as archive:
        native=_resampled_fields(archive,view,1,world_dir=str(tmp_path),
            variant_key=variant,origin_key='C1')[component]
        scaled=_resampled_fields(archive,view,3,world_dir=str(tmp_path),
            variant_key=variant,origin_key='C1')[component]
    assert np.array_equal(np.isfinite(scaled),
        np.repeat(np.repeat(np.isfinite(native),3,axis=0),3,axis=1))
    assert np.nanmin(scaled) >= 0.
    assert np.nanmin(scaled) >= np.nanmin(native)-1e-6
    assert np.nanmax(scaled) <= np.nanmax(native)+1e-5
    if maximum is not None:
        assert np.nanmax(scaled) <= maximum


def test_coarse_seasonal_inputs_do_not_gain_cubic_extrema():
    from world.decision_maps import _resize
    values=np.zeros((6,12));values[:,3:6]=1.
    for shape in ((18,36),(13,25)):
        rendered=_resize(values,shape)
        assert rendered.min() >= 0. and rendered.max() <= 1.
