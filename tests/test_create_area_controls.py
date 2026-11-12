"""Placed-area tuning reuses real sculpt operations, storage and preview."""
import copy

import numpy as np
import pytest

from world.brief import normalize_brief
from world.override import apply_elevation_nudges, get_world_overrides
from world.region_briefs import (TERRAIN_CONTROLS, normalise_region, read_region,
    report, terrain_operations, wetland_field, woodland_field)
from world.sphere import Grid
from world.thesis_places import materialise_places


AREA=dict(id='edit_area_controls',shape='circle',lat=0,lon=0,radius_km=800,text='hills',name='Ember')


@pytest.mark.parametrize('field,bounds',TERRAIN_CONTROLS.items())
def test_optional_area_fields_are_finite_bounded_and_default_to_original_records(field,bounds):
    legacy=normalise_region(AREA)
    assert field not in legacy
    for bad in [None,'',float('nan'),float('inf'),True,'wrong',[]]:
        assert normalise_region(dict(AREA,**{field:bad}))==legacy
    for value,expected in [(-1e9,bounds[0]),(1e9,bounds[1])]:
        assert normalise_region(dict(AREA,**{field:value}))[field]==expected


@pytest.mark.parametrize('text',['mountains','drowned ruins','caves','hills','lake','deep lake','lowland','strait'])
def test_strength_scales_real_ground_changes_without_changing_default_recipe(text):
    # Mountains and hills are built by the plates since ec1ea55c; the stamped
    # brushes they fall back to (imports with their own heights, plate-less
    # cards) are what scale here.
    grid=Grid(180,90,6371)
    ground=np.full((90,180),1500.0)
    area=dict(AREA,text=text)
    brushes=lambda region: terrain_operations([region],mountain_guide=False)
    base_ops=brushes(area);saved=copy.deepcopy(base_ops)
    full=apply_elevation_nudges(grid,ground,base_ops)
    half=apply_elevation_nudges(grid,ground,brushes(dict(area,terrain_strength=.5)))
    assert np.max(np.abs(full-ground))>0
    assert np.allclose(half-ground,(full-ground)*.5)
    assert brushes(dict(area,terrain_strength=1))==saved
    assert brushes(dict(area,terrain_strength=0))==[]
    assert terrain_operations([dict(area,terrain_strength=0)])==[]


@pytest.mark.parametrize('text,sign',[('mountains',1),('hills',1),('caves',1),('lake',1),('deep lake',1),('drowned ruins',-1)])
def test_relief_amount_and_stroke_hardness_reach_the_existing_tools(text,sign):
    area=dict(AREA,text=text,terrain_amount_m=900,terrain_strength=.4,terrain_hardness=.2)
    if text in ('mountains','hills'):
        # The plates build these (ec1ea55c): the amount, scaled by the
        # strength, picks the guide's nearest strength. 900 m at 40% is too
        # low for even hills, so the stamped brush below carries it.
        assert terrain_operations([area])[0]['mode']!='mountain_guide'
        assert terrain_operations([dict(area,terrain_strength=1)])[0]['strokes'][0]['strength']=='hills'
        assert terrain_operations([dict(area,terrain_amount_m=4000,terrain_strength=.65)])[0]['strokes'][0]['strength']=='mountains'
        assert terrain_operations([dict(area,terrain_amount_m=4000,terrain_strength=1)])[0]['strokes'][0]['strength']=='high'
    operation=terrain_operations([area],mountain_guide=False)[0]
    assert operation['delta_m']==sign*(900 if operation['mode']=='stroke' else 360)
    if operation['mode']=='stroke':
        assert operation['hardness']==.2 and operation['strength']==.4


def test_channel_bearing_overrides_words_only_for_circular_channels():
    area=dict(AREA,text='strait north to south',terrain_bearing_deg=90)
    operation=terrain_operations([area])[0]
    assert operation['path'][0]['lon'] < operation['path'][-1]['lon']
    assert abs(operation['path'][0]['lat'])<1e-6
    assert read_region(area)['bearing_deg']==90
    rectangle=dict(area,shape='rect',lat_span_deg=20,lon_span_deg=4)
    operation=terrain_operations([rectangle])[0]
    assert operation['path'][0]['lat'] < operation['path'][-1]['lat']
    assert '90°' in report([area])['regions'][0]['reading']


def test_protection_keeps_its_own_strength_and_supports_explicit_hard_edge():
    area=dict(AREA,text='keep this ground with a 100 km soft edge',terrain_strength=0)
    soft=terrain_operations([area])
    assert soft and all(op['mode']=='protect' and op['blend_km']==100 for op in soft)
    hard=terrain_operations([dict(area,protection_blend_km=0)])
    assert hard and all(op['blend_km']==0 for op in hard)
    assert all(op['blend_km']==200 for op in terrain_operations([dict(area,protection_blend_km=200)]))


def test_zero_ground_strength_keeps_climate_vegetation_and_landmark_requests():
    from world.region_briefs import climate_masks, describe_regions
    grid=Grid(180,90,6371)
    area=dict(AREA,text='burning volcanic rainforest with forest',terrain_strength=0)
    assert not terrain_operations([area])
    assert climate_masks(grid,[area])[1]==['wet']
    assert woodland_field(grid,[area]) is not None
    assert describe_regions(grid,[area])[0]['fantasy_key']=='firelands'


def test_order_and_all_controls_survive_normalisation_materialisation_and_recipe(tmp_path):
    from world import world_recipe
    areas=[dict(AREA,text='forest bog',**{field:(low+high)/2 for field,(low,high) in TERRAIN_CONTROLS.items()}),
        dict(AREA,id='edit_area_second',text='grassland marsh')]
    brief=normalize_brief({'region_briefs':areas})
    before=copy.deepcopy(brief)
    materialise_places(str(tmp_path),brief)
    assert brief==before
    saved=get_world_overrides(str(tmp_path))['region_briefs']
    for field in TERRAIN_CONTROLS: assert saved[0][field]==areas[0][field]
    grid=Grid(180,90,6371)
    assert not np.array_equal(woodland_field(grid,areas),woodland_field(grid,areas[::-1]))
    assert not np.array_equal(wetland_field(grid,areas),wetland_field(grid,areas[::-1]))
    recipe=world_recipe.normalise_recipe({'kind':world_recipe.RECIPE_KIND,'seed':17,'preset':'balanced','brief':brief})['recipe']
    assert recipe['brief']['region_briefs']==brief['region_briefs']
