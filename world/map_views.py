"""Named World-map views, carried in project backups with revision-safe writes.

Camera coordinates are fractions of the fitted sheet, not window pixels. The
catalogue remains the authority for available layers and filter choices; missing
choices are reported on reopening, never silently substituted in this file.
"""
import json
import math
from pathlib import Path
import re
import uuid

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized

FILENAME = 'map_views.json'
MAX_VIEWS = 50
MAX_BYTES = 256 * 1024


def text(value, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value) > limit \
            or any(ord(c) < 32 for c in value):
        raise ValueError(f'Use 1 to {limit} printable characters')
    return value.strip()


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError('Invalid saved map position')
    return value


def strings(value):
    if not isinstance(value, list) or len(value) > 200:
        raise ValueError('Invalid saved map layers')
    return list(dict.fromkeys(text(item) for item in value))


def mapping(value, boolean=False):
    if not isinstance(value, dict) or len(value) > 100:
        raise ValueError('Invalid saved map filter')
    result = {}
    for key, item in value.items():
        if boolean and type(item) is not bool:
            raise ValueError('A map overlay is on or off')
        result[text(key)] = item if boolean else text(item)
    return result


#: What a view saved on a continent or region map keeps of it
#: (web/continent-maps.js captureMap): which map, its view, and where it
#: looks in fractions of its frame and multiples of its fitted zoom.
MAP_KEYS = frozenset(('kind', 'number', 'region', 'level', 'name', 'view', 'season',
                      'projection', 'fx', 'fy', 'zoom'))


