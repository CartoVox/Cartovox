"""Linked structure copies (C-19): resolution, overrides that survive updates,
detaching, library versions and updates across every saved map, in Python and
in the browser module under the same numbers."""
import copy
import json
import math
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from world import (cartography, map_documents as docs, map_objects, render_studio, structure_library as lib,
                   structure_links as links, vtt_export)
from test_map_objects import item, png_asset
from test_render_studio import world  # noqa: F401  (fixture)

NODE = shutil.which('node')
WEB = Path(__file__).resolve().parents[1] / 'web'
node_only = pytest.mark.skipif(not NODE, reason='Node required')


def structure(name='Gatehouse'):
    """Three parts: a tinted roof, an ink-only line and a textured wall, in two groups."""
    return dict(format='atlas-map-structure', version=1, name=name, canvas_height=1000, assets=[png_asset()], objects=[
        item(id='wall', kind='rectangle', x=40, y=50, size=6, aspect=2, fill='#a0a0a0', stroke='#303030', texture='art-1',
             group='outer'),
        item(id='roof', kind='polygon', x=60, y=45, size=4, angle=15, fill='#aa4422', stroke='#221100',
             points=[[-1, 1], [0, -1], [1, 1]], group='outer', group_path=['outer', 'top']),
        item(id='line', kind='line', x=50, y=60, size=3, fill='none', stroke='#112233')])


def counter():
    serial = iter(range(1, 10 ** 6))
    return lambda: f'fresh-{next(serial)}'


def place(spec, where, **options):
    spec = lib.clean_structure(spec)
    return links.resolve(spec, where, link_id='link-1', group='copy-1', structure='structure_' + '1' * 32,
                         digest='a' * 64, new_id=counter(), **options)


def appearance_of(result):
    return {'objects': result['objects'], 'assets': result['assets'], 'structure_links': [result['link']]}


def canvas(height, point):
    return point[0] * 10, point[1] * height / 100


# ---------------------------------------------------------------------------
# Resolution and the pose read back from the parts
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('height', [500, 1000, 1500])
@pytest.mark.parametrize('where', [dict(x=50, y=50, scale=1, rotation=0), dict(x=30, y=62, scale=1.7, rotation=-35),
                                   dict(x=71, y=40, scale=.6, rotation=170)])
def test_resolve_then_pose_reads_back_the_same_pose(height, where):
    result = place(structure(), where, height=height)
    spec = lib.clean_structure(structure())
    # Parts keep their shape relative to each other: a similarity in canvas units.
    a = math.radians(where['rotation'])
    for part, original in zip(result['objects'], spec['objects']):
        assert part['size'] == pytest.approx(original['size'] * where['scale'])
        assert part['angle'] == pytest.approx(links.norm_angle(original['angle'] + where['rotation']))
    anchors = links.anchors(spec)
    for part, anchor in zip(result['objects'], anchors):
        x, y = canvas(height, (part['x'], part['y']))
        assert x == pytest.approx(where['x'] * 10 + where['scale'] * (anchor['x'] * math.cos(a) - anchor['y'] * math.sin(a)))
        assert y == pytest.approx(where['y'] * height / 100 + where['scale'] * (anchor['x'] * math.sin(a) + anchor['y'] * math.cos(a)))
    got = links.pose(result['link'], result['objects'], height)
    assert got == pytest.approx(where)
    # Every part is grouped under the copy, named after the structure; inner groups are fresh.
    assert all(part['group'] == 'copy-1' for part in result['objects'])
    assert result['objects'][1]['group_path'][:1] == ['copy-1'] and 'outer' not in result['objects'][1]['group_path']
    assert result['objects'][0]['group_names'][0] == 'Gatehouse'
    assert map_objects.clean_objects(result['objects'], result['assets'])
    assert links.clean(result['link'] and [result['link']], result['objects']) == [result['link']]


def test_a_copy_that_would_leave_the_sheet_is_moved_back_and_says_so():
    result = place(structure(), dict(x=1, y=99, scale=1, rotation=0))
    assert result['adjusted']
    assert all(0 <= part['x'] <= 100 and 0 <= part['y'] <= 100 for part in result['objects'])
    with pytest.raises(ValueError, match='too large'):
        place(structure(), dict(x=50, y=50, scale=4, rotation=0), height=500)
    with pytest.raises(ValueError, match='10%'):
        place(structure(), dict(x=50, y=50, scale=5, rotation=0))


