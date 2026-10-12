"""Uncompleted repair recommendations cannot become completed hydrology cuts."""
from dataclasses import replace,asdict
import json
import numpy as np
import pytest
from world.config import CONFIG
from world.sphere import Grid
from world.hydrography import condition_terrain
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.conditioning_validation import saved_check
from world.scientific_validation import validate_archive_fields


def hollow(proposal='breach'):
    g=Grid(12,8,50.)
    land=np.zeros((8,12),bool);land[1:7,1:11]=True
    z=np.where(land,200.,-500.);z[4,4]=120.
    cfg=replace(CONFIG,width=12,height=8,radius_km=50.,erosion_passes=0,
        hydro_micro_depression_area_km2=1e9 if proposal=='fill' else 0.,
        hydro_micro_depression_depth_m=100.,hydro_breach_max_depth_m=70. if proposal=='preserve' else 95.,
        lake_evaporation_scale=0.,lake_seepage_mm_yr=0.,lake_min_area_km2=0.,lake_min_depth_m=0.)
    return g,cfg,z,land


@pytest.mark.parametrize('proposal',['fill','breach','preserve'])
@pytest.mark.parametrize('shift',[0,7])
def test_recommendation_does_not_change_ground_or_remove_a_real_basin(proposal,shift):
    g,cfg,z,land=hollow(proposal);z=np.roll(z,shift,axis=1);land=np.roll(land,shift,axis=1)
    original=z.copy()
    candidate=condition_terrain(g,cfg,z,land,propose_repairs=True)
    actual=condition_terrain(g,cfg,z,land)
    assert len(actual.basins)==len(candidate.basins)==1
    assert candidate.basins[0].conditioning==proposal
    assert actual.basins[0].conditioning=='preserve'
    assert actual.basins[0].repair_proposal==proposal
    assert actual.diagnostics['repair_candidates'][proposal]==1
    np.testing.assert_array_equal(actual.routing_elevation,actual.filled_elevation)
    for name in ('filled_elevation','depression_depth','depression_id','flood_parent','flat_distance'):
        np.testing.assert_array_equal(getattr(candidate,name),getattr(actual,name))
    np.testing.assert_array_equal(z,original)


def test_production_water_budget_retains_a_shallow_uncut_hollow():
    g,cfg,z,land=hollow()
    model=Hydrology(g,cfg,z,land,np.full(z.shape,1600.),np.full(z.shape,10.)).run()
    assert model.depression_basins[0].conditioning=='preserve'
    assert model.depression_basins[0].repair_proposal=='breach'
    assert model.lake_nodes and model.lake[4,4]
    assert model.lake_id[4,4]>=0
    np.testing.assert_array_equal(model.elev,z)
    graph=build_hydrology_graph(model)
    node=graph['lakes'][0]
    assert node['depression_basin_id']==graph['depressions'][0]['id']
    assert model.conditioning_diagnostics['breached_depressions']==0


def saved(tmp_path):
    g,cfg,z,land=hollow()
    model=Hydrology(g,cfg,z,land,np.full(z.shape,1600.),np.full(z.shape,10.)).run()
    fields={'elevation':z.astype('f4'),'land':land,**model.export_fields()}
    graph=build_hydrology_graph(model)
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(graph))
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    return fields,graph


def test_saved_policy_checks_archive_footprints_and_keeps_its_scope(tmp_path):
    fields,graph=saved(tmp_path)
    result=saved_check(tmp_path,fields)
    assert result.status=='pass'
    assert result.evidence['preserved_basins']==1
    assert 'not finite-volume' in result.evidence['scope']


