"""Guided Limits are the actual search/build contract, not decorative controls."""
import dataclasses
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world.brief import compile_brief, normalize_brief, starter_brief, vocabulary
from world.brief_limits import catalog
from world.candidate_promise import saved_checks
from world.metrics import SCALAR_METRICS, author_rule_spec, describe_brief_contract, evaluate_brief_contract


def test_every_offered_feature_is_measured_in_its_available_intent_modes():
    choices = catalog()
    assert len(choices['features']) == 18 and len(choices['metrics']) == 17
    assert vocabulary()['limits'] == choices
    for feature in choices['features']:
        for field in feature['modes']:
            mode = {'must_have':'must', 'prefer':'prefer', 'avoid':'avoid'}[field]
            check = author_rule_spec({'rule': feature['rule']}, mode)
            assert check['scored'] and check['metric'] in SCALAR_METRICS, (feature, mode)
    assert 'avoid' not in next(row for row in choices['features'] if row['id'] == 'broken-coast')['modes']
    for metric in choices['metrics']:
        assert metric['id'] in SCALAR_METRICS


@pytest.mark.parametrize('share', ['land_fraction', 'largest_land_share', 'polar_land_share', 'shallow_sea_share'])
def test_share_ranges_keep_native_storage_and_correct_percentage_checks(share):
    brief = starter_brief()
    brief['must_have'] = [dict(metric=share, min=.2, max=.4, unit='%', label='My percentage range')]
    rule = normalize_brief(brief)['must_have'][0]
    assert (rule['min'], rule['max']) == (.2, .4)
    for value, expected in [(.1, False), (.3, True), (.5, False)]:
        result = evaluate_brief_contract(brief, {share: value})
        check = next(row for row in result['checks'] if row['label'] == 'My percentage range')
        assert (check['low'], check['high'], check['unit'], check['value'], check['passed']) == (20, 40, '%', value * 100, expected)


def test_compatible_continent_ranges_guide_the_intersection_in_generation():
    brief = starter_brief()
    brief['must_have'] = ['2 to 8 major continents', '7 to 9 major continents']
    assert describe_brief_contract(brief)['conflicts'] == []
    cfg, _, _ = compile_brief(brief, seed=7)
    assert cfg.continent_target in (7, 8)


@pytest.mark.parametrize('rules', [
    dict(must_have=[dict(metric='highest_peak_m', min=6000, label='Tall peaks'), dict(metric='highest_peak_m', max=2000, label='Low peaks')]),
    dict(must_have=['high mountains', dict(metric='highest_peak_m', max=2000, unit='m')]),
    dict(must_have=[dict(metric='land_fraction', min=.2, max=.4)], avoid=['mostly ocean']),
    dict(must_have=[dict(metric='island_count', min=3, max=1)]),
    dict(prefer=[dict(metric='highest_peak_m', min='bad')]),
    dict(must_have=['2 to 4 major continents'], avoid=['2 to 3 major continents', 'exactly 4 major continents']),
])
def test_impossible_or_invalid_ranges_stop_search_without_evaluating_seeds(rules, monkeypatch):
    from world import search
    brief = starter_brief(); brief.update(rules)
    if 'land_fraction' in str(rules):
        brief['must_have'][0]['max'] = .23  # Avoid mostly ocean needs at least 24%.
    def forbidden(*args, **kwargs):
        raise AssertionError('contradictory checks must not spend the seed budget')
    monkeypatch.setattr(search, '_cached_preview', forbidden)
    result = search.search_candidates(brief, count=1, budget=1)
    assert result['budget'] == 0 and result['results'] == [] and result['search_contract']['conflicts']