def test_tint_mixes_fill_and_ink_but_leaves_none_alone():
    result = place(structure(), dict(x=50, y=50, scale=1, rotation=0), tint='#0000ff', strength=.5)
    wall, roof, line = result['objects']
    assert wall['fill'] == links.tinted('#a0a0a0', '#0000ff', .5) == '#5050d0'
    assert line['fill'] == 'none' and line['stroke'] == links.tinted('#112233', '#0000ff', .5)
    assert result['link']['members'][0]['fill'] == '#a0a0a0'  # the structure's own colour is remembered


# ---------------------------------------------------------------------------
# Updates keep what the author did to the copy
# ---------------------------------------------------------------------------

def moved(objects, height, dx, dy, turn, factor, pivot):
    """The editor's own group transform: rotate and scale about a pivot in canvas units."""
    a = math.radians(turn)
    out = []
    for part in objects:
        x, y = canvas(height, (part['x'], part['y']))
        x, y = x - pivot[0], y - pivot[1]
        x, y = pivot[0] + factor * (x * math.cos(a) - y * math.sin(a)) + dx, pivot[1] + factor * (x * math.sin(a) + y * math.cos(a)) + dy
        out.append({**part, 'x': x / 10, 'y': y * 100 / height, 'size': part['size'] * factor,
                    'angle': links.norm_angle(part['angle'] + turn)})
    return out


def version_two():
    spec = structure()
    spec['objects'][1]['fill'] = '#336699'     # the library recolours the roof
    spec['objects'][1]['x'] = 62               # and nudges it
    del spec['objects'][2]                     # drops the line
    spec['objects'].append(item(id='flag', kind='banner', x=45, y=40, size=2, fill='#ffcc00', stroke='#000000'))
    return spec


def test_update_keeps_pose_tint_and_hand_picked_colours_and_replaces_the_rest():
    height = 500
    first = place(structure(), dict(x=40, y=50, scale=1, rotation=0), height=height, tint='#00ff00', strength=.25)
    appearance = {**appearance_of(first), 'object_layers': map_objects.DEFAULT_LAYERS, 'scene': {}}
    # The author turns and grows the copy with the ordinary tools, recolours
    # the wall's ink by hand, and changes the roof's opacity (not kept).
    parts = moved(appearance['objects'], height, 80, -20, 30, 1.5, (400, 250))
    parts[0]['stroke'] = '#ff00ff'
    parts[1]['opacity'] = .3
    appearance['objects'] = [item(id='before'), *parts, item(id='after')]
    where = links.pose(first['link'], appearance['objects'], height)
    updated, adjusted = links.update(appearance, [], 'link-1', lib.clean_structure(version_two()), 'b' * 64,
                                     new_id=counter())
    assert not adjusted
    objects = updated['objects']
    assert [o['id'] for o in objects][0] == 'before' and objects[-1]['id'] == 'after'  # stacking kept
    by_source = {m['source']: next(o for o in objects if o['id'] == m['id']) for m in updated['structure_links'][0]['members']}
    assert set(by_source) == {'wall', 'roof', 'flag'}
    assert by_source['wall']['id'] == parts[0]['id'] and by_source['roof']['id'] == parts[1]['id']
    assert not any(o['id'] == parts[2]['id'] for o in objects)  # the dropped line is gone
    assert by_source['wall']['stroke'] == '#ff00ff'                                   # hand-picked ink kept
    assert by_source['wall']['fill'] == links.tinted('#a0a0a0', '#00ff00', .25)       # tint kept
    assert by_source['roof']['fill'] == links.tinted('#336699', '#00ff00', .25)       # library colour, tinted
    assert by_source['roof']['opacity'] == 1                                          # other part edits replaced
    assert by_source['flag']['fill'] == links.tinted('#ffcc00', '#00ff00', .25)
    after = links.pose(updated['structure_links'][0], objects, height)
    assert after['scale'] == pytest.approx(where['scale']) and after['rotation'] == pytest.approx(where['rotation'])
    assert updated['structure_links'][0]['digest'] == 'b' * 64
    # The appearance cleans as a whole, links included.
    cleaned = cartography.clean_appearance(updated, render_studio.LAYER_IDS)
    assert cleaned['structure_links'] == updated['structure_links']


