"""The floor-plan interchange, isolated from generators and storage."""
import json

import pytest

from world import floorplan, map_lighting, map_objects
from world.floorplan import shapes


@pytest.fixture
def proposal():
    levels = []
    for i in range(2):
        corners = [[1, 1], [9, 1], [9, 9], [1, 9]]
        outline = [dict(line=[a, b]) for a, b in shapes.sides(corners)]
        walls = [dict(**line, material='wall.ashlar', thickness_ft=1, openings=[], rim=None)
                 for line in outline]
        edges = []
        if i == 1:
            edges.append(dict(a='r1', b='outside', at=[5, 9], kind='door', state='locked', width_sq=1))
            walls[2]['openings'].append(dict(t=.5, width_ft=5, kind='door'))
        levels.append(dict(
            index=i, id=f'L{i}', name=f'Room {i}', elevation_ft=10-10*i, footprint='shared', columns=10,
            outline=outline, walls=walls, edges=edges,
            rooms=[dict(id='r1', purpose='store', shape=dict(type='poly', points=corners),
                        area_sq=64, focal='chest', ruin=0, tags=[])],
            stairs=[dict(id=f's{i}', x=2, y=2, to=dict(level=f'L{1-i}', stair=f's{1-i}'))],
            furniture=[dict(prop='chest', room='r1', x=4, y=4, angle=0, variant=1)],
            clutter=[], lights=[dict(prop='brazier', x=6, y=6, bright_ft=10, dim_ft=20, color='#ffb86b')]))
    return floorplan.plan(dict(kind='store', levels=levels), seed=1)


def test_exchange_and_reader_ids(proposal):
    decoded = floorplan.validate(json.loads(json.dumps(proposal)))
    assert decoded['metrics']['empty_share'] == .36
    scene = floorplan.to_scene(decoded, 'L1', look='keep')
    assert scene == floorplan.to_scene(decoded, 1, look='keep')
    assert proposal == decoded
    map_lighting.clean(scene['lighting'])
    items = {o['id']: o for o in map_objects.clean_objects(scene['objects'])}
    assert items['roomfloor-r1_0']['kind'] == 'polygon'
    assert items['site-stair-s1']['stair_to'] == 'site-stair-s0'
    assert items['site-door-0']['door_state'] == 'locked'
    walls = [o for k, o in items.items() if k.startswith('roomwall-')]
    assert len(walls) == 5 and all(o['height'] == 10 for o in walls)
    assert items['site-prop-0']['height'] > 0


@pytest.mark.parametrize('path,bad', [
    (['levels', 0, 'rows'], 21), (['levels', 0, 'hull'], [[0, 0], [4, 5], [14, 0]]),
    (['version'], 2), (['square_ft'], 10), (['levels', 1, 'id'], 'L0'),
    (['levels', 0, 'stairs', 0, 'to', 'stair'], 'lost'),
    (['levels', 1, 'edges', 0, 'b'], 'r99'), (['levels', 1, 'edges', 0, 'state'], 'none'),
    (['levels', 0, 'walls', 0, 'line'], [[0, 0], [0, 0]]),
    (['levels', 0, 'furniture', 0, 'x'], float('nan')), (['levels', 0, 'rooms', 0, 'area_sq'], 63),
    (['levels', 0, 'lights', 0, 'bright_ft'], -1),
])
def test_refuse_broken_references_and_geometry(proposal, path, bad):
    parent = proposal
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = bad
    with pytest.raises(ValueError):
        floorplan.validate(proposal)


def test_interior_placements_round_trip_through_the_plan_in_square_units(proposal):
    from world.floorplan.interiors import furnish_interior, SQUARE_M
    from world.interior_kit import reach

    level = proposal['levels'][1]
    ring = [[x * 100, y * 100] for x, y in level['rooms'][0]['shape']['points']]
    door = [500, 900]
    furniture, lights, up, down = furnish_interior(
        ring, [ring + ring[:1]], [door], columns=10, start=door, avoid=(),
        entrance=door, outward=(0, 1), kind='house', storey=0, storeys=1)
    assert up is down is None and lights[0][0] == 'hearth'
    bed = next(prop for prop in furniture if prop['prop'] == 'kit.bed')
    assert bed['size_sq'] * SQUARE_M == pytest.approx(reach('bed')[1] / 100)
    assert all(1 < prop[axis] < 9 for prop in furniture for axis in ('x', 'y'))
    level['furniture'] = furniture
    proposal = floorplan.plan(proposal, seed=1)
    decoded = floorplan.validate(json.loads(json.dumps(proposal)))
    drawing = floorplan.to_scene(decoded, 'L1', look='keep')
    assert drawing == floorplan.to_scene(proposal, 'L1', look='keep')
    objects = map_objects.clean_objects(drawing['objects'])
    bed_parts = [item for item in objects if 'Linen bed' in item['group_names']]
    assert len(bed_parts) > 1 and len({item['group'] for item in bed_parts}) == 1
