"""A city's underground saved as a dungeon level under its street scene
(world/scene_underground.py), the gazetteer kept with a saved city for the World Bible, and
the names endpoint's inn signs and keepers."""
import copy

import pytest

from test_city_routes import call, library, body  # noqa: F401  (fixtures)
from world import city_document
from world.city_names import blank_city_names


@pytest.fixture
def scenes_root(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    from world import scene_projects
    return scene_projects


def level():
    return {'name': 'Westmarch · underground', 'sheet_m': 400,
            'lines': [{'points': [[20, 50], [80, 50]], 'width_m': 2.4}, {'points': [[50, 20], [50, 80]], 'width_m': 1.2}],
            'polygons': [{'points': [[60, 60], [70, 60], [70, 68], [60, 68]]}],
            'water': [{'points': [[61, 61], [69, 61], [69, 67], [61, 67]]}],
            'marks': [{'kind': 'stairs', 'x': 65, 'y': 64, 'size_m': 3, 'name': 'Stairs'},
                      {'kind': 'trapdoor', 'x': 50, 'y': 50, 'size_m': 1.6, 'name': 'Manhole'}],
            'links': [{'x': 65, 'y': 64, 'label': 'Stairs'}, {'x': 50, 'y': 50, 'label': 'Manhole'}]}


def test_the_underground_is_a_child_scene_with_walls_and_ways_both_ways(scenes_root):
    from world import map_documents, scene_hotspots, scene_underground
    street = scenes_root.create('Westmarch', 'square')
    made = scene_underground.create(street['id'], level())
    child = made['scene']
    assert made['links'] == 2 and made['walls'] >= 2
    assert child['parent']['id'] == street['id']
    objects = map_documents.read_document(scenes_root.resolve(child['id']), 'composition')['settings']['appearance']['objects']
    walls = [o for o in objects if o['kind'] == 'path' and o['height'] > 0]
    # The crossing of two passages is one opening: one outline round both, with its wall.
    assert len([o for o in objects if o['name'] == 'Underground floor']) == 2 and len(walls) == 2
    assert {o['kind'] for o in objects} >= {'stairs', 'trapdoor', 'polygon', 'path'}
    down = scene_hotspots.read_folder(scenes_root.resolve(street['id']))['pins']
    up = scene_hotspots.read_folder(scenes_root.resolve(child['id']))['pins']
    assert [p['label'] for p in down] == ['Down: Stairs', 'Down: Manhole'] and all(p['target']['id'] == child['id'] for p in down)
    assert [p['label'] for p in up] == ['Up: Stairs', 'Up: Manhole'] and all(p['target']['id'] == street['id'] for p in up)
    assert (down[0]['x'], down[0]['y']) == (up[0]['x'], up[0]['y'])


def test_a_bad_level_is_refused_before_anything_is_made(scenes_root):
    from world import scene_underground
    street = scenes_root.create('Westmarch', 'square')
    for change in ({'marks': [{'kind': 'dragon', 'x': 1, 'y': 1, 'size_m': 1, 'name': 'x'}]},
                   {'lines': [{'points': [[0, 0]], 'width_m': 2}]}, {'sheet_m': -1}, {'name': ''}):
        with pytest.raises(ValueError):
            scene_underground.create(street['id'], {**level(), **change})
    assert [p.name for p in scenes_root.root().iterdir() if p.name.startswith('scene_')] == [street['id']]


def test_a_city_keeps_its_gazetteer_and_the_world_bible_reads_it(tmp_path, monkeypatch, body):  # noqa: F811
    from tests.professionalization_world import build_professionalization_world
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world = build_professionalization_world(tmp_path)
    text = '# Testford: gazetteer\n\n## Inns\n\n- **The Crooked Oar** — Inn · 12 Mill Street\n'
    created = call('POST', '/api/cities', world.parent, {**copy.deepcopy(body), 'world_id': world.name, 'place_id': 'C1', 'gazetteer': text})
    assert created.status == 201, created.body
    assert (world / 'cities' / 'C1' / 'gazetteer.md').read_text(encoding='utf-8') == text
    assert city_document.gazetteers(str(world)) == [(created.body['document']['name'], text)]
    # A save without one keeps the last; a control character is refused.
    header = created.body['document']
    assert call('POST', '/api/cities/C1', world.parent, {'document': header, 'base_revision': 1, 'world_id': world.name}).status == 200
    assert (world / 'cities' / 'C1' / 'gazetteer.md').is_file()
    bad = call('POST', '/api/cities/C1', world.parent, {'document': header, 'base_revision': 2, 'world_id': world.name, 'gazetteer': 'a\x00b'})
    assert bad.status == 400
    from world.world_bible import _author_sections
    sections = dict(_author_sections(str(world), 'en'))
    assert sections['Cities'] == [(header['name'], text)]


def test_inns_and_keepers_are_named_in_the_tongue():
    rows = [{'id': f'd1:building:{n}:sign', 'kind': 'inn'} for n in range(6)]
    rows += [{'id': f'd1:building:{n}:keeper', 'kind': 'keeper', 'type': 'baker'} for n in range(6)]
    answer = blank_city_names(rows, seed=42)
    assert answer == blank_city_names(rows, seed=42)
    names = answer['names']
    assert all(names[f'd1:building:{n}:sign'].startswith('The ') for n in range(6))
    keepers = [names[f'd1:building:{n}:keeper'] for n in range(6)]
    assert all(len(name.split(' ')) == 2 for name in keepers) and len(set(keepers)) == 6
