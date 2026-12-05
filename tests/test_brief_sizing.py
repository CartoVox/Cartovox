"""Physical area dimensions use the generation sphere without changing records."""
import copy
import math
import re

import pytest

from studio_routes.create import post_brief_sizing
from world.brief import read_thesis, vocabulary
from world.brief_sizing import resolve
from world.thesis_places import PLACEMENT_WORDS


def circle(**changes):
    return dict(region=dict(shape='circle',lat=25,lon=179,radius_km=500),distance=300,**changes)


def test_calculation_is_read_only_and_uses_composed_planet_radius():
    body=dict(brief={'topology':{'archetype':'balanced'}},overrides={'radius_km':7000},
              sizing=dict(region=dict(shape='rect',lat=60,lon=179),height=400,width=800))
    before=copy.deepcopy(body)
    result=post_brief_sizing(body)
    assert body==before and result.status==200
    assert result.body['planet_radius_km']==7000
    assert result.body['sizes']==pytest.approx(dict(lat_span_deg=math.degrees(400/7000),
                                                   lon_span_deg=math.degrees(800/3500)))


@pytest.mark.parametrize('measure,distance,unit,expected',[
    ('radius',300,'km',300),('diameter',600,'km',300),
    ('diameter',600,'miles',482.8032),('radius',100000,'m',100),
])
def test_circle_radius_and_diameter_share_familiar_units(measure,distance,unit,expected):
    request=circle(measure=measure,unit=unit);request['distance']=distance
    assert resolve(request,6100)['sizes']==pytest.approx({'radius_km':expected})


@pytest.mark.parametrize('shape,sizes',[
    ('circle',{'radius_km':500}),('rect',{'lat_span_deg':6,'lon_span_deg':12}),
])
def test_scale_multiplies_native_dimensions_and_preserves_the_input(shape,sizes):
    request=dict(region=dict(shape=shape,lat=25,lon=179,text='ruins',enabled=False,**sizes),mode='scale',percent=150)
    before=copy.deepcopy(request)
    assert resolve(request,6100)['sizes']=={key:value*1.5 for key,value in sizes.items()}
    assert request==before


def test_rectangles_measure_width_on_the_centre_parallel_and_height_on_meridian():
    def sizes(lat,radius=6100):
        return resolve(dict(region=dict(shape='rect',lat=lat),height=400,width=800),radius)['sizes']
    equator=sizes(0);north=sizes(60);south=sizes(-60);large=sizes(0,12200)
    assert north==south
    assert north['lon_span_deg']==pytest.approx(equator['lon_span_deg']*2)
    assert north['lat_span_deg']==equator['lat_span_deg']
    assert large==pytest.approx({key:value/2 for key,value in equator.items()})


@pytest.mark.parametrize('sizing',[
    None,[],{},dict(region={'shape':'polygon'}),circle(mode='unknown'),
    circle(measure='circumference'),circle(unit='hours'),circle(percent=9,mode='scale'),
    circle(percent=1001,mode='scale'),
    *[dict(circle(),distance=value) for value in (True,'300',0,-1,9,2501,float('nan'),float('inf'),10**1000)],
    dict(region=dict(shape='rect',lat=90),height=400,width=800),
    dict(region=dict(shape='rect',lat=89),height=400,width=800),
    dict(region=dict(shape='rect',lat=91),height=400,width=800),
    dict(region=dict(shape='rect',lat=0),height=1,width=800),
    dict(region=dict(shape='rect',lat=0),height=400,width=100000),
    dict(region=dict(shape='rect',lat=89,lat_span_deg=4,lon_span_deg=4),mode='scale',percent=100),
])
def test_invalid_sizes_are_visible_errors_instead_of_silent_clamping(sizing):
    result=post_brief_sizing({'sizing':sizing})
    assert result.status==400 and result.body['error']


# A sample: tests/test_create_placement.py reads every placement word.
@pytest.mark.parametrize('words',PLACEMENT_WORDS[::6])
@pytest.mark.parametrize('suffix,shape',[
    ('with diameter 600 miles','circle'),('with size 400 km by 800 km','rect'),
])
def test_all_published_size_examples_are_reviewed_local_areas(words,suffix,shape):
    phrase=f'{words[0]} at 25 N, 60 W {suffix}'
    assert any(phrase in row['phrases'] for row in vocabulary()['places'])
    result=read_thesis(phrase)
    assert not result['cues'] and not result['places']['leftovers']
    region=result['places']['proposals'][0]['region']
    assert (region['lat'],region['lon'],region['shape'])==(25,-60,shape)
    if shape=='circle': assert region['radius_km']==pytest.approx(482.8032)
    else:
        expected=resolve(dict(region=dict(shape='rect',lat=25),height=400,width=800),6100)['sizes']
        assert {key:region[key] for key in expected}==pytest.approx(expected)


def test_shared_and_mixed_units_use_actual_advanced_planet_and_keep_separate_global_cues():
    for suffix,height,width in [('400 by 800 km',400,800),('400 miles by 800 km',643.7376,800)]:
        result=read_thesis(f'hills at latitude -25 longitude 179 with size {suffix}; planet radius 9000 km',
                           settings={'radius_km':7000})
        assert [cue['value'] for cue in result['cues']]==[{'radius_km':9000}]
        expected=resolve(dict(region=dict(shape='rect',lat=-25),height=height,width=width),7000)['sizes']
        region=result['places']['proposals'][0]['region']
        assert {key:region[key] for key in expected}==pytest.approx(expected)


def test_equivalent_diameter_keeps_existing_circle_identity_and_default_radius():
    def area(suffix): return read_thesis('hills at 25 N, 60 W'+suffix)['places']['proposals'][0]['region']
    assert area(' with diameter 1000 km')==area(' with radius 500 km')
    assert area('')['radius_km']==1000


@pytest.mark.parametrize('words',[
    'hills at 25 N, 60 W with diameter 600 bananas',
    'hills at 25 N, 60 W with diameter 6000 km',
    'hills at 25 N, 60 W with size 400 km by 800 bananas',
    'hills at 25 N, 60 W with size 400 by 800',
    'hills at 25 N, 60 W with size -400 by 800 km',
    'hills at 89 N, 60 W with size 400 by 800 km',
    'maybe hills at 25 N, 60 W with size 400 by 800 km',
    'no hills at 25 N, 60 W with diameter 600 km',
])
def test_unsupported_or_uncertain_sizes_are_held_without_default_or_planet_fallback(words):
    result=read_thesis(words)
    assert not result['places']['proposals'] and result['places']['leftovers']
    assert not result['cues']


@pytest.mark.parametrize('written,expected', [('1,000', 1000), ('1 000', 1000), ('1 000', 1000),
                                              ('12,500.5', 12500.5), ('2500', 2500), ('.5', .5), ('-40', -40)])
def test_one_number_pattern_reads_grouped_thousands_everywhere(written, expected):
    from world.brief_units import NUMBER, value
    assert re.fullmatch(NUMBER, written) and value(written) == expected
    if 20 <= expected <= 5000:
        region = read_thesis(f'hills at 25 N, 60 W with diameter {written} km')['places']['proposals'][0]['region']
        assert region['radius_km'] == pytest.approx(expected / 2)


@pytest.mark.parametrize('written,ambiguous', [('1.000', True), ('25.125', True), ('0.125', False),
                                               ('1.5', False), ('1000.000', False), ('1,000', False)])
def test_a_dot_before_exactly_three_digits_is_ambiguous(written, ambiguous):
    from world.brief_units import ambiguous as is_ambiguous
    assert is_ambiguous(written) is ambiguous