def clean_map(value):
    """A saved view's continent or region map, or None for the World map."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != MAP_KEYS \
            or value['kind'] not in ('continent', 'region'):
        raise ValueError('Invalid saved continent or region map')
    if value['kind'] == 'continent':
        if type(value['number']) is not int or not 0 < value['number'] < 100000:
            raise ValueError('Invalid saved continent')
        region, level = None, None
    else:
        region, level = value['region'], value['level']
        if not isinstance(region, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', region) \
                or level not in ('standard', 'high', 'ultra'):
            raise ValueError('Invalid saved region map')
    name = value['name']
    if not isinstance(name, str) or len(name) > 120 or any(ord(c) < 32 for c in name):
        raise ValueError('Invalid saved map name')
    return {'kind': value['kind'],
            'number': value['number'] if value['kind'] == 'continent' else None,
            'region': region, 'level': level, 'name': name.strip(),
            'view': text(value['view']),
            'season': text(value['season']) if value['season'] is not None else None,
            'projection': text(value['projection']),
            'fx': number(value['fx'], -1, 2), 'fy': number(value['fy'], -1, 2),
            'zoom': number(value['zoom'], 0.05, 65536)}


def clean_view(value):
    base = {'id', 'name', 'layer', 'layer_title', 'camera', 'presentation',
            'turn', 'filters', 'landmarks', 'grid'}
    if not isinstance(value, dict) or set(value) - {'map'} != base:
        raise ValueError('Invalid saved map view')
    if not isinstance(value['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', value['id']):
        raise ValueError('Invalid map view identity')
    camera, look, layers, grid = (value[key] for key in ('camera', 'presentation', 'landmarks', 'grid'))
    if not isinstance(camera, dict) or set(camera) != {'x', 'y', 'zoom'}:
        raise ValueError('A map view needs a position and zoom')
    # `rivers` (shown or hidden) arrived after the first saved views, which
    # keep whatever the world shows when they are opened; so did the flat
    # map's central meridian.
    if not isinstance(look, dict) or set(look) - {'rivers', 'central_meridian'} != {'projection', 'map_style', 'shallows'} \
            or ('rivers' in look and type(look['rivers']) is not bool) \
            or ('central_meridian' in look and (type(look['central_meridian']) not in (int, float)
                                                or not -180 <= look['central_meridian'] <= 180)):
        raise ValueError('A map view needs its map appearance')
    if not isinstance(layers, dict) or set(layers) - {'lettering'} != {'enabled', 'categories', 'realm'} \
            or type(layers['enabled']) is not bool or not isinstance(layers['realm'], str):
        raise ValueError('Invalid borders and places selection')
    lettering = {}
    if 'lettering' in layers:
        choice = layers['lettering']
        if not isinstance(choice, dict) or set(choice) != {'text', 'icons', 'fixedSize', 'textSize', 'iconSize'} \
                or any(type(choice[key]) is not bool for key in ('text', 'icons', 'fixedSize')):
            raise ValueError('Invalid saved map lettering')
        lettering = {'lettering': {**{key: choice[key] for key in ('text', 'icons', 'fixedSize')},
                                  **{key: number(choice[key], .6, 1.8) for key in ('textSize', 'iconSize')}}}
    if not isinstance(grid, dict) or set(grid) != {'mode', 'size'} \
            or grid['mode'] not in ('off', 'square', 'hex') \
            or not isinstance(grid['size'], dict) or set(grid['size']) != {'square', 'hex'} \
            or grid['size']['square'] not in ('1', '2', '5', '10', '15', '30') \
            or grid['size']['hex'] not in ('250', '500', '1000', '2000'):
        raise ValueError('Invalid map grid')
    filters = value['filters']
    if filters is not None:
        if not isinstance(filters, dict) or set(filters) != {'selected', 'overlays', 'variant', 'parameters'}:
            raise ValueError('Invalid map class filters')
        filters = {'selected': strings(filters['selected']),
                   'overlays': mapping(filters['overlays'], boolean=True),
                   'variant': text(filters['variant']) if filters['variant'] is not None else None,
                   'parameters': mapping(filters['parameters'])}
    return {'id': value['id'], 'name': text(value['name'], 80),
            'layer': text(value['layer']), 'layer_title': text(value['layer_title']),
            'camera': {'x': number(camera['x'], -4, 5), 'y': number(camera['y'], -4, 5),
                       'zoom': number(camera['zoom'], .6, 6)},
            'presentation': {key: item if key == 'rivers'
                             else number(item, -180, 180) if key == 'central_meridian' else text(item)
                             for key, item in look.items()},
            'turn': number(value['turn'], -180, 180), 'filters': filters,
            'landmarks': {'enabled': layers['enabled'], 'categories': strings(layers['categories']),
                          'realm': text(layers['realm']) if layers['realm'] else '', **lettering},
            'grid': {'mode': grid['mode'], 'size': dict(grid['size'])},
            **({'map': clean_map(value['map'])} if value.get('map') is not None else {})}


def _path(world_dir):
    path = Path(world_dir) / FILENAME
    if path.is_symlink():
        raise ValueError('Map views must be stored inside their project')
    return path


@synchronized
def read(world_dir):
    path = _path(world_dir)
    if not path.exists():
        return {'version': 1, 'revision': 0, 'views': []}
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Saved map views exceed 256 KiB')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or set(data) != {'version', 'revision', 'views'} \
            or type(data['version']) is not int or data['version'] != 1 \
            or type(data['revision']) is not int or data['revision'] < 0 \
            or not isinstance(data['views'], list) or len(data['views']) > MAX_VIEWS:
        raise ValueError('Saved map views are damaged or unsupported')
    views = [clean_view(row) for row in data['views']]
    if len({row['id'] for row in views}) != len(views):
        raise ValueError('Saved map views have duplicate identities')
    return {**data, 'views': views}


@synchronized
def change(world_dir, command):
    before = read(world_dir)
    if not isinstance(command, dict) or type(command.get('revision')) is not int \
            or command['revision'] != before['revision']:
        raise DocumentConflict('Saved views changed in another window. Reload views before saving again.')
    rows = before['views']
    action = command.get('action')
    if action == 'create':
        if len(rows) >= MAX_VIEWS:
            raise ValueError('A world keeps up to 50 saved views. Delete one first.')
        rows.append(clean_view({**command.get('view', {}), 'id': uuid.uuid4().hex}))
    else:
        index = next((i for i, row in enumerate(rows) if row['id'] == command.get('id')), None)
        if index is None:
            raise ValueError('That saved view is no longer in this world. Reload views.')
        if action == 'rename':
            rows[index] = {**rows[index], 'name': text(command.get('name'), 80)}
        elif action == 'replace':
            rows[index] = clean_view({**command.get('view', {}), 'id': rows[index]['id'], 'name': rows[index]['name']})
        elif action == 'delete':
            rows.pop(index)
        else:
            raise ValueError('Unknown saved view action')
    result = {**before, 'revision': before['revision'] + 1, 'views': rows}
    if len((json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > MAX_BYTES:
        raise ValueError('Saved map views exceed 256 KiB')
    atomic_write_json(str(_path(world_dir)), result)
    return result
