"""Check applicability follows compiled inputs and actual saved land evidence."""
from dataclasses import asdict
import hashlib
import json

import numpy as np
import pytest

from studio_routes.actions import post_preview
from world.brief import compile_brief, read_thesis, starter_brief
from world.candidate_promise import (promise_record, promise_report, saved_checks,
                                     saved_metrics, write)
from world.metrics import (LEFT_OUT_WITHOUT_OCEAN, describe_brief_contract,
                           evaluate_brief_contract, observed_no_ocean_band)
from world.presets import get_preset_config
from world.search import controlled_variations, search_candidates


@pytest.mark.parametrize('shape', ['balanced', 'archipelago', 'twin_hemispheres',
                                  'fjordland', 'drowned', 'equatorial_belt', 'inland_sea', 'rifted'])
@pytest.mark.parametrize(('fraction', 'band'), [(1., 'dry'), (.88, 'inland')])
def test_advanced_land_from_world_uses_the_actual_compiled_target(shape, fraction, band):
    brief = starter_brief(shape)
    brief['topology']['land_fraction'] = None
    cfg, _, _ = compile_brief(brief, seed=7, expert_overrides={'target_land_fraction': fraction})
    plan = describe_brief_contract(brief, effective_config=cfg)
    reading = read_thesis('', brief, settings={'target_land_fraction': fraction})['search_contract']
    assert cfg.target_land_fraction == fraction
    assert plan == reading
    assert not {row['metric'] for row in plan['topology_checks']} & LEFT_OUT_WITHOUT_OCEAN[band]
    assert plan['left_out']['band'] == band


def test_advanced_ocean_target_overrules_a_dry_brief_and_keeps_planet_and_author_rules():
    brief = starter_brief('balanced')
    brief['topology']['land_fraction'] = [1., 1.]
    cfg, _, _ = compile_brief(brief, seed=7, expert_overrides={'target_land_fraction': .31})
    assert describe_brief_contract(brief, effective_config=cfg)['left_out'] is None
    brief['topology']['land_fraction'] = None
    brief['must_have'] = ['exactly 3 major continents']
    cfg, _, _ = compile_brief(brief, seed=7, expert_overrides={'target_land_fraction': 1.}, planet_profile='glaciated')
    contract = evaluate_brief_contract(brief, {'major_continent_count': 1,
        'high_latitude_land_share': .3}, 'glaciated', effective_config=cfg)
    assert any(row['label'] == 'High-latitude land for ice sheets' and row['passed'] for row in contract['checks'])
    assert any(row['kind'] == 'count' and row['passed'] is False for row in contract['checks'])


def test_actual_search_and_sharp_preview_do_not_reintroduce_impossible_checks():
    brief = starter_brief('balanced')
    brief['topology']['land_fraction'] = None
    settings = {'target_land_fraction': 1.}
    result = search_candidates(brief, count=1, budget=1, search_seed=60613,
                               width=60, height=30, expert_overrides=settings)
    assert result['search_contract']['left_out']['band'] == 'dry'
    assert result['results'][0]['metrics']['land_fraction'] == pytest.approx(1.)
    assert result['results'][0]['contract']['checks'] == []
    preview = post_preview({'seed': 60613, 'brief': brief, 'overrides': settings,
                            'width': 60, 'height': 30}, {}, {})
    assert preview.status == 200 and preview.body['contract']['checks'] == []
    assert preview.body['contract']['left_out']['band'] == 'dry'


def test_true_neighbour_contracts_use_the_same_effective_dry_target():
    brief = starter_brief('balanced')
    brief['topology']['land_fraction'] = None
    result = controlled_variations(60613, brief, count=2, width=60, height=30,
                                   expert_overrides={'target_land_fraction': 1.})
    assert result['search_contract']['left_out']['band'] == 'dry'
    assert len(result['results']) == 2
    assert all(row['contract']['left_out']['band'] == 'dry'
               and not row['contract']['checks'] for row in result['results'])


@pytest.mark.parametrize(('fraction', 'band'), [(.859, None), (.86, 'inland'),
                                               (.994, 'inland'), (.995, 'dry')])
def test_effective_land_applicability_boundaries(fraction, band):
    brief = starter_brief('balanced')
    cfg, _, _ = compile_brief(brief, seed=7, expert_overrides={'target_land_fraction': fraction})
    left = describe_brief_contract(brief, effective_config=cfg)['left_out']
    assert (left['band'] if left else None) == band


