"""Authored geographic measurements, with atomic revision-checked world saves.

Only coordinates and presentation are stored. Totals remain readings of the
current saved planet radius in the browser; these are not simulated routes.
"""
import json
import math
from pathlib import Path
import re

from .document_lock import document_lock
from .manifest import atomic_write_json
from .map_documents import DocumentConflict

FILENAME = 'map_measurements.json'
MAX_BYTES = 2 * 1024 * 1024
MAX_MEASUREMENTS = 50
MAX_POINTS = 400
MAX_INTEGER = 9007199254740991


def _integer(value, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_INTEGER:
        raise ValueError('Invalid measurement number or revision')
    return value


def _point(value):
    if not isinstance(value, dict) or set(value) != {'lat', 'lon'}:
        raise ValueError('A measurement point needs latitude and longitude')
    for key, bound in (('lat', 90), ('lon', 180)):
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or abs(number) > bound:
            raise ValueError('Invalid measurement coordinates')
    return dict(value)


def _item(value):
    if not isinstance(value, dict) or set(value) != {
            'id', 'number', 'name', 'colour', 'closed', 'hidden', 'points'}:
        raise ValueError('Invalid saved measurement')
    if not isinstance(value['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,40}', value['id']):
        raise ValueError('Invalid measurement identity')
    name = value['name']
    if (not isinstance(name, str) or len(name) > 60
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)):
        raise ValueError('Measurement names use up to 60 printable characters')
    if type(value['colour']) is not int or not 0 <= value['colour'] < 6:
        raise ValueError('Invalid measurement colour')
    if any(type(value[key]) is not bool for key in ('closed', 'hidden')):
        raise ValueError('Measurements are open/closed and visible/hidden')
    points = value['points']
    if not isinstance(points, list) or not (3 if value['closed'] else 2) <= len(points) <= MAX_POINTS:
        raise ValueError('A measurement keeps 2–400 points, or at least 3 for a shape')
    return {**value, 'number': _integer(value['number'], 1), 'points': [_point(p) for p in points]}


def _clean(value):
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'sequence', 'items'}
            or type(value['version']) is not int or value['version'] != 1
            or not isinstance(value['items'], list) or len(value['items']) > MAX_MEASUREMENTS):
        raise ValueError('Saved measurements are damaged or unsupported')
    rows = [_item(row) for row in value['items']]
    if len({row['id'] for row in rows}) != len(rows):
        raise ValueError('Saved measurements have duplicate identities')
    sequence = _integer(value['sequence'])
    if any(row['number'] > sequence for row in rows):
        raise ValueError('Saved measurement sequence precedes its records')
    return {**value, 'revision': _integer(value['revision']), 'sequence': sequence, 'items': rows}


def _path(world_dir):
    path = Path(world_dir) / FILENAME
    if path.is_symlink():
        raise ValueError('Measurements must stay inside their world')
    return path


def _read(world_dir):
    path = _path(world_dir)
    if not path.exists():
        return {'version': 1, 'revision': 0, 'sequence': 0, 'items': [], 'exists': False}
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Saved measurements exceed 2 MiB')
    value = _clean(json.loads(path.read_text(encoding='utf-8')))
    return {**value, 'exists': True}


def read(world_dir):
    with document_lock(world_dir, timeout=None):
        return _read(world_dir)


def save(world_dir, command):
    with document_lock(world_dir):
        if not Path(world_dir).is_dir():
            raise ValueError('This world is no longer available')
        before = _read(world_dir)
        clean = _clean(command)
        if clean['revision'] != before['revision']:
            raise DocumentConflict('Measurements changed in another window. Reload the world measurements before saving again.')
        if clean['revision'] == MAX_INTEGER:
            raise ValueError('Measurement revision limit reached')
        result = {**clean, 'revision': before['revision'] + 1}
        if len((json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > MAX_BYTES:
            raise ValueError('Saved measurements exceed 2 MiB')
        atomic_write_json(str(_path(world_dir)), result)
        return {**result, 'exists': True}
