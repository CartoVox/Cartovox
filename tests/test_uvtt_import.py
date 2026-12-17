"""Universal VTT battle maps (.dd2vtt/.uvtt) imported as scenes (CS-VTT).

The fixtures are built here from the public format description (Arkenforge's
"Universal VTT files" page): a ``resolution`` block, ``line_of_sight`` and
``objects_line_of_sight`` polylines, ``portals``, ``lights``,
``environment`` and a base64 ``image``. No third-party file is used.

What is proved:

* a CartoVox scene exported, imported and exported again keeps its walls,
  low walls, doors (with their states) and lights to 1e-6 of a square;
* the format's variants (format 0.2 and 0.3, with and without lights,
  ``line_of_sight`` and the ``walls`` spelling, ``objects_line_of_sight``,
  portals closed and open, a moved map origin, PNG/JPEG/WebP or no picture,
  a ratio CartoVox cannot draw exactly) land where the file puts them;
* malformed and hostile files are refused whole, in the six interface
  languages, and leave nothing behind;
* existing scenes are untouched by an import or a refusal.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import math
import struct
import zlib
from pathlib import Path

import pytest
from PIL import Image

from world import map_documents, uvtt_import
from world.map_objects import DEFAULT
from world.vtt_export import scene_features, universal_vtt
from studio_routes.scenes import dispatch_scene_route

ROOT = Path(__file__).resolve().parents[1]
AUDIT = Path(__file__).with_name('fixtures') / 'scene_audit_rooms.json'
TOLERANCE = 1e-6


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    from world import scene_projects
    return scene_projects


def png(size, kind='PNG', colour='#b8a888'):
    out = io.BytesIO()
    Image.new('RGB', size, colour).save(out, format=kind)
    return out.getvalue()


def encode(document):
    return base64.b64encode(json.dumps(document).encode()).decode()


def post(document, **extra):
    data = document if isinstance(document, str) else encode(document)
    return dispatch_scene_route('POST', '/api/scenes/import-vtt', body={'data': data, **extra})


def appearance_of(library, scene_id):
    folder = library.resolve(scene_id)
    return map_documents.read_document(folder, 'composition')['settings']['appearance']


def export(appearance, image=None):
    """What Scene Studio's Universal VTT export writes for ``appearance``."""
    geojson, extent, grid, lights = scene_features(appearance)
    return universal_vtt(geojson, grid=grid, extent=extent, lights_m=lights, image_png=image)


def same_points(a, b):
    assert len(a) == len(b)
    for p, q in zip(a, b):
        assert abs(p['x'] - q['x']) <= TOLERANCE and abs(p['y'] - q['y']) <= TOLERANCE, (p, q)


def same_tabletop(first, second):
    """Walls, low walls, doors and lights agree to 1e-6 of a square."""
    for key in ('line_of_sight', 'objects_line_of_sight'):
        assert len(first[key]) == len(second[key]), key
        for a, b in zip(first[key], second[key]):
            same_points(a, b)
    assert len(first['portals']) == len(second['portals'])
    for a, b in zip(first['portals'], second['portals']):
        same_points(a['bounds'], b['bounds'])
        same_points([a['position']], [b['position']])
        assert a['closed'] == b['closed'] and a['state'] == b['state']
        assert abs(math.remainder(a['rotation'] - b['rotation'], math.tau)) <= TOLERANCE
    assert len(first['lights']) == len(second['lights'])
    for a, b in zip(first['lights'], second['lights']):
        same_points([a['position']], [b['position']])
        assert abs(a['range'] - b['range']) <= TOLERANCE
        assert abs(a['intensity'] - b['intensity']) <= TOLERANCE and a['color'] == b['color']


