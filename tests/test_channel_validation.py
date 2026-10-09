"""Dry channel climbs cannot be hidden by endpoint fall or depression labels."""
import json
from dataclasses import replace

import numpy as np
import pytest

from world.channel_validation import CHECK_ID, channel_height_check
from world.config import CONFIG
from world.health import build_simulation_health, build_saved_simulation_health, load_or_build_simulation_health
from world.scientific_validation import validate_saved_world
from world.sphere import Grid


def fixture():
    z = np.array([[10., 20., 0., -10.], [10., 9., 8., 7.]])
    land = np.ones(z.shape, bool); land[0, 3] = False
    lake = np.zeros(z.shape, bool)
    return z, land, lake, [{'id': 7, 'cells': [0, 1, 2, 3], 'start': 0, 'end': 3}]


def test_local_climb_is_an_error_even_when_reach_ends_lower():
    row = channel_height_check(*fixture())
    assert row.status == 'error'
    assert row.evidence['uphill_dry_edges'] == 1
    assert row.evidence['maximum_dry_edge_rise_m'] == 10
    assert row.location == {'row': 0, 'column': 0}
    assert row.evidence['worst_edge'] == {'reach_id': 7, 'source_cell': 0, 'target_cell': 1, 'rise_m': 10.}


def test_lake_contacts_are_counted_without_claiming_their_head_is_valid():
    z, land, lake, reaches = fixture(); lake[0, 1] = True
    row = channel_height_check(z, land, lake, reaches)
    assert row.status == 'pass'
    assert row.evidence['assessed_dry_edges'] == 0
    assert row.evidence['water_contact_edges'] == 3
    assert 'separate water-head' in row.evidence['scope']


def test_missing_lake_mask_or_interior_paths_is_not_a_pass():
    z, land, lake, reaches = fixture()
    assert channel_height_check(z, land, None, reaches).status == 'warning'
    assert channel_height_check(z, land, lake, [{'start': 0, 'end': 2}]).status == 'warning'
    assert channel_height_check(z, land, lake, []).status == 'warning'
    # Existing proven errors still win over missing evidence on another reach.
    assert channel_height_check(z, land, lake, [*reaches, {'start': 4, 'end': 5}]).status == 'error'


def test_shared_directed_edges_are_not_double_counted_and_reverse_edges_are_distinct():
    z, land, lake, reaches = fixture()
    duplicate = {**reaches[0], 'id': 8}
    row = channel_height_check(z, land, lake, [*reaches, duplicate])
    assert row.evidence['unique_channel_edges'] == 3
    assert row.evidence['uphill_dry_edges'] == 1
    reverse = {'id': 9, 'path': np.array([2, 1])}
    assert channel_height_check(z, land, lake, [*reaches, reverse]).evidence['uphill_dry_edges'] == 2


@pytest.mark.parametrize('path', [[0, -1], [0, 999], [0., 1.], [True, False], [[0, 1]], None, 'bad'])
def test_malformed_paths_are_errors_not_omitted_reaches(path):
    z, land, lake, _ = fixture()
    assert channel_height_check(z, land, lake, [{'cells': path}]).status == 'error'


@pytest.mark.parametrize('field,value', [('z', np.full((2, 4), np.nan)),
    ('z', np.full((2, 4), 1e300)), ('z', np.ones((2, 4), complex)),
    ('z', np.ones(8)), ('land', np.ones((2, 4))), ('lake', np.zeros((2, 3), bool)),
    ('lake', np.zeros((2, 4), np.int8))])
def test_malformed_fields_are_errors(field, value):
    z, land, lake, reaches = fixture()
    values = {'z': z, 'land': land, 'lake': lake}; values[field] = value
    assert channel_height_check(values['z'], values['land'], values['lake'], reaches).status == 'error'


@pytest.mark.parametrize('scale', [0., 10000.])
def test_delivered_precision_and_height_tolerance_agree_for_live_and_saved(scale):
    z, land, lake, reaches = fixture()
    z[0, :3] = [scale, scale+.0004, scale-1.]
    live = channel_height_check(z, land, lake, reaches)
    saved = channel_height_check(z.astype('f4'), land, lake, reaches)
    assert live.to_dict() == saved.to_dict()
    assert live.status == 'pass'


