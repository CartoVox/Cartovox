"""Step inside a building: an interior scene from a settlement scene's footprint."""
import base64
import io
import math
import numpy
from uuid import uuid4

import pytest
from PIL import Image

from world import map_documents as docs, scene_hotspots as hotspots, scene_interiors as interiors
from world import scene_projects as scenes, settlement_source as source
from world.map_objects import DOOR_SPAN, transform_points


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


HOUSE = [[40, 45], [60, 45], [60, 55], [40, 55]]          # 20 m by 10 m, metres, y down


def settlement():
    return {'format': source.FORMAT, 'version': 1,
            'svg': '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#879955"/></svg>',
            'geojson': {'type': 'FeatureCollection',
                        'metadata': {'schema_version': 1, 'generator': {'id': 'cartovox-native', 'version': '1.0.0'},
                                     'coordinate_system': 'local_metres_y_down', 'coordinate_units': 'metres'},
                        'features': [
                            {'type': 'Feature', 'properties': {'kind': 'house', 'asset': 'cottage'},
                             'geometry': {'type': 'Polygon', 'coordinates': [HOUSE + [HOUSE[0]]]}},
                            # The road runs south of the house: its door faces it.
                            {'type': 'Feature', 'properties': {'kind': 'road', 'width': 6},
                             'geometry': {'type': 'LineString', 'coordinates': [[10, 70], [90, 70]]}}]}}


