"""Ships, airships and built dungeons as linked scene levels (world/site_builder.py),
and the one-page dungeon sheet that prints them (world/one_page_dungeon.py)."""
import io
import json

import pytest

from world import one_page_dungeon, site_builder as sites
from world.map_objects import clean_objects


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    from world import scene_projects
    return scene_projects


def _reachable(level):
    """Rooms reached from the first through doors (and passages)."""
    rooms = level.room_cells()
    through = {edge for edge, _state in level.doors}
    start = sorted(rooms)[0]
    seen, stack = {start}, [start]
    while stack:
        room = stack.pop()
        for cell in rooms[room]:
            for other in sites._neighbours(cell):
                owner = level.cells.get(other)
                if owner and owner not in seen and (owner == room or sites._edge(cell, other) in through):
                    seen.add(owner)
                    stack.append(owner)
    return seen, set(rooms)


@pytest.mark.parametrize('kind', sites.KINDS)
def test_every_kind_is_the_same_each_time_and_every_room_is_reached(kind):
    site = sites.plan({'kind': kind})
    assert sites.fingerprint(site) == sites.fingerprint(sites.plan({'kind': kind}))
    assert sites.fingerprint(site) != sites.fingerprint(sites.plan({'kind': kind, 'variant': 2}))
    names = [level.name for level in site['levels']]
    for index, level in enumerate(site['levels']):
        seen, rooms = _reachable(level)
        assert seen == rooms, (kind, level.name, rooms - seen)
        # Every object is one the scene editor accepts.
        objects = sites.level_objects(level, sites.look_of(kind), site['links'], index, names)
        clean_objects(objects)
        assert any(item['id'].startswith('roomfloor-') for item in objects)
        assert any(item['id'].startswith('roomwall-') and item['height'] > 0 for item in objects)
        assert site['keys'][index], (kind, level.name)
    # Each stair stands on floor on both of the levels it joins, and no
    # square holds two of them.
    squares = {}
    for link in site['links']:
        for index in (link['a'], link['b']):
            assert (link['c'], link['r']) in site['levels'][index].cells
            assert (index, link['c'], link['r']) not in squares
            squares[(index, link['c'], link['r'])] = link['id']
    assert len(site['wandering']) == 8


def test_dungeons_have_loops_and_a_way_that_skips_a_level():
    for kind in sites.DUNGEONS:
        site = sites.plan({'kind': kind})
        pairs = [(link['a'], link['b']) for link in site['links']]
        # More than one way between some pair of levels, or a way past one.
        assert len(pairs) > len(set(pairs)) or any(b - a > 1 for a, b in pairs), kind
        assert any(b - a > 1 for a, b in pairs) or kind == 'prison', kind
    keep = sites.plan({'kind': 'keep'})
    doors = sum(len(level.doors) for level in keep['levels'])
    rooms = sum(len([room for room in level.room_cells() if room != 'hall']) for level in keep['levels'])
    assert doors >= rooms  # a tree would have one fewer door than rooms on every floor


def test_vessels_name_their_travel_mode_and_their_decks():
    galleon = sites.plan({'kind': 'galleon'})
    assert [level.name for level in galleon['levels']] == ['Main deck', 'Gun deck', 'Lower hold']
    assert galleon['mode']['key'] == 'ship'
    assert sites.plan({'kind': 'airship'})['mode']['key'] == 'airship'
    assert sites.plan({'kind': 'barge'})['mode']['key'] == 'riverboat'
    uses = {use for level in galleon['levels'] for use in level.uses.values()}
    assert {'captain', 'gundeck', 'hold', 'magazine'} <= uses


def test_bad_choices_are_refused():
    for body in ({'kind': 'spaceship'}, {'kind': 'keep', 'variant': 0}, {'kind': 'keep', 'feature_id': 'x'},
                 {'kind': 'keep', 'name': 'x' * 61}):
        with pytest.raises(ValueError):
            sites.plan(body)


