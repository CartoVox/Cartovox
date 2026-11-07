"""Explicit area choices use the same region models in every consumer."""
import copy

import numpy as np
import pytest

from studio_routes.create import get_briefs, post_described_region_reading
from world.brief import normalize_brief, read_thesis
from world.region_briefs import (normalise_region, read_description, read_region,
    terrain_operations, climate_masks, woodland_field, wetland_field,
    sealed_mask, ground_regions, paint_fantasy, delta_requests, describe_regions)
from world.region_effects import OPTIONS, catalog, normalise
from world.sphere import Grid

AREA=dict(id='edit_effects',name='Ember',shape='circle',lat=0,lon=0,radius_km=1400,text='hills')
CHOICES=[(field,key) for field,(_label,choices) in OPTIONS.items() for key in ['none',*(key for key,_label in choices)]]


@pytest.mark.parametrize('text',['','hills','forest bog','volcanic rainforest','strait east to west',
    'keep this ground with a soft edge','white sand desert','a walled city','ruined shrine'])
def test_absent_effect_choices_preserve_the_original_reading_and_records(text):
    area=dict(AREA,text=text)
    assert read_region(area)==read_description(text)
    assert 'effects' not in normalise_region(area)
    assert normalise_region(dict(area,effects={}))==normalise_region(area)


@pytest.mark.parametrize('field,value',CHOICES)
def test_each_catalog_choice_overrides_only_its_effect(field,value):
    area=dict(AREA,text='volcanic rainforest forest bog walled city white sand delta',effects={field:value})
    before=copy.deepcopy(area)
    base=read_description(area['text']);result=read_region(area)
    expected=(value=='on') if field=='delta' else '' if value=='none' else value
    assert result[field]==expected
    assert all(result[key]==base[key] for key in OPTIONS if key!=field)
    assert result['text']==area['text'] and result['kind']==base['kind']
    assert result['effect_overrides']=={field:value}
    assert area==before
    assert normalise_region(area)['effects']=={field:value}


@pytest.mark.parametrize('bad',[None,[],True,5,'wet',{'climate':False},{'unknown':'wet'},
    {'climate':'wrong'},{'terrain':'follow'},{'surface':None},{'delta':True}])
def test_invalid_imported_effect_choices_fall_back_to_description(bad):
    assert normalise(bad)=={}
    assert normalise_region(dict(AREA,effects=bad))==normalise_region(AREA)


def test_catalog_is_additive_to_starters_and_every_choice_is_validated():
    assert get_briefs().body['area_effects']==catalog()
    assert get_briefs().body['briefs']
    for item in catalog():
        assert item['choices'][0]['value']==''
        for choice in item['choices']:
            expected={item['field']:choice['value']} if choice['value'] else {}
            assert normalise({item['field']:choice['value']})==expected


def test_off_is_local_to_one_request_and_other_areas_still_take_effect():
    grid=Grid(72,36,6371)
    area=dict(AREA,text='volcanic rainforest forest bog walled city white sand delta',
              effects={field:'none' for field in OPTIONS})
    assert terrain_operations([area])==[]
    assert climate_masks(grid,[area])==([],[])
    assert woodland_field(grid,[area]) is None and wetland_field(grid,[area]) is None
    assert sealed_mask(grid,[area]) is None
    assert list(ground_regions([area]))==[] and delta_requests(grid,[area])==[]
    colors=np.zeros((grid.h,grid.w),dtype=np.int32)
    assert paint_fantasy(grid,colors,[area])['cells']==0
    other=dict(AREA,id='other',text='forest bog')
    np.testing.assert_array_equal(woodland_field(grid,[other,area]),woodland_field(grid,[other]))
    np.testing.assert_array_equal(wetland_field(grid,[other,area]),wetland_field(grid,[other]))
    # Turning requests off preserves the named canonical place and prose.
    entry=describe_regions(grid,[area])[0]
    assert entry['name']==area['name'] and entry['custom_lore']==area['text']
    assert 'fantasy_key' not in entry
    assert 'standing higher' not in entry['region_brief']['reading']


def test_delta_override_reading_does_not_promise_a_suppressed_river_delta():
    area=dict(AREA,text='delta',effects={'delta':'none'})
    response=post_described_region_reading({'text':area['text'],'region':area})
    assert response.status==200 and response.body['delta'] is False
    assert 'a delta built out' not in response.body['reading']
    assert 'River delta request: No request from this area' in response.body['reading']
    assert 'Ground shape from description: Lowland' in response.body['reading']


