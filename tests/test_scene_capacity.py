"""A 50,000-object scene with 1,000 artworks stays bounded and editable."""
import base64
import io
import json
import math
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from world import map_art, map_objects


SYMBOLS = ['tree', 'broadleaf_tree', 'mountain', 'hill', 'house', 'castle', 'ruins', 'marsh_reeds', 'camp', 'banner']
SHAPES = ['rectangle', 'ellipse', 'line', 'arrow', 'door']


def capacity_assets(count=1000, side=40):
    """Distinct noisy PNG stamps of about 6 KiB each: a thousand of them come
    close to the 8 MiB budget, the heaviest library a composition can hold."""
    rng = np.random.default_rng(1414)
    rows = []
    for index in range(count):
        tile = np.zeros((side, side, 4), np.uint8)
        tile[..., :3] = rng.integers(0, 256, (side, side, 3), dtype=np.uint8)
        yy, xx = np.indices((side, side))
        tile[..., 3] = np.where((yy - side / 2) ** 2 + (xx - side / 2) ** 2 < (side / 2 - 1) ** 2, 255, 0)
        stream = io.BytesIO()
        Image.fromarray(tile, 'RGBA').save(stream, format='PNG')
        rows.append({'id': f'art-{index}', 'name': f'Stamp {index}', 'pack': f'Pack {index % 8}',
                     'tags': 'capacity', 'data': map_art.PREFIX + base64.b64encode(stream.getvalue()).decode()})
    return rows


def capacity_objects(count=5000, assets=1000):
    """Mixed shapes, stamps, drawings, groups and masks spread across a sheet.

    Deterministic, so a measurement and a render hash can be repeated.
    """
    rng = np.random.default_rng(991)
    rows = []
    masks_left = 400  # the aggregate mask-point cap is shared by every object
    for i in range(count):
        roll = i % 20
        row = {**map_objects.DEFAULT, 'id': f'o-{i}', 'layer': ['base', 'ground', 'buildings', 'detail'][i % 4],
               'x': round(float(rng.uniform(1, 99)), 2), 'y': round(float(rng.uniform(1, 99)), 2),
               'size': round(float(rng.uniform(.4, 2.2)), 2), 'angle': round(float(rng.uniform(-180, 180)), 1)}
        if roll < 7:
            kind = SYMBOLS[i % len(SYMBOLS)]
            row.update(kind=kind, name=f'{kind.replace("_", " ").title()} {i}')
        elif roll < 12:
            row.update(kind='art', asset=f'art-{i % assets}', name=f'Stamp {i}')
        elif roll < 15:
            kind = SHAPES[i % len(SHAPES)]
            row.update(kind=kind, name=f'{kind.title()} {i}', aspect=round(float(rng.uniform(.5, 2)), 2),
                       fill='#c9b48a', texture=f'art-{i % assets}' if i % 60 == 12 else '')
        else:
            kind = 'polygon' if roll < 18 else 'path'
            count_points = int(rng.integers(4, 18))
            points = [[round(math.cos(k / count_points * math.tau) * float(rng.uniform(.4, 1)), 3),
                       round(math.sin(k / count_points * math.tau) * float(rng.uniform(.4, 1)), 3)]
                      for k in range(count_points)]
            row.update(kind=kind, name=f'Drawing {i}', points=points, fill='#8aa872' if kind == 'polygon' else 'none')
        if i % 7 == 0:
            outer = f'quarter-{i % 5}'
            row.update(group=outer, group_path=[outer, f'block-{i % 35}'] if i % 2 else [outer])
        if roll == 3 and masks_left >= 8:
            row['masks'] = [{'mode': 'erase', 'points': [[-.3, -.3], [0, 0], [.3, .2], [.5, .5]],
                             'width': .3, 'feather': .2, 'opacity': 1},
                            {'mode': 'restore', 'points': [[0, 0], [.1, .1], [.2, 0], [.3, -.1]],
                             'width': .2, 'feather': 0, 'opacity': 1}]
            masks_left -= 8
        if i % 250 == 5:
            row['clip'] = 'harbour'
        if i % 97 == 0:
            row['opacity'] = .6
        rows.append(row)
    return rows


