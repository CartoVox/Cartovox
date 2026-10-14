"""Shape checks report the measured geometry without inventing rift or ice evidence."""
import copy
from unittest.mock import patch

import pytest

from world.brief import read_thesis, starter_brief
from world.metrics import check_id, evaluate_brief_contract, story_affordances
from world.search import _quality, search_candidates, controlled_variations
from tests.test_story_contract import metrics


def geography(**extra):
    fields = metrics(primary_separation_deg=160, high_latitude_land_share=.25)
    fields.update(extra)
    return fields


def test_a_dominant_continent_with_a_basin_is_geometry_not_observed_rifting():
    brief = starter_brief('rifted')
    brief['thesis'] = 'The Old Empire calls its drowned heart the Rift.'
    original = copy.deepcopy(brief)
    fields = geography(largest_land_share=.95, inland_sea_area_mkm2=8.)
    before = evaluate_brief_contract(brief, fields)
    plan = read_thesis(brief['thesis'], brief)['search_contract']['topology_checks']
    review = [row for row in before['checks'] if not row['scored']]
    assert len(review) == 1
    assert review[0]['label'] == 'Rift valleys and flooded grabens'
    assert 'not the rift valleys' in review[0]['unmeasured']
    assert before['passed'] and before['score'] == 100 and before['status'] == 'review'
    assert not before['fully_evaluated'] and before['review_required_count'] == 1
    assert review[0]['id'] == next(row['id'] for row in plan if not row['scored'])
    dominant = before['checks'][0]
    assert dominant['label'] == 'Land in a dominant continent'
    assert dominant['id'] == check_id('topology', 'largest_land_share', 'must',
                                     'rifted: The continent the rift tears through')
    # Removing only the review row reconstructs the prior numerical account.
    from world.metrics import _contract
    measured = _contract(copy.deepcopy([row for row in before['checks'] if row['scored']]))
    assert measured['score'] == before['score'] and measured['passed'] == before['passed']
    assert _quality({'contract': before}) == _quality({'contract': {**before, 'status': 'match',
                                                                 'fully_evaluated': True,
                                                                 'review_required_count': 0}})
    assert brief == original


@pytest.mark.parametrize('profile', ['glaciated', None, 'earthlike', 'slow_rotator', 'tropical'])
@pytest.mark.parametrize('shape', ['balanced', 'ice_age'])
def test_planet_context_selects_conditional_ice_scenario_with_explicit_precedence(profile, shape):
    stories = story_affordances(geography(polar_land_share=.22), shape, planet_profile=profile)
    scenario = profile == 'glaciated' or (shape == 'ice_age' and profile in (None, 'earthlike'))
    if scenario:
        assert all('could' in item or 'might' in item or 'If ' in item for item in stories)
        assert any('ice-age scenario' in item for item in stories)
        assert not any(item.startswith(('Ice sheets divide', 'Post-glacial islands preserve')) for item in stories)
    else:
        assert not any('glacial' in item.lower() or 'ice-age' in item for item in stories)
    assert story_affordances(geography(), shape) == story_affordances(geography(), shape, planet_profile=None)


def test_search_and_neighbour_cards_receive_the_chosen_planet_context():
    def preview(seed, *args, **kwargs):
        return {'seed': seed, 'metrics': geography(), 'stats': {}, 'thumbnail': 'test'}
    brief = starter_brief('balanced')
    with patch('world.search._cached_preview', side_effect=preview):
        found = search_candidates(brief, count=2, budget=4, search_seed=17, planet_profile='glaciated')
    assert all(any('ice-age scenario' in story for story in row['story_affordances'])
               for row in found['results'])
    with patch('world.search._cached_preview', side_effect=preview):
        neighbours = controlled_variations(17, brief, count=2, planet_profile='glaciated')
    assert all(any('ice-age scenario' in story for story in row['story_affordances'])
               for row in neighbours['results'])


def test_sharper_preview_receives_planet_context_without_touching_author_prose():
    from studio_routes.actions import post_preview
    brief = starter_brief('rifted')
    brief['thesis'] = 'The Old Empire calls its drowned heart the Rift.'
    original = copy.deepcopy(brief)
    with patch('world.preview.generate_preview', return_value={'metrics': geography(
            largest_land_share=.95, inland_sea_area_mkm2=8.)}):
        response = post_preview({'brief': brief, 'planet_profile': 'glaciated', 'seed': 17}, {}, {})
    assert response.status == 200
    assert response.body['contract']['status'] == 'review'
    assert any('ice-age scenario' in story for story in response.body['story_affordances'])
    assert brief == original


def test_no_ocean_applicability_and_authored_rules_keep_their_existing_meaning():
    for band, labels in [('dry', []), ('inland', ['Enclosed sea area'])]:
        brief = starter_brief('rifted')
        brief['topology']['land_fraction'] = band
        brief['must_have'] = ['exactly one continent']
        plan = read_thesis('', brief)['search_contract']
        assert [row['label'] for row in plan['topology_checks']] == labels
        assert plan['checks'][0]['hard'] and plan['checks'][0]['scored']


def test_avoid_preferences_still_bound_the_ice_scenario_notes():
    stories = story_affordances(geography(island_count=30), 'balanced',
                               ['islands', 'maritime'], planet_profile='glaciated')
    assert not any('islands' in row or 'sea roads' in row for row in stories)
    assert any('ice-age scenario' in row for row in stories)
