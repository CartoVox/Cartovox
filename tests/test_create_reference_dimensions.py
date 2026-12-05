"""Reference moves and sized prose compose with the same physical geometry."""
import copy
import math

import pytest

from studio_routes.create import post_brief_placement
from world.brief import read_thesis, vocabulary
from world.brief_placement import resolve
from world.brief_sizing import relocated_sizes, resolve as size_area
from world.thesis_places import PLACEMENT_WORDS, read_places

ANCHORS=[dict(name='Ember',lat=0,lon=179),dict(name='Frost',lat=60,lon=-179)]
RECT=dict(id='keep',shape='rect',lat=0,lon=179,lat_span_deg=4,lon_span_deg=8,
          text='rocky hills',enabled=False,terrain_strength=.4,effects={'climate':'wet'})


@pytest.mark.parametrize('old_lat,new_lat',[(0,60),(60,0),(-30,30),(25,25),(60,-60)])
def test_relocation_preserves_meridian_height_and_parallel_width(old_lat,new_lat):
    region=dict(RECT,lat=old_lat);before=copy.deepcopy(region)
    sizes=relocated_sizes(region,new_lat,7000)
    assert region==before
    assert sizes['lat_span_deg']==region['lat_span_deg']
    assert sizes['lon_span_deg']*math.cos(math.radians(new_lat))==pytest.approx(
        region['lon_span_deg']*math.cos(math.radians(old_lat)))


@pytest.mark.parametrize('mode,options',[
    ('at',{}),('offset',{'distance':400,'bearing':0}),
    ('between',{'target':dict(lat=0,lon=-179),'fraction':.25}),
])
def test_api_is_read_only_and_optional_preservation_extends_the_original_answer(mode,options):
    placement=dict(mode=mode,origin=dict(lat=60,lon=179),**options)
    original=resolve(placement,7000)
    body=dict(overrides={'radius_km':7000},placement=dict(placement,preserve_distances=True,region=RECT))
    before=copy.deepcopy(body)
    answer=post_brief_placement(body)
    assert answer.status==200 and body==before
    assert {key:answer.body[key] for key in original}==original
    assert answer.body['sizes']==relocated_sizes(RECT,answer.body['lat'],7000)
    assert resolve(dict(placement,preserve_distances=False,region=RECT),7000)==original


@pytest.mark.parametrize('region,target,flag',[
    (dict(RECT,shape='circle'),60,True),(None,60,True),(RECT,60,'true'),
    (RECT,60,1),(dict(RECT,lat=90),0,True),(RECT,90,True),
    (dict(RECT,lat_span_deg=20),85,True),(dict(RECT,lon_span_deg=100),60,True),
    (dict(RECT,lat_span_deg='4'),60,True),(dict(RECT,lon_span_deg=True),60,True),
])
def test_invalid_or_impossible_preservation_returns_an_error_without_partial_move(region,target,flag):
    body=dict(placement=dict(mode='at',origin=dict(lat=target,lon=179),region=region,preserve_distances=flag))
    before=copy.deepcopy(body)
    result=post_brief_placement(body)
    assert body==before and result.status==400 and result.body['error']


# A sample: tests/test_create_placement.py reads every placement word.
@pytest.mark.parametrize('words',PLACEMENT_WORDS[::6])
@pytest.mark.parametrize('template,shape',[
    ('{feature} at Ember with radius 200 miles','circle'),
    ('{feature} 300 miles east of Ember with diameter 600 km','circle'),
    ('{feature} 25% of the way from Ember to Frost with size 400 by 800 km','rect'),
])
def test_all_new_published_reference_examples_resolve_locally(words,template,shape):
    phrase=template.format(feature=words[0])
    assert any(phrase in row['phrases'] for row in vocabulary()['places'])
    result=read_thesis(phrase,placement_anchors=ANCHORS,settings={'radius_km':7000})
    assert result['cues']==[] and not result['places']['leftovers'],(phrase,result)
    region=result['places']['proposals'][0]['region']
    assert region['shape']==shape
    if ' at Ember ' in phrase:
        assert (region['lat'],region['lon'])==(0,179)
        assert region['radius_km']==pytest.approx(321.8688)
    elif shape=='circle': assert region['radius_km']==300
    else:
        expected=size_area(dict(region=dict(shape='rect',lat=region['lat']),height=400,width=800),7000)['sizes']
        assert {key:region[key] for key in expected}==pytest.approx(expected)