def test_a_site_is_made_as_linked_scenes_with_keys_and_prints_on_one_page(library):
    from pypdf import PdfReader
    from world import map_documents, room_key, scene_hotspots
    proposal = sites.preview({'kind': 'keep', 'name': 'Greyhold'})
    with pytest.raises(sites.Changed):
        sites.create({'kind': 'keep', 'name': 'Greyhold', 'token': 'stale'})
    made = sites.create({'kind': 'keep', 'name': 'Greyhold', 'token': proposal['token']})
    assert [level['name'] for level in made['levels']] == ['Battlements', "Lord's floor", 'Great hall floor', 'Cellars']
    root = made['scene']
    assert root['name'] == 'Greyhold: Great hall floor'
    listed = {row['id']: row for row in library.listing()['scenes']}
    assert len(listed) == 4
    children = [row for row in listed.values() if row['id'] != root['id']]
    assert all(row['parent']['id'] == root['id'] for row in children)
    assert sites.read(library.resolve(root['id']))['name'] == 'Greyhold'
    for level in made['levels']:
        folder = library.resolve(level['id'])
        key = room_key.read(level['id'])
        assert key['rooms'] and key['numbers_shown']
        assert all(room['edited'] for room in key['rooms'])  # the generator's words
        objects = map_documents.read_document(folder, 'composition')['settings']['appearance']['objects']
        stairs = [item for item in objects if item['kind'] in ('stairs', 'trapdoor') and item['id'].startswith('site-stair-')]
        pins = scene_hotspots.read_folder(folder)['pins']
        assert len(stairs) == len(pins) > 0
        assert all(pin['target']['id'] in listed for pin in pins)
    # The same stair is at the same place on both levels it joins.
    by_pin = {}
    for level in made['levels']:
        for pin in scene_hotspots.read_folder(library.resolve(level['id']))['pins']:
            by_pin.setdefault(pin['id'], []).append((pin['x'], pin['y'], pin['label'].split()[0]))
    assert by_pin and all(len(rows) == 2 and rows[0][:2] == rows[1][:2] and {rows[0][2], rows[1][2]} == {'Down', 'Up'}
                          for rows in by_pin.values())
    for paper in ('a4', 'letter'):
        data = one_page_dungeon.pdf(made['levels'][0]['id'], paper)
        reader = PdfReader(io.BytesIO(data))
        assert len(reader.pages) == 1
        text = reader.pages[0].extract_text()
        assert 'Greyhold' in text and 'Wandering (d8)' in text and 'GM:' in text
    players = PdfReader(io.BytesIO(one_page_dungeon.pdf(root['id'], 'a4', players=True))).pages[0].extract_text()
    assert 'GM:' not in players and 'Wandering' not in players
    with pytest.raises(ValueError):
        one_page_dungeon.pdf(root['id'], 'tabloid')


def test_any_scene_prints_on_one_page_and_a_site_backup_keeps_its_record(library):
    from pypdf import PdfReader
    plain = library.create('Empty room')
    assert len(PdfReader(io.BytesIO(one_page_dungeon.pdf(plain['id']))).pages) == 1
    proposal = sites.preview({'kind': 'caravel'})
    made = sites.create({'kind': 'caravel', 'token': proposal['token']})
    import base64
    import zipfile
    archive = library.export_backup(made['scene']['id'])
    assert 'site-source.json' in zipfile.ZipFile(io.BytesIO(archive)).namelist()
    copy = library.import_backup(base64.b64encode(archive).decode())
    assert sites.read(library.resolve(copy['id']))['kind'] == 'caravel'


def test_the_routes_preview_create_and_print(library):
    from studio_routes.scenes import dispatch_scene_route
    preview = dispatch_scene_route('POST', '/api/scenes/site', body={'kind': 'mine', 'action': 'preview'})
    assert preview.status == 200 and len(preview.body['levels']) == 3 and preview.body['levels'][0]['svg'].startswith('<svg')
    stale = dispatch_scene_route('POST', '/api/scenes/site', body={'kind': 'mine', 'action': 'create', 'token': 'x'})
    assert stale.status == 409
    made = dispatch_scene_route('POST', '/api/scenes/site',
                                body={'kind': 'mine', 'action': 'create', 'token': preview.body['token']})
    assert made.status == 201
    sheet = dispatch_scene_route('GET', f"/api/scenes/{made.body['scene']['id']}/one-page",
                                 query={'paper': ['letter'], 'players': ['0']})
    assert sheet.status == 200 and sheet.body.startswith(b'%PDF')
    assert dispatch_scene_route('POST', '/api/scenes/site', body={'kind': 'mine'}).status == 400


