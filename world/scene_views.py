"""How a scene is looked at: its isometric settings, and its saved viewpoints.

The isometric view (``web/scene-iso-view.js``) is a picture of the plan, and
which corner it is seen from, whether the walls toward the reader are cut
down, which finishes the floors have, are choices about the picture rather
than facts about the scene. They still belong to the scene: an author who
turned a tavern to its best corner expects to find it there tomorrow. So they
are kept here, per saved map, and never in the map document -- a map whose
picture was never set up is byte for byte what it was.

A viewpoint is a named way of looking at the scene: a saved map, the floor
shown, the plan (at a zoom, centred on a point) or the isometric picture (from
a corner). A hotspot can open one (``scene_hotspots`` ``destination``), so a
pin on a town can open straight onto the tavern's upper floor seen from the
south-west.

Kept in ``views.json`` in the scene folder, with a revision so two windows do
not overwrite each other, and carried by scene backups.
"""
import math
import re

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, read_document, synchronized

FILENAME = 'views.json'
MAX_BYTES = 128 * 1024
MAX_VIEWPOINTS = 50
_ID = re.compile(r'[a-zA-Z0-9_-]{1,80}')

#: The isometric picture's settings, their choices and what they are before
#: an author chooses. The names match the view's own options.
SETTINGS = {
    'mode': ('plan', 'both', 'iso'),
    'view': ('auto', 0, 1, 2, 3),
    'cutaway': ('cut', 'full', 'low'),
    'walls': ('stone', 'brick', 'timber', 'plaster'),
    'floors': ('none', 'planks', 'flagstones', 'tiles', 'cobbles'),
    'ground': ('none', 'flagstones', 'cobbles', 'grass', 'earth'),
    'frame': ('content', 'canvas'),
}
SWITCHES = ('roofs', 'windows', 'shadows', 'floors_below', 'lamps', 'captions')
ZOOMS = (1, 2, 4)
MODES = ('plan', 'iso')


def _text(value, limit, what):
    if not isinstance(value, str) or not value.strip() or len(value) > limit \
            or any(ord(c) < 32 for c in value):
        raise ValueError(f'{what} needs 1 to {limit} printable characters')
    return value.strip()


def clean_settings(value):
    """One saved map's picture settings; only what was chosen is kept."""
    if not isinstance(value, dict) or set(value) - set(SETTINGS) - set(SWITCHES):
        raise ValueError('Unknown isometric view setting')
    result = {}
    for key, raw in value.items():
        if key in SWITCHES:
            if not isinstance(raw, bool):
                raise ValueError(f'The isometric setting {key} is on or off')
        elif raw not in SETTINGS[key] or isinstance(raw, bool):
            raise ValueError(f'Unknown choice for the isometric setting {key}')
        result[key] = raw
    return result


def _number(value, low, high, what):
    # The bounds first: math.isfinite() of a whole number past a float's
    # range raises OverflowError, which is no ValueError, so the request
    # failed with a 500 instead of saying what is wrong.
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f'{what} is a number from {low} to {high}')
    return value


def clean_viewpoint(value):
    from .map_objects import MAX_LEVEL, MIN_LEVEL
    if (not isinstance(value, dict)
            or set(value) != {'id', 'name', 'document', 'level', 'mode', 'zoom', 'x', 'y', 'view'}):
        raise ValueError('A viewpoint has a name, a saved map, a floor, a view and where it looks')
    if not isinstance(value['id'], str) or not _ID.fullmatch(value['id']):
        raise ValueError('Invalid viewpoint identity')
    if not isinstance(value['document'], str) or not _ID.fullmatch(value['document']):
        raise ValueError('A viewpoint looks at a saved map')
    level = value['level']
    if type(level) is not int or not MIN_LEVEL <= level <= MAX_LEVEL:
        raise ValueError(f'A viewpoint floor is a whole number from {MIN_LEVEL} to {MAX_LEVEL}')
    if value['mode'] not in MODES:
        raise ValueError('A viewpoint shows the plan or the isometric picture')
    if value['zoom'] not in ZOOMS or isinstance(value['zoom'], bool):
        raise ValueError('A viewpoint zooms the plan to 100%, 200% or 400%')
    if value['view'] not in SETTINGS['view'] or isinstance(value['view'], bool):
        raise ValueError('A viewpoint sees the picture from a corner, or the best one')
    return {'id': value['id'], 'name': _text(value['name'], 80, 'A viewpoint name'),
            'document': value['document'], 'level': level, 'mode': value['mode'], 'zoom': value['zoom'],
            'x': _number(value['x'], 0, 100, 'Where a viewpoint looks across'),
            'y': _number(value['y'], 0, 100, 'Where a viewpoint looks down'), 'view': value['view']}