def handmade(canvas):
    """A room set with every kind of tabletop piece, some at the sheet's edges."""
    def wall(id, points, x, y, size, height=10, angle=0, aspect=1, kind='path'):
        return {**DEFAULT, 'id': id, 'kind': kind, 'name': 'Wall', 'points': points, 'x': x, 'y': y,
                'size': size, 'aspect': aspect, 'angle': angle, 'height': height}

    def door(id, x, y, size, angle, state):
        return {**DEFAULT, 'id': id, 'kind': 'door', 'name': 'Door', 'x': x, 'y': y, 'size': size,
                'angle': angle, 'door_state': state, 'height': 7}
    objects = [
        wall('north', [[-1, 0], [-.2, 0], [.3, .4], [1, .1]], 50, 20, 30, angle=8),
        wall('tower', [[-1, 1], [0, -1], [1, 1]], 30, 60, 6, kind='polygon'),
        wall('long', [[-1, 0], [1, 0]], 80, 50, 12, angle=90, aspect=3.5),
        wall('crates', [[-1, -1], [1, 1]], 65, 75, 4, height=3),
        wall('low', [[-1, 0], [0, .5], [1, 0]], 20, 85, 8, height=2.5),
        door('front', 40, 40, 4, 0, 'closed'),
        door('side', 70, 30, 3, 90, 'open'),
        door('vault', 25, 30, 5, -135, 'locked'),
        door('hidden', 55, 65, 3.5, 30, 'secret'),
        # A door in the top edge: its own square would leave the sheet.
        door('edge', 50, 1, 4, 180, 'closed'),
    ]
    lights = [{'id': 'torch', 'name': 'Torch', 'x': 30, 'y': 40, 'radius': 8, 'intensity': .9, 'softness': .7,
               'color': '#ffb060'},
              {'id': 'moon', 'name': 'Moonwell', 'x': 75.5, 'y': 80.25, 'radius': 22.5, 'intensity': .35,
               'softness': .7, 'color': '#a0c8ff'}]
    return {'scene': {'background': '#ddd3bd', 'grid': 'square', 'columns': 40, 'color': '#6f6657',
                      'opacity': .3, 'cell_size': 5, 'unit': 'ft', 'canvas': canvas, 'space': 'local', 'level': 0},
            'objects': objects,
            'lighting': {'enabled': True, 'darkness': .45, 'shade': '#172033', 'lights': lights}}


def saved(library, appearance):
    made = library.create('Source scene', appearance['scene']['canvas'])
    folder = library.resolve(made['id'])
    value = map_documents.read_document(folder, 'composition')
    value['settings']['appearance'].update(appearance)
    map_documents.save_document(folder, value)
    return appearance_of(library, made['id'])


# -- round trip ----------------------------------------------------------------

@pytest.mark.parametrize('canvas', ['landscape', 'wide', 'square', 'portrait', 'tall'])
def test_a_cartovox_scene_exported_imported_and_exported_again_keeps_every_piece(library, canvas):
    source = saved(library, handmade(canvas))
    first = export(source)
    span = first['resolution']['map_size']
    first_with_picture = export(source, png((span['x'] * 50, span['y'] * 50)))
    assert first['line_of_sight'] and first['objects_line_of_sight'] and len(first['portals']) == 5
    assert {row['state'] for row in first['portals']} == {'closed', 'open', 'locked', 'secret'}
    response = post(first_with_picture, name='Round trip')
    assert response.status == 201, response.body
    scene = response.body['scene']
    assert scene['imported_map'] and response.body['report']['left_out'] == 0
    imported = appearance_of(library, scene['id'])
    assert imported['scene']['columns'] == 40 and imported['scene']['grid'] == 'square'
    second = export(imported)
    same_tabletop(first, second)
    # And once more: an imported map exports what it imported.
    again = post(export(imported, png((span['x'] * 50, span['y'] * 50))), name='Twice')
    same_tabletop(first, export(appearance_of(library, again.body['scene']['id'])))


def test_the_audit_room_set_round_trips_through_a_real_tabletop_scene(library):
    recorded = json.loads(AUDIT.read_text(encoding='utf-8'))
    source = saved(library, {'scene': recorded['scene'], 'lighting': recorded['lighting'],
                             'objects': [{**DEFAULT, **row} for row in recorded['objects']]})
    first = export(source)
    assert len(first['line_of_sight']) >= 10 and first['portals'] and first['lights']
    response = post(first, name='Audit rooms')
    assert response.status == 201, response.body
    same_tabletop(first, export(appearance_of(library, response.body['scene']['id'])))