def capacity_appearance(count=5000, assets=1000):
    layers = [{'id': 'base', 'name': 'Base', 'visible': True, 'locked': False},
              {'id': 'ground', 'name': 'Ground', 'visible': True, 'locked': False, 'opacity': .9},
              {'id': 'buildings', 'name': 'Buildings', 'visible': True, 'locked': False},
              {'id': 'detail', 'name': 'Detail', 'visible': True, 'locked': False, 'blend': 'multiply'}]
    painting = [{'id': f'paint-{k}', 'layer': 'ground', 'tool': 'brush', 'size': 1.5, 'opacity': .6, 'pressure': 'none',
                 'hardness': .5, 'grain': .2, 'color': '#6b8f4e',
                 'points': [[5 + k * .9, 10 + j * 2.0, 1] for j in range(30)]} for k in range(100)]
    return {'scene': {'space': 'local', 'canvas': 'square'},
            'assets': capacity_assets(assets), 'objects': capacity_objects(count, assets),
            'object_layers': layers,
            'object_groups': {'quarter-1': {'visible': True, 'locked': False, 'opacity': .8},
                              'quarter-2': {'visible': True, 'locked': False, 'clip': 'harbour'}},
            'clip_masks': [{'id': 'harbour', 'name': 'Harbour', 'points': [[10, 10], [90, 12], [85, 88], [12, 80]]}],
            'painting': painting,
            'page_labels': [{'text': f'Caption {k}', 'x': 2 + k * 1.9, 'y': 4 + (k % 10) * 9} for k in range(50)]}