def test_explicit_choices_drive_the_actual_masks_brushes_and_reading_endpoint():
    grid=Grid(72,36,6371)
    area=dict(AREA,text='old ruins',effects={'terrain':'hills','climate':'wet','vegetation':'forest',
        'wetland':'marsh','hydrology':'sealed','surface':'basalt','fantasy':'firelands','delta':'on'},
        terrain_strength=.4,terrain_amount_m=700)
    before=copy.deepcopy(area)
    # Since 8e6e37f0d strength scales the height before a guide strength is
    # picked: 0.4 x 700 m is too low for even hills, so the stamped brush
    # carries it; at full strength the Hills choice is the plates' guide.
    assert terrain_operations([area])[0]['mode']=='stroke'
    assert terrain_operations([dict(area,terrain_strength=1)])[0]['mode']=='mountain_guide'
    assert terrain_operations([area],mountain_guide=False)[0]['delta_m']==700
    assert climate_masks(grid,[area])[1]==['wet']
    assert woodland_field(grid,[area]).max()==2
    assert wetland_field(grid,[area]).max()>0 and sealed_mask(grid,[area]).any()
    assert next(ground_regions([area]))[1]=='basalt' and delta_requests(grid,[area])
    colors=np.zeros((grid.h,grid.w),dtype=np.int32)
    assert paint_fantasy(grid,colors,[area],land=np.ones_like(colors,dtype=bool))['cells']>0
    response=post_described_region_reading({'text':area['text'],'region':area})
    assert response.status==200 and response.body['effect_overrides']==area['effects']
    assert response.body['terrain_operations']==terrain_operations([area])
    assert area==before
    from world.edit_influence import _region_readings
    assert next(_region_readings([area]))[1]['climate']=='wet'


def test_choices_survive_brief_recipe_and_materialisation_without_touching_other_fields(tmp_path):
    from world.thesis_places import materialise_places
    from world.override import get_world_overrides
    from world.world_recipe import normalise_recipe, RECIPE_KIND
    area=dict(AREA,enabled=False,effects={'climate':'wet','terrain':'none'},terrain_strength=.7)
    brief=normalize_brief({'region_briefs':[area]})
    expected=copy.deepcopy(brief)
    materialise_places(str(tmp_path),brief)
    saved=get_world_overrides(str(tmp_path))['region_briefs'][0]
    assert saved['effects']==area['effects'] and saved['enabled'] is False
    assert saved['terrain_strength']==.7 and brief==expected
    recipe=normalise_recipe({'kind':RECIPE_KIND,'seed':17,'preset':'balanced','brief':brief})['recipe']
    assert recipe['brief']['region_briefs']==brief['region_briefs']


@pytest.mark.parametrize('choice,words',[
    ('raise','mountains'),('lower','canyon'),('rough','caves'),('hills','hills'),
    ('lake','lake'),('deep_lake','deep lake'),('strait','strait'),
    ('lowland','lowland'),('protect','keep this ground'),
])
def test_each_explicit_ground_choice_replays_the_existing_brush_recipe(choice,words):
    controls=dict(terrain_strength=.4,terrain_amount_m=700,terrain_hardness=.2,
                  terrain_bearing_deg=75,protection_blend_km=100)
    explicit=dict(AREA,text='old ruins',effects={'terrain':choice},**controls)
    native=dict(AREA,text=words,**controls)
    assert terrain_operations([explicit])==terrain_operations([native])


def test_a_ground_choice_over_described_mountains_keeps_the_plates_out():
    lowered=dict(AREA,text='mountains',effects={'terrain':'lower'})
    assert [op['mode'] for op in terrain_operations([lowered])]==[
        op['mode'] for op in terrain_operations([dict(AREA,text='canyon')])]
    assert all(op['mode']!='mountain_guide' for op in terrain_operations([lowered]))


def test_candidate_preview_uses_effect_choices_and_off_preserves_untouched_ground():
    from dataclasses import replace
    from world.config import CONFIG
    from world.thesis_places import preview_places
    cfg=replace(CONFIG,width=48,height=24,seed=991,moisture_iterations=8,current_iterations=4)
    grid=Grid(cfg.width,cfg.height,cfg.radius_km)
    elevation=np.full((grid.h,grid.w),500.)
    explicit=dict(AREA,text='old ruins',effects={'terrain':'hills','climate':'desert','vegetation':'forest'})
    native=dict(AREA,text='hills desert forest')
    first=preview_places(cfg,grid,elevation,elevation>0,[explicit])
    second=preview_places(cfg,grid,elevation,elevation>0,[native])
    np.testing.assert_array_equal(first[0],second[0])
    np.testing.assert_array_equal(first[2][0],second[2][0])
    np.testing.assert_array_equal(first[2][1],second[2][1])
    off=dict(AREA,effects={'terrain':'none','climate':'none','vegetation':'none'})
    unchanged=preview_places(cfg,grid,elevation,elevation>0,[off])
    np.testing.assert_array_equal(unchanged[0],elevation)
    assert unchanged[2] is None


@pytest.mark.parametrize('text',['white sand desert','black volcanic sand desert','red desert','salt flats','stony desert'])
def test_material_areas_keep_local_scope_without_replacing_continent_zone_grammar(text):
    reading=read_thesis(text+' in the north; planet radius 7000 km')
    assert len(reading['places']['proposals'])==1
    assert [cue['value'] for cue in reading['cues']]==[{'radius_km':7000}]
    assert read_region(reading['places']['proposals'][0]['region'])['surface']
    legacy=read_thesis('a large desert in the center of the continent')
    assert not legacy['places']['proposals']
    assert legacy['cues'][0]['field'].startswith('climate_zones.')