def clean(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'settings', 'viewpoints'}
            or value['version'] != 1 or type(value['revision']) is not int or value['revision'] < 0
            or not isinstance(value['settings'], dict) or not isinstance(value['viewpoints'], list)
            or len(value['viewpoints']) > MAX_VIEWPOINTS):
        raise ValueError(f'Invalid scene views; up to {MAX_VIEWPOINTS} viewpoints')
    settings = {}
    for document, chosen in value['settings'].items():
        if not isinstance(document, str) or not _ID.fullmatch(document):
            raise ValueError('Isometric settings belong to a saved map')
        settings[document] = clean_settings(chosen)
    viewpoints, seen = [], set()
    for row in value['viewpoints']:
        row = clean_viewpoint(row)
        if row['id'] in seen:
            raise ValueError('Two viewpoints share one identity')
        seen.add(row['id'])
        viewpoints.append(row)
    return {'version': 1, 'revision': value['revision'], 'settings': settings, 'viewpoints': viewpoints}


def empty():
    return {'version': 1, 'revision': 0, 'settings': {}, 'viewpoints': []}


def read_folder(folder):
    import json
    path = folder / FILENAME
    if path.is_symlink():
        raise ValueError('Scene views must not be a symbolic link')
    if not path.exists():
        return empty()
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Scene views exceed 128 KiB')
    return clean(json.loads(path.read_text(encoding='utf-8')))


def write_folder(folder, value):
    import json
    value = clean(value)
    if len((json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()) > MAX_BYTES:
        raise ValueError('Scene views exceed 128 KiB')
    atomic_write_json(str(folder / FILENAME), value)


@synchronized
def read(identifier):
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    return read_folder(folder)


@synchronized
def save(identifier, command):
    """``settings`` for one saved map, or ``save_view`` / ``delete_view``."""
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier); scenes.metadata(folder)
    before = read_folder(folder)
    if not isinstance(command, dict) or type(command.get('revision')) is not int \
            or command['revision'] != before['revision']:
        raise DocumentConflict('This scene’s views changed in another window. Reload the scene to see them.')
    action = command.get('action')
    value = {**before, 'revision': before['revision'] + 1, 'settings': dict(before['settings']),
             'viewpoints': list(before['viewpoints'])}
    if action == 'settings':
        document = command.get('document')
        if not isinstance(document, str) or not _ID.fullmatch(document):
            raise ValueError('Choose a saved map')
        read_document(folder, document)
        chosen = clean_settings(command.get('settings'))
        if chosen:
            value['settings'][document] = chosen
        else:
            value['settings'].pop(document, None)
    elif action == 'save_view':
        view = clean_viewpoint(command.get('view'))
        read_document(folder, view['document'])
        rows = value['viewpoints']
        index = next((i for i, row in enumerate(rows) if row['id'] == view['id']), None)
        if index is None:
            if len(rows) >= MAX_VIEWPOINTS:
                raise ValueError(f'A scene keeps up to {MAX_VIEWPOINTS} viewpoints. Delete one first.')
            rows.append(view)
        else:
            rows[index] = view
    elif action == 'delete_view':
        rows = [row for row in value['viewpoints'] if row['id'] != command.get('id')]
        if len(rows) == len(value['viewpoints']):
            raise ValueError('That viewpoint is not in this scene. Reload the scene to see its viewpoints.')
        value['viewpoints'] = rows
    else:
        raise ValueError('Unknown scene view action')
    write_folder(folder, value)
    return value


def viewpoint(folder, identifier):
    """A saved viewpoint of a scene folder, or None when it has gone."""
    try:
        rows = read_folder(folder)['viewpoints']
    except (OSError, ValueError):
        return None
    return next((row for row in rows if row['id'] == identifier), None)