INDEX_CHECK = r"""
const spatial = require(process.argv[1] + '/render-spatial.js');
let seed = 20260928; const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const report = {points: 0, boxes: 0, found: 0};
for (const height of [500, 1000, 1750]) {
  const items = Array.from({length: 1500}, (_, i) => ({id: 'o' + i, x: random() * 110 - 5, y: random() * 110 - 5,
    size: i % 97 === 0 ? 20 + random() * 80 : .25 + random() * 4, aspect: .25 + random() * 3.75, angle: random() * 360 - 180,
    flip: random() < .3, shear_x: i % 5 ? 0 : random() * 120 - 60, shear_y: i % 7 ? 0 : random() * 120 - 60,
    width: random() * 40, shadow_x: 0, shadow_y: 0, shadow_blur: 0, blur: i % 11 ? 0 : random() * 20}));
  const tracker = spatial.tracker({cell: 50});
  let index = tracker.sync(items, height);
  // Kept in step: move, replace and remove objects, then query again.
  for (let i = 0; i < 300; i++) items[i] = {...items[i], x: random() * 100, angle: random() * 360 - 180};
  items.splice(300, 100);
  index = tracker.sync(items, height);
  if (index.size !== items.length) throw Error('index lost track of objects');
  for (let q = 0; q < 400; q++) {
    const x = random() * 1100 - 50, y = random() * (height + 100) - 50;
    const brute = items.filter(item => spatial.hits(item, x, y, height)).map(item => item.id).sort();
    const found = [...index.point(x, y)].filter(id => spatial.hits(items.find(item => item.id === id), x, y, height)).sort();
    if (JSON.stringify(brute) !== JSON.stringify(found)) throw Error(`point ${x},${y}: ${brute} vs ${found}`);
    const boxBrute = items.filter(item => spatial.overlaps(spatial.reach(item, height), {left: x, top: y, right: x, bottom: y})).map(i => i.id).sort();
    if (JSON.stringify(boxBrute) !== JSON.stringify([...index.point(x, y)].sort())) throw Error('point candidates differ from brute force');
    report.points++; report.found += brute.length;
    const w = random() * 300, h = random() * 300, box = {left: x, top: y, right: x + w, bottom: y + h};
    const inBox = items.filter(item => spatial.meets(item, box, height)).map(item => item.id).sort();
    const viaIndex = [...index.search(box)].filter(id => spatial.meets(items.find(item => item.id === id), box, height)).sort();
    if (JSON.stringify(inBox) !== JSON.stringify(viaIndex)) throw Error('box selection differs from brute force');
    const near = items.filter(item => spatial.overlaps(spatial.reach(item, height), box)).map(item => item.id).sort();
    if (JSON.stringify(near) !== JSON.stringify([...index.search(box)].sort())) throw Error('box candidates differ from brute force');
    report.boxes++; report.found += inBox.length;
  }
}
// The exact tests agree with geometry: a square's own corners are on it,
// points just outside are not, and a box that only grazes a turned
// square's bounding box, but not the square, does not select it.
const item = {x: 50, y: 50, size: 2, aspect: 1, angle: 45, flip: false, shear_x: 0, shear_y: 0};
const [corner] = spatial.corners(item, 500);
if (!spatial.hits(item, corner[0] * .999 + 500 * .001, corner[1] * .999 + 250 * .001, 500)) throw Error('corner missed');
if (spatial.hits(item, 500 + 20, 250 + 20, 500)) throw Error('outside point hit');
const reachBox = spatial.boxOf(spatial.corners(item, 500));
if (spatial.meets(item, {left: reachBox.left, top: reachBox.top, right: reachBox.left + 2, bottom: reachBox.top + 2}, 500)) throw Error('grazing box selected a turned square');
process.stdout.write(JSON.stringify(report));
"""


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_spatial_index_finds_every_hit_the_brute_force_finds_and_no_more():
    web = Path(__file__).resolve().parents[1] / 'web'
    result = subprocess.run([shutil.which('node'), '-e', INDEX_CHECK, str(web)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['points'] == report['boxes'] == 1200 and report['found'] > 1000


def test_five_thousand_objects_and_a_thousand_artworks_save_small_and_read_back_whole(tmp_path, monkeypatch):
    from world import map_documents as docs, scene_projects as scenes, cartography, render_studio
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    folder = scenes.resolve(scenes.create('Crowded')['id'])
    value = docs.read_document(folder, 'composition')
    appearance = capacity_appearance()
    value['settings']['appearance'].update(appearance)
    value['settings']['layers'] = ['scene', 'objects', 'captions']
    saved = docs.save_document(folder, value)
    expected = cartography.clean_appearance({**value['settings']['appearance']}, render_studio.LAYER_IDS)
    assert saved['settings']['appearance']['objects'] == expected['objects']
    assert len(saved['settings']['appearance']['assets']) == map_art.MAX_ASSETS == 1000
    assert docs.read_document(folder, 'composition')['settings']['appearance']['objects'] == expected['objects']
    # Objects are kept as what differs from a new one: the composition data
    # of 5,000 objects is about 1 MB, still inside even the old 4 MiB cap.
    snapshot = max((folder / 'map_documents').glob('snapshot-*.json'), key=lambda path: path.stat().st_size)
    assert snapshot.stat().st_size < 1.5 * 1024 * 1024 < docs.MAX_SNAPSHOT_BYTES
    stored = json.loads(snapshot.read_text())['appearance']['objects']
    assert not any(row.get('stroke') == map_objects.DEFAULT['stroke'] for row in stored)
    assert sum(len(row) for row in stored) < 10 * len(stored) < sum(len(row) for row in expected['objects'])


def test_fifty_thousand_stamps_save_reload_and_render_on_both_sides_of_a_join(tmp_path, monkeypatch):
    from world import map_documents as docs, scene_projects as scenes, render_studio as rs
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    folder = scenes.resolve(scenes.create('City watch')['id'])
    doc = docs.read_document(folder, 'composition')
    appearance = doc['settings']['appearance']
    appearance.update(scene={'space':'local','canvas':'square'}, objects=[
        {'id':f'tree-{i}', 'name':f'Tree {i}', 'kind':'tree', 'size':.25, 'x':.2+(i%250)*.4,
         'y':.25+(i//250)*.5, 'angle':i%180, 'stroke':'#45331a'} for i in range(50000)])
    doc['settings']['layers'] = ['scene','objects']
    saved = docs.save_document(folder, doc)
    read = docs.read_document(folder,'composition')['settings']['appearance']
    assert len(read['objects']) == 50000
    assert read['objects'] == saved['settings']['appearance']['objects']
    assert max(f.stat().st_size for f in (folder/'map_documents').glob('snapshot-*.json')) > 4*1024**2
    # The densest sheet has a row on each side of this tile boundary.
    plan = rs.plan(folder, resolution=512, layers=['objects'], appearance=read)
    cache = {}
    for x in (0, 256):
        tile = dict(x=x,y=0,width=256,height=256)
        rgba = rs.render_tile(None, plan, 'objects', tile, cache=cache)
        assert rgba[:,:,3].any()


def test_group_clip_coverage_is_computed_once_per_window_and_draws_the_same(monkeypatch):
    from world import map_clips, render_studio as rs
    from test_object_capacity import thousand_objects
    objects = thousand_objects()
    for i, row in enumerate(objects):
        row['group'] = f'g{i % 3}'
    appearance = {'scene': {'space': 'local', 'canvas': 'square'}, 'objects': objects,
                  'object_groups': {'g1': {'visible': True, 'locked': False, 'clip': 'window'}},
                  'clip_masks': [{'id': 'window', 'name': 'Window', 'points': [[8, 8], [92, 14], [80, 90], [15, 75]]}]}
    plan = rs.plan('/nonexistent', resolution=512, layers=['scene', 'objects'], appearance=appearance)
    calls = []
    original = map_clips.coverage
    monkeypatch.setattr(map_clips, 'coverage', lambda *args: calls.append(1) or original(*args))
    map_clips._COVERAGES.clear()
    kept = rs.render_tile(None, plan, 'objects', rs.tile_grid(512, 512)[0])
    # The members of g1 are interleaved with the others: hundreds of runs,
    # one coverage.
    assert len(calls) == 1
    monkeypatch.setattr(map_clips, '_inside', lambda mask, origin, size, width, height:
                        np.asarray(original(mask, origin, size, width, height), dtype=np.uint16))
    fresh = rs.render_tile(None, plan, 'objects', rs.tile_grid(512, 512)[0])
    assert np.array_equal(kept, fresh) and kept[..., 3].any()


HISTORY_CHECK = r"""
const history = require(process.argv[1] + '/render-command-history.js');
const objects = Array.from({length: 5000}, (_, i) => ({id: 'o' + i, x: i % 100, y: i % 77, points: [[0, 0], [1, 1]], name: 'Tree ' + i}));
const art = 'data:image/png;base64,' + 'A'.repeat(8000);
let now = {appearance: {objects, assets: Array.from({length: 1000}, (_, i) => ({id: 'a' + i, data: art + i}))}};
const applied = [];
const timeline = history.create({apply: value => applied.push(value), limit: 40});
const states = [history.copy(now)];
for (let step = 0; step < 60; step++) {
  const next = history.copy(now);
  next.appearance.objects[step % 5000] = {...next.appearance.objects[step % 5000], x: 1000 + step};
  timeline.record('move', history.copy(now), history.copy(next));
  now = next; states.push(history.copy(now));
}
// Forty steps kept; undo walks back through all of them.
for (let i = 0; i < 40; i++) { timeline.undo(); }
const report = {undo: timeline.state().undoCount, redo: timeline.state().redoCount, applied: applied.length};
// Undo walked back exactly: each applied state equals the recorded one.
for (let i = 0; i < 40; i++) if (!history.same(applied[i], states[states.length - 2 - i])) throw Error('undo ' + i + ' differs');
// Handed-out states are copies: editing one leaves the history intact.
applied[0].appearance.objects[0].x = -1;
timeline.redo();
if (applied.at(-1).appearance.objects[0].x === -1) throw Error('history was edited through a copy');
// What is stored shares every unchanged part with its neighbour, and a
// state equal to the one before it is that state.
const a = history.copy(now), b = history.copy(now);
b.appearance.objects[3] = {...b.appearance.objects[3], x: -5};
const shared = history.share(a, b);
if (shared.appearance.objects[0] !== a.appearance.objects[0] || shared.appearance.assets !== a.appearance.assets) throw Error('unchanged parts were not shared');
if (shared.appearance.objects[3] === a.appearance.objects[3] || shared.appearance.objects[3].x !== -5) throw Error('the change was lost');
if (history.share(a, history.copy(a)) !== a) throw Error('an equal state was stored twice');
if (history.copy(a).appearance.assets[0].data !== a.appearance.assets[0].data) throw Error('artwork text was not shared');
// A row the editor has already copied and marked immutable must stay
// recognisable after it changes, or unrelated undos recheck every object.
const stamp = b.appearance.objects[3];
Object.defineProperty(stamp, history.SHARED, {value:true});
const moved = history.copy(history.share(a, b), true);
if (moved.appearance.objects[3] !== stamp) throw Error('the immutable copy was lost');
if (history.copy(moved).appearance.objects[3] === stamp) throw Error('a mutable copy aliases history');
process.stdout.write(JSON.stringify(report));
"""


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_undo_history_shares_unchanged_objects_and_hands_out_copies():
    web = Path(__file__).resolve().parents[1] / 'web'
    result = subprocess.run([shutil.which('node'), '-e', HISTORY_CHECK, str(web)], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'undo': 0, 'redo': 40, 'applied': 40}
