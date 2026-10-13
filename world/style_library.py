"""Shared named artwork styles: a name for a look, usable in every map and scene.

*Copy artwork style* holds one copied style only while an editor is open. A
saved style is the same snapshot with a name: the ink, fill, line, opacity,
soft-edge, shadow and blend values of one object, kept in the author's data
folder beside the shared structure and artwork libraries. Applying one goes
through the ordinary copy-style preview, so it never changes a map by itself,
and a map keeps the values it was given if the saved style is later renamed,
trashed or removed.

Values are validated by the same rules the map objects use, so a saved style
can never hold a value a map would refuse.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
import uuid

from .manifest import atomic_write_json
from .map_objects import clean_object
from .paths import data_root

#: The appearance values a style carries, and nothing about identity,
#: position, grouping or artwork. `web/render-object-style.js` FIELDS names
#: the same fields, and a test keeps the two lists equal.
LEGACY_STYLE_FIELDS = ('stroke', 'fill', 'width', 'dash', 'opacity', 'blur', 'shadow',
                'shadow_blur', 'shadow_x', 'shadow_y', 'shadow_color', 'blend')
STYLE_FIELDS = (*LEGACY_STYLE_FIELDS, 'cap', 'join')
VERSION = 2
FORMAT = 'cartovox-style-preset'
EXPORT_FORMAT = 'cartovox-style-presets'
MAX_ENTRIES = 500
FILE_BYTES = 16384
IMPORT_BYTES = 2 * 1024 * 1024
ID = re.compile(r'style_[0-9a-f]{32}')
LOCK = threading.RLock()
ENTRY_KEYS = {'format', 'version', 'id', 'revision', 'name', 'tags',
              'created_at', 'trashed', 'values'}


class Conflict(ValueError):
    pass


def text(value, limit, label, empty=False):
    if (not isinstance(value, str) or len(value) > limit
            or any(ord(c) < 32 for c in value) or (not empty and not value.strip())):
        raise ValueError(f'{label} needs printable text up to {limit} characters')
    return value.strip()


def clean_values(raw, *, version=VERSION):
    """Appearance values checked by map-object rules; old styles use old defaults."""
    fields = LEGACY_STYLE_FIELDS if version == 1 else STYLE_FIELDS
    if not isinstance(raw, dict) or set(raw) != set(fields):
        raise ValueError('A saved style needs exactly the artwork style values '
                         '(including Line ends and Corners in version 2)')
    item = clean_object({'id': 'style_probe', **raw}, set(), None)
    return {key: item[key] for key in STYLE_FIELDS}


def root():
    folder = Path(data_root()) / 'style-library'
    if folder.is_symlink():
        raise ValueError('Style library must not be a symbolic link')
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _path(identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError('Invalid saved style ID')
    path = root() / f'{identifier}.json'
    if path.is_symlink():
        raise ValueError('Saved styles must not be symbolic links')
    if not path.is_file():
        raise FileNotFoundError('Saved style is missing; refresh the library')
    return path


def _entry(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > FILE_BYTES:
        raise ValueError('Damaged or unsafe saved style file')
    value = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value, dict) or set(value) != ENTRY_KEYS
            or value['format'] != FORMAT or type(value['version']) is not int
            or value['version'] not in (1, VERSION) or value['id'] != path.stem):
        raise ValueError('Damaged saved style')
    text(value['name'], 80, 'Name')
    text(value['tags'], 160, 'Tags', True)
    if (type(value['revision']) is not int or value['revision'] < 1
            or type(value['trashed']) is not bool
            or type(value['created_at']) is not int or value['created_at'] < 0):
        raise ValueError('Damaged saved style revision')
    value['values'] = clean_values(value['values'], version=value['version'])
    # Reading a legacy style changes no file. A subsequent metadata edit or
    # export writes the complete current schema, retaining its former defaults.
    value['version'] = VERSION
    return value


def _count():
    count = 0
    for path in root().iterdir():
        if path.name.startswith('.tmp-'):
            continue
        if path.is_symlink() or not path.is_file() or not (
                path.suffix == '.json' and ID.fullmatch(path.stem)):
            raise ValueError('Unexpected entry in the style library; repair it before saving')
        count += 1
    return count


def listing():
    with LOCK:
        entries, damaged = [], []
        for path in root().glob('style_*.json'):
            try:
                entries.append(_entry(path))
            except (OSError, ValueError, TypeError, KeyError):
                damaged.append(path.stem)
        entries.sort(key=lambda row: (row['name'].casefold(), row['id']))
        return {'entries': entries, 'damaged': sorted(damaged),
                'count': _count(), 'max_entries': MAX_ENTRIES}


def _new_entry(name, values, tags):
    return {'format': FORMAT, 'version': VERSION, 'id': 'style_' + uuid.uuid4().hex,
            'revision': 1, 'name': text(name, 80, 'Style name'),
            'tags': text(tags, 160, 'Tags', True), 'created_at': int(time.time()),
            'trashed': False, 'values': clean_values(values)}


def _write(entries):
    with LOCK:
        if _count() + len(entries) > MAX_ENTRIES:
            raise ValueError(
                f'Style library is full ({MAX_ENTRIES} saved styles, including '
                'trash). Export the ones you want to keep, then permanently '
                'remove trash.')
        for entry in entries:
            atomic_write_json(str(root() / f"{entry['id']}.json"), entry)
    return entries


def create(name, values, tags=''):
    return _write([_new_entry(name, values, tags)])[0]


def export_document():
    """Every saved style not in the trash, as one portable file."""
    styles = [{'name': row['name'], 'tags': row['tags'], 'values': row['values']}
              for row in listing()['entries'] if not row['trashed']]
    return {'format': EXPORT_FORMAT, 'version': VERSION, 'styles': styles}


def import_document(raw):
    """Add every style in an exported file, or none of them.

    Each style is checked before any is written, so a file with one bad value
    adds nothing rather than half its contents. Imported styles are new
    entries: a name that already exists is kept twice rather than overwritten.
    """
    if (not isinstance(raw, dict) or set(raw) != {'format', 'version', 'styles'}
            or raw['format'] != EXPORT_FORMAT or type(raw['version']) is not int
            or raw['version'] not in (1, VERSION) or not isinstance(raw['styles'], list)):
        raise ValueError('Choose a CartoVox saved styles file (version 1 or 2)')
    if not raw['styles']:
        raise ValueError('That file holds no saved styles')
    if len(json.dumps(raw)) > IMPORT_BYTES:
        raise ValueError('A saved styles file is limited to 2 MiB')
    entries = []
    for index, style in enumerate(raw['styles'], 1):
        if not isinstance(style, dict) or set(style) != {'name', 'tags', 'values'}:
            raise ValueError(f'Style {index} in that file is not a saved style')
        try:
            cleaned = clean_values(style['values'], version=raw['version'])
            entries.append(_new_entry(style['name'], cleaned, style['tags']))
        except ValueError as error:
            raise ValueError(f'Style {index} in that file: {error}') from None
    return _write(entries)


def update(body):
    with LOCK:
        path = _path(body.get('id'))
        info = _entry(path)
        if type(body.get('revision')) is not int or body['revision'] != info['revision']:
            raise Conflict('Saved style changed in another window. Refresh before trying again.')
        action = body.get('action')
        if action == 'delete':
            if not info['trashed']:
                raise ValueError('Move the style to trash before permanently removing it')
            path.unlink()
            return {'ok': True}
        if action == 'metadata':
            info['name'] = text(body.get('name'), 80, 'Name')
            info['tags'] = text(body.get('tags', ''), 160, 'Tags', True)
        elif action in ('trash', 'restore'):
            info['trashed'] = action == 'trash'
        else:
            raise ValueError('Unknown style library action')
        info['revision'] += 1
        atomic_write_json(str(path), info)
        return {'entry': info}
