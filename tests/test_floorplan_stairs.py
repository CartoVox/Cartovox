"""An interior must still have usable stairs after saving the child scene."""
from test_scene_interior_edges import HOUSE, library, step_inside, town_with  # noqa: F401
from world import map_documents as docs, scene_projects as scenes, tabletop
from test_tabletop import act


def test_generated_flights_survive_saving_and_take_a_token_upstairs(library):
    result = step_inside(town_with(HOUSE, kind='house'), storeys=3)
    assert result.status == 201, result.body
    child = result.body['scene']['id']
    saved = docs.read_document(scenes.resolve(child), 'composition')['settings']['appearance']
    stairs = {s['id']: s for s in saved['objects'] if s['kind'] == 'stairs'}
    assert len(stairs) == 4
    for key, stamp in stairs.items():
        partner = stairs[stamp['stair_to']]
        assert partner['stair_to'] == key
        assert partner['layer'] != stamp['layer']
        assert (partner['x'], partner['y']) == (stamp['x'], stamp['y'])
        assert stamp['height'] == 0
    ground = next(s for s in stairs.values() if s['layer'] == 'base')
    act(child, 'options', snap=False)
    act(child, 'token', token=dict(id='hero', name='Aria', label='Aria', kind='party', x=5, y=5, hp=9))
    move = act(child, 'move', id='hero', x=ground['x'], y=ground['y'])
    assert move['stairs']['floor'] == 1
    assert tabletop.read(child, floor=1)['state']['tokens'][0]['id'] == 'hero'


def test_nearest_adjacent_stairs_use_square_distances_and_respect_overrides():
    from world.floorplan.stairs import pair_adjacent_stairs
    layers = [dict(id=str(n), level=n) for n in range(4)]

    def stamp(key, level, x, y, **extra):
        return dict(id=key, kind='stairs', layer=str(level), x=x, y=y, **extra)

    objects = [stamp('a', 0, 50, 50), stamp('b', 1, 54, 50), stamp('c', 1, 50, 56),
               stamp('d', 0, 20, 20), stamp('e', 1, 24, 28),
               stamp('f', 3, 20, 20), stamp('g', 1, 20, 20, stair_to='h'),
               stamp('h', 2, 70, 70, stair_to='g'), stamp('i', 0, 20, 20)]
    # 20 x 10 squares. c is closer than b; e is diagonally out of reach.
    objects[2]['kind'] = 'trapdoor'
    pair_adjacent_stairs(objects, layers, columns=20, rows=10)
    assert {s['id']: s['stair_to'] for s in objects if s.get('stair_to')} == {
        'a': 'c', 'c': 'a', 'g': 'h', 'h': 'g'}