@pytest.mark.parametrize('corruption',['marker','missing_marker','missing_field','mode','kind','hint','count','id','area','pit','potential'])
def test_saved_policy_rejects_missing_stale_or_virtual_repair_claims(tmp_path,corruption):
    fields,graph=saved(tmp_path)
    if corruption=='marker':fields['hydrology_conditioning_schema']=np.array(999)
    if corruption=='missing_marker':del fields['hydrology_conditioning_schema']
    if corruption=='missing_field':del fields['depression_id']
    if corruption=='mode':graph['conditioning']['mode']='repair_proposals'
    if corruption=='kind':graph['depressions'][0]['conditioning']='breach'
    if corruption=='hint':graph['depressions'][0]['repair_proposal']='unknown'
    if corruption=='count':graph['depressions'][0]['cell_count']+=1
    if corruption=='id':graph['depressions'][0]['id']+=1
    if corruption=='area':graph['depressions'][0]['area_km2']+=1.
    if corruption=='pit':graph['depressions'][0]['pit']['cell']=0
    if corruption=='potential':fields['hydrology_routing_elevation_m']=fields['hydrology_routing_elevation_m'].copy();fields['hydrology_routing_elevation_m'][4,4]=120.
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(graph))
    assert saved_check(tmp_path,fields).status=='error'


@pytest.mark.parametrize('marker',[None,1])
def test_legacy_policy_is_readable_without_a_new_claim(tmp_path,marker):
    fields,graph=saved(tmp_path)
    graph['conditioning'].pop('model_version')
    if marker is None:fields.pop('hydrology_conditioning_schema')
    else:fields['hydrology_conditioning_schema']=np.array(1,np.int16)
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(graph))
    assert saved_check(tmp_path,fields).status=='warning'


def test_partial_policy_fields_cannot_masquerade_as_legacy():
    from tests.test_scientific_validation import _valid_legacy_fields
    fields=_valid_legacy_fields();fields['hydrology_conditioning_schema']=np.array(2,np.int16)
    assert not validate_archive_fields(fields)['passed']


def test_empty_claim_cannot_hide_an_existing_physical_depression(tmp_path):
    fields,graph=saved(tmp_path)
    fields['depression_id']=np.full(fields['land'].shape,-1,np.int32)
    graph['depressions']=[]
    graph['conditioning'].update(depression_count=0,preserved_basins=0,
        repair_candidates={'fill':0,'breach':0,'preserve':0})
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(graph))
    result=saved_check(tmp_path,fields)
    assert result.status=='error' and 'saved ground' in result.message


def test_a_dry_worlds_terminal_lake_may_stand_above_the_filled_potential(tmp_path):
    """No ocean: the filled potential is seeded at the lowest cell, so the lake
    there -- the terminal reservoir no spill bounds -- stands above it. Every
    "No oceans: a dry world" build that held one failed publication with
    "Settled routing differs from the saved water surface"."""
    g,cfg,z,_=hollow()
    land=np.ones(z.shape,bool);z=np.full(z.shape,200.);z[4,4]=120.;z[4,5]=150.
    model=Hydrology(g,cfg,z,land,np.full(z.shape,1600.),np.full(z.shape,10.)).run()
    fields={'elevation':z.astype('f4'),'land':land,**model.export_fields()}
    routing=fields['hydrology_routing_elevation_m'];filled=fields['hydrology_filled_elevation_m']
    assert int(fields['lake_routing_schema'])==2 and fields['lake_id'][4,4]>=0
    assert (routing>filled+1.).any()
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(build_hydrology_graph(model)))
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    assert saved_check(tmp_path,fields).status=='pass'
    # Any other water above its potential is still refused.
    assert fields['lake_id'][4,5]>=0
    fields['lake_id']=fields['lake_id'].copy();fields['lake_id'][4,5]=fields['lake_id'][4,4]+7
    assert saved_check(tmp_path,fields).status=='error'


@pytest.mark.parametrize('kind',['ocean','monotone'])
def test_true_empty_inventory_is_valid(tmp_path,kind):
    g,cfg,z,land=hollow()
    z=np.full(z.shape,-500.) if kind=='ocean' else np.tile(np.arange(g.h)[:,None]*100.,(1,g.w))
    land=np.zeros(z.shape,bool) if kind=='ocean' else z>0
    model=Hydrology(g,cfg,z,land,np.full(z.shape,1600.),np.full(z.shape,10.)).run()
    fields={'elevation':z.astype('f4'),'land':land,**model.export_fields()}
    assert not model.depression_basins
    (tmp_path/'hydrology_graph.json').write_text(json.dumps(build_hydrology_graph(model)))
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    assert saved_check(tmp_path,fields).status=='pass'
