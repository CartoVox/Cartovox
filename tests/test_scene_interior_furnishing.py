"""Interiors come furnished, with a floor for each storey and a stair between them,
and a building drawn on any scene can be stepped into like a settlement's."""
import math
import random
import time

import numpy
import pytest
from PIL import Image, ImageDraw

from test_scene_interiors import APPEARANCE, library, outline_source, settlement  # noqa: F401
from world.floorplan import interiors as kit_plan
from world import map_documents as docs, scene_hotspots as hotspots, scene_interiors as interiors
from world import scene_projects as scenes
from world.map_objects import DEFAULT, geometry


def sheet(built):
    across, down = map(int, built['canvas'].split(':'))
    return 1000 * down / across


def hull(points):
    points = sorted(set(map(tuple, points)))
    if len(points) < 3:
        return points
    def side(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in points:
        while len(lower) >= 2 and side(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(points):
        while len(upper) >= 2 and side(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def separated(a, b, gap=0.5):
    """Whether two convex outlines are apart by a separating axis."""
    for poly in (a, b):
        for i, p in enumerate(poly):
            q = poly[(i + 1) % len(poly)]
            n = (q[1] - p[1], p[0] - q[0])
            length = math.hypot(*n) or 1
            pa = [(x * n[0] + y * n[1]) / length for x, y in a]
            pb = [(x * n[0] + y * n[1]) / length for x, y in b]
            if max(pa) + gap <= min(pb) or max(pb) + gap <= min(pa):
                return True
    return False


def pieces(built, layer='base'):
    """Each piece of furniture on a floor, as the outline of all it draws."""
    height = sheet(built)
    groups = {}
    for raw in built['objects']:
        item = {**DEFAULT, **raw}
        if item['layer'] != layer or not (item['group'] or item['name'] == 'Stairs'):
            continue
        key = item['group'] or item['id']
        for points, _ in geometry(item, 1000, height):
            groups.setdefault(key, []).extend(map(tuple, points))
    return {key: hull(points) for key, points in groups.items()}


def walls(built, layer='base'):
    height = sheet(built)
    lines = []
    for raw in built['objects']:
        item = {**DEFAULT, **raw}
        if item['layer'] == layer and item['kind'] == 'path':
            for points, _ in geometry(item, 1000, height):
                lines.append([tuple(p) for p in points])
    return lines


def floor_outline(built, layer='base'):
    height = sheet(built)
    item = next({**DEFAULT, **raw} for raw in built['objects']
                if raw['name'] == 'Floor' and raw.get('layer', 'base') == layer)
    return [tuple(p) for p in geometry(item, 1000, height)[0][0]]


def crosses(poly, a, b):
    """Whether segment a-b passes through the inside of a convex outline."""
    for step in range(1, 40):
        t = step / 40
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if interiors._inside(list(p), [list(q) for q in poly]):
            # Only a clear crossing counts, not a wall drawn along an edge.
            inset = [(q[0] + (sum(x for x, _ in poly) / len(poly) - q[0]) * .15,
                      q[1] + (sum(y for _, y in poly) / len(poly) - q[1]) * .15) for q in poly]
            if interiors._inside(list(p), [list(q) for q in inset]):
                return True
    return False


def check_furnishing(built, layer='base'):
    placed = pieces(built, layer)
    outline = [list(p) for p in floor_outline(built, layer)]
    keys = list(placed)
    for key in keys:
        # Inside the building, and through no wall.
        assert all(interiors._inside(list(p), outline) for p in placed[key]), key
        for line in walls(built, layer):
            for a, b in zip(line, line[1:]):
                assert not crosses(placed[key], a, b), key
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            assert separated(placed[a], placed[b]), (a, b)
    return placed


def test_every_room_of_a_house_is_furnished_and_nothing_overlaps():
    built = interiors.plan(APPEARANCE, settlement(), 50, 50, 1)
    placed = check_furnishing(built)
    names = {(raw.get('group_names') or [''])[0] for raw in built['objects'] if raw.get('group')}
    assert {'Stone hearth', 'Dining table and benches', 'Linen bed', 'Travel chest'} <= names
    assert built['building']['furniture'] == len(placed) >= 6
    # Each of the three rooms has something in it.
    height = sheet(built)
    xs = sorted(sum(p[0] for p in poly) / len(poly) for poly in placed.values())
    thirds = [(x - 114) / (886 - 114) * 3 for x in xs]
    assert {int(t) for t in thirds} == {0, 1, 2}
    assert height


def test_a_tavern_has_its_tables_downstairs_and_its_beds_upstairs():
    tavern = settlement()
    tavern['geojson']['features'][0]['properties'] = {'kind': 'tavern', 'name': 'The Crooked Oar'}
    built = interiors.plan(APPEARANCE, tavern, 50, 50)
    assert built['name'] == 'Inside The Crooked Oar'
    assert built['building']['storeys'] == 2
    assert [layer['level'] for layer in built['object_layers']] == [0, 1]
    ground = {(raw.get('group_names') or [raw['name']])[0] for raw in built['objects']
              if raw.get('layer', 'base') == 'base'}
    upper = {(raw.get('group_names') or [raw['name']])[0] for raw in built['objects'] if raw.get('layer') == 'floor-1'}
    assert 'Round table and stools' in ground and 'Stairs' in ground
    assert 'Linen bed' in upper and 'Stairwell' in upper and 'Round table and stools' not in upper
    check_furnishing(built)
    check_furnishing(built, 'floor-1')


def reachable(built, layer, start):
    height = sheet(built)
    picture = Image.new('L', (1000, math.ceil(height)), 0)
    pen = ImageDraw.Draw(picture)
    pen.polygon(floor_outline(built, layer), fill=1)
    for line in walls(built, layer):
        pen.line(line, fill=0, width=3)
    total = int((numpy.asarray(picture) == 1).sum())
    ImageDraw.floodfill(picture, (round(start[0]), round(start[1])), 2)
    return int((numpy.asarray(picture) == 2).sum()) / total


def test_a_tower_climbs_three_floors_and_every_floor_can_be_walked():
    tower = settlement()
    tower['geojson']['features'][0]['properties'] = {'kind': 'house'}
    built = interiors.plan(APPEARANCE, tower, 50, 50, 3)
    assert built['building']['storeys'] == 3
    height = sheet(built)
    stairs = [{**DEFAULT, **raw} for raw in built['objects'] if raw['name'] == 'Stairs']
    wells = [{**DEFAULT, **raw} for raw in built['objects'] if raw['name'] == 'Stairwell']
    assert [item['layer'] for item in stairs] == ['base', 'floor-1']
    assert [item['layer'] for item in wells] == ['floor-1', 'floor-2']
    assert all(item['height'] == 0 for item in stairs)       # a flight is not a wall
    for stair, well in zip(stairs, wells):
        # The stairwell above is the stair's own footprint.
        a = sorted(map(tuple, numpy.round(geometry(stair, 1000, height)[0][0], 3)))
        b = sorted(map(tuple, numpy.round(geometry(well, 1000, height)[0][0], 3)))
        assert numpy.allclose(numpy.mean(a, axis=0), numpy.mean(b, axis=0), atol=.01)
        # And the floor above can be walked from where the stair arrives:
        # just past its top edge, the way it climbs.
        from world.map_objects import transform_points
        landing = transform_points(stair, [[0, -1 - kit_plan.LANDING_M / kit_plan.STAIR_L]], 1000, height)[0]
        assert reachable(built, well['layer'], landing) > .97
        check_furnishing(built, well['layer'])


def test_storeys_follow_the_author_the_height_or_the_kind():
    ring = [[0, 0], [8, 0], [8, 6], [0, 6]]
    assert interiors.storeys_of('house', ring) == 1
    assert interiors.storeys_of('tower', ring) == 3 and interiors.storeys_of('inn', ring) == 2
    assert interiors.storeys_of('house', ring, 'auto', 9.5) == 3
    assert interiors.storeys_of('tower', ring, 1) == 1
    for bad in (0, 5, True, '2'):
        with pytest.raises(ValueError):
            interiors.storeys_of('house', ring, bad)


def drawn_scene(objects, **scene):
    made = scenes.create('Village green', 'wide')
    folder = scenes.resolve(made['id'])
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    settings['appearance'] = {**settings['appearance'], 'objects': objects,
                              'scene': {**settings['appearance']['scene'], 'grid': 'square', 'columns': 40,
                                        'cell_size': 5, 'unit': 'ft', **scene}}
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': settings})
    return made


def shape(name, x, y, size, aspect=1.0, **extra):
    return {**DEFAULT, 'id': name.lower().replace(' ', '-') + str(x), 'kind': 'rectangle', 'name': name,
            'x': x, 'y': y, 'size': size, 'aspect': aspect, **extra}


def test_a_building_drawn_on_any_scene_can_be_stepped_into(library):
    # A 200 ft sheet: a tavern 12 x 8 squares' worth, a rug, and a lane south of it.
    lane = {**DEFAULT, 'id': 'lane', 'kind': 'path', 'name': 'Market lane', 'x': 50, 'y': 80, 'size': 60,
            'points': [[-1, 0], [1, 0]]}
    parent = drawn_scene([shape('The Tavern', 30, 40, 15, 1.5), shape('Rug', 70, 40, 6), lane])
    folder = scenes.resolve(parent['id'])
    assert hotspots.read(parent['id'])['buildings'] is True
    with pytest.raises(ValueError, match='Click inside a building'):
        interiors.create(parent['id'], 70, 40)                   # a rug is not a building
    made = interiors.create(parent['id'], 30, 40)
    assert made['building']['kind'] == 'tavern' and made['building']['storeys'] == 2
    # 22.5% of 200 ft across is 45 ft: the footprint is the shape's, in metres.
    assert made['building']['width_m'] == pytest.approx(45 * .3048, rel=1e-3)
    child = scenes.resolve(made['scene']['id'])
    assert scenes.metadata(child)['name'] == 'Inside The Tavern'
    appearance = docs.read_document(child, 'composition')['settings']['appearance']
    names = {(raw.get('group_names') or [raw['name']])[0] for raw in appearance['objects']}
    assert {'Round table and stools', 'Stone hearth', 'Stairs', 'Walls', 'Door'} <= names
    assert [layer['id'] for layer in appearance['object_layers']] == ['base', 'floor-1']
    # The door faces the lane.
    door = next({**DEFAULT, **raw} for raw in appearance['objects'] if raw['name'] == 'Door')
    assert door['y'] > 50
    # The interior itself has nothing to step into: its rooms are not buildings.
    assert hotspots.read(made['scene']['id'])['buildings'] is False
    pins = hotspots.read_folder(folder)['pins']
    assert pins[0]['label'] == 'Step inside: The Tavern'


def test_a_kit_building_is_stepped_into_whole(library):
    # A kit cottage: several shapes in one group, the footing the largest.
    group = {'group': 'kit-cottage'}
    parts = [shape('Cottage stone footing', 50, 50, 16, 1.2, **group),
             shape('Cottage sunlit roof', 47, 50, 14, .6, **group),
             shape('Cottage chimney', 53, 46, 3.5, **group)]
    parent = drawn_scene(parts)
    made = interiors.create(parent['id'], 47, 50)             # a click on the roof
    assert made['building']['kind'] == 'house' and made['scene']['name'] == 'Inside the cottage'
    assert made['building']['width_m'] == pytest.approx(16 * 1.2 / 100 * 200 * .3048, rel=1e-3)
    assert made['building']['storeys'] == 1


def test_a_shape_tall_enough_stands_as_a_building_whatever_its_name(library):
    parent = drawn_scene([shape('Block', 50, 50, 20, height=30)])
    made = interiors.create(parent['id'], 50, 50)
    # Thirty feet is three storeys.
    assert made['building']['kind'] == 'building' and made['building']['storeys'] == 3


def test_furnishing_holds_for_any_footprint_and_stays_quick():
    rng = random.Random(7)
    worst = 0.0
    for trial in range(60):
        w, d = rng.uniform(5, 24), rng.uniform(4, 16)
        ring = [[0, 0], [w, 0], [w, d], [0, d]]
        if trial % 3 == 1:                                     # an L
            ring = [[0, 0], [w, 0], [w, d * .5], [w * .5, d * .5], [w * .5, d], [0, d]]
        theta = math.radians(rng.uniform(0, 180))
        turned = [[50 + x * math.cos(theta) - y * math.sin(theta), 50 + x * math.sin(theta) + y * math.cos(theta)]
                  for x, y in ring]
        source = outline_source(turned)
        source['geojson']['features'][0]['properties'] = {'kind': rng.choice(['house', 'tavern', 'temple', 'barn', 'tower'])}
        inside = next(p for p in ([(turned[0][0] + turned[2][0]) / 2, (turned[0][1] + turned[2][1]) / 2],
                                  [sum(p[0] for p in turned) / len(turned), sum(p[1] for p in turned) / len(turned)],
                                  [(turned[0][0] * 3 + turned[3][0] + turned[1][0]) / 5,
                                   (turned[0][1] * 3 + turned[3][1] + turned[1][1]) / 5])
                      if interiors._inside(p, turned))
        started = time.perf_counter()
        built = interiors.plan(APPEARANCE, source, *inside)
        worst = max(worst, time.perf_counter() - started)
        for storey in range(built['building']['storeys']):
            check_furnishing(built, 'base' if storey == 0 else f'floor-{storey}')
    assert worst < 1.5


def test_no_flight_fits_a_small_house_but_the_ground_floor_is_still_furnished():
    ring = [[0, 0], [4, 0], [4, 4], [0, 4]]
    built = interiors._interior(ring, [], 'house', 'House', (50, 50), 3)
    assert built['building']['storeys'] == 1
    assert built['building']['furniture'] > 0
    assert all(item['kind'] != 'stairs' and not item.get('stair_to') for item in built['objects'])