def test_a_scene_exported_twice_through_import_keeps_its_picture_on_the_grid(library):
    source = saved(library, handmade('landscape'))
    first = export(source, png((40 * 64, 27 * 64)))
    response = post(first)
    reference = appearance_of(library, response.body['scene']['id'])['reference']
    # The picture's top left is the map's, at 64 pixels a square over 40 columns.
    assert reference['width_percent'] == pytest.approx(100)
    assert reference['x'] == pytest.approx(50)
    assert reference['y'] * 2 / 100 * (27 / 40 * 1000) == pytest.approx(27 / 40 * 1000, abs=1e-6)
    assert reference['locked'] and reference['export'] and reference['opacity'] == 1


# -- hand-built fixtures of the format's variants ---------------------------

def dungeondraft(**changes):
    """A Dungeondraft-like format 0.3 map, 20 x 12 squares at 70 pixels."""
    document = {
        'format': 0.3,
        'resolution': {'map_origin': {'x': 0, 'y': 0}, 'map_size': {'x': 20, 'y': 12}, 'pixels_per_grid': 70},
        'line_of_sight': [
            [{'x': 1, 'y': 1}, {'x': 9, 'y': 1}, {'x': 9, 'y': 5}],
            [{'x': 11, 'y': 1}, {'x': 19, 'y': 1}, {'x': 19, 'y': 11}, {'x': 1, 'y': 11}, {'x': 1, 'y': 1}],
        ],
        'objects_line_of_sight': [[{'x': 4.5, 'y': 6}, {'x': 6.5, 'y': 6}, {'x': 6.5, 'y': 7}]],
        'portals': [
            {'position': {'x': 10, 'y': 1}, 'bounds': [{'x': 9, 'y': 1}, {'x': 11, 'y': 1}],
             'rotation': 0, 'closed': True, 'freestanding': False},
            {'position': {'x': 9, 'y': 6}, 'bounds': [{'x': 9, 'y': 5}, {'x': 9, 'y': 7}],
             'rotation': math.pi / 2, 'closed': False, 'freestanding': False},
            {'position': {'x': 15, 'y': 6}, 'bounds': [{'x': 14.5, 'y': 6}, {'x': 15.5, 'y': 6}],
             'rotation': 0, 'closed': True, 'freestanding': True},
        ],
        'environment': {'baked_lighting': False, 'ambient_light': 'ff404060'},
        'lights': [
            {'position': {'x': 5, 'y': 3}, 'range': 4, 'intensity': 1, 'color': 'ffeccd8b', 'shadows': True},
            {'position': {'x': 15, 'y': 8.5}, 'range': 2.5, 'intensity': .6, 'color': 'ff80b0ff', 'shadows': False},
        ],
        'image': base64.b64encode(png((20 * 70, 12 * 70))).decode(),
        'software': 'hand-built fixture', 'creator': 'CartoVox tests',
    }
    document.update(changes)
    return document


def grid_lines(appearance):
    """The imported scene's walls, low walls, doors and lights in squares,
    as the exporter reads them, with the sheet's origin at the map's."""
    return export(appearance)


def test_format_0_3_with_lights_lands_every_piece_where_the_file_puts_it(library):
    document = dungeondraft()
    response = post(document, name='Crypt of the hand-built fixture')
    assert response.status == 201, response.body
    report = response.body['report']
    assert report == {**report, 'walls': 2, 'low_walls': 1, 'doors': 3, 'lights': 2, 'left_out': 0, 'columns': 20,
                      'squares': [20, 12], 'pixels_per_grid': 70, 'reduced': False}
    appearance = appearance_of(library, response.body['scene']['id'])
    assert appearance['scene']['canvas'] == '5:3' and appearance['scene']['unit'] == 'ft'
    back = grid_lines(appearance)
    assert back['resolution']['map_size'] == {'x': 20, 'y': 12}
    for wanted, actual in zip(document['line_of_sight'], back['line_of_sight']):
        same_points(actual, wanted)
    same_points(back['objects_line_of_sight'][0], document['objects_line_of_sight'][0])
    for wanted, actual in zip(document['portals'], back['portals']):
        same_points(actual['bounds'], wanted['bounds'])
        assert actual['closed'] == wanted['closed']
        assert actual['state'] == ('closed' if wanted['closed'] else 'open')
    for wanted, actual in zip(document['lights'], back['lights']):
        same_points([actual['position']], [wanted['position']])
        assert actual['range'] == pytest.approx(wanted['range'], abs=TOLERANCE)
        assert actual['color'] == wanted['color']
    assert appearance['lighting']['enabled']
    # A dim ambient (#404060) is a dark scene; the picture is not baked.
    assert appearance['lighting']['darkness'] == pytest.approx(1 - (.2126 * 64 + .7152 * 64 + .0722 * 96) / 255)


