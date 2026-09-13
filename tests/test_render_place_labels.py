"""Place lettering edits never change the identity or position of a world feature."""
import hashlib
from pathlib import Path

import numpy as np
import pytest

from world import cartography as cart, render_studio as rs
from test_render_studio import world


def edited(world, **values):
    source = rs.Source(world)
    record = rs._label_records(source)[0][0]
    item = {'id': record['id'], 'token': cart.label_identity(record), **values}
    return {'label_edits': {'world': Path(world).name, 'items': [item]}}


def test_place_editor_exposes_stable_identities_across_output_sizes(world):
    small = rs.plan(world, resolution=256)['label_editor']
    large = rs.plan(world, resolution=1024)['label_editor']
    assert small['places'] == large['places']
    assert small['world'] == Path(world).name
    assert small['places'][0]['id'] == 'C1'


def test_manual_text_keeps_the_feature_at_its_saved_location(world):
    source = rs.Source(world)
    original = rs._label_records(source)[0][0]
    appearance = edited(world, text='The <Hidden> Capital', x=75, y=75, size=2, font='italic')
    records, _, context = cart.label_context(source, appearance, 512)
    result, _ = rs.place_labels(records, {}, columns=source.columns, rows=source.rows, sheet_width=512, sheet_height=256)
    placed = next(p for p in result if p['id'] == original['id'])
    assert placed['name'] == 'The <Hidden> Capital'
    assert (placed['column'], placed['row']) == (original['column'], original['row'])
    assert (placed['text_x'], placed['text_y']) == (384, 192)
    assert placed['font'] == 'italic'
    assert context['ignored'] == 0
    tile = rs.tile_grid(512)[0]
    baseline = rs.plan(world, resolution=512, layers=['settlements'])
    changed = rs.plan(world, resolution=512, layers=['settlements'], appearance=appearance)
    assert np.array_equal(rs.render_tile(source, baseline, 'settlements', tile), rs.render_tile(source, changed, 'settlements', tile))


def test_hidden_labels_and_stale_edits_are_reported(world):
    source = rs.Source(world)
    appearance = edited(world, hidden=True)
    records, _, context = cart.label_context(source, appearance, 512)
    assert all(r['id'] != 'C1' for r in records)
    assert context['hidden'] == 1
    source.summary['names']['cities']['C1'] = 'A new canonical name'
    records, _, context = cart.label_context(source, appearance, 512)
    assert next(r for r in records if r['id'] == 'C1')['name'] == 'A new canonical name'
    assert context['ignored'] == 1 and context['note']
    appearance['label_edits']['world'] = 'another-world'
    records, _, context = cart.label_context(rs.Source(world), appearance, 512)
    assert any(r['id'] == 'C1' for r in records)
    assert context['ignored'] == 1


@pytest.mark.parametrize('size', [1, 4])
def test_moved_label_and_its_original_dot_are_seamless_across_tiles(world, size):
    appearance = edited(world, text='Faraway name', x=50, y=50, size=size)
    appearance['layer_styles'] = {'labels': {'size': size, 'halo_width': 4}}
    plan = rs.plan(world, resolution=512, layers=['labels'], appearance=appearance)
    source = rs.Source(world)
    whole = rs.render_tile(source, plan, 'labels', rs.tile_grid(512, 512)[0])
    tiled = np.zeros_like(whole)
    cache = {}
    for tile in rs.tile_grid(512, 128):
        pixels = rs.render_tile(source, plan, 'labels', tile, cache=cache)
        tiled[tile['y']:tile['y']+tile['height'], tile['x']:tile['x']+tile['width']] = pixels
    assert np.array_equal(whole, tiled)


def test_label_edits_roundtrip_with_the_manifest_without_changing_world(world, tmp_path):
    root = Path(world)
    before = {p.name: hashlib.sha256(p.read_bytes()).digest() for p in root.iterdir() if p.is_file()}
    appearance = edited(world, text='CartoVox <Capital>', font='display', size=1.8, x=40, y=30)
    first = rs.render(world, str(tmp_path/'first'), resolution=512, layers=['labels'], appearance=appearance)
    second = rs.render(world, str(tmp_path/'second'), resolution=512, layers=['labels'], appearance=first['appearance'])
    assert first['appearance']['label_edits'] == appearance['label_edits']
    assert np.array_equal(np.asarray(rs.flatten(first, str(tmp_path/'first'))), np.asarray(rs.flatten(second, str(tmp_path/'second'))))
    assert all(hashlib.sha256(root.joinpath(name).read_bytes()).digest() == digest for name, digest in before.items())


@pytest.mark.parametrize('values', [{'x': -1, 'y': 1}, {'x': 1}, {'font': 'comic'}, {'size': 0},
    {'hidden': 'yes'}, {'text': '<script>\n'}, {'text': ''}, {'text': 'x'*161}, {'token': 'bad'}, {'id': '../bad'}])
def test_invalid_place_edits_are_rejected(world, values):
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance=edited(world, **values))


def test_duplicate_place_edits_are_rejected(world):
    appearance = edited(world, hidden=True)
    appearance['label_edits']['items'] *= 2
    with pytest.raises(ValueError):
        rs.plan(world, resolution=256, appearance=appearance)


def test_browser_place_edit_validation_matches_server(world):
    import json
    import shutil
    import subprocess
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    value = edited(world, text='The <Capital>', x=25, y=30, size=1.5, font='italic')['label_edits']
    script = """
      const api = require(process.argv[1]);
      const input = JSON.parse(process.argv[2]);
      const valid = api.validate(input);
      const invalid = [
        {...input,items:[...input.items,...input.items]},
        {...input,world:''},
        ...[{hidden:'yes'},{font:'bad'},{text:' '},{size:0},{token:'bad'},{x:101}].map(change => ({...input,items:[{...input.items[0],...change}]}))
      ];
      if (invalid.some(value => {try {api.validate(value);return true;}catch (_) {return false;}})) throw Error('Invalid edits accepted');
      process.stdout.write(JSON.stringify(valid));
    """
    module = Path(__file__).resolve().parents[1] / 'web/render-place-labels.js'
    output = subprocess.run([node, '-e', script, str(module), json.dumps(value)], text=True, capture_output=True, check=True)
    assert json.loads(output.stdout) == cart.clean_label_edits(value)
