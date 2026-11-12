"""The pointcrawl: a realm's recorded roads and lanes as numbered, timed links."""
import io
import json
import zipfile

import numpy as np
import pytest

from tests.test_travel_flying_river import _world
from world import pointcrawl


def _roads(root, roads, lanes=(), realm_cols=None):
    """Record roads and sea lanes as cell runs between named places."""
    data = dict(np.load(f'{root}/world_data.npz'))
    h, w = data['land'].shape
    realm = np.zeros((h, w), np.int16)
    if realm_cols is not None:
        realm[:, realm_cols:] = 1
    data['realm'] = realm
    np.savez_compressed(f'{root}/world_data.npz', **data)
    settlement = {'roads': [cells for _ends, cells in roads], 'road_ends': [ends for ends, _cells in roads],
                  'road_drawn': [None] * len(roads), 'road_names': [None] * len(roads),
                  'road_class': ['track'] * len(roads), 'road_kind': ['track'] * len(roads),
                  'sea_lanes': [cells for _ends, cells in lanes], 'sea_lane_roles': [ends for ends, _cells in lanes],
                  'sea_lane_drawn': [None] * len(lanes), 'sea_lane_names': [None] * len(lanes),
                  'railways': [], 'railway_ends': [], 'railway_drawn': [], 'railway_names': []}
    with open(f'{root}/transport_source.json', 'w') as handle:
        json.dump({'schema_version': 1, 'grid': {'width': w, 'height': h, 'radius_km': 1000.},
                   'coordinate_units': 'cell', 'settlement': settlement,
                   'names': {'cities': {f'C{i}': f'Town {i}' for i in range(1, 7)}, 'realms': {}}}, handle)
    summary = json.load(open(f'{root}/world_summary.json'))
    summary['names']['realms'] = {'C1': 'West', 'C2': 'East'}
    json.dump(summary, open(f'{root}/world_summary.json', 'w'))


