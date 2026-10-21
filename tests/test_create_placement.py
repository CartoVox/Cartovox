"""Reference controls and prose use the same spherical geometry and native units."""
import copy
import math

import pytest

from studio_routes.create import post_brief_placement
from world.brief import read_thesis, vocabulary
from world.brief_placement import resolve
from world.thesis_places import PLACEMENT_WORDS, read_places

ANCHORS=[dict(name='Ember',lat=0,lon=179),dict(name='Frost',lat=0,lon=-179)]


def test_endpoint_uses_the_generation_composition_and_does_not_mutate_input():
    body=dict(brief={'topology':{'archetype':'balanced'}},overrides={'radius_km':7000},
              placement=dict(mode='offset',origin=dict(lat=0,lon=179),distance=500,unit='km',bearing=90))
    before=copy.deepcopy(body)
    result=post_brief_placement(body)
    assert result.status==200 and body==before
    assert result.body['radius_km']==7000
    assert result.body['lon']==pytest.approx(-176.907444,abs=1e-6)
    prose=read_places('hills 500 km east of Ember',anchors=ANCHORS,radius_km=7000)['proposals'][0]['region']
    assert (result.body['lat'],result.body['lon'])==(prose['lat'],prose['lon'])


@pytest.mark.parametrize('fraction,longitude',[(0,179),(.25,179.5),(.5,180),(.75,-179.5),(1,-179)])
def test_route_fractions_take_the_short_arc_across_the_date_line(fraction,longitude):
    result=resolve(dict(mode='between',origin=ANCHORS[0],target=ANCHORS[1],fraction=fraction),6100)
    assert result['lat']==0
    assert abs((result['lon']-longitude+180)%360-180)<1e-6


def test_at_mode_and_coincident_routes_preserve_the_reference():
    assert resolve(dict(mode='at',origin=ANCHORS[0]),6100)['lon']==179
    assert resolve(dict(mode='between',origin=ANCHORS[0],target=ANCHORS[0],fraction=.25),6100)['lon']==179


@pytest.mark.parametrize('placement',[
    {}, {'mode':'unknown','origin':ANCHORS[0]},
    {'origin':{'lat':float('nan'),'lon':0}}, {'origin':{'lat':91,'lon':0}},
    {'origin':{'lat':True,'lon':0}}, {'origin':{'lat':0,'lon':181}},
    {'origin':ANCHORS[0],'distance':float('inf')}, {'origin':ANCHORS[0],'distance':-1},
    {'origin':ANCHORS[0],'distance':13000}, {'origin':ANCHORS[0],'bearing':361},
    {'origin':ANCHORS[0],'distance':30000,'unit':'miles'},
    {'origin':ANCHORS[0],'unit':'hours'},
    {'mode':'between','origin':ANCHORS[0],'target':ANCHORS[1],'fraction':1.1},
    {'mode':'between','origin':dict(lat=0,lon=0),'target':dict(lat=0,lon=180)},
])
def test_invalid_requests_return_a_visible_400_without_writing_records(placement):
    assert post_brief_placement({'placement':placement}).status==400


def test_half_circumference_bound_and_polar_wrap_are_finite():
    with pytest.raises(ValueError): resolve(dict(origin=ANCHORS[0],distance=4000),1000)
    result=resolve(dict(origin=dict(lat=89,lon=179),distance=1000,bearing=0),6100)
    assert all(math.isfinite(result[key]) for key in ('lat','lon'))
    assert -90<=result['lat']<=90 and -180<=result['lon']<=180


@pytest.mark.parametrize('words,lat,lon,radius',[
    ('forests at 25 N, 60 W',25,-60,1000),
    ('forests at 25°N 60°W',25,-60,1000),
    ('forests at 25 south, 60 east',-25,60,1000),
    ('forests at latitude -25 longitude 60',-25,60,1000),
    ('hills at latitude 0, longitude 179 with radius 500 miles',0,179,804.672),
    ('small ruins at 0 N, 180 E',0,180,500),
])
def test_explicit_coordinates_and_radii_are_reviewed_local_areas(words,lat,lon,radius):
    result=read_thesis(words)
    assert result['cues']==[]
    assert not result['places']['leftovers']
    region=result['places']['proposals'][0]['region']
    assert (region['lat'],region['lon'],region['radius_km'])==pytest.approx((lat,lon,radius))


@pytest.mark.parametrize('words',[
    'forests at 95 N, 60 W','forests at 25 N, 185 W','forests at -25 S, 60 E',
    'maybe forests at 25 N, 60 W','no forests at 25 N, 60 W',
    'forests at 25 N, 60 W with radius 3000 km','forests at 25 N, 60 W with radius 1 mile',
    'forests at 25 N, 60 W with radius 500 bananas',
    'forests at latitude 25 longitude -60 with radius 500',
    'hills 101% of the way from Ember to Frost','hills 500 km on bearing 400 degrees from Ember',
    'possibly hills 25% of the way from Ember to Frost',
    'do not add hills 500 km on bearing 75 degrees from Ember',
])
def test_invalid_or_uncertain_prose_keeps_visible_leftovers_and_no_global_fallback(words):
    result=read_thesis(words,placement_anchors=ANCHORS)
    assert not result['places']['proposals'] and result['places']['leftovers']
    assert result['cues']==[]


def test_distance_units_bearings_and_route_wording_share_the_control_math():
    for words,placement in [
        ('hills 300 miles east of Ember',dict(mode='offset',distance=300,unit='miles',bearing=90)),
        ('hills 500 km on bearing 75 degrees from Ember',dict(mode='offset',distance=500,unit='km',bearing=75)),
        ('hills 25% of the way from Ember to Frost',dict(mode='between',target=ANCHORS[1],fraction=.25)),
    ]:
        expected=resolve(dict(origin=ANCHORS[0],**placement),6100)
        result=read_places(words,anchors=ANCHORS)['proposals'][0]['region']
        assert (result['lat'],result['lon'])==(expected['lat'],expected['lon'])


@pytest.mark.parametrize('words',PLACEMENT_WORDS)
def test_every_new_published_placement_example_reaches_a_real_local_feature(words):
    row=next(row for row in vocabulary()['places'] if row['phrases'][0].startswith(words[0]+' in '))
    for example in row['phrases'][:7]:
        result=read_thesis(example,placement_anchors=ANCHORS)
        assert len(result['places']['proposals'])==1,(example,result['places'])
        assert not result['cues'],(example,result['cues'])


def test_local_radius_does_not_hide_a_separate_explicit_planet_radius():
    result=read_thesis('forests at 25 N, 60 W with radius 500 miles; planet radius 7000 km')
    assert [cue['value'] for cue in result['cues']]==[{'radius_km':7000}]
    assert result['cues'][0]['keyword_preview'] is False
    assert read_thesis('tides off')['cues'][0]['keyword_preview'] is False
    assert read_thesis('axial tilt 97 degrees')['cues'][0]['keyword_preview'] is False
    descriptive=read_thesis('broken coasts')['cues']
    assert descriptive and all(cue.get('keyword_preview',True) for cue in descriptive)


def test_fractional_routes_on_small_planets_do_not_inherit_an_offset_distance():
    result=read_places('hills 25% of the way from Ember to Frost',anchors=ANCHORS,radius_km=100)
    assert not result['leftovers']
    assert result['proposals'][0]['region']['lon']==179.5
