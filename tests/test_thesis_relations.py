"""Named area/realm references become explicit, reviewable saved coordinates."""
import copy

import pytest

from studio_routes.create import post_brief_reading
from world.brief import normalize_brief
from world.thesis_places import MAX_PLACES, read_places
from world.thesis_places import PLACEMENT_WORDS
from world.thesis_relations import destination

ANCHORS = [dict(id='ember',name='Ember',lat=0,lon=179),dict(id='frost',name='Frost',lat=0,lon=-179)]


def test_relative_directions_use_great_circle_distance_and_wrap_the_date_line():
    radius = 7000
    result = read_places('small forests 500 km east of Ember', anchors=ANCHORS, radius_km=radius)
    region = result['proposals'][0]['region']
    assert region['lat']==pytest.approx(0) and region['lon']==pytest.approx(-176.907444,abs=1e-5)
    assert region['radius_km']==500
    assert region['lon']==pytest.approx(destination((0,179),90,500,radius)[1],abs=1e-5)
    assert 'fixed when applied' in result['proposals'][0]['reading']


def test_between_uses_the_short_geodesic_and_near_preserves_the_anchor():
    result = read_places('hills between Ember and Frost, forests near Ember', anchors=ANCHORS)
    assert len(result['proposals'])==2
    assert abs(result['proposals'][0]['region']['lon'])==pytest.approx(180)
    assert result['proposals'][1]['region']['lon']==179


@pytest.mark.parametrize('words', ['forests north of Missing', 'maybe forests north of Ember',
    'no forests near Ember','hills 13000 km east of Ember','hills 0.1 km east of Ember'])
def test_unknown_negated_or_out_of_range_anchors_are_reported(words):
    result = read_places(words,anchors=ANCHORS)
    assert not result['proposals'] and result['leftovers']


def test_ambiguous_names_and_antipodes_require_manual_choice():
    ambiguous = ANCHORS+[dict(name='Ember',lat=40,lon=0)]
    assert not read_places('forests near Ember',anchors=ambiguous)['proposals']
    opposite = [dict(name='A',lat=0,lon=0),dict(name='B',lat=0,lon=180)]
    assert not read_places('hills between A and B',anchors=opposite)['proposals']


def test_reading_uses_realm_homelands_and_authored_regions_without_mutation():
    brief = {'region_briefs':[dict(id='area_a',shape='circle',name='Ember',text='hills',lat=5,lon=10,radius_km=500)]}
    roster = {'realms':[dict(name='Frost',homeland=dict(lat=40,lon=20))]}
    before = copy.deepcopy((brief,roster))
    response = post_brief_reading({'thesis':'forests near Ember, mountains south of Frost','brief':brief,'nation_brief':roster})
    assert response.status==200 and len(response.body['places']['proposals'])==2
    assert (brief,roster)==before
    assert not [row for row in response.body['cues'] if row['field'].startswith(('climate.','geology.'))]


def test_applied_area_shape_name_and_disabled_state_survive_brief_normalisation():
    regions = [dict(id=f'area_{index}',shape='rect',name=f'Area {index}',text='hills',lat=0,lon=179,
                    lat_span_deg=10,lon_span_deg=20,enabled=index%2==0) for index in range(MAX_PLACES)]
    brief = normalize_brief({'region_briefs':regions})
    assert len(brief['region_briefs'])==MAX_PLACES
    for expected,actual in zip(regions,brief['region_briefs']):
        assert all(actual[key]==value for key,value in expected.items())


@pytest.mark.parametrize('words',PLACEMENT_WORDS)
def test_all_advertised_local_feature_aliases_use_the_existing_region_engine(words):
    from world.brief import read_thesis
    from world.region_briefs import read_description
    for word in words:
        result=read_thesis(f'{word} 500 km east of Ember',placement_anchors=ANCHORS)
        assert len(result['places']['proposals'])==1,word
        assert read_description(result['places']['proposals'][0]['region']['text'])['understood'],word
        assert result['cues']==[],(word,result['cues'])


def test_local_requests_do_not_swallow_a_separate_global_setting():
    from world.brief import read_thesis, vocabulary
    result=read_thesis('salt marsh in the northeast; cave system in the south; moon mass 1.5 lunar masses')
    assert len(result['places']['proposals'])==2
    assert [(row['field'],row['value']) for row in result['cues']]==[
        ('settings.moon_mass_lunar',{'moon_mass_lunar':1.5})]
    assert len(vocabulary()['places'])==len(PLACEMENT_WORDS)
    assert any('tidal marsh' in row['phrases'] for row in vocabulary()['places'])


@pytest.mark.parametrize('words,where', [('a desert at the centre', 'centre'),
                                         ('forests at the north', 'north'),
                                         ('an inland sea at the centre', 'centre')])
def test_a_map_direction_after_at_is_a_direction_not_an_unknown_anchor(words, where):
    result = read_places(words, anchors=ANCHORS)
    assert [row['where'] for row in result['proposals']] == [where]
    assert not result['leftovers']


def test_the_middle_of_the_land_is_not_an_anchor_and_a_named_heart_still_is():
    for words in ('an inland sea at its heart', 'a lake at the heart of the continent',
                  'a great inland sea at its core'):
        result = read_places(words, anchors=ANCHORS)
        assert not result['spans'] and not result['proposals']
        assert result['leftovers'] and 'anchor' not in result['leftovers'][0]['reason']
    named = read_places('a lake at the Heart', anchors=[*ANCHORS, dict(name='the Heart', lat=10, lon=20)])
    assert named['proposals'][0]['region']['lat'] == 10
    assert 'anchor' in read_places('a lake at Missing', anchors=ANCHORS)['leftovers'][0]['reason']