@pytest.mark.parametrize('clause',[
    'near Ember with radius 200 miles','between Ember and Frost with diameter 600 km',
    '500 km on bearing 75 degrees from Ember with size 400 miles by 800 km',
    'at "Ember and Frost" with size 400 by 800 km',
    'at "Ember with radius" with diameter 600 km',
])
def test_sizing_composes_with_existing_reference_forms_and_quoted_names(clause):
    anchors=[*ANCHORS,dict(name='Ember and Frost',lat=25,lon=10),dict(name='Ember with radius',lat=30,lon=20)]
    result=read_thesis('hills '+clause+'; planet radius 9000 km',placement_anchors=anchors)
    assert len(result['places']['proposals'])==1 and not result['places']['leftovers']
    assert [cue['value'] for cue in result['cues']]==[{'radius_km':9000}]


@pytest.mark.parametrize('clause',[
    'near Ember with radius 1 mile','near Ember with radius 200 bananas',
    'at Ember with diameter 6000 km','at Ember with size 400 by 800',
    'at Ember with size -400 by 800 km','at Missing with radius 300 km',
    'near Ember with radius 20.5 bananas','at Ember with size 20.5 by 40.5 bananas',
    '25% of the way from Ember to Frost with size 400 km by 800 bananas',
    'at Ember with size maybe 400 by 800 km','maybe hills at Ember with radius 200 km',
    'no hills near Ember with diameter 600 km',
])
def test_invalid_or_uncertain_sizes_own_their_words_without_global_or_default_fallback(clause):
    phrase=clause if clause.startswith(('maybe','no ')) else 'hills '+clause
    result=read_thesis(phrase,placement_anchors=ANCHORS)
    assert not result['places']['proposals'] and result['places']['leftovers']
    assert not result['cues']


@pytest.mark.parametrize('phrase,identity',[
    ('hills near Ember','edit_thesis_relative_a6203de2088e'),
    ('small forests 500 km east of Ember','edit_thesis_relative_42c69c1b1fd2'),
    ('hills 500 km on bearing 75 degrees from Ember','edit_thesis_relative_f43085ba48e7'),
    ('hills 25% of the way from Ember to Frost','edit_thesis_relative_b3a82f5f06df'),
    ('hills between Ember and Frost','edit_thesis_relative_6907baf2502f'),
])
def test_existing_reference_ids_remain_stable(phrase,identity):
    anchors=[ANCHORS[0],dict(name='Frost',lat=0,lon=-179)]
    assert read_places(phrase,anchors=anchors)['proposals'][0]['id']==identity


def test_exact_anchor_placement_works_on_small_planets_without_an_offset_distance():
    result=read_places('hills at Ember',anchors=ANCHORS,radius_km=100)
    assert not result['leftovers'] and result['proposals'][0]['region']['lon']==179


@pytest.mark.parametrize('suffix',['with size 400 by 800 km','with diameter 600 miles'])
def test_sized_request_identity_does_not_change_when_an_anchor_or_planet_changes(suffix):
    phrase='hills at Ember '+suffix
    before=read_places(phrase,anchors=ANCHORS)['proposals'][0]['region']
    after=read_places(phrase,anchors=[dict(ANCHORS[0],lat=30,lon=20)],radius_km=7000)['proposals'][0]['region']
    assert before['id']==after['id']
    assert (after['lat'],after['lon'])==(30,20)
    if before['shape']=='rect': assert before['lon_span_deg']!=after['lon_span_deg']