def test_updating_an_unchanged_version_leaves_the_copy_where_it_is():
    first = place(structure(), dict(x=33, y=55, scale=1.2, rotation=48), height=500)
    appearance = appearance_of(first)
    again, _ = links.update(appearance, [], 'link-1', lib.clean_structure(structure()), 'a' * 64, new_id=counter())
    for before, after in zip(first['objects'], again['objects']):
        assert after['id'] == before['id']
        for key in ('x', 'y', 'size', 'angle'):
            assert after[key] == pytest.approx(before[key], abs=1e-9)
        assert after['fill'] == before['fill'] and after['stroke'] == before['stroke']


def test_detach_keeps_the_parts_and_forgets_the_link():
    first = place(structure(), dict(x=50, y=50, scale=1, rotation=0))
    appearance = appearance_of(first)
    plain = links.detach(appearance, 'link-1')
    assert plain['objects'] == appearance['objects'] and plain['structure_links'] == []
    with pytest.raises(ValueError, match='no longer on this map'):
        links.update(plain, [], 'link-1', lib.clean_structure(structure()), 'b' * 64)


@pytest.mark.parametrize('change,message', [
    (lambda a: a['structure_links'][0]['members'].append({**a['structure_links'][0]['members'][0], 'source': 'x'}), 'one linked copy part'),
    (lambda a: a['structure_links'][0].update(digest='nope'), 'version'),
    (lambda a: a['structure_links'][0].update(structure='structure_x'), 'library structure'),
    (lambda a: a['structure_links'][0]['members'][0].update(id='gone'), 'not on the map'),
    (lambda a: a['structure_links'][0].update(extra=1), 'invalid linked'),
    (lambda a: a['structure_links'][0].update(tint='red'), 'tint'),
])
def test_invalid_links_are_refused(change, message):
    appearance = appearance_of(place(structure(), dict(x=50, y=50, scale=1, rotation=0)))
    change(appearance)
    with pytest.raises(ValueError, match=message):
        links.clean(appearance['structure_links'], appearance['objects'])


def test_linked_copies_draw_exactly_as_their_parts_everywhere(world):
    """Nothing to resolve at draw time: the sheet, its SVG, scene heights and
    the tabletop export all see a copy's parts, link or no link."""
    from types import SimpleNamespace
    from world import scene_height
    result = place(structure(), dict(x=50, y=50, scale=2, rotation=20), height=1000)
    for part in result['objects']:
        part['height'] = 12
    scene = {'space': 'local', 'canvas': 'square'}
    with_links = cartography.clean_appearance({**appearance_of(result), 'scene': scene}, render_studio.LAYER_IDS)
    without = {**with_links, 'structure_links': []}
    assert map_objects.svg_document(with_links, 640, 640) == map_objects.svg_document(without, 640, 640)
    assert vtt_export.scene_features(with_links) == vtt_export.scene_features(without)
    assert vtt_export.scene_features(with_links)[0]['features']
    pictures = []
    for appearance in (with_links, without):
        plan = render_studio.plan(world, resolution=512, layers=['scene', 'objects'], appearance=appearance)
        source = render_studio.Source(world)
        tile = render_studio.tile_grid(512)[0]
        pictures.append((render_studio.render_tile(source, plan, 'objects', tile),
                         scene_height.render(SimpleNamespace(plan=plan, size=(512, 512), origin=(0, 0)), {})))
    assert np.array_equal(pictures[0][0], pictures[1][0]) and pictures[0][0][..., 3].any()
    assert np.array_equal(pictures[0][1], pictures[1][1])


# ---------------------------------------------------------------------------
# JS and Python agree
# ---------------------------------------------------------------------------