def test_range_checks_reappear_on_the_saved_world_with_the_same_ids(tmp_path):
    from world.presets import get_preset_config
    from world.metrics import structural_metrics
    from world.sphere import Grid
    cfg = dataclasses.replace(get_preset_config('balanced'), width=64, height=32)
    grid = Grid(64, 32, cfg.radius_km)
    land = np.zeros((32, 64), dtype=bool); land[8:24, 4:16] = True
    elevation = np.where(land, 6200., -4000.)
    np.savez_compressed(tmp_path / 'world_data.npz', land=land, elevation=elevation)
    (tmp_path / 'world_config.json').write_text(json.dumps(dataclasses.asdict(cfg)))
    brief = starter_brief()
    brief['must_have'] = [dict(metric='highest_peak_m', min=5000, max=7000, label='Peaks 5–7 km')]
    brief['prefer'] = [dict(metric='land_fraction', min=.1, max=.5, label='Land coverage', unit='%')]
    metrics = structural_metrics(grid, land, elevation)
    candidate = evaluate_brief_contract(brief, metrics)
    saved = saved_checks(str(tmp_path), brief, metrics['major_continent_count'])
    expected = {row['id']: (row['value'], row['passed']) for row in candidate['checks'] if row['mode'] in ('must', 'prefer')}
    for row in saved:
        assert (row['value'], row['passed']) == expected[row['id']]


def test_builder_converts_percentages_rejects_reversed_ranges_and_emits_count_grammar():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required for Limits controls')
    module = str(Path(__file__).resolve().parents[1] / 'web' / 'brief-limits.js')
    script = f"""
      const api=require({json.dumps(module)});const catalog={json.dumps(catalog())};
      const share=catalog.metrics.find(row=>row.id==='land_fraction');
      const count=catalog.metrics.find(row=>row.id==='major_continent_count');
      const good=api.rangeRule(share,'25','40');
      const exact=api.rangeRule(count,'3','3');const band=api.rangeRule(count,'2','4');
      const fractional=api.rangeRule(catalog.metrics.find(row=>row.id==='primary_separation_deg'),'30.5','60.5');
      let fractionalCountRejected=false;try{{api.rangeRule(count,'2.5','3');}}catch(e){{fractionalCountRejected=true;}}
      const invalid=[];for(const values of [['80','20'],['101',''],['bad',''],['','']]){{
        try{{api.rangeRule(share,...values);invalid.push(false);}}catch(e){{invalid.push(true);}}
      }}
      process.stdout.write(JSON.stringify({{good,exact,band,invalid,fractional,fractionalCountRejected}}));
    """
    result = json.loads(subprocess.check_output([node, '-e', script], text=True))
    assert (result['good']['min'], result['good']['max'], result['good']['metric']) == (.25, .4, 'land_fraction')
    assert result['exact'] == {'rule': 'exactly 3 major continents'}
    assert result['band'] == {'rule': '2 to 4 major continents'}
    assert all(result['invalid'])
    assert result['fractional']['min'] == 30.5 and result['fractionalCountRejected']


def test_editing_checks_preserves_weights_units_custom_labels_and_the_original_on_error():
    node=shutil.which('node')
    if not node: pytest.skip('Node is required for Limits controls')
    module=str(Path(__file__).resolve().parents[1]/'web/brief-limits.js')
    script=f"""
      const api=require({json.dumps(module)}),catalog={json.dumps(catalog())};
      const metric=catalog.metrics.find(row=>row.id==='land_fraction');
      const old={{...api.rangeRule(metric,'20','40'),weight:5}},before=JSON.stringify(old);
      const revised=api.reviseRule(old,old.rule,metric,'25','35');
      const named=api.reviseRule(old,'My inner sea',metric,'25','35');
      const plain=api.reviseRule({{rule:'many islands',weight:3}},'high mountains');
      let rejected=false;try{{api.reviseRule(old,old.rule,metric,'40','20');}}catch(_){{rejected=true;}}
      process.stdout.write(JSON.stringify({{old,revised,named,plain,rejected,untouched:before===JSON.stringify(old)}}));
    """
    result=json.loads(subprocess.check_output([node,'-e',script],text=True))
    assert (result['revised']['min'],result['revised']['max'],result['revised']['weight'])==(.25,.35,5)
    assert '25–35' in result['revised']['rule'] and '20–40' not in result['revised']['rule']
    assert result['named']['rule']==result['named']['label']=='My inner sea'
    assert result['plain']=={'rule':'high mountains','weight':3}
    assert result['rejected'] and result['untouched']


