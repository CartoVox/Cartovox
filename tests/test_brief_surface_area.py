"""Surface sizing uses the configured sphere and the engine's existing footprints."""
import copy
import math

import numpy as np
import pytest

from studio_routes.create import post_brief_sizing
from world.brief import read_thesis, vocabulary
from world.brief_sizing import resolve
from world.region_briefs import region_mask
from world.sphere import Grid
from world.thesis_places import PLACEMENT_WORDS, read_places

ANCHORS=[dict(name='Ember',lat=25,lon=179),dict(name='Frost',lat=60,lon=-179)]


def request(shape='circle',lat=25,area=500000,**options):
    return dict(region=dict(shape=shape,lat=lat,lon=179),mode='area',area=area,**options)


def independent_area(shape,sizes,latitude,radius):
    if shape=='circle':
        angle=np.linspace(0,sizes['radius_km']/radius,10001)
        return 2*math.pi*radius**2*np.trapezoid(np.sin(angle),angle)
    south,north=np.radians([latitude-sizes['lat_span_deg']/2,latitude+sizes['lat_span_deg']/2])
    return radius**2*math.radians(sizes['lon_span_deg'])*(math.sin(north)-math.sin(south))


@pytest.mark.parametrize('shape',['circle','rect'])
@pytest.mark.parametrize('latitude',[-60,0,60])
@pytest.mark.parametrize('radius',[6100,9000])
def test_exact_surface_area_and_rectangle_physical_ratio(shape,latitude,radius):
    result=resolve(request(shape,latitude,aspect_ratio=2),radius)
    assert independent_area(shape,result['sizes'],latitude,radius)==pytest.approx(500000,rel=1e-8)
    assert result['surface_area_km2']==pytest.approx(500000)
    assert result['planet_share_percent']==pytest.approx(100*500000/(4*math.pi*radius**2))
    if shape=='rect':
        assert result['sizes']['lon_span_deg']*math.cos(math.radians(latitude))/result['sizes']['lat_span_deg']==pytest.approx(2)


@pytest.mark.parametrize('shape',['circle','rect'])
@pytest.mark.parametrize('unit,value,target',[
    ('km²',500000,500000),('mi²',200000,200000*1.609344**2),
    ('ha',50000000,500000),('m²',500000000000,500000),
    ('planet_percent',.2,4*math.pi*7000**2*.002),
])
def test_units_and_percent_share_use_real_generation_composition_without_writes(shape,unit,value,target):
    body=dict(sizing=request(shape,area=value,area_unit=unit),overrides={'radius_km':7000})
    before=copy.deepcopy(body)
    answer=post_brief_sizing(body)
    assert answer.status==200 and body==before
    assert answer.body['planet_radius_km']==7000
    assert answer.body['surface_area_km2']==pytest.approx(target)


@pytest.mark.parametrize('radius,reach',[(6100,10),(6100,2500),(100,math.pi*100),(1000000,10)])
def test_circle_endpoints_and_full_small_sphere_are_supported(radius,reach):
    area=4*math.pi*radius**2*math.sin(reach/(2*radius))**2
    result=resolve(request(area=area),radius)
    assert result['sizes']['radius_km']==pytest.approx(reach,rel=1e-12)


@pytest.mark.parametrize('latitude,height,width',[(0,.1,.1),(60,10,20),(45,90,180)])
def test_rectangle_native_boundaries_are_supported(latitude,height,width):
    ratio=width*math.cos(math.radians(latitude))/height
    target=independent_area('rect',{'lat_span_deg':height,'lon_span_deg':width},latitude,6100)
    result=resolve(request('rect',latitude,area=target,aspect_ratio=ratio),6100)
    assert result['sizes']==pytest.approx({'lat_span_deg':height,'lon_span_deg':width},rel=1e-12)


@pytest.mark.parametrize('shape',['circle','rect'])
@pytest.mark.parametrize('latitude',[-60,25])
def test_existing_engine_masks_cover_the_requested_surface_across_the_date_line(shape,latitude):
    grid=Grid(1440,720,6100)
    result=resolve(request(shape,latitude,aspect_ratio=2),6100)
    mask=region_mask(grid,dict(shape=shape,lat=latitude,lon=179,**result['sizes']))
    assert mask[:,:5].any() and mask[:,-5:].any()
    assert np.asarray(grid.cell_area_km2)[mask].sum()==pytest.approx(500000,rel=.035)


