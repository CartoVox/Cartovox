"""Failed optional ground estimates remain distinguishable from absent scope."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import desert_ground as dg
from world.biomes import BIOME_INDEX
from world.campaign import _normalise_weather
from world.cell_inspector import inspect_world_cell
from world.cell_scope import cell_scope
from world.gazetteer import _climate_sections
from world.ground_forcing import ground_status, normalise_ground_status
from test_ground_forcing import build_world


def rewrite(path, fields):
    np.savez_compressed(path / 'world_data.npz', **fields)


def inspect(path):
    return inspect_world_cell(str(path), 11.25, 11.25)['climate']


def timeline():
    return [{'lat':11.25, 'lon':11.25, 'at_sea':False,
             'day_of_year':180, 'temperature_c':32}]


def test_actual_solver_failure_is_explained_in_inspector_scope_dossier_and_plan(tmp_path, monkeypatch):
    build_world(tmp_path)
    monkeypatch.setattr(dg, 'MAX_SPIN_UP_DAYS', 1)
    climate = inspect(tmp_path)
    assert climate['ground'] is None
    assert climate['ground_status'] == ground_status('nonconverged')
    with cell_scope(str(tmp_path)) as scope:
        assert inspect_world_cell(str(tmp_path),11.25,11.25,scope=scope)['climate'] == climate
    sections = _climate_sections(SimpleNamespace(still_sun=False), {'climate':climate},11.25,11.25)
    fact = next(fact for section in sections for fact in section['facts'] if fact['label']=='Ground underfoot')
    assert fact['value'] == ground_status('nonconverged')['note']
    rows = timeline()
    summary = dg.annotate_journey(str(tmp_path), rows, lambda day:.5)
    assert summary['ground_status'] == climate['ground_status']
    assert 'ground_midday_c' not in rows[0]
    assert 'ground_days' not in summary and 'scorching_ground_days' not in summary
    record = _normalise_weather(summary)
    assert record['ground_status'] == summary['ground_status']
    assert _normalise_weather(record) == record


@pytest.mark.parametrize('missing', ['temp_warmest', 'temp_coldest'])
def test_missing_climate_does_not_look_like_a_solver_failure(tmp_path, missing):
    fields = build_world(tmp_path)
    fields.pop(missing)
    rewrite(tmp_path, fields)
    climate = inspect(tmp_path)
    assert climate['ground'] is None
    assert climate['ground_status'] == ground_status('missing_climate')


def test_invalid_orbit_is_not_claimed_to_be_an_unsettled_cycle(tmp_path):
    fields = build_world(tmp_path)
    fields['orbital_obliquity_deg'] = np.array([float('nan')])
    rewrite(tmp_path, fields)
    assert inspect(tmp_path)['ground_status'] == ground_status('invalid_inputs')


@pytest.mark.parametrize('water', [False, True])
def test_inapplicable_surfaces_do_not_call_the_optional_solver(tmp_path, monkeypatch, water):
    fields = build_world(tmp_path)
    fields.pop('ground_surface')
    fields['biome_id'][:] = BIOME_INDEX['temperate_forest']
    if water:
        fields['land'][:] = False
        fields['elevation'][:] = -500
    rewrite(tmp_path, fields)
    def forbidden(*args, **kwargs):
        raise AssertionError('Inapplicable surface called the ground solver')
    monkeypatch.setattr(dg, 'cell_ground', forbidden)
    assert inspect(tmp_path)['ground_status'] == ground_status('water_surface' if water else 'shaded_or_wet')


def test_missing_journey_classification_has_no_invented_zero_hazard(tmp_path):
    fields = build_world(tmp_path)
    fields.pop('biome_id')
    rewrite(tmp_path, fields)
    summary = dg.annotate_journey(str(tmp_path),timeline(),lambda day:.5)
    assert summary == {'ground_status':ground_status('missing_biome')}


def test_unrelated_solver_errors_are_not_swallowed(tmp_path, monkeypatch):
    build_world(tmp_path)
    def broken(*args, **kwargs):
        raise RuntimeError('Unexpected implementation defect')
    monkeypatch.setattr(dg, 'ground_day_night', broken)
    with pytest.raises(RuntimeError,match='Unexpected implementation defect'):
        dg.annotate_journey(str(tmp_path),timeline(),lambda day:.5)


@pytest.mark.parametrize('replacement', ['nonconverged','missing','sea','forest'])
def test_repeated_annotation_cannot_retain_a_previous_ground_temperature(tmp_path, monkeypatch, replacement):
    fields=build_world(tmp_path)
    rows=timeline()
    dg.annotate_journey(str(tmp_path),rows,lambda day:.5)
    assert 'ground_midday_c' in rows[0]
    if replacement=='nonconverged':
        monkeypatch.setattr(dg,'MAX_SPIN_UP_DAYS',1)
    elif replacement=='missing':
        fields.pop('biome_id')
        rewrite(tmp_path,fields)
    elif replacement=='sea':
        rows[0]['at_sea']=True
    else:
        fields.pop('ground_surface')
        fields['biome_id'][:]=BIOME_INDEX['temperate_forest']
        rewrite(tmp_path,fields)
    dg.annotate_journey(str(tmp_path),rows,lambda day:.5)
    assert not any(key=='ground' or key.startswith('ground_') for key in rows[0])


@pytest.mark.parametrize('value', [None, {}, [], {'reason':[]}, {'reason':'unknown'},
    {'status':'available','reason':'nonconverged'}])
def test_legacy_and_malformed_status_does_not_gain_a_reason(value):
    assert normalise_ground_status(value) is None
    assert 'ground_status' not in _normalise_weather({'ground_status':value})


def test_status_note_is_canonical_and_independently_copied():
    status = {**ground_status('nonconverged'), 'note':'Invented success'}
    record = _normalise_weather({'ground_status':status})
    status['reason'] = 'available'
    assert record['ground_status'] == ground_status('nonconverged')


def test_optional_failure_does_not_discard_valid_route_weather(tmp_path, monkeypatch):
    from test_weather_route import build_world as route_world
    from world.weather_route import route_weather
    route_world(str(tmp_path))
    with np.load(tmp_path/'world_data.npz') as data:
        fields={key:data[key] for key in data.files}
    fields['biome_id']=np.full(fields['land'].shape,BIOME_INDEX['hot_desert'])
    fields['aridity']=np.full(fields['land'].shape,.1)
    rewrite(tmp_path,fields)
    monkeypatch.setattr(dg,'MAX_SPIN_UP_DAYS',1)
    result=route_weather(str(tmp_path),[[-75,30],[-65,30]],8,mode='foot',frequency=0,sweep=4)
    assert result['available'] and len(result['sweep'])==4
    summary=result['chosen']['summary']
    assert summary['ground_status']==ground_status('nonconverged')
    assert 'scorching_ground_days' not in summary
    assert all('ground_midday_c' not in row for row in result['chosen']['timeline'])