def test_a_tampered_site_record_is_refused(library, tmp_path):
    folder = tmp_path / 'scene'
    folder.mkdir()
    (folder / sites.FILENAME).write_text(json.dumps({'format': sites.FORMAT, 'version': 1, 'kind': 'starship',
                                                     'levels': [], 'wandering': []}))
    with pytest.raises(ValueError):
        sites.read(folder)
    assert sites.read(tmp_path) is None


def test_a_place_in_a_world_seeds_the_site_and_its_scenes_link_to_it(tmp_path, monkeypatch):
    from professionalization_world import build_professionalization_world
    from world import scene_projects as scenes
    from world.manifest import read_json, record_revision
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    world = build_professionalization_world(tmp_path / 'worlds')
    summary = json.loads((world / 'world_summary.json').read_text())
    summary['names']['etymology'] = {'cities': {'C1': {'name': 'Westhaven', 'lang': 'motu'}}}
    (world / 'world_summary.json').write_text(json.dumps(summary))
    record_revision(str(world), kind='generate', label='fixture',
                    resolved_config=read_json(str(world / 'world_config.json'), {}))
    body = {'kind': 'keep', 'world_id': world.name, 'feature_id': 'C1'}
    site = sites.plan(body)
    assert site['place']['name'] == 'Westhaven' and site['place']['tongue'] == 'motu'
    assert site['name'] == 'Keep of Westhaven'
    # Another place in the same world is another keep.
    assert sites.fingerprint(site) != sites.fingerprint(sites.plan({**body, 'feature_id': 's1'}))
    assert sites.plan({**body, 'kind': 'auto'})['kind'] in sites.KINDS
    made = sites.create({**body, 'token': sites.fingerprint(site)})
    root = scenes.metadata(scenes.resolve(made['scene']['id']))
    assert root['link']['world_id'] == world.name and root['link']['feature_id'] == 'C1'
    child = scenes.metadata(scenes.resolve(made['levels'][0]['id']))
    assert child['link']['world_id'] == world.name  # the levels follow the entrance level's place


def test_sites_place_lights_for_vtt_exports(library):
    from world import map_documents as documents
    from world import scene_projects as scenes
    from world.vtt_export import scene_features

    for kind, expected_word in (('galleon', 'lantern'), ('keep', 'brazier')):
        review = sites.preview({'kind': kind, 'variant': 2})
        made = sites.create({'kind': kind, 'variant': 2, 'token': review['token']})
        total_lights = 0
        names = []
        for row in made['levels']:
            doc = documents.read_document(scenes.resolve(row['id']), 'composition')
            appearance = doc['settings']['appearance']
            lighting = appearance.get('lighting') or {}
            assert lighting.get('enabled') is True
            assert lighting.get('lights')
            _geojson, _extent, _grid, vtt_lights = scene_features(appearance)
            assert len(vtt_lights) == len(lighting['lights'])
            total_lights += len(vtt_lights)
            names.extend(str(item['name']).lower() for item in lighting['lights'])
        assert total_lights >= 2
        assert any(expected_word in name for name in names)


