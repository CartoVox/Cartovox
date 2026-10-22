"""Author intent survives exact reading, weighted search and saved recipes."""
import copy

import pytest

from world.brief import normalize_brief, starter_brief, validate_brief
from world.metrics import author_rule_spec, evaluate_brief_contract
from world.metric_requests import parse_request


@pytest.mark.parametrize('words,metric,low,high', [
    ('20 to 40 islands', 'island_count', 20, 40),
    ('islands: between 20 and 40', 'island_count', 20, 40),
    ('at least 12 mapped islands', 'island_count', 12, None),
    ('land coverage 25–40%', 'land_fraction', 25, 40),
    ('25% to 40% land', 'land_fraction', 25, 40),
    ('polar land at most 10%', 'polar_land_share', None, 10),
    ('highest peak 6 ± 1 km', 'highest_peak_m', 5000, 7000),
    ('highest peak 6000 m', 'highest_peak_m', 5400, 6600),
    ('highest peak exactly 6000 m', 'highest_peak_m', 6000, 6000),
    ('island count 40', 'island_count', 36, 44),
    ('highest peak 5 km to 6000 m', 'highest_peak_m', 5000, 6000),
    ('trench elevation -9000 to -6000 m', 'deepest_trench_m', -9000, -6000),
    ('continent separation 40 to 80 degrees', 'primary_separation_deg', 40, 80),
    ('land area 90 to 120 million km²', 'land_area_mkm2', 90, 120),
])
def test_numeric_words_use_the_same_measurement_as_the_limits_editor(words, metric, low, high):
    spec = author_rule_spec({'rule': words}, 'must')
    assert spec['scored'] and spec['metric'] == metric
    assert (spec['low'], spec['high']) == (low, high)
    value = low if high is None else high if low is None else (low + high) / 2
    native = value / 100 if spec['unit'] == '%' else value
    assert author_rule_spec({'rule': words}, 'avoid')['target'].startswith('not ')
    brief = starter_brief(); brief['must_have'] = [{'rule': words}]
    checked = evaluate_brief_contract(brief, {metric: native})
    assert next(row for row in checked['checks'] if row['label'] == words)['passed']


@pytest.mark.parametrize('words', [
    'My hero sailed past 30 islands and fought a war', 'land 0.3',
    'land 150%', '2.5 islands', 'highest peak 40 km', 'islands 40 to 20',
    'highest peak 5 km to 6000 hours', 'land 20 ± 40%', '20 islands or a continent',
])
def test_ambiguous_narrative_and_impossible_units_are_not_numeric_requests(words):
    assert parse_request(words) is None


@pytest.mark.parametrize('words,low,high', [
    ('island count 3', 3, 3), ('island count 0', 0, 0), ('polar land 0%', 0, 0),
    ('land coverage 95%', .855, 1), ('trench elevation -19000 m', -20000, -17100),
    ('highest peak 8.000 km', 7200, 8800),
])
def test_a_single_number_is_about_it_within_the_metric_range(words, low, high):
    request = parse_request(words)
    assert (request['min'], request['max']) == pytest.approx((low, high))


def test_preferences_can_outweigh_each_other_without_overriding_a_required_failure():
    brief = starter_brief()
    brief['prefer'] = [{'rule':'20 to 40 islands', 'weight':5}, {'rule':'highest peak 6 to 7 km'}]
    original = copy.deepcopy(brief)
    first = evaluate_brief_contract(brief, {'island_count':30, 'highest_peak_m':4000})
    second = evaluate_brief_contract(brief, {'island_count':5, 'highest_peak_m':6500})
    assert first['score'] > second['score']
    assert next(row for row in first['checks'] if row['label']=='20 to 40 islands')['weight'] == 5
    brief['must_have'] = [{'rule':'highest peak 6 to 7 km'}]
    assert not evaluate_brief_contract(brief, {'island_count':30, 'highest_peak_m':4000})['passed']
    assert original['prefer'] == brief['prefer']


@pytest.mark.parametrize('weight', [True, -2, 0, 11, float('nan'), 'very'])
def test_malformed_imported_importance_is_reported_and_normalised_safely(weight):
    brief = starter_brief(); brief['prefer'] = [{'rule':'many islands','weight':weight}]
    assert 'weight' not in normalize_brief(brief)['prefer'][0]
    assert any('importance' in row['message'] for row in validate_brief(brief))


def test_a_world_recipe_retains_weighted_requests_and_all_32_authored_areas():
    from world.world_recipe import RECIPE_KIND, normalise_recipe
    brief = starter_brief()
    brief['prefer'] = [{'rule':'20 to 40 islands','weight':5}]
    brief['region_briefs'] = [dict(id=f'area_{index}',shape='rect',name=f'Area {index}',
        text='hills',lat=0,lon=179,lat_span_deg=10,lon_span_deg=20,enabled=index%2==0)
        for index in range(32)]
    result = normalise_recipe(dict(kind=RECIPE_KIND,schema_version=1,preset='balanced',seed=42,brief=brief))
    assert not result['problems']
    restored = normalise_recipe(result['recipe'])['recipe']['brief']
    assert restored['prefer']==brief['prefer']
    for expected,actual in zip(brief['region_briefs'],restored['region_briefs'],strict=True):
        assert all(actual[key]==value for key,value in expected.items())