def test_format_0_2_without_lights_or_environment_imports_walls_and_doors_only(library):
    document = dungeondraft(format=0.2)
    for key in ('lights', 'environment', 'objects_line_of_sight', 'software', 'creator'):
        document.pop(key)
    document['image'] = base64.b64encode(png((1400, 840), 'WEBP')).decode()
    response = post(document)
    assert response.status == 201, response.body
    appearance = appearance_of(library, response.body['scene']['id'])
    assert not appearance['lighting']['enabled'] and appearance['lighting']['lights'] == []
    back = grid_lines(appearance)
    assert back['lights'] == [] and back['objects_line_of_sight'] == []
    assert len(back['line_of_sight']) == 2 and len(back['portals']) == 3
    assert response.body['scene']['name'] == 'Battle map'


def test_line_of_sight_and_the_walls_spelling_and_low_walls_are_each_their_own_kind(library):
    sight = dungeondraft()
    walls = dungeondraft(walls=sight.pop('line_of_sight'))
    both = dungeondraft(walls=[[{'x': 0, 'y': 0}, {'x': 5, 'y': 5}]])
    first, second, third = (appearance_of(library, post(row).body['scene']['id']) for row in (sight, walls, both))
    assert grid_lines(first)['line_of_sight'] == []
    # "walls" stands in for line_of_sight when only it is given ...
    for actual, wanted in zip(grid_lines(second)['line_of_sight'], walls['walls']):
        same_points(actual, wanted)
    # ... and the format's own key wins when both are.
    assert len(grid_lines(third)['line_of_sight']) == 2
    # objects_line_of_sight is a low wall: it blocks a body, not a view.
    low = [row for row in second['objects'] if row['name'] == 'Imported low wall']
    tall = [row for row in second['objects'] if row['name'] == 'Imported wall']
    assert low and all(row['height'] * .3048 < 1.5 for row in low)
    assert tall and all(row['height'] * .3048 >= 1.5 for row in tall)


def test_portals_closed_open_and_cartovox_states_keep_their_state(library):
    document = dungeondraft()
    document['portals'][0]['state'] = 'locked'
    document['portals'][2]['state'] = 'secret'
    document['portals'][1]['state'] = 'locked'  # contradicts closed: false
    appearance = appearance_of(library, post(document).body['scene']['id'])
    states = [row['door_state'] for row in appearance['objects'] if row['kind'] == 'door']
    assert states == ['locked', 'open', 'secret']


def test_a_moved_map_origin_is_the_sheet_top_left(library):
    document = dungeondraft()
    shift = {'x': -7.25, 'y': 12.5}
    document['resolution']['map_origin'] = shift

    def moved(point):
        return {'x': point['x'] + shift['x'], 'y': point['y'] + shift['y']}
    original = json.loads(json.dumps(document))
    document['line_of_sight'] = [[moved(p) for p in run] for run in document['line_of_sight']]
    document['objects_line_of_sight'] = [[moved(p) for p in run] for run in document['objects_line_of_sight']]
    for portal in document['portals']:
        portal['bounds'] = [moved(p) for p in portal['bounds']]
        portal['position'] = moved(portal['position'])
    for light in document['lights']:
        light['position'] = moved(light['position'])
    back = grid_lines(appearance_of(library, post(document).body['scene']['id']))
    for actual, wanted in zip(back['line_of_sight'], original['line_of_sight']):
        same_points(actual, wanted)
    for actual, wanted in zip(back['portals'], original['portals']):
        same_points(actual['bounds'], wanted['bounds'])
    same_points([back['lights'][0]['position']], [original['lights'][0]['position']])


