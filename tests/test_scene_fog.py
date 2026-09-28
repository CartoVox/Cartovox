"""Fog of war: reveals and covers kept per saved map and floor, sight through walls and doors."""
import pytest

from world import map_documents as docs, scene_fog as fog, scene_interiors as interiors
from world import scene_projects as scenes
from world.map_objects import DOOR_SPAN, transform_points
from test_scene_interiors import picture, settlement


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def house():
    """A 20 m by 10 m house as a scene: three rooms in a row, closed doors between."""
    from uuid import uuid4
    town = scenes.create('Ashford', settlement_source=settlement(), image=picture(), request_id=uuid4().hex)
    return interiors.create(town['id'], 50, 50, storeys=1)['scene']['id']


def edit(identifier, change):
    folder = scenes.resolve(identifier)
    current = docs.read_document(folder, 'composition')
    settings = current['settings']
    change(settings['appearance'])
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'],
                                'name': current['name'], 'settings': settings})


def inside(point, ring):
    x, y = point
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def room_points(identifier):
    """Sheet % points in the middle of the west, middle and east rooms."""
    appearance = docs.read_document(scenes.resolve(identifier), 'composition')['settings']['appearance']
    across, down = map(int, appearance['scene']['canvas'].split(':'))
    height = 1000 * down / across
    doors = sorted((item for item in appearance['objects'] if item['name'] == 'Inner door'),
                   key=lambda item: item['x'])
    centres = [transform_points(item, DOOR_SPAN, 1000, height) for item in doors]
    middles = [((a[0] + b[0]) / 20, (a[1] + b[1]) / 2 / height * 100) for a, b in centres]
    west, east = middles
    return tuple((float(x), float(y)) for x, y in ((west[0] - 8, west[1]), ((west[0] + east[0]) / 2, west[1]), (east[0] + 8, east[1])))


def test_sight_stops_at_walls_and_closed_doors_and_passes_open_ones(library):
    identifier = house()
    west, middle, east = room_points(identifier)
    shown = fog.save(identifier, {'revision': 0, 'document': 'composition', 'action': 'sight',
                                  'x': middle[0], 'y': middle[1]})
    polygon = shown['steps'][0]['points']
    assert shown['steps'][0]['op'] == 'reveal' and shown['steps'][0]['from'] == [round(middle[0], 3), round(middle[1], 3)]
    assert inside(middle, polygon) and not inside(west, polygon) and not inside(east, polygon)
    # Open the doors: the same point now sees into both side rooms.
    edit(identifier, lambda appearance: [item.update(door_state='open') for item in appearance['objects']
                                         if item['name'] == 'Inner door'])
    wider = fog.save(identifier, {'revision': 1, 'document': 'composition', 'action': 'sight',
                                  'x': middle[0], 'y': middle[1]})['steps'][1]['points']
    assert inside(west, wider) and inside(east, wider)


def test_areas_undo_and_conflicts(library):
    identifier = house()
    square = [[10, 10], [30, 10], [30, 30], [10, 30]]
    first = fog.save(identifier, {'revision': 0, 'document': 'composition', 'action': 'reveal', 'points': square})
    second = fog.save(identifier, {'revision': 1, 'document': 'composition', 'action': 'cover',
                                   'points': [[15, 15], [20, 15], [20, 20]]})
    assert [step['op'] for step in second['steps']] == ['reveal', 'cover']
    # Undo puts the previous steps back; another window's stale revision is refused.
    undone = fog.save(identifier, {'revision': 2, 'document': 'composition', 'action': 'replace',
                                   'steps': first['steps']})
    assert undone['steps'] == first['steps'] and undone['revision'] == 3
    with pytest.raises(fog.DocumentConflict):
        fog.save(identifier, {'revision': 2, 'document': 'composition', 'action': 'replace', 'steps': []})
    assert fog.save(identifier, {'revision': 3, 'document': 'composition', 'action': 'replace',
                                 'steps': []})['steps'] == []
    with pytest.raises(ValueError, match='Drag across'):
        fog.save(identifier, {'revision': 4, 'document': 'composition', 'action': 'reveal',
                              'points': [[5, 5], [5.01, 5], [5.01, 5.01]]})
    with pytest.raises(ValueError, match='3 to 4,000 points'):
        fog.save(identifier, {'revision': 4, 'document': 'composition', 'action': 'reveal', 'points': [[5, 5]]})


def test_each_floor_keeps_its_own_fog(library):
    identifier = house()
    square = [[10, 10], [30, 10], [30, 30], [10, 30]]
    fog.save(identifier, {'revision': 0, 'document': 'composition', 'action': 'reveal', 'points': square})
    edit(identifier, lambda appearance: appearance['scene'].update(level=1))
    upstairs = fog.read(identifier)
    assert upstairs['floor'] == 1 and upstairs['steps'] == []
    edit(identifier, lambda appearance: appearance['scene'].update(level=0))
    assert fog.read(identifier)['steps'][0]['points'] == square
    assert set(fog.read_folder(scenes.resolve(identifier))['maps']) == {'composition@0'}


def test_the_routes_read_and_change_the_fog(library):
    from studio_routes.scenes import dispatch_scene_route
    identifier = house()
    path = f'/api/scenes/{identifier}/fog'
    assert dispatch_scene_route('GET', path, query={'document': ['composition']}).body['steps'] == []
    changed = dispatch_scene_route('POST', path, body={'revision': 0, 'document': 'composition',
                                                       'action': 'reveal', 'points': [[0, 0], [50, 0], [50, 50]]})
    assert changed.status == 200 and changed.body['revision'] == 1
    stale = dispatch_scene_route('POST', path, body={'revision': 0, 'document': 'composition',
                                                     'action': 'replace', 'steps': []})
    assert stale.status == 409


def test_sight_on_an_empty_sheet_sees_it_all(library):
    identifier = scenes.create('Field')['id']
    edit(identifier, lambda appearance: appearance['scene'].update(canvas='2:1', columns=40))
    shown = fog.save(identifier, {'revision': 0, 'document': 'composition', 'action': 'sight', 'x': 50, 'y': 50})
    xs = [p[0] for p in shown['steps'][0]['points']]
    ys = [p[1] for p in shown['steps'][0]['points']]
    assert min(xs) <= 0.01 and max(xs) >= 99.99 and min(ys) <= 0.01 and max(ys) >= 99.99
