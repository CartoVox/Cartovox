"""Measured movement and a requested bound are separate answers."""
import dataclasses
import hashlib
import json
import math

import numpy as np
import pytest

from world.brief import starter_brief
from world.candidate_promise import _actual, promise_record, promise_report, saved_metrics
from world.metrics import evaluate_brief_contract, structural_metrics
from world.config import CONFIG
from world.sphere import Grid


def check(value, passed=True, **extra):
    return dict(id='share', metric='largest_land_share', unit='%', value=value,
                label='No overwhelming landmass', target='≤ 82%', passed=passed, **extra)


def report(card, saved):
    record = promise_record({'seed': 7, 'contract': {'checks': [card]},
                             'resolution': [240, 120], 'inputs_hash': 'h'},
                            seed=7, build_inputs_hash='h')
    return promise_report(record, [saved])


def test_large_measurement_movement_does_not_claim_a_broken_bound():
    result = report(check(27), check(56))
    row = result['checks'][0]
    assert (result['held'], result['changed'], result['measurement_changed']) == (1, 0, 1)
    assert (row['card_value'], row['saved_value'], row['delta'], row['delta_unit']) == (27, 56, 29, 'percentage points')
    assert 'bound still passes' in result['comparison_note']


@pytest.mark.parametrize('card,saved,moved', [(56.001, 56.002, False), (44.6, 45.4, True),
                                           (0.124, 0.126, True), (100, 100, False),
                                           (.125, .126, False), (.124, .125, True)])
def test_visible_precision_controls_movement_without_changing_thresholds(card, saved, moved):
    result = report(check(card), check(saved))
    assert result['checks'][0]['measurement_changed'] is moved
    assert result['changed'] == 0


@pytest.mark.parametrize('missing', [None, True, math.nan, math.inf, '27', 10**400])
def test_missing_or_invalid_legacy_values_do_not_invent_a_delta(missing):
    row = report(check(missing), check(56))['checks'][0]
    assert row['measurement_changed'] is False
    assert row['delta'] is None and row['card_value'] is None and row['saved_value'] is None


def test_large_finite_legacy_percent_and_negative_zero_format_safely():
    assert _actual(check(1e30)) == '1e+30%'
    assert _actual(check(10**400)) == 'not measured'
    assert _actual(check(-.001)) == '0%'


def test_a_tropical_bound_is_exact_despite_rounded_display():
    brief = starter_brief('balanced')
    brief['must_have'] = [{'label': 'Tropic rule', 'metric': 'tropical_land_share', 'min': .45}]
    # Numeric author rules use raw metric units; threshold equality passes.
    for value, expected in [(.4495, False), (.45, True), (.4505, True)]:
        contract = evaluate_brief_contract(brief, {'tropical_land_share': value})
        rule = next(row for row in contract['checks'] if row['label'] == 'Tropic rule')
        assert rule['passed'] is expected
        assert '23.5°' in rule['method'] and 'not warm climate' in rule['method']


def test_preview_and_legacy_saved_archive_use_the_same_area_definition(tmp_path):
    grid = Grid(60, 30, CONFIG.radius_km)
    land = np.zeros((30, 60), dtype=bool)
    land[10:20, 0:6] = True
    land[10:20, -4:] = True  # Same landmass across the longitude seam.
    land[1:7, 20:30] = True
    elevation = np.where(land, 500., -3000.)
    np.savez_compressed(tmp_path / 'world_data.npz', land=land, elevation=elevation)
    cfg = dataclasses.replace(CONFIG, width=60, height=30, axial_tilt_deg=50.)
    (tmp_path / 'world_config.json').write_text(json.dumps(dataclasses.asdict(cfg), default=list))
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    preview = structural_metrics(grid, land, elevation)
    saved = saved_metrics(str(tmp_path))
    assert preview == saved
    area = grid.cell_area_km2
    assert saved['largest_land_share'] == pytest.approx(float(area[10:20, :6].sum() + area[10:20, -4:].sum()) / area[land].sum())
    assert saved['tropical_land_share'] == pytest.approx(area[land & (np.abs(grid.lat2d_deg) < 23.5)].sum() / area[land].sum())
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    assert not (tmp_path / 'candidate_promise.json').exists()


def test_saved_world_shows_same_status_card_movement_and_method():
    from tests.test_world_dashboard_module import _run
    result = _run('''
      const controller=worldDashboard.create({document,state:{activeWorldId:'world_1'},escapeHtml});
      controller.render({name:'A world',manifest:{},summary:{},preview:{},stats:{},
        story_checks:[{id:'share',passed:true,label:'No overwhelming landmass',actual:'56%',
          target:'≤ 82%',method:'Area of all land.'}],
        candidate_promise:{inputs_match:true,resolution:[240,120],comparison_note:'Preview estimate.',
          checks:[{id:'share',card_passed:true,saved_passed:true,held:true,changed:false,
          measurement_changed:true,on_card:'27%'}]}});
      process.stdout.write(JSON.stringify(dashboard.innerHTML));
    ''')
    assert 'The finished world kept the one thing its preview showed.' in result
    assert 'The preview showed 27%.' in result and 'data-tip="Area of all land."' in result
    # The preview's grid and method note are the engine's, not the author's.
    assert 'Card grid' not in result and 'Preview estimate.' not in result


def test_choose_compares_stable_ids_and_visible_values_without_null_coercion():
    from tests.test_candidate_results_module import _run, WEB
    result = _run('''
      const view=require(MODULE).create({document});
      const check=(id,value,passed=true,label='Share')=>({id,value,passed,label,
        metric:'largest_land_share',unit:'%',scored:true});
      const old={checks:[check('a',27),check('b',56.001),check('c',null),check('d',45,true)]};
      const now={checks:[check('a',56,true,'Renamed share'),check('b',56.002),check('c',0),check('d',44.999,false)]};
      process.stdout.write(JSON.stringify(view.changedChecks(old,now)));
    '''.replace('MODULE', json.dumps(str(WEB / 'candidate-view.js'))))
    assert result == [{'kind': 'moved', 'line': 'Renamed share: 27% on the card, 56% at this size '
                                                '(still what you asked for)'},
                      {'kind': 'changed', 'line': 'Share: 45% on the card, 45% at this size'}]
    # The first row moved but still passes, so it is disclosed, not a change.
    # The last row is an actual threshold flip despite identical rounded
    # values; the subprecision movement and missing legacy number stay quiet.
