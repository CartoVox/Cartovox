"""Tester map workflows share saved evidence and leave simulation bytes intact."""
import io
import json
from dataclasses import replace
import numpy as np
from PIL import Image
import pytest
from professionalization_world import build_professionalization_world
from world.manifest import atomic_write_json


@pytest.fixture
def world(tmp_path,monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path))
    folder=build_professionalization_world(tmp_path/'worlds')
    with np.load(folder/'world_data.npz',allow_pickle=False) as saved:fields={name:saved[name] for name in saved.files}
    shape=fields['land'].shape
    fields.update(plate_id=np.broadcast_to(np.arange(shape[1])[None,:]//(shape[1]//2),shape).copy(),
                  plate_velocity_east=np.full(shape,.01),plate_velocity_north=np.zeros(shape),boundary_type=np.zeros(shape,dtype=np.int8))
    np.savez_compressed(folder/'world_data.npz',**fields)
    atomic_write_json(str(folder/'tectonic_provenance.json'),{'plates':[dict(id=0,area_mkm2=123.5,
        oceanic_crust_reference_age_myr=65,angular_speed_deg_per_myr=.4,
        euler_pole={'latitude_deg':22,'longitude_deg':-35})]})
    return folder


def test_gradient_changes_picture_and_not_saved_values(world):
    from world.dynamic_maps import render_dynamic_map
    from world.dynamic_map_controls import dynamic_map_spec
    original=(world/'world_data.npz').read_bytes()
    first=render_dynamic_map(str(world),'temperature')
    second=render_dynamic_map(str(world),'temperature',palette='magma')
    assert first!=second
    assert Image.open(io.BytesIO(first)).size==Image.open(io.BytesIO(second)).size
    assert (world/'world_data.npz').read_bytes()==original
    choices=next(row for row in dynamic_map_spec(str(world),'temperature')['parameters'] if row['key']=='palette')
    assert any(row['key']=='cividis' and len(row['gradient'])==9 for row in choices['options'])
    with pytest.raises(ValueError):render_dynamic_map(str(world),'temperature',palette='invented')


def test_uv_and_vegetation_hover_match_the_painted_native_cell(world):
    from world.hover_reading import read_point
    from world.uv_exposure import uv_saved_world
    from world.vegetation_types import classify_saved_world,class_row
    for variant,name in [('open','uv_index_open'),('canopy','uv_index_canopy')]:
        value=read_point(str(world),0,-50,layer='uv_exposure',parameters={'variant':variant})
        row,col=value['cell']['row'],value['cell']['col']
        assert value['layer_reading']['value']==pytest.approx(float(uv_saved_world(str(world))[name][row,col]))
        assert 'UV' in value['layer_reading']['line'] or 'canopy' in value['layer_reading']['line']
    value=read_point(str(world),0,-50,layer='vegetation_types')
    row,col=value['cell']['row'],value['cell']['col']
    category=class_row(classify_saved_world(str(world))[row,col])
    assert value['layer_reading']['line']==category[1]


def test_plate_land_fill_coast_and_saved_rotation_reading(world):
    from world.dynamic_maps import render_dynamic_map
    from world.hover_reading import read_point
    first=render_dynamic_map(str(world),'tectonics',land_fill='0')
    second=render_dynamic_map(str(world),'tectonics',land_fill='100')
    assert first!=second
    result=read_point(str(world),0,-80,layer='tectonics')['layer_reading']
    assert result['id']==0 and '123.5' in result['line'] and '65 Myr' in result['line']
    assert '0.4 °/Myr' in result['line'] and '6.1 cm/yr' in result['line']
    assert 'Euler pole 22°, -35°' in result['line']
    with pytest.raises(ValueError):render_dynamic_map(str(world),'tectonics',land_fill='101')


def test_islets_group_only_near_matching_terrain_and_keep_held_regions():
    from world.physiography import _group_small_islands
    from world.sphere import Grid
    grid=Grid(360,180,6371);labels=np.full((180,360),-1,dtype=int)
    labels[85:95,20:30]=0;labels[90,31]=1;labels[90,33]=2;labels[90,50]=3
    classes=np.zeros_like(labels);classes[labels==2]=1
    mass=labels.copy();areas={0:1e6,1:100,2:100,3:100}
    grouped,retained,count=_group_small_islands(grid,labels,classes,areas,mass,areas,1000)
    assert count==1 and grouped[90,31]==0 and grouped[90,33]==2 and grouped[90,50]==3
    assert retained[0]==1e6+100 and np.array_equal(grouped<0,labels<0)
    held,_,count=_group_small_islands(grid,labels,classes,areas,mass,areas,1000,frozenset({1}))
    assert held[90,31]==1 and count==0


def test_all_realm_subjects_include_realms_beyond_suggested_plate_limit():
    from test_atlas_variants import _tiny_plate_inputs
    from world.atlas_subjects import plan,rectangle,slot
    grid,cfg,elev,land,hyd,biome,canopy,civ,settle,names=_tiny_plate_inputs()
    settle.realm[land & (grid.lon2d_deg>0)]=7
    inputs=dict(grid=grid,cfg=replace(cfg,plate_max_regions=1),land=land,settlement=settle,names=names)
    plates=plan(inputs,{'region_plates':'realms'})
    assert {row['subject']['realm'] for row in plates}=={0,7}
    assert len({slot(row) for row in plates})==2
    assert rectangle([-20,20,170,-170])==[-20,20,170,190]
    a=plan(inputs,dict(region_plates='rectangle',region_bounds=[-10,10,20,40],region_title='My coast'))[0]
    b=plan(inputs,dict(region_plates='rectangle',region_bounds=[-10,10,30,50],region_title='My coast'))[0]
    assert slot(a)!=slot(b) and a['region']==[-10,10,20,40]


@pytest.mark.parametrize('bounds',[None,[0,0,10,20],[-91,2,3,4],[1,2,3,float('nan')],[1,2,3,3],['1',2,3,4]])
def test_invalid_atlas_rectangles_are_rejected(bounds):
    from world.atlas_subjects import rectangle
    with pytest.raises(ValueError):rectangle(bounds)


def test_actual_rectangle_and_realm_rendering_keeps_existing_plates_and_simulation(world,monkeypatch):
    from test_atlas_variants import _tiny_plate_inputs
    from world import deferred_atlas
    grid,cfg,elev,land,hyd,biome,canopy,civ,settle,names=_tiny_plate_inputs()
    settle.realm[land & (grid.lon2d_deg>0)]=7
    cfg=replace(cfg,plate_width_region=420,plate_width_world=420,plate_width_continent=420,out_dir=str(world),seed=991)
    summary=json.loads((world/'world_summary.json').read_text())
    inputs=dict(grid=grid,cfg=cfg,elevation=elev,land=land,hydrology=hyd,biome_id=biome,canopy=canopy,
        civilization=civ,settlement=settle,names=names,fantasy=None,tectonics=None,summary=summary)
    monkeypatch.setattr(deferred_atlas,'_saved_atlas_inputs',lambda *_:inputs)
    expected=(world/'world_data.npz').read_bytes()
    deferred_atlas.render_saved_atlas_variants(str(world),label_output='both',atlas_options=dict(
        include_world=False,include_continents=False,include_regions=True,region_plates='rectangle',
        region_bounds=[-30,30,-80,80],region_title='The chosen coast'))
    current=json.loads((world/'world_summary.json').read_text())
    custom=[row for row in current['atlas_plates'] if row.get('custom_bounds')]
    assert len(custom)==2
    for row in custom:
        with Image.open(world/row['path']) as picture:assert picture.width>=420
    inputs['summary']=current
    deferred_atlas.render_saved_atlas_variants(str(world),label_output='unlabelled',atlas_options=dict(
        include_world=False,include_continents=False,include_regions=True,region_plates='realms'))
    current=json.loads((world/'world_summary.json').read_text())
    assert {row['subject']['realm'] for row in current['atlas_plates'] if row.get('realm_subject')}=={0,7}
    assert all((world/row['path']).is_file() for row in custom)
    assert (world/'world_data.npz').read_bytes()==expected


def test_tectonic_scaled_route_prefers_fields_and_keeps_legacy_sheet_fallback(world,monkeypatch):
    from studio_routes.world_map_reads import get_scaled_map
    from studio_routes.parsers import BinaryResponse
    from world import sheet_density
    response=get_scaled_map(world.name,str(world),{'view':['tectonics'],'scale':['2'],'land_fill':['75']},{})
    assert isinstance(response,BinaryResponse) and response.status==200
    with Image.open(io.BytesIO(response.body)) as picture:
        assert picture.width==96 and picture.height==48
    with np.load(world/'world_data.npz',allow_pickle=False) as saved:
        fields={name:saved[name] for name in saved.files if name!='plate_id'}
    np.savez_compressed(world/'world_data.npz',**fields)
    calls=[]
    monkeypatch.setattr(sheet_density,'render_sheet',lambda *args:calls.append(args) or 'legacy.png')
    monkeypatch.setattr(sheet_density,'etag',lambda *args:'legacy-etag')
    response=get_scaled_map(world.name,str(world),{'view':['tectonics'],'scale':['1']},{})
    assert calls and response.path=='legacy.png'


def test_palette_key_and_hover_cache_follow_saved_evidence(world):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.map_key import describe
    from world.hover_reading import read_point
    spec=dynamic_map_spec(str(world),'temperature')
    key=describe(spec,'Temperature',parameters={'palette':'cividis'})
    option=next(option for row in spec['parameters'] if row['key']=='palette'
                for option in row['options'] if option['key']=='cividis')
    assert key['scale']['gradient']==option['gradient']
    assert 'Colour gradient: Cividis' in key['choices']
    before=read_point(str(world),0,-50,layer='temperature')['layer_reading']['value']
    with np.load(world/'world_data.npz',allow_pickle=False) as saved:
        fields={name:saved[name] for name in saved.files}
    fields['temp_annual']=fields['temp_annual']+7
    np.savez_compressed(world/'world_data.npz',**fields)
    after=read_point(str(world),0,-50,layer='temperature')['layer_reading']['value']
    assert after==pytest.approx(before+7)


def test_rectangle_job_validation_and_realm_title_refresh(world):
    from studio_routes.jobs import _atlas_options
    from world.deferred_atlas import _current_plate_titles
    from test_atlas_variants import _tiny_plate_inputs
    from world.atlas_subjects import plan,slot
    for bounds in ([0,0,10,20],[1,2,3,float('nan')]):
        options,error=_atlas_options({'atlas_options':{'region_plates':'rectangle','region_bounds':bounds}})
        assert options is None and error.status==400
    options,error=_atlas_options({'atlas_options':{'region_plates':'rectangle','region_bounds':[-10,10,170,-170]}})
    assert error is None and options['region_bounds']==[-10,10,170,-170]
    grid,cfg,elev,land,hyd,biome,canopy,civ,settle,names=_tiny_plate_inputs()
    inputs=dict(grid=grid,cfg=cfg,elevation=elev,land=land,hydrology=hyd,civilization=civ,
                fantasy=None,settlement=settle,names=names)
    realms=plan(inputs,{'region_plates':'realms','region_outline':False})
    names['realms']['C1']='New realm name'
    inputs['summary']={'atlas_plates':realms,'atlas_render':{'selection':{'region_plates':'rectangle',
        'region_bounds':[-10,10,20,40],'region_title':'My coast'}}}
    assert _current_plate_titles(inputs,str(world))[slot(realms[0])] == ('New realm name', 'realms:C1')


def test_full_region_builder_publishes_grouped_islands_and_consistent_areas():
    from world.physiography import build_physiography
    from world.sphere import Grid
    grid=Grid(360,180,6371)
    land=np.zeros((180,360),dtype=bool)
    land[85:95,20:30]=True;land[90,31]=True;land[90,50]=True
    result=build_physiography(grid,np.where(land,100.,-100.),land)
    labels=result['region_map']
    assert labels[90,31]==labels[85,25]  # The island joins the matching coast.
    assert labels[90,50]!=labels[90,31]  # The distant island keeps its region.
    assert result['regions'][labels[90,31]]['landmass_count']==2
    assert np.all(labels[~land]==-1)
    assert sum(item['cells'] for item in result['regions'])==int(land.sum())
    assert sum(item['area_km2'] for item in result['regions'])==pytest.approx(float(grid.cell_area_km2[land].sum()),abs=1)


def test_a_keys_histogram_counts_the_painted_area_in_each_step(world):
    from world.layer_reading import HISTOGRAM_BINS, histogram
    result = histogram(str(world), 'temperature')
    assert len(result['bins']) == HISTOGRAM_BINS
    assert result['minimum'] == -40.0 and result['maximum'] == 40.0
    assert sum(result['bins']) == pytest.approx(1.0, abs=1e-3)
    # The drainage key is logarithmic and land-only: its bars count land.
    drainage = histogram(str(world), 'drainage')
    assert drainage['log'] and sum(drainage['bins']) == pytest.approx(1.0, abs=1e-3)
    # A class map has no ramp to stand bars on.
    assert histogram(str(world), 'soils') is None