def saved_fixture(folder, *, actual='dry', target=.31, imported=False):
    folder.mkdir()
    cfg = asdict(get_preset_config('balanced'))
    cfg['target_land_fraction'] = target
    if imported:
        cfg['terrain_heightmap_path'] = 'source_heightfield.npz'
    (folder / 'world_config.json').write_text(json.dumps(cfg))
    land = np.ones((30, 60), dtype=bool)
    if actual == 'ocean':
        land[:, :42] = False
    elif actual == 'inland':
        land[8:22, 24:36] = False
    elif actual == 'channel':
        land[:, :6] = False
    elevation = np.where(land, 1000., -1000.)
    np.savez_compressed(folder / 'world_data.npz', elevation=elevation, land=land)
    brief = starter_brief('balanced')
    brief['topology']['land_fraction'] = None
    brief['must_have'] = ['exactly 3 major continents']
    # The legacy card carried the shape's default checks. The saved author
    # now also asks for a count, which must remain a measured explicit rule.
    card = evaluate_brief_contract({**brief, 'must_have': []},
                                  {'major_continent_count': 3, 'largest_land_share': .5})
    card['checks'].append({'id': 'old-unknown-check', 'label': 'Older unmeasured climate',
        'kind': 'range', 'metric': 'unknown_metric', 'passed': True, 'scored': True, 'value': 10})
    record = promise_record({'seed': 7, 'contract': card}, seed=7, build_inputs_hash='fixture')
    write(str(folder), record)
    return brief, record


def _dropped(record, checks):
    """Card topology rows the saved world's contract does not ask, beside
    the shape's continent count the authored count already set aside."""
    from world.metrics import _SILHOUETTE_COUNT_CHECKS
    asked = {row['id'] for row in checks}
    return [row for row in record['contract']['checks']
            if row.get('kind') == 'topology' and row.get('scored', True) and row['id'] not in asked
            and row['label'] not in _SILHOUETTE_COUNT_CHECKS]


def test_rows_a_saved_no_ocean_world_omits_are_not_counted_and_author_checks_stay(tmp_path):
    folder = tmp_path / 'dry'
    brief, record = saved_fixture(folder)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
    checks = saved_checks(str(folder), brief, 1)
    assert len(_dropped(record, checks)) == 1
    assert next(row for row in checks if row['kind'] == 'count')['passed'] is False
    report = promise_report(record, checks)
    dropped = {row['id'] for row in _dropped(record, checks)}
    assert all(row['saved'] is None and not row['held'] and not row['changed']
               for row in report['checks'] if row['id'] in dropped | {'old-unknown-check'})
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


@pytest.mark.parametrize(('actual', 'target', 'imported', 'expected_dropped'), [
    ('ocean', 1., False, 0), ('inland', .31, False, 0), ('inland', .88, False, 1),
    ('inland', .88, True, None), ('channel', .88, True, None), ('channel', .31, False, 0)])
def test_saved_applicability_needs_actual_land_and_generated_inland_provenance(tmp_path, actual, target, imported, expected_dropped):
    folder = tmp_path / 'world'
    brief, record = saved_fixture(folder, actual=actual, target=target, imported=imported)
    brief['topology']['land_fraction'] = [1., 1.]  # requested intent is not saved evidence
    checks = saved_checks(str(folder), brief, 1)
    if expected_dropped is None:
        assert checks is None, 'an imported high-land surface cannot acquire generated no-ocean applicability'
    else:
        assert len(_dropped(record, checks)) == expected_dropped


@pytest.mark.parametrize('bad', [None, True, 'one', float('nan'), float('inf')])
def test_malformed_inland_dominance_does_not_create_na_evidence(bad):
    assert observed_no_ocean_band({'land_fraction': .88, 'major_continent_count': 1,
        'largest_land_share': bad}, {'target_land_fraction': .88}) is None


def test_missing_or_invalid_archive_is_unavailable(tmp_path):
    folder = tmp_path / 'invalid'
    brief, record = saved_fixture(folder)
    (folder / 'world_data.npz').unlink()
    assert saved_checks(str(folder), brief, 1) is None
    assert all(row['saved'] is None for row in promise_report(record, None)['checks'])
    np.savez_compressed(folder / 'world_data.npz', elevation=np.ones((30, 60)), land=np.full((30, 60), np.nan))
    assert saved_metrics(str(folder)) is None


@pytest.mark.parametrize(('profile', 'metric'), [('glaciated', 'high_latitude_land_share'),
                                               ('tropical', 'tropical_land_share')])
def test_an_unmeasured_retained_planet_row_stays_unmeasured(tmp_path, monkeypatch, profile, metric):
    import world.candidate_promise as promises
    folder = tmp_path / profile
    brief, record = saved_fixture(folder)
    card = evaluate_brief_contract({**brief, 'must_have': []},
        {'major_continent_count': 3, 'largest_land_share': .5, metric: .4}, profile)
    record['contract'] = {**card, 'planet_profile': profile}
    write(str(folder), record)
    observed = saved_metrics(str(folder))
    observed.pop(metric)
    monkeypatch.setattr(promises, 'saved_metrics', lambda _folder, *_: dict(observed))
    checks = saved_checks(str(folder), brief, 1)
    planet = next(row for row in card['checks'] if row['metric'] == metric)
    report = promise_report(record, checks)
    row = next(row for row in report['checks'] if row['id'] == planet['id'])
    assert row['saved'] is None and not row['held'] and not row['changed']