def test_jpeg_data_urls_and_maps_without_a_picture_are_accepted(library):
    with_jpeg = dungeondraft(image='data:image/jpeg;base64,' + base64.b64encode(png((1400, 840), 'JPEG')).decode())
    appearance = appearance_of(library, post(with_jpeg).body['scene']['id'])
    assert appearance['reference']['source_format'] == 'jpeg'
    bare = dungeondraft()
    bare.pop('image')
    response = post(bare)
    assert response.status == 201
    appearance = appearance_of(library, response.body['scene']['id'])
    assert 'reference' not in appearance or appearance['reference'] is None
    assert appearance['scene']['opacity'] == .3
    assert not response.body['scene'].get('imported_map')


def test_a_ratio_cartovox_cannot_draw_leaves_clear_squares_and_exact_walls(library):
    document = dungeondraft(image=base64.b64encode(png((101 * 20, 60 * 20))).decode())
    document['resolution'].update(map_size={'x': 101, 'y': 60}, pixels_per_grid=20)
    document['line_of_sight'].append([{'x': 100.5, 'y': 59.5}, {'x': 0.25, 'y': 59.75}])
    response = post(document)
    assert response.status == 201, response.body
    appearance = appearance_of(library, response.body['scene']['id'])
    scene = appearance['scene']
    assert scene['columns'] == 101 and scene['canvas'] != '101:60'
    across, down = (int(part) for part in scene['canvas'].split(':'))
    assert scene['columns'] * down / across >= 60
    back = grid_lines(appearance)
    for actual, wanted in zip(back['line_of_sight'], document['line_of_sight']):
        same_points(actual, wanted)
    reference = appearance['reference']
    assert reference['width_percent'] == pytest.approx(100)


def test_a_wall_of_more_points_than_one_path_holds_is_split_and_kept(library):
    ring = [{'x': 10 + 8 * math.cos(i / 600 * math.tau), 'y': 6 + 5 * math.sin(i / 600 * math.tau)}
            for i in range(601)]
    document = dungeondraft(line_of_sight=[ring], portals=[], lights=[])
    document.pop('objects_line_of_sight')
    response = post(document)
    assert response.status == 201 and response.body['report']['walls'] == 3
    paths = [row for row in appearance_of(library, response.body['scene']['id'])['objects'] if row['kind'] == 'path']
    joined = []
    for row in paths:
        from world.map_objects import transform_points
        sheet = transform_points(row, row['points'], 1000, 600)
        points = [{'x': x / 50, 'y': y / 50} for x, y in sheet]
        joined += points if not joined else points[1:]
    same_points(joined, ring)


def test_a_large_picture_is_reduced_without_moving_a_wall(library):
    document = dungeondraft(image=base64.b64encode(png((5600, 3360))).decode())
    document['resolution']['pixels_per_grid'] = 280
    response = post(document)
    assert response.status == 201 and response.body['report']['reduced']
    appearance = appearance_of(library, response.body['scene']['id'])
    assert appearance['reference']['width'] * appearance['reference']['height'] <= 16_000_000
    assert appearance['reference']['width_percent'] == pytest.approx(100)
    for actual, wanted in zip(grid_lines(appearance)['line_of_sight'], document['line_of_sight']):
        same_points(actual, wanted)


def test_lights_and_doors_off_the_map_are_left_out_and_counted(library):
    document = dungeondraft()
    document['lights'].append({'position': {'x': -40, 'y': 3}, 'range': 4, 'intensity': 1, 'color': 'ffffffff'})
    document['line_of_sight'].append([{'x': 300, 'y': 300}, {'x': 310, 'y': 300}])
    response = post(document)
    assert response.status == 201
    assert response.body['report']['left_out'] == 2 and response.body['report']['lights'] == 2


def test_an_import_under_a_site_level_is_its_child(library):
    parent = library.create('Keep, ground floor')
    response = post(dungeondraft(), name='Cellar battle map', parent_id=parent['id'])
    assert response.status == 201, response.body
    assert response.body['scene']['parent']['id'] == parent['id']


