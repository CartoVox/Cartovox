"""Saved feature styles and boundaries obey composition coordinates."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import cartography as c, render_studio as rs
from test_render_studio import world


def test_landmark_styles_default_validate_and_preserve_unknown_ids():
    assert c.clean_appearance({}, rs.LAYER_IDS)['landmark_styles'] == {}
    spec = {'gone': {'visible': False, 'size': 2, 'color': '#AABBCC', 'symbol': 'square'}}
    clean = c.clean_appearance({'landmark_styles': spec}, rs.LAYER_IDS)
    assert clean['landmark_styles']['gone'] == {**spec['gone'], 'color': '#aabbcc'}


@pytest.mark.parametrize('spec', [{'size': 0}, {'color': 'red'}, {'visible': 1}, {'symbol': 'bad'}, {'opacity': .5}])
def test_invalid_individual_style_rejected(spec):
    with pytest.raises(ValueError):
        c.clean_appearance({'landmark_styles': {'pin': spec}}, rs.LAYER_IDS)


def test_individual_landmark_color_hidden_and_regional_transform():
    source = SimpleNamespace(columns=360, rows=180, cartography_lore={'routes': [], 'features': [
        {'id': 'a', 'category': 'wonders', 'lon': 10, 'lat': 20},
        {'id': 'b', 'category': 'passes', 'lon': 15, 'lat': 20}]})
    plan = {'resolution': {'width': 100, 'height': 100}, 'window': {'cells': [180, 60, 200, 80], 'whole_world': False},
            'appearance': {'layer_styles': {'landmarks': {'color': '#0000ff'}},
                           'landmark_styles': {'a': {'color': '#ff0000', 'symbol': 'square'}, 'b': {'visible': False}}}}
    window = SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(100, 100))
    pixels = c.landmarks(window, {})
    assert tuple(pixels[50, 50]) == (255, 0, 0, 255)
    assert not pixels[:, 70:, 3].any()
    window.origin = (40, 40); window.size = (20, 20)
    assert np.array_equal(c.landmarks(window, {}), pixels[40:60, 40:60])


def test_divisions_filter_and_authored_outline_seams(tmp_path):
    (tmp_path / 'overrides.json').write_text(json.dumps({'region_briefs': [
        {'id': 'r', 'lat': 0, 'lon': 179, 'shape': 'rect', 'lat_span_deg': 10, 'lon_span_deg': 8},
        {'id': 'disabled', 'lat': 0, 'lon': 0, 'radius_km': 100, 'enabled': False},
        {'id': 'circle', 'lat': 0, 'lon': 0, 'radius_km': 100}, None]}))
    source = SimpleNamespace(world_dir=tmp_path, radius_km=6371, cartography_lore={'features': [], 'routes': [
        {'category': 'divisions_2', 'segments': [[[0, 0], [1, 1]]]},
        {'category': 'roads', 'segments': [[[2, 2], [3, 3]]]}]})
    rows = c.lore_records(source, 'divisions')
    assert len(rows) == 3
    for row in rows:
        for segment in row['segments']:
            assert all(abs(b[0] - a[0]) <= 180 for a, b in zip(segment, segment[1:]))


def test_plan_exposes_landmark_catalog_and_empty_divisions(world):
    result = rs.plan(world, resolution=512, layers=['divisions', 'landmarks'])
    assert isinstance(result['landmark_editor'], list)
    assert [layer['id'] for layer in result['layers']] == ['divisions', 'landmarks']


def test_missing_or_malformed_authored_region_file_is_empty(tmp_path):
    source = SimpleNamespace(world_dir=tmp_path, radius_km=6100)
    assert c.authored_region_routes(source) == []
    (tmp_path / 'overrides.json').write_text('broken')
    assert c.authored_region_routes(source) == []
    (tmp_path / 'overrides.json').write_text('{"region_briefs": {}}')
    assert c.authored_region_routes(source) == []


def test_divisions_tiles_equal_sheet_and_crop_excludes_remote_route(tmp_path):
    source = SimpleNamespace(columns=360, rows=180, world_dir=tmp_path, cartography_lore={'features': [], 'routes': [
        {'category': 'divisions_1', 'segments': [[[0, 10], [10, 0]]]},
        {'category': 'provinces', 'segments': [[[-100, 10], [-90, 0]]]}]})
    plan = {'resolution': {'width': 100, 'height': 100}, 'window': {'cells': [180, 80, 190, 90], 'whole_world': False}, 'appearance': {}}
    window = SimpleNamespace(source=source, plan=plan, origin=(0, 0), size=(100, 100))
    sheet = c.routes(window, {}, 'divisions')
    assert sheet[50, 50, 3] > 0
    window.origin = (40, 40); window.size = (20, 20)
    assert np.array_equal(c.routes(window, {}, 'divisions'), sheet[40:60, 40:60])


def test_malformed_legacy_region_polygon_is_skipped(tmp_path):
    (tmp_path / 'overrides.json').write_text(json.dumps({'region_briefs': [
        {'lat': 0, 'lon': 0, 'shape': 'polygon', 'points': [None, None, None]},
        {'lat': 0, 'lon': 0, 'shape': 'rect', 'lat_span_deg': 'Infinity', 'lon_span_deg': 1}]}))
    assert c.authored_region_routes(SimpleNamespace(world_dir=tmp_path, radius_km=6100)) == []


def test_reserved_landmark_ids_rejected_in_browser_and_server():
    import shutil
    import subprocess
    from pathlib import Path
    for key in ('__proto__', 'constructor', 'prototype'):
        with pytest.raises(ValueError):
            c.clean_appearance({'landmark_styles': {key: {'size': 2}}}, rs.LAYER_IDS)
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    script = """
      const api = require(process.argv[1]), catalog = JSON.parse(process.argv[2]);
      for (const id of ['__proto__','constructor','prototype']) {
        const styles = Object.create(null); styles[id] = {size:2};
        const raw = {format:api.FORMAT,version:1,name:'reserved ID',settings:{...catalog.recipes[0],appearance:{landmark_styles:styles}}};
        let rejected = false; try { api.validate(raw,catalog); } catch (_) { rejected = true; }
        if (!rejected) throw Error('accepted reserved ID');
      }
      if (({}).size !== undefined) throw Error('prototype mutated');
      process.stdout.write('ok');
    """
    result = subprocess.run([node, '-e', script, str(Path(__file__).resolve().parents[1] / 'web' / 'render-recipes.js'), json.dumps(rs.catalog())], capture_output=True, text=True, check=True)
    assert result.stdout == 'ok'


@pytest.mark.parametrize('lat,lat_span,lon_span,expected_span', [(85, 30, 20, 20), (0, 20, 270, 270), (0, 20, 360, 360), (0, 20, 500, 360)])
def test_authored_rect_outline_matches_polar_and_wide_region_mask(tmp_path, lat, lat_span, lon_span, expected_span):
    raw = {'id': 'r', 'shape': 'rect', 'lat': lat, 'lon': 0, 'lat_span_deg': lat_span, 'lon_span_deg': lon_span}
    (tmp_path / 'overrides.json').write_text(json.dumps({'region_briefs': [raw]}))
    rows = c.authored_region_routes(SimpleNamespace(world_dir=tmp_path, radius_km=6100))
    assert len(rows) == 1
    segments = rows[0]['segments']
    assert all(-90 <= point[1] <= 90 for line in segments for point in line)
    assert max(point[1] for line in segments for point in line) == min(90, lat + lat_span / 2)
    horizontal_span = sum(abs(b[0] - a[0]) for line in segments for a, b in zip(line, line[1:]) if a[1] == b[1])
    assert horizontal_span == pytest.approx(2 * expected_span)
    if expected_span == 360:
        assert all(a[1] == b[1] for line in segments for a, b in zip(line, line[1:]))
    # Export is a view of the shape and does not rewrite author input.
    assert json.loads((tmp_path / 'overrides.json').read_text())['region_briefs'][0] == raw


def test_authored_regions_with_accented_names_survive_a_windows_locale(tmp_path, monkeypatch):
    # overrides.json is UTF-8 with ensure_ascii=False. Read with Windows'
    # cp1252 default, Á/ā/ō raise, and the outlines silently vanished.
    from pathlib import Path
    raw = {'id': 'r', 'shape': 'rect', 'lat': 10, 'lon': 20, 'lat_span_deg': 8,
           'lon_span_deg': 12, 'name': 'Ōstmark', 'text': 'Ásvaldā'}
    (tmp_path / 'overrides.json').write_text(
        json.dumps({'region_briefs': [raw]}, ensure_ascii=False), encoding='utf-8')
    read_text = Path.read_text
    monkeypatch.setattr(Path, 'read_text', lambda self, encoding=None, errors=None:
                        read_text(self, encoding=encoding or 'cp1252', errors=errors))
    rows = c.authored_region_routes(SimpleNamespace(world_dir=tmp_path, radius_km=6100))
    assert [row['name'] for row in rows] == ['Ōstmark']
    assert c.described_region_entries(tmp_path) == [{'id': 'r', 'name': 'Ōstmark'}]