@pytest.fixture
def root(tmp_path):
    root = _world(tmp_path, [(10, 3), (10, 8), (10, 14), (10, 19), (10, 28), (4, 31)], peak=None)
    road = lambda a, b: [(10, col) for col in range(a, b + 1)]
    _roads(root, [(['C1', 'C2'], road(3, 8)), (['C2', 'C3'], road(8, 14)), (['C3', 'C4'], road(14, 19)),
                  (['C5', 'C6'], [(row, 28 + (10 - row) // 2) for row in range(10, 3, -1)])],
           lanes=[(['C4', 'C5'], [(10, col) for col in range(20, 28)])], realm_cols=24)
    data = dict(np.load(f'{root}/world_data.npz'))
    data['elevation'][10, 11] = 2600.
    np.savez_compressed(f'{root}/world_data.npz', **data)
    return root


def test_links_are_the_recorded_roads_timed_along_their_cells_with_a_pass(root):
    result = pointcrawl.pointcrawl(root, realm='West', mode='horse')
    ids = {node['id']: node for node in result['nodes']}
    assert {'C1', 'C2', 'C3', 'C4'} <= set(ids) and ids['C5']['beyond'] and 'C6' not in ids
    passes = [node for node in result['nodes'] if node['kind'] == 'pass']
    assert len(passes) == 1 and passes[0]['height_m'] == 2600
    assert [edge['n'] for edge in result['edges']] == list(range(1, len(result['edges']) + 1))
    sea = next(edge for edge in result['edges'] if edge['kind'] == 'sea')
    assert sea['mode'] == 'ship' and {sea['a'], sea['b']} == {'C4', 'C5'}
    first = next(edge for edge in result['edges'] if {edge['a'], edge['b']} == {'C1', 'C2'})
    assert first['days'] > 0 and first['km'] > 0
    climb = [edge for edge in result['edges'] if passes[0]['id'] in (edge['a'], edge['b'])]
    assert len(climb) == 2 and any('high mountain ground' in edge['hazards'] for edge in climb)
    for node in result['nodes']:
        assert 0 <= node['x'] <= pointcrawl.WIDTH and 0 <= node['y'] <= pointcrawl.HEIGHT
    gaps = [np.hypot(a['x'] - b['x'], a['y'] - b['y']) for i, a in enumerate(result['nodes'])
            for b in result['nodes'][i + 1:]]
    assert min(gaps) >= pointcrawl.MIN_GAP * 0.9


def test_the_players_see_no_hazards_and_only_what_the_fog_shows(root):
    result = pointcrawl.pointcrawl(root, realm='West')
    players = pointcrawl.for_players(result, root)
    assert len(players['nodes']) == len(result['nodes'])
    assert all('hazards' not in edge and 'dangerous' not in edge for edge in players['edges'])
    json.dump({'active_id': 'c1', 'campaigns': [{'id': 'c1', 'name': 'Table', 'fog': {
        'enabled': True, 'steps': [{'op': 'reveal', 'kind': 'circle', 'radius_km': 300.,
                                    'points': [[result['nodes'][0]['lon'], result['nodes'][0]['lat']]]}]}}]},
              open(f'{root}/campaigns.json', 'w'))
    fogged = pointcrawl.for_players(result, root)
    assert 0 < len(fogged['nodes']) < len(result['nodes'])
    shown = {node['id'] for node in fogged['nodes']}
    assert all(edge['a'] in shown and edge['b'] in shown for edge in fogged['edges'])


def test_the_sheet_key_and_foundry_scene(root):
    result = pointcrawl.pointcrawl(root, realm='West')
    assert pointcrawl.draw(result, 'pdf')[:4] == b'%PDF'
    assert '| 1 |' in pointcrawl.key_markdown(result)
    with zipfile.ZipFile(io.BytesIO(pointcrawl.foundry_zip(result))) as archive:
        scene = json.loads(archive.read('pointcrawl-scene.json'))
        assert archive.read('pointcrawl.png')[:4] == b'\x89PNG'
    assert len(scene['notes']) == len(result['nodes']) and len(scene['drawings']) == len(result['edges'])
    assert scene['background']['src'] == 'pointcrawl.png'
    with pytest.raises(ValueError):
        pointcrawl.pointcrawl(root, realm='West', mode='griffon')
    with pytest.raises(LookupError):
        pointcrawl.pointcrawl(root, realm='Nowhere')


def test_the_names_the_sheet_gives_its_own_points_are_said_in_the_readers_language(root):
    from world.ui_text import sidecars
    result = pointcrawl.pointcrawl(root, realm='West')
    crossing = next(node for node in result['nodes'] if node['kind'] == 'pass')
    road = crossing['name'].values['road']
    assert str(crossing['name']) == f'{road} pass'
    assert f'{road}-Pass' in pointcrawl.key_markdown(result, 'de')
    with zipfile.ZipFile(io.BytesIO(pointcrawl.foundry_zip(result, language='fr'))) as archive:
        notes = json.loads(archive.read('pointcrawl-scene.json'))['notes']
    assert f'Col de {road}' in [note['text'] for note in notes]
    said = next(node for node in sidecars(result)['nodes'] if node['kind'] == 'pass')
    assert said['i18n']['name'] == {'key': '{road} pass', 'values': {'road': road}}


def test_the_realms_caves_are_points_the_players_see_once_found(root, monkeypatch):
    first = pointcrawl.pointcrawl(root, realm='West')
    town = next(node for node in first['nodes'] if node['id'] == 'C2')
    # One cave in the West, one lava tube far off in the East's land.
    sites = [{'id': 'cv1', 'kind': 'karst_cave', 'name': 'The Weeping Hollow', 'lat': town['lat'] + 1,
              'lon': town['lon'], 'length_km': 40},
             {'id': 'lt1', 'kind': 'lava_tube', 'name': '', 'lat': town['lat'], 'lon': 170.0}]
    monkeypatch.setattr(pointcrawl, '_cave_sites', lambda _dir: sites)
    result = pointcrawl.pointcrawl(root, realm='West')
    caves = [node for node in result['nodes'] if node['kind'] == 'cave']
    assert [node['name'] for node in caves] == ['The Weeping Hollow']
    track = next(edge for edge in result['edges'] if edge['b'] == caves[0]['id'])
    assert track['kind'] == 'wild' and track['dangerous'] and track['a'] in {'C1', 'C2', 'C3', 'C4'}
    # The players see it only once the campaign has revealed it.
    assert caves[0]['id'] not in {node['id'] for node in pointcrawl.for_players(result, root)['nodes']}
    json.dump({'active_id': 'c1', 'campaigns': [{'id': 'c1', 'name': 'Table', 'revealed_feature_ids': ['cv1']}]},
              open(f'{root}/campaigns.json', 'w'))
    assert 'cv1' in {node['id'] for node in pointcrawl.for_players(result, root)['nodes']}
    with zipfile.ZipFile(io.BytesIO(pointcrawl.foundry_zip(result))) as archive:
        notes = json.loads(archive.read('pointcrawl-scene.json'))['notes']
    assert any(note['texture']['src'] == 'icons/svg/cave.svg' for note in notes)