@pytest.mark.parametrize('sizing,radius',[
    *[(request(area=value),6100) for value in [True,'500000',0,-1,float('nan'),float('inf'),10**1000,1e-10,1e12]],
    (request(area_unit='km'),6100),(request(area=101,area_unit='planet_percent'),6100),
    (request(area=100,area_unit='planet_percent'),6100),
    (request('rect',90),6100),(request('rect',89,area=500000),6100),
    (request('rect',aspect_ratio=0),6100),(request('rect',aspect_ratio=.049),6100),
    (request('rect',aspect_ratio=21),6100),(request('rect',aspect_ratio=True),6100),
    (request('rect',aspect_ratio='2'),6100),(request('rect',area=100,area_unit='planet_percent'),6100),
    (request(area=1),1),
])
def test_invalid_or_impossible_surface_requests_fail_without_clamping(sizing,radius):
    answer=post_brief_sizing(dict(sizing=sizing,overrides={'radius_km':radius}))
    assert answer.status==400 and answer.body['error']


# A sample: tests/test_create_placement.py reads every placement word.
@pytest.mark.parametrize('words',PLACEMENT_WORDS[::6])
@pytest.mark.parametrize('template,shape',[
    ('{feature} at 25 N, 60 W with area 500000 km²','circle'),
    ('{feature} at Ember with area 0.2% of planet','circle'),
    ('{feature} 25% of the way from Ember to Frost with rectangular area 500000 km² at ratio 2:1','rect'),
])
def test_every_published_surface_area_example_proposes_the_existing_geometry(words,template,shape):
    phrase=template.format(feature=words[0])
    assert any(phrase in row['phrases'] for row in vocabulary()['places'])
    result=read_thesis(phrase,placement_anchors=ANCHORS)
    assert result['cues']==[] and not result['places']['leftovers']
    region=result['places']['proposals'][0]['region']
    target=4*math.pi*6100**2*.002 if '% of planet' in phrase else 500000
    assert region['shape']==shape
    assert independent_area(shape,region,region['lat'],6100)==pytest.approx(target,rel=1e-8)


@pytest.mark.parametrize('suffix',[
    'with area 200000 square miles','with area 50000000 hectares',
    'with area 0.2 percent of the planet','with rectangular area 500000 km² at ratio 0.5:1',
    'with rectangle area 500000 km²',
])
@pytest.mark.parametrize('location',['at 25 N, 60 W','near Ember'])
def test_familiar_area_units_decimal_ratios_and_separate_global_settings(suffix,location):
    result=read_thesis(f'hills {location} {suffix}; planet radius 9000 km',placement_anchors=ANCHORS)
    assert len(result['places']['proposals'])==1 and not result['places']['leftovers']
    assert [cue['value'] for cue in result['cues']]==[{'radius_km':9000}]


@pytest.mark.parametrize('suffix',[
    'with area 500000 bananas','with area 0.2%','with area 0.2% of land',
    'with area -500000 km²','with area 100% of planet','with area maybe 500000 km²',
    'with rectangular area 500000 km² at ratio 0:1',
    'with rectangular area 500000 km² at ratio 2:0',
    'with rectangular area 500000 km² at ratio 21:1',
    'with area 500000 km² at ratio 2:1',
])
@pytest.mark.parametrize('location',['at 25 N, 60 W','near Ember'])
def test_invalid_local_area_words_stay_visible_without_default_or_global_fallback(suffix,location):
    result=read_thesis(f'hills {location} {suffix}',placement_anchors=ANCHORS)
    assert not result['places']['proposals'] and result['places']['leftovers']
    assert result['cues']==[]


def test_relative_surface_area_identity_remains_stable_after_anchor_and_planet_changes():
    phrase='hills at Ember with rectangular area 500000 km² at ratio 2:1'
    first=read_places(phrase,anchors=ANCHORS)['proposals'][0]['region']
    second=read_places(phrase,anchors=[dict(ANCHORS[0],lat=60)],radius_km=9000)['proposals'][0]['region']
    assert first['id']==second['id'] and first['lon_span_deg']!=second['lon_span_deg']


@pytest.mark.parametrize(("size", "dimension"), [
    ("with area 500000 km²", "radius_km"),
    ("with rectangular area 500000 km² at ratio 2:1", "lon_span_deg"),
    ("size 500 km by 1000 km", "lon_span_deg"),
])
def test_explicit_area_identity_follows_the_written_size_across_planet_changes(size, dimension):
    phrase = f"hills at 25 N, 60 W {size}"
    first = read_places(phrase, radius_km=6100)["proposals"][0]["region"]
    second = read_places(phrase, radius_km=7000)["proposals"][0]["region"]
    assert first["id"] == second["id"]
    assert first[dimension] != second[dimension]