def run_node(script, payload):
    source = json.dumps(payload)
    result = subprocess.run([NODE, '-e', """
      const links=require(process.argv[1]),input=JSON.parse(process.argv[2]);
      let serial=0;const counter=()=>{serial=0;return ()=>`fresh-${++serial}`;};
    """ + script, str(WEB / 'render-structure-links.js'), source], text=True, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def close(a, b):
    if isinstance(a, dict):
        assert set(a) == set(b), (set(a) ^ set(b))
        for key in a:
            close(a[key], b[key])
    elif isinstance(a, list):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            close(x, y)
    elif isinstance(a, (int, float)) and not isinstance(a, bool):
        assert a == pytest.approx(b, abs=1e-9)
    else:
        assert a == b


@node_only
@pytest.mark.parametrize('where,height,tint', [(dict(x=50, y=50, scale=1, rotation=0), 500, ('', 0)),
                                               (dict(x=20, y=70, scale=1.3, rotation=-120), 1000, ('#4080c0', .6)),
                                               (dict(x=2, y=2, scale=.5, rotation=179.5), 1500, ('#ffffff', 1))])
def test_browser_resolve_pose_and_update_match_python(where, height, tint):
    spec = lib.clean_structure(structure())
    python = links.resolve(spec, where, link_id='link-1', group='copy-1', structure='structure_' + '1' * 32,
                           digest='a' * 64, new_id=counter(), height=height, tint=tint[0], strength=tint[1])
    browser = run_node("""
      const {spec,where,height,tint}=input;
      const out=links.resolve(spec,where,{linkId:'link-1',group:'copy-1',structure:'structure_'+'1'.repeat(32),digest:'a'.repeat(64),newId:counter(),height,tint:tint[0],strength:tint[1]});
      process.stdout.write(JSON.stringify(out));
    """, dict(spec=spec, where=where, height=height, tint=tint))
    close(python, browser)
    # The author moves the copy and recolours a part; the next version lays down alike.
    appearance = appearance_of(python)
    appearance['objects'] = moved(appearance['objects'], height, -30, 15, 12, .8, (500, height / 2))
    appearance['objects'][0]['fill'] = '#010203'
    newer = lib.clean_structure(version_two())
    py_pose = links.pose(python['link'], appearance['objects'], height)
    py_update, py_adjusted = links.update({**appearance, 'scene': {'space': 'local', 'canvas': {500: '2:1', 1000: '1:1', 1500: '2:3'}[height]}},
                                          [], 'link-1', newer, 'b' * 64, new_id=counter())
    js = run_node("""
      const {appearance,newer,height,link}=input;
      const pose=links.pose(link,appearance.objects,height);
      const out=links.update(appearance,'link-1',newer,'b'.repeat(64),{height,newId:counter()});
      process.stdout.write(JSON.stringify({pose,objects:out.objects,assets:out.assets,links:out.links,adjusted:out.adjusted}));
    """, dict(appearance=appearance, newer=newer, height=height, link=python['link']))
    close(py_pose, js['pose'])
    close(py_update['objects'], js['objects'])
    close(py_update['assets'], js['assets'])
    close(py_update['structure_links'], js['links'])
    assert py_adjusted == js['adjusted']
    # Both sides accept each other's links.
    run_node("links.validate(input.links,input.objects);process.stdout.write('1')",
             dict(links=py_update['structure_links'], objects=py_update['objects']))


@node_only
def test_browser_transform_keeps_nudges_and_capture_round_trips():
    spec = lib.clean_structure(structure())
    first = links.resolve(spec, dict(x=45, y=50, scale=1, rotation=0), link_id='link-1', group='copy-1',
                          structure='structure_' + '1' * 32, digest='a' * 64, new_id=counter(), height=500)
    appearance = appearance_of(first)
    appearance['objects'][1]['x'] += 1.5   # a nudged roof
    result = run_node("""
      const {appearance}=input,height=500;
      const moved=links.transform(appearance,'link-1',{x:55,y:45,scale:1.25,rotation:30,tint:'#000000',strength:.5},height);
      const after={...appearance,objects:moved.objects,structure_links:moved.links};
      const pose=links.pose(after.structure_links[0],after.objects,height);
      // Saving the copy's parts as a structure and laying it down again changes nothing.
      const captured=links.capture(after,'link-1',after.objects,height);
      const where=links.recentred(pose,captured,height);
      const again=links.update(after,'link-1',captured,'c'.repeat(64),{height,where});
      process.stdout.write(JSON.stringify({pose,moved:after.objects,captured,again:again.objects}));
    """, dict(appearance=appearance))
    assert result['pose'] == pytest.approx(dict(x=55, y=45, scale=1.25, rotation=30))
    # The nudge travelled with the copy: the roof is still offset from where resolve would put it.
    fresh = links.resolve(spec, result['pose'], link_id='link-1', group='copy-1', new_id=counter(), height=500)
    assert abs(fresh['objects'][1]['x'] - result['moved'][1]['x']) > .5
    # Tinted parts took the new tint; the captured structure has the untinted colours.
    assert result['moved'][0]['fill'] == links.tinted('#a0a0a0', '#000000', .5)
    assert [o['fill'] for o in result['captured']['objects']] == ['#a0a0a0', '#aa4422', 'none']
    assert [o['id'] for o in result['captured']['objects']] == ['wall', 'roof', 'line']
    lib.clean_structure(result['captured'])
    for before, after in zip(result['moved'], result['again']):
        assert after['id'] == before['id']
        for key in ('x', 'y', 'size', 'angle'):
            assert after[key] == pytest.approx(before[key], abs=1e-6)
        assert after['fill'] == before['fill']


# ---------------------------------------------------------------------------
# Library versions and every saved map on the device
# ---------------------------------------------------------------------------

@pytest.fixture
def device(tmp_path, monkeypatch):
    from world import paths, scene_projects
    monkeypatch.setattr(lib, 'data_root', lambda: tmp_path)
    monkeypatch.setattr(paths, 'data_root', lambda: tmp_path)
    monkeypatch.setattr(scene_projects, 'data_root', lambda: tmp_path)
    return tmp_path


def saved_map(folder, entry, identifier, where, height=500, extra=()):
    spec = lib.read(entry['id'])['structure']
    result = links.resolve(spec, where, link_id='link-' + identifier, group='copy-' + identifier,
                           structure=entry['id'], digest=entry['digest'], new_id=counter(), height=height)
    settings = dict(base='full', resolution='1k', layers=['land', 'objects'], detail=0, textures={},
                    appearance={'objects': [*result['objects'], *extra], 'assets': result['assets'],
                                'structure_links': [result['link']]})
    return docs.save_document(folder, dict(id=identifier, revision=0, name='Map ' + identifier, settings=settings))


def test_replace_versions_an_entry_and_updates_reach_every_saved_map_with_undo(device):
    entry = lib.create(structure(), 'keep')
    assert lib.update(dict(action='replace', id=entry['id'], revision=1, structure=structure()))['entry']['digest'] == entry['digest']
    world = device / 'worlds' / 'north'
    scene = device / 'scenes' / ('scene_' + '2' * 32)
    scene.mkdir(parents=True)
    (scene / 'scene.json').write_text(json.dumps({'format': 'atlas-scene-project', 'version': 1, 'name': 'Keep interior', 'created_at': 1}))
    entry = lib.metadata(entry['id'])
    saved_map(world, entry, 'one', dict(x=40, y=50, scale=1, rotation=10))
    saved_map(world, entry, 'open', dict(x=60, y=50, scale=1, rotation=0))
    saved_map(scene, entry, 'hall', dict(x=50, y=50, scale=1, rotation=0), height=1000)
    # A new version; its name and tags stay.
    newer = lib.update(dict(action='replace', id=entry['id'], revision=entry['revision'], structure=version_two()))['entry']
    assert newer['revision'] == entry['revision'] + 1 and newer['digest'] != entry['digest']
    assert newer['name'] == 'Gatehouse' and newer['tags'] == 'keep' and newer['objects'] == 3
    with pytest.raises(lib.Conflict):
        lib.update(dict(action='replace', id=entry['id'], revision=entry['revision'], structure=structure()))
    rows = links.usage(entry['id'], newer['digest'])
    assert sorted((row['owner'], row['document'], row['stale']) for row in rows) == [
        ('north', 'one', 1), ('north', 'open', 1), ('scene_' + '2' * 32, 'hall', 1)]
    result = links.update_everywhere(entry['id'], skip={'owner': 'north', 'document': 'open'})
    assert not result['failed']
    assert sorted(change['document'] for change in result['changes']) == ['hall', 'one']
    one = docs.read_document(world, 'one')
    assert one['revision'] == 2
    assert one['settings']['appearance']['structure_links'][0]['digest'] == newer['digest']
    assert {m['source'] for m in one['settings']['appearance']['structure_links'][0]['members']} == {'wall', 'roof', 'flag'}
    assert docs.read_document(world, 'open')['revision'] == 1  # the open map updates in its editor
    # Undo puts back the earlier versions, except a map saved since.
    hall = docs.read_document(scene, 'hall')
    docs.save_document(scene, dict(id='hall', revision=hall['revision'], name='Map hall', settings=hall['settings']))
    undone = links.undo_everywhere(result['changes'])
    assert undone['restored'] == ['Map one'] and undone['kept'] == ['Map hall']
    back = docs.read_document(world, 'one')
    assert back['revision'] == 3
    assert back['settings']['appearance']['structure_links'][0]['digest'] == entry['digest']


def test_a_removed_library_structure_leaves_copies_drawing_their_last_version(device):
    entry = lib.create(structure())
    world = device / 'worlds' / 'south'
    before = saved_map(world, entry, 'map', dict(x=50, y=50, scale=1, rotation=0))
    lib.update(dict(action='trash', id=entry['id'], revision=1))
    lib.update(dict(action='delete', id=entry['id'], revision=2))
    with pytest.raises(FileNotFoundError):
        links.update_everywhere(entry['id'])
    after = docs.read_document(world, 'map')
    assert after['settings'] == before['settings']
    assert after['settings']['appearance']['structure_links'][0]['structure'] == entry['id']


def test_structure_library_routes_for_linked_copies(device):
    from studio_routes.registry import dispatch_exact_route
    entry = lib.create(structure())
    world = device / 'worlds' / 'east'
    saved_map(world, entry, 'map', dict(x=50, y=50, scale=1, rotation=0))
    post = lambda body: dispatch_exact_route('POST', '/api/structure-library', body=body)
    usage = post({'action': 'usage', 'id': entry['id'], 'digest': entry['digest']})
    assert usage.status == 200
    replaced = post({'action': 'replace', 'id': entry['id'], 'revision': 1, 'structure': version_two(), 'owner': 'east'})
    assert replaced.status == 200
    updated = post({'action': 'update-copies', 'id': entry['id']})
    assert updated.status == 200
    assert post({'action': 'update-copies', 'id': 'structure_nope'}).status == 400
    assert post({'action': 'adopt', 'id': entry['id'], 'owner': '../east'}).status == 400
    assert post({'action': 'undo-copies', 'changes': 'x'}).status == 400


def test_originals_travel_with_library_structures(device):
    """A structure saved from a map keeps its artwork's original; a map placing it gets the file."""
    from world import map_art
    import base64, io
    from PIL import Image
    world = device / 'worlds' / 'west'
    rng = np.random.default_rng(3)
    picture = Image.fromarray(rng.integers(0, 255, (900, 900, 4), dtype=np.uint8))
    buffer = io.BytesIO(); picture.save(buffer, format='PNG')
    kept = docs.store_original(world, 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode())
    assert kept['original']
    spec = structure()
    spec['assets'][0] = {**spec['assets'][0], 'data': kept['data'], 'original': kept['original']}
    entry = lib.create(spec, originals_from=world / 'map_documents')
    assert (lib.folder(entry['id']) / kept['original']['file']).is_file()
    assert lib.read(entry['id'])['structure']['assets'][0]['original'] == kept['original']
    elsewhere = device / 'worlds' / 'far'
    (elsewhere / 'map_documents').mkdir(parents=True)
    assert lib.adopt_originals(entry['id'], elsewhere) == {'copied': 1}
    assert (elsewhere / 'map_documents' / kept['original']['file']).read_bytes() == \
        (world / 'map_documents' / kept['original']['file']).read_bytes()
    # A structure whose original cannot be found is kept with its working copy.
    lost = lib.create(spec, originals_from=device / 'nowhere')
    assert 'original' not in lib.read(lost['id'])['structure']['assets'][0]
    assert lib.listing()['count'] == 2
    # The library still lists and removes entries that hold originals.
    lib.update(dict(action='trash', id=entry['id'], revision=1))
    lib.update(dict(action='delete', id=entry['id'], revision=2))
    assert lib.listing()['count'] == 1