# -- malformed and hostile files ------------------------------------------------

def patched_png(width, height):
    """A PNG whose header claims ``width`` x ``height`` (its data is tiny)."""
    raw = bytearray(png((4, 4)))
    ihdr = struct.pack('>II', width, height) + bytes(raw[24:29])
    raw[16:29] = ihdr
    raw[29:33] = struct.pack('>I', zlib.crc32(b'IHDR' + ihdr) & 0xffffffff)
    return bytes(raw)


def gif():
    out = io.BytesIO()
    Image.new('RGB', (8, 8)).save(out, format='GIF')
    return out.getvalue()


HOSTILE = {
    'not base64': ('!!!', uvtt_import.NOT_UVTT),
    'empty': ('', uvtt_import.NOT_UVTT),
    'not json': (base64.b64encode(b'<svg onload="alert(1)"/>').decode(), uvtt_import.NOT_JSON),
    'json list': (encode([1, 2]), uvtt_import.NOT_UVTT),
    'no resolution': (encode({'format': 0.3, 'line_of_sight': []}), uvtt_import.NOT_UVTT),
    'nan': (base64.b64encode(json.dumps(dungeondraft()).replace('"range": 4', '"range": NaN').encode()).decode(),
            uvtt_import.NOT_JSON),
    'infinity': (base64.b64encode(b'{"resolution": {"map_size": {"x": Infinity, "y": 1}}}').decode(),
                 uvtt_import.NOT_JSON),
    'deep nesting': (base64.b64encode(b'{"resolution": {}, "x": ' + b'[' * 50 + b']' * 50 + b'}').decode(),
                     uvtt_import.TOO_DEEP),
    'recursion bomb': (base64.b64encode(b'[' * 200_000 + b']' * 200_000).decode(), uvtt_import.TOO_DEEP),
    'container flood': (base64.b64encode(b'{"resolution":{},"x":[' + b'{},' * 400_001 + b'{}]}').decode(),
                        uvtt_import.TOO_DEEP),
    'zero map': (encode(dungeondraft(resolution={'map_size': {'x': 0, 'y': 12}, 'pixels_per_grid': 70})),
                 uvtt_import.BAD_GRID),
    'string size': (encode(dungeondraft(resolution={'map_size': {'x': '20', 'y': 12}, 'pixels_per_grid': 70})),
                    uvtt_import.BAD_GRID),
    'bool grid': (encode(dungeondraft(resolution={'map_size': {'x': 20, 'y': 12}, 'pixels_per_grid': True})),
                  uvtt_import.BAD_GRID),
    'too wide': (encode(dungeondraft(image=None, resolution={'map_size': {'x': 401, 'y': 12}, 'pixels_per_grid': 70})),
                 uvtt_import.TOO_BIG_MAP),
    'bool point': (encode(dungeondraft(line_of_sight=[[{'x': True, 'y': 1}, {'x': 2, 'y': 2}]])),
                   uvtt_import.BAD_ENTRY),
    'huge point': (encode(dungeondraft(line_of_sight=[[{'x': 1e300, 'y': 1}, {'x': 2, 'y': 2}]])),
                   uvtt_import.BAD_ENTRY),
    'wall not a list': (encode(dungeondraft(line_of_sight={'a': 1})), uvtt_import.BAD_ENTRY),
    'portal without bounds': (encode(dungeondraft(portals=[{'position': {'x': 1, 'y': 1}, 'closed': True}])),
                              uvtt_import.BAD_ENTRY),
    'portal closed text': (encode(dungeondraft(portals=[{'bounds': [{'x': 1, 'y': 1}, {'x': 2, 'y': 1}],
                                                         'closed': 'yes'}])), uvtt_import.BAD_ENTRY),
    'light without place': (encode(dungeondraft(lights=[{'range': 3}])), uvtt_import.BAD_ENTRY),
    'too many lights': (encode(dungeondraft(lights=[{'position': {'x': 1, 'y': 1}, 'range': 1}] * 257)),
                        uvtt_import.TOO_MANY),
    'svg picture': (encode(dungeondraft(image=base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"/>').decode())),
                    uvtt_import.BAD_IMAGE),
    'gif picture': (encode(dungeondraft(image=base64.b64encode(gif()).decode())), uvtt_import.BAD_IMAGE),
    'picture not base64': (encode(dungeondraft(image='%%%')), uvtt_import.BAD_IMAGE),
    'truncated picture': (encode(dungeondraft(image=base64.b64encode(png((200, 200))[:60]).decode())),
                          uvtt_import.BAD_IMAGE),
    'picture bomb': (encode(dungeondraft(image=base64.b64encode(patched_png(60000, 60000)).decode())),
                     uvtt_import.HUGE_IMAGE),
    'picture not text': (encode(dungeondraft(image=12)), uvtt_import.BAD_IMAGE),
    'name with a control': (encode(dungeondraft()), uvtt_import.BAD_NAME),
}


@pytest.mark.parametrize('case', sorted(HOSTILE))
def test_malformed_and_hostile_files_are_refused_whole_and_leave_nothing(library, case):
    data, message = HOSTILE[case]
    response = post(data, **({'name': 'Bad\x07name'} if case == 'name with a control' else {}))
    assert response.status == 400, response.body
    assert response.body['error'] == message
    assert response.body['i18n']['error']['key'] == message
    root = library.root()
    assert not root.exists() or not any(path.name.startswith('scene_') for path in root.iterdir())


def test_a_file_past_the_size_limit_is_refused_before_it_is_decoded(library, monkeypatch):
    monkeypatch.setattr(uvtt_import, 'MAX_FILE_BYTES', 1024)
    response = post(dungeondraft())
    assert response.status == 400 and response.body['error'] == uvtt_import.TOO_LARGE


def test_every_refusal_is_said_in_the_six_interface_languages():
    with (ROOT / 'tools/localisation/messages.tsv').open(encoding='utf-8') as handle:
        rows = {row['English']: row for row in csv.DictReader(handle, delimiter='\t')}
    messages = [value for name, value in vars(uvtt_import).items() if name.isupper() and isinstance(value, str)
                and name not in ('SHEET',)]
    assert len(messages) == 11
    for message in messages:
        row = rows[message]
        assert all(row[language].strip() for language in ('de', 'fr', 'es', 'pt', 'pl'))
        assert all(row[language] != message for language in ('de', 'fr', 'es', 'pt', 'pl'))


# -- neutrality -------------------------------------------------------------------

def tree_digest(root):
    digest = hashlib.sha256()
    for path in sorted(Path(root).rglob('*')):
        if path.is_file():
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_existing_scenes_are_untouched_by_an_import_or_a_refusal(library):
    image = 'data:image/png;base64,' + base64.b64encode(png((640, 480))).decode()
    kept = [library.create('Blank cellar'), library.create('Own map', image=image),
            library.create('Wide hall', 'wide')]
    before = {row['id']: tree_digest(library.resolve(row['id'])) for row in kept}
    metadata = {row['id']: json.loads((library.resolve(row['id']) / 'scene.json').read_text()) for row in kept}
    assert 'imported_map' not in metadata[kept[0]['id']] and metadata[kept[1]['id']]['imported_map']
    assert post(dungeondraft()).status == 201
    assert post(HOSTILE['picture bomb'][0]).status == 400
    assert post(dungeondraft(), parent_id=kept[0]['id']).status == 201
    for row in kept:
        assert tree_digest(library.resolve(row['id'])) == before[row['id']], row['name']


def test_an_imported_map_travels_in_a_scene_backup_and_its_name_is_only_a_name(library):
    response = post(dungeondraft(), name='../../outside/crypt')
    assert response.status == 201
    scene = response.body['scene']
    assert scene['name'] == '../../outside/crypt'
    folder = library.resolve(scene['id'])
    assert folder.parent == library.root() and sorted(path.name for path in folder.iterdir()) == sorted(
        path.name for path in library.resolve(library.create('Plain')['id']).iterdir())
    settings = map_documents.read_document(folder, 'composition')['settings']
    restored = library.import_backup(base64.b64encode(library.export_backup(scene['id'])).decode())
    assert map_documents.read_document(library.resolve(restored['id']), 'composition')['settings'] == settings