def test_ship_at_port_offers_and_executes_moor_in_harbour(tmp_path, monkeypatch):
    from professionalization_world import build_professionalization_world
    from world import map_documents as documents
    from world import scene_hotspots as hotspots
    from world import scene_projects as scenes
    from world.manifest import read_json, record_revision

    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    world = build_professionalization_world(tmp_path / 'worlds')
    lore = json.loads((world / 'world_lore.json').read_text())
    # Mark C1 as a port settlement in world_lore.json so read_place sees port=True.
    for row in lore.get('settlements') or []:
        if str(row.get('id')) == 'C1':
            row.setdefault('data', {})['port'] = True
    (world / 'world_lore.json').write_text(json.dumps(lore))
    record_revision(str(world), kind='generate', label='fixture',
                    resolved_config=read_json(str(world / 'world_config.json'), {}))

    harbour = scenes.create('Westhaven Harbour', 'wide',
                            link={'world_id': world.name, 'feature_id': 'C1'})
    body = {'kind': 'galleon', 'world_id': world.name, 'feature_id': 'C1', 'variant': 1}
    review = sites.preview(body)
    assert any(row['id'] == harbour['id'] for row in review['harbour_scenes'])

    made = sites.create({**body, 'token': review['token'], 'moor_scene_id': harbour['id']})
    assert made['moored'] and made['moored']['scene_id'] == harbour['id']

    harbour_folder = scenes.resolve(harbour['id'])
    comp = documents.read_document(harbour_folder, 'composition')
    ships = [obj for obj in comp['settings']['appearance']['objects'] if obj.get('kind') == 'ship']
    assert len(ships) == 1 and ships[0]['name'] == review['name']
    pins = hotspots.read_folder(harbour_folder)['pins']
    assert any(pin['target'].get('id') == made['scene']['id'] for pin in pins)


@pytest.mark.parametrize('kind', sorted(sites.VESSELS))
def test_curved_hull_blocks_a_closed_loop_in_both_tabletop_formats(kind):
    from world.map_objects import clean_objects
    from world.vtt_export import foundry_scene, scene_features, universal_vtt
    site = sites.plan({'kind': kind})
    for level in site['levels']:
        rows = sites.level_objects(level, sites.look_of(kind))
        hull = next(obj for obj in rows if obj['id'] == 'ship-hull')
        assert hull['points'][0] == hull['points'][-1] and len(hull['points']) > 48
        assert any(obj['id'].startswith('roomfloor-') for obj in rows)
        appearance = {'scene': {'columns': level.cols, 'cell_size': 5, 'unit': 'ft', 'canvas': 'wide'},
                      'objects': clean_objects([hull])}
        features, extent, grid, _ = scene_features(appearance)
        ring = features['features'][0]
        assert ring['properties']['kind'] == 'wall'
        coords = ring['geometry']['coordinates']
        assert coords[0] == coords[-1] and all(a != b for a, b in zip(coords, coords[1:]))
        universal = universal_vtt(features, extent=extent, grid=grid)
        assert len(universal['line_of_sight'][0]) == len(coords)
        foundry = foundry_scene(features, extent=extent, grid=grid)
        assert len(foundry['walls']) == len(coords) - 1


@pytest.mark.parametrize('kind', ['keep', 'tower', 'prison'])
def test_planned_sites_use_the_same_geometry_for_review_and_saved_floors(kind, library):
    from studio_routes.scenes import dispatch_scene_route
    from world import map_documents, room_key
    body = {'kind': kind, 'seed': 13}
    proposal = sites.plan(body)
    review = dispatch_scene_route('POST', '/api/scenes/site', body={**body, 'action': 'preview'})
    assert review.status == 200 and review.body['token'] == sites.fingerprint(proposal)
    assert all('<polygon' in row['svg'] for row in review.body['levels'])
    result = dispatch_scene_route('POST', '/api/scenes/site',
                                  body={**body, 'action': 'create', 'token': review.body['token']})
    assert result.status == 201
    for index, row in enumerate(result.body['levels']):
        folder = library.resolve(row['id'])
        saved = map_documents.read_document(folder, 'composition')['settings']['appearance']
        grid = saved['scene']
        assert (grid['grid'], grid['cell_size'], grid['unit']) == ('square', 5, 'ft')
        assert {r['id'] for r in room_key.read(row['id'])['rooms']} == set(proposal['keys'][index])
        paths = [o for o in saved['objects'] if o['id'].startswith('roomwall-')]
        if kind == 'tower':
            assert max(len(o['points']) for o in paths) > 24
        assert all(path['height'] == sites.WALL_FT for path in paths)