def picture():
    data = io.BytesIO()
    Image.new('RGB', (2048, 2048), '#879955').save(data, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(data.getvalue()).decode()


def town():
    return scenes.create('Ashford', settlement_source=settlement(), image=picture(), request_id=uuid4().hex)


def test_a_building_becomes_an_interior_with_walls_a_door_and_a_way_back(library):
    parent = town()
    made = interiors.create(parent['id'], 50, 50)          # the middle of the house
    child = scenes.resolve(made['scene']['id'])
    meta = scenes.metadata(child)
    assert meta['parent']['id'] == parent['id'] and meta['name'] == 'Inside the cottage'
    appearance = docs.read_document(child, 'composition')['settings']['appearance']
    scene = appearance['scene']
    assert (scene['unit'], scene['grid'], scene['cell_size']) == ('ft', 'square', 5)
    across, down = map(int, scene['canvas'].split(':'))
    # The sheet is the building and its margin, at five-foot squares.
    assert abs(scene['columns'] * 5 * 0.3048 - 26) < 5 * 0.3048
    # The ground floor's building; the rest is furniture, each piece a group.
    ground = [item for item in appearance['objects'] if item.get('layer', 'base') == 'base']
    kinds = {item['name']: item for item in ground if not item.get('group')}
    assert set(kinds) == {'Floor', 'Walls', 'Door', 'Inner wall', 'Inner door', 'Stairs'}
    assert kinds['Walls']['height'] == 10 and kinds['Floor']['height'] == 0
    height = 1000 * down / across
    walls = transform_points(kinds['Walls'], kinds['Walls']['points'], 1000, height)
    leaf = transform_points(kinds['Door'], DOOR_SPAN, 1000, height)
    # The door fills the gap the walls leave, on the side facing the road.
    ends = sorted([tuple(walls[0]), tuple(walls[-1])])
    assert all(min(math.dist(end, p) for p in leaf) < 0.5 for end in ends)
    per_m = 1000 / (scene['columns'] * 5 * 0.3048)
    assert math.dist(*leaf) == pytest.approx(interiors.DOOR_M * per_m, rel=1e-3)
    south_wall_y = height / 2 + 5 * per_m
    assert all(abs(p[1] - south_wall_y) < 0.5 for p in leaf)
    # A tabletop gets the walls, and a door in each opening: the way in and two inside.
    from world.vtt_export import scene_plan
    counts = scene_plan(appearance)['counts']
    assert counts['doors'] == 3 and counts['walls'] == 1 + 4
    assert scene_plan(appearance)['grid_metres'] == pytest.approx(5 * 0.3048)
    # And the settlement scene has a pin that opens it.
    pins = hotspots.read_folder(scenes.resolve(parent['id']))['pins']
    assert [pin['target']['id'] for pin in pins] == [made['scene']['id']]
    assert pins[0]['label'] == 'Step inside: Cottage'
    # And the interior has one just outside its door that leads back out.
    back = hotspots.read_folder(child)['pins']
    assert [pin['target']['id'] for pin in back] == [parent['id']]
    assert back[0]['label'] == 'Step outside: Ashford'
    door = transform_points(kinds['Door'], [[0, 0]], 1000, height)[0]
    assert back[0]['y'] > door[1] / height * 100 > 50          # south of the door, the road side


def test_only_a_building_can_be_stepped_into(library):
    parent = town()
    with pytest.raises(ValueError, match='Click inside a building'):
        interiors.create(parent['id'], 10, 10)
    plain = scenes.create('Paper')
    with pytest.raises(ValueError, match='Click inside a building'):
        interiors.create(plain['id'], 50, 50)
    with pytest.raises(ValueError, match='floors'):
        interiors.create(parent['id'], 50, 50, storeys=7)


def test_the_route_steps_inside(library):
    from studio_routes.scenes import dispatch_scene_route
    parent = town()
    response = dispatch_scene_route('POST', f"/api/scenes/{parent['id']}/interior", body={'x': 50, 'y': 50})
    assert response.status == 201
    assert response.body['scene']['parent']['id'] == parent['id']


def reachable_share(built):
    """The share of a planned floor a walk from the entrance reaches, doors open."""
    from PIL import ImageDraw
    from world.map_objects import DEFAULT
    across, down = map(int, built['canvas'].split(':'))
    height = 1000 * down / across
    picture = Image.new('L', (1000, math.ceil(height)), 0)
    pen = ImageDraw.Draw(picture)
    objects = [{**DEFAULT, **item} for item in built['objects'] if item.get('layer', 'base') == 'base']
    floor = next(item for item in objects if item['name'] == 'Floor')
    pen.polygon([tuple(p) for p in transform_points(floor, floor['points'], 1000, height)], fill=1)
    for item in objects:
        if item['kind'] == 'path':
            pen.line([tuple(p) for p in transform_points(item, item['points'], 1000, height)], fill=0, width=3)
    total = int((numpy.asarray(picture) == 1).sum())
    door = next(item for item in objects if item['name'] == 'Door')
    # Just inside the entrance: the door's own swing side, past its leaf.
    start = transform_points(door, [[0, 0.2]], 1000, height)[0]
    ImageDraw.floodfill(picture, (round(start[0]), round(start[1])), 2)
    return int((numpy.asarray(picture) == 2).sum()) / total


def outline_source(ring):
    value = settlement()
    value['geojson']['features'][0]['geometry']['coordinates'] = [ring + [ring[0]]]
    return value


APPEARANCE = {'scene': {'canvas': '1:1'}, 'reference': {'data': 'x', 'x': 50, 'y': 50, 'width_percent': 100,
                                                       'width': 2048, 'height': 2048, 'rotation': 0}}


def test_a_long_house_is_parted_into_rooms_a_walk_from_the_door_reaches():
    built = interiors.plan(APPEARANCE, settlement(), 50, 50, 1)
    names = [item['name'] for item in built['objects']]
    # 20 m long, 10 m deep: three rooms in a row, a door into each side room.
    assert names.count('Inner door') == 2 and built['building']['inner_doors'] == 2
    assert reachable_share(built) > .97


@pytest.mark.parametrize('turn', [0, 17, 45, 90, 133])
@pytest.mark.parametrize('ring', [
    [[30, 30], [56, 30], [56, 53], [30, 53]],                              # two rows of rooms
    [[30, 30], [48, 30], [48, 44], [58, 44], [58, 58], [30, 58]],          # an L
    [[30, 30], [58, 30], [58, 40], [44, 40], [44, 52], [30, 52]],          # an L with a thin wing
])
def test_every_room_of_any_footprint_can_be_reached(ring, turn):
    theta = math.radians(turn)
    turned = [[50 + (x - 50) * math.cos(theta) - (y - 50) * math.sin(theta),
               50 + (x - 50) * math.sin(theta) + (y - 50) * math.cos(theta)] for x, y in ring]
    middle = [sum(p[0] for p in turned) / len(turned), sum(p[1] for p in turned) / len(turned)]
    source = outline_source(turned)
    if not interiors._inside(middle, turned):
        middle = [(turned[0][0] + turned[2][0]) / 2, (turned[0][1] + turned[2][1]) / 2]
    built = interiors.plan(APPEARANCE, source, *middle)
    assert built['building']['inner_doors'] >= 1
    assert reachable_share(built) > .97


def test_open_buildings_stay_one_room_and_overlaps_mean_the_smaller():
    temple = settlement()
    temple['geojson']['features'][0]['properties'] = {'kind': 'temple'}
    built = interiors.plan(APPEARANCE, temple, 50, 50)
    assert [item['name'] for item in built['objects'] if not item.get('group')][:3] == ['Floor', 'Walls', 'Door']
    assert not any(item['name'] in ('Inner wall', 'Inner door') for item in built['objects'])
    # Furnished as a temple: an altar facing the door, and benches.
    names = [item['name'] for item in built['objects']]
    assert names.count('Altar') == 1 and names.count('Bench') >= 4
    # A cottage drawn over a bigger footprint: a click on it means the cottage.
    both = settlement()
    both['geojson']['features'].insert(0, {'type': 'Feature', 'properties': {'kind': 'temple'},
        'geometry': {'type': 'Polygon', 'coordinates': [[[20, 20], [80, 20], [80, 80], [20, 80], [20, 20]]]}})
    assert interiors.plan(APPEARANCE, both, 50, 50)['building']['kind'] == 'house'
    both['geojson']['features'][0]['id'] = 'shrine'
    assert interiors.plan(APPEARANCE, both, 50, 50, building_id='shrine')['building']['kind'] == 'temple'


def test_step_inside_keeps_one_grid_scaled_plank_asset_for_every_floor(library):
    from studio_routes.scenes import dispatch_scene_route
    from test_map_objects import png_asset

    parent = town()
    route = f"/api/scenes/{parent['id']}/interior"
    planks = png_asset('scene-texture-planks-plan', size=(64, 64))
    response = dispatch_scene_route('POST', route, body={'x':50, 'y':50, 'storeys':3, 'floor_asset':planks})
    assert response.status == 201
    folder = scenes.resolve(response.body['scene']['id'])
    appearance = docs.read_document(folder, 'composition')['settings']['appearance']
    assert appearance['assets'] == [planks]
    floors = [o for o in appearance['objects'] if o['texture']]
    assert len(floors) == 3
    assert all(o['locked'] and o['name'] == 'Floor' and o['texture'] == planks['id'] for o in floors)
    assert all(o['texture_tile'] == pytest.approx(min(100,800/appearance['scene']['columns']),abs=.0001)
               for o in floors)
    before = hotspots.read_folder(scenes.resolve(parent['id']))
    with pytest.raises(ValueError):
        interiors.create(parent['id'], 50, 50, floor_asset={**planks, 'data':'bad image'})
    assert hotspots.read_folder(scenes.resolve(parent['id'])) == before


def test_city_tavern_uses_its_own_storeys_and_a_separate_cellar_flight():
    src = settlement()
    building = src['geojson']['features'][0]
    building['properties'].update(use='tavern', storeys=2, cellar=True, anchor='abcdef01')
    built = interiors.plan(APPEARANCE, src, 50, 50)
    assert built['building']['kind'] == 'tavern'
    assert built['building']['storeys'] == 2
    layers = {layer['id']: layer['level'] for layer in built['object_layers']}
    assert sorted(layers.values()) == [-1, 0, 1]
    flights = {o['id']: o for o in built['objects'] if o['kind'] == 'stairs'}
    assert len(flights) == 4
    for ident, stair in flights.items():
        target = flights[stair['stair_to']]
        assert target['stair_to'] == ident
        assert abs(layers[stair['layer']] - layers[target['layer']]) == 1
    assert len({(s['x'], s['y']) for s in flights.values()}) == 2
    assert any('Barrel' in o['name'] and layers[o['layer']] == -1 for o in built['objects'] if 'layer' in o)
    building['properties'].update(use='workshop', trade='smith', storeys=1, cellar=False)
    forge = interiors.plan(APPEARANCE, src, 50, 50)
    assert forge['building']['kind'] == 'forge'
    assert forge['building']['storeys'] == 1 and 'object_layers' not in forge


def test_city_npcs_start_on_free_squares_hidden_from_players(library):
    from world import tabletop
    names = ['Reed', 'Lea', 'Spring']
    made = interiors.create(town()['id'], 50, 50, residents=names)
    identifier = made['scene']['id']
    tokens = tabletop.read(identifier, floor=0)['state']['tokens']
    assert [p['name'] for p in tokens] == names
    assert len({(p['x'], p['y']) for p in tokens}) == len(names)
    assert all(p['kind'] == 'npc' and not p['visible'] for p in tokens)
    assert not tabletop.read(identifier, floor=0, player=True)['state']['tokens']
    assert not tabletop.read(identifier, floor=1)['state']['tokens']