def test_every_range_builder_uses_the_engine_measurement_and_native_units():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required for Limits controls')
    module = str(Path(__file__).resolve().parents[1] / 'web' / 'brief-limits.js')
    choices = catalog()['metrics']
    script = f"""
      const api=require({json.dumps(module)});
      const ranges={json.dumps(choices)}.map(metric=>{{
        const low=Math.ceil(metric.min+(metric.max-metric.min)*.25);
        const high=Math.floor(metric.min+(metric.max-metric.min)*.75);
        return {{metric:metric.id,low,high,percent:metric.percent,
          rule:api.rangeRule(metric,String(low),String(high))}};
      }});
      process.stdout.write(JSON.stringify(ranges));
    """
    ranges = json.loads(subprocess.check_output([node, '-e', script], text=True))
    for row in ranges:
        brief = starter_brief(); brief['must_have'] = [row['rule']]
        mid = (row['low'] + row['high']) / 2
        if row['metric'] == 'major_continent_count':
            mid = round(mid)
        native = mid / 100 if row['percent'] else mid
        checked = evaluate_brief_contract(brief, {row['metric']: native})
        check = next(item for item in checked['checks'] if item['mode'] == 'must')
        assert check['scored'] and check['passed'], row
        assert check['metric'] == row['metric']
        assert check['low'] == row['low'] and check['high'] == row['high']
        outside = (row['high'] + 1) / 100 if row['percent'] else row['high'] + 1
        failed = evaluate_brief_contract(brief, {row['metric']: outside})
        assert not next(item for item in failed['checks'] if item['mode'] == 'must')['passed'], row


def test_malformed_legacy_metrics_remain_for_review_without_crashing_reading():
    brief = starter_brief()
    brief['must_have'] = [{'metric':['not a metric'], 'rule':'my custom story constraint'}]
    plan = describe_brief_contract(normalize_brief(brief))
    assert not plan['conflicts'] and not plan['checks'][0]['scored']


def test_an_avoided_range_passes_outside_its_bounds():
    brief = starter_brief()
    brief['avoid'] = [dict(metric='highest_peak_m', max=3000, label='Low peaks', unit='m')]
    for peak, passed in [(2000, False), (3000, False), (4000, True)]:
        check = next(row for row in evaluate_brief_contract(brief, {'highest_peak_m': peak})['checks']
                     if row['label'] == 'Low peaks')
        assert check['passed'] is passed, peak
    assert check['target'].startswith('not ')
    share = starter_brief()
    share['avoid'] = [dict(metric='polar_land_share', min=.1, max=.2, label='Some polar land')]
    for value, passed in [(.05, True), (.15, False), (.25, True)]:
        check = next(row for row in evaluate_brief_contract(share, {'polar_land_share': value})['checks']
                     if row['label'] == 'Some polar land')
        assert check['passed'] is passed, value


@pytest.mark.parametrize('avoid,conflict', [
    ([dict(metric='highest_peak_m', max=3000)], False),
    ([dict(metric='highest_peak_m', min=4000)], True),
    ([dict(metric='highest_peak_m', max=5500), dict(metric='highest_peak_m', min=5500)], True),
    ([dict(metric='highest_peak_m', max=5500), dict(metric='highest_peak_m', min=6000)], False),
])
def test_avoided_ranges_conflict_only_when_they_cover_every_required_value(avoid, conflict):
    brief = starter_brief()
    brief['must_have'] = [dict(metric='highest_peak_m', min=5000, max=8000)]
    brief['avoid'] = avoid
    assert bool(describe_brief_contract(brief)['conflicts']) is conflict


@pytest.mark.parametrize('rule', [dict(metric='highest_peak_m', min=25000), dict(metric='land_fraction', max=1.5),
                                  dict(metric='island_count', min=2.5), dict(metric='deepest_trench_m', max=100)])
def test_ranges_outside_the_offered_bounds_stop_search(rule):
    brief = starter_brief()
    brief['must_have'] = [rule]
    assert describe_brief_contract(brief)['conflicts']
