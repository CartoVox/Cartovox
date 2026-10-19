"""Comparison pictures use the same two fixed-terrain solves and shared scales."""

import base64
import io
import json
import shutil
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from world import climate_lab as lab


def pixels(uri):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(uri.split(',', 1)[1]))))


def test_absolute_maps_share_colours_and_difference_is_symmetric_without_mutation():
    before = np.array([[0., 10.], [20., 30.]])
    after = np.array([[10., 0.], [30., 20.]])
    land = np.zeros(before.shape, dtype=bool)
    original = [values.copy() for values in (before, after, land)]
    out = lab._comparison_maps(before, after, land, 'temp_annual')
    assert out['scale']['min'] == 0
    assert out['scale']['max'] == 30
    assert out['difference_scale']['min'] == -10
    assert out['difference_scale']['max'] == 10
    assert out['unit'] == '°C'
    assert out['extent'] == [-180, -90, 180, 90]
    assert out['projection'] == 'equirectangular'
    first, second, difference = [pixels(out[key]) for key in
                                 ('before_png', 'after_png', 'difference_png')]
    np.testing.assert_array_equal(first[0, 0], second[0, 1])
    np.testing.assert_array_equal(first[1, 1], second[1, 0])
    np.testing.assert_array_equal(difference[0, 0], [179, 56, 53])
    np.testing.assert_array_equal(difference[0, 1], [40, 98, 166])
    assert first.shape == (2, 2, 3)
    for values, saved in zip((before, after, land), original):
        np.testing.assert_array_equal(values, saved)


def test_zero_difference_is_neutral_and_rainfall_uses_annual_units():
    values = np.full((4, 8), 700.)
    out = lab._comparison_maps(values, values, np.zeros_like(values, dtype=bool), 'precip_annual')
    assert out['unit'] == 'mm/year'
    assert out['scale']['min'] == out['scale']['max'] == 700
    assert out['difference_scale']['min'] == out['difference_scale']['max'] == 0
    np.testing.assert_array_equal(pixels(out['difference_png']),
                                  np.broadcast_to([244, 243, 239], (4, 8, 3)))


def test_bad_fields_decline_to_draw_or_explain_misalignment():
    values = np.zeros((4, 8))
    missing = values.copy()
    missing[0, 0] = np.nan
    out = lab._comparison_maps(values, missing, values.astype(bool), 'temp_annual')
    assert out['available'] is False
    assert 'nonfinite' in out['note']
    with pytest.raises(ValueError, match='share the terrain grid'):
        lab._comparison_maps(values, values[:2], values.astype(bool), 'temp_annual')


def test_compare_adds_pictures_from_exactly_two_solves_with_identical_terrain(tmp_path, monkeypatch):
    from world import climate
    from tests.test_climate_lab import build_world
    build_world(str(tmp_path))
    data_before = (tmp_path / 'world_data.npz').read_bytes()
    config_before = (tmp_path / 'world_config.json').read_bytes()
    calls = []

    class Climate:
        def __init__(self, grid, cfg, elevation, land):
            self.cfg = cfg
            calls.append((elevation.copy(), land.copy(), cfg))

        def run(self):
            shape = calls[-1][0].shape
            return SimpleNamespace(temp_annual=np.full(shape, self.cfg.atmospheric_greenhouse_c),
                                   precip_annual=np.full(shape, 700.), ice_fraction=np.zeros(shape))

    monkeypatch.setattr(climate, 'Climate', Climate)
    out = lab.compare_climate(str(tmp_path), {'global_temperature_change_c': 5}, width=8, height=4)
    assert len(calls) == 2
    np.testing.assert_array_equal(calls[0][0], calls[1][0])
    np.testing.assert_array_equal(calls[0][1], calls[1][1])
    assert calls[1][2].atmospheric_greenhouse_c - calls[0][2].atmospheric_greenhouse_c == 5
    for row in out['comparisons']:
        if row['field'] == 'ice_fraction':
            assert 'maps' not in row
            continue
        assert row['maps']['available'] is True
        assert pixels(row['maps']['before_png']).shape == (4, 8, 3)
    assert next(row for row in out['comparisons'] if row['field'] == 'temp_annual')['mean_change'] == 5
    json.dumps(out, allow_nan=False)
    assert (tmp_path / 'world_data.npz').read_bytes() == data_before
    assert (tmp_path / 'world_config.json').read_bytes() == config_before


@pytest.mark.skipif(not shutil.which('node'), reason='node is required for the Climate Lab controller')
@pytest.mark.parametrize('kind', ['maps', 'legacy', 'malformed', 'unavailable'])
def test_browser_renders_real_maps_or_an_explanation_without_another_request(kind):
    from test_climate_lab_module import _run
    maps = lab._comparison_maps(np.zeros((4, 8)), np.ones((4, 8)),
                                np.zeros((4, 8), dtype=bool), 'temp_annual')
    row = {'field': 'temp_annual', 'label': 'Annual mean temperature', 'unit': 'C',
           'before_mean': 0, 'after_mean': 1}
    if kind == 'maps':
        row['maps'] = maps
    elif kind == 'malformed':
        row['maps'] = {**maps, 'before_png': 'javascript:alert(1)'}
    elif kind == 'unavailable':
        row['maps'] = {'available': False, 'note': 'Missing finite fields'}
    response = {'changed': {'global_temperature_change_c': {'from': 0, 'to': 1, 'change': 1}},
                'comparisons': [row], 'note': 'Fixed terrain'}
    result = _run(f"""
      const nodes = {{}};
      const node = id => nodes[id] ??= {{value:'', textContent:'', innerHTML:'',
        classList:{{contains(){{return true;}}, toggle(){{}}}}, setAttribute(){{}},
        addEventListener(){{}}, removeEventListener(){{}}}};
      node('climate-lab-parameter').value='global_temperature_change_c';
      node('climate-lab-value').value='1';
      const calls=[];
      const controller=climateLab.create({{document:{{getElementById:node}},
        state:{{activeWorldId:'w1'}}, displayMetricUnit:(value,unit)=>`${{value}} ${{unit}}`,
        requestConfirmation:async()=>{{calls.push('confirm');return true;}},
        startJob:()=>calls.push('start'),
        fetch:async url=>{{calls.push(url);return {{ok:true,json:async()=>({json.dumps(response)})}};}} }});
      controller.init();
      return controller.compare().then(()=>({{html:node('climate-lab-compare').innerHTML,
        calls,compared:controller.compared()}}));
    """)
    assert result['calls'] == ['/api/worlds/w1/climate-compare']
    assert result['compared'] == {'global_temperature_change_c': 1}
    assert '0 C → 1 C' in result['html']
    if kind == 'maps':
        assert result['html'].count('<img ') == 3
        for text in ('Current', 'Scenario', 'scenario − current', '°C', 'Comparison grid: 8 × 4'):
            assert text in result['html']
    else:
        assert '<img ' not in result['html']
        assert 'climate-comparison-unavailable' in result['html']