def save(tmp_path):
    z, land, lake, reaches = fixture()
    fields = {'elevation': z.astype('f4'), 'land': land, 'lake': lake,
              'temp_annual': np.full(z.shape, 12.), 'temp_warmest': np.full(z.shape, 20.),
              'temp_coldest': np.full(z.shape, 4.), 'precip_annual': np.full(z.shape, 800.),
              'biome_id': np.full(z.shape, 12, np.int16),
              'depression_id': np.zeros(z.shape, np.int32),
              'salt_pan': np.ones(z.shape, bool)}
    np.savez(tmp_path/'world_data.npz', **fields)
    (tmp_path/'hydrology_graph.json').write_text(json.dumps({'river_reaches': reaches}))
    (tmp_path/'world_config.json').write_text(json.dumps({'width': 4, 'height': 2}))
    return fields, reaches


def test_live_saved_health_and_validator_share_every_edge_and_location(tmp_path):
    fields, reaches = save(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    grid = Grid(4, 2, CONFIG.radius_km)
    live = build_simulation_health(grid, replace(CONFIG, width=4, height=2),
        elevation=fields['elevation'].astype(float), land=fields['land'],
        arrays=fields, river_reaches=reaches)
    saved = build_saved_simulation_health(str(tmp_path))
    validated = validate_saved_world(tmp_path)
    checks = [next(row for row in report['checks'] if row['id'] == CHECK_ID)
              for report in (live, saved, validated)]
    assert all(row['status'] == 'error' for row in checks)
    assert checks[0]['evidence'] == checks[1]['evidence'] == checks[2]['evidence']
    assert not validated['passed']
    assert validated['integrity_passed']
    assert validated['dry_channel_consistency_passed'] is False
    assert checks[0]['location'] == checks[1]['location']
    assert live['counts']['physical_contradictions'] == saved['counts']['physical_contradictions'] == 1
    assert 'physical contradiction' in live['summary']
    assert checks[0]['location']['layer'] == 'relief'
    assert checks[2]['location'] == {'row': 0, 'column': 0}
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_older_healthy_report_gains_current_evidence_without_losing_or_writing_history(tmp_path):
    save(tmp_path)
    original = {'schema_version': 3, 'score': 95, 'status': 'review',
                'checks': [{'id': 'custom.recorded', 'status': 'warning', 'message': 'Retain this.'}],
                'comparison': {'score_delta': 5}}
    path = tmp_path/'simulation_health.json'; path.write_text(json.dumps(original))
    report = load_or_build_simulation_health(str(tmp_path))
    assert report['score'] == 77 and report['status'] == 'attention'
    assert report['counts']['errors'] == report['counts']['warnings'] == 1
    assert report['comparison'] == original['comparison']
    assert report['checks'][0]['id'] == 'custom.recorded'
    assert json.loads(path.read_text()) == original
    assert load_or_build_simulation_health(str(tmp_path)) == report


def test_publication_keeps_inspectable_physical_failure_but_never_calls_it_scientifically_passed(tmp_path):
    from world import publication
    save(tmp_path)
    publication.begin(tmp_path)
    record = publication.finish(tmp_path, summary=False)
    assert record['validation']['integrity_passed']
    assert not record['validation']['passed']
    assert record['validation']['dry_channel_consistency_passed'] is False
    assert record['validation']['physical_errors'][0]['id'] == CHECK_ID
    assert record['validation']['physical_errors'][0]['evidence']['uphill_dry_edges'] == 1
    assert publication.verify(tmp_path)['verified']


def test_publication_still_rejects_malformed_channel_evidence(tmp_path):
    from world import publication
    save(tmp_path)
    (tmp_path/'hydrology_graph.json').write_text(json.dumps({'river_reaches':[{'id':7,'cells':[0,999]}]}))
    validation = validate_saved_world(tmp_path)
    assert not validation['passed'] and not validation['integrity_passed']
    publication.begin(tmp_path)
    with pytest.raises(ValueError, match='publication validation failed'):
        publication.finish(tmp_path, summary=False)
