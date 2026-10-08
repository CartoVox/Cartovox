"""Portable place selections with atomic, revision-checked project writes."""
import json
from pathlib import Path
import re
import uuid

from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized
from .place_finder import clean_criteria, places

FILENAME = 'place_shortlists.json'
MAX_BYTES = 512 * 1024


def _text(value, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value) > limit \
            or any(ord(c) < 32 for c in value):
        raise ValueError(f'Use 1 to {limit} printable characters')
    return value.strip()


def _clean(row):
    if not isinstance(row, dict) or set(row) != {'id', 'name', 'criteria', 'places'} \
            or not isinstance(row['id'], str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', row['id']) \
            or not isinstance(row['places'], list) or not 1 <= len(row['places']) <= 200:
        raise ValueError('A shortlist needs a name and 1 to 200 places')
    refs = []
    for item in row['places']:
        if not isinstance(item, dict) or set(item) != {'id', 'name'}:
            raise ValueError('Invalid saved place reference')
        refs.append({'id': _text(item['id'], 160), 'name': _text(item['name'], 240)})
    if len({item['id'] for item in refs}) != len(refs):
        raise ValueError('A place can appear only once in a shortlist')
    return {'id': row['id'], 'name': _text(row['name'], 80),
            'criteria': clean_criteria(row['criteria']), 'places': refs}


def _path(world_dir):
    path = Path(world_dir) / FILENAME
    if path.is_symlink():
        raise ValueError('Place shortlists must be stored inside their project')
    return path


@synchronized
def read(world_dir):
    path = _path(world_dir)
    if not path.exists():
        return {'version': 1, 'revision': 0, 'shortlists': []}
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Place shortlists exceed 512 KiB')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or set(data) != {'version', 'revision', 'shortlists'} \
            or type(data['version']) is not int or data['version'] != 1 \
            or type(data['revision']) is not int or data['revision'] < 0 \
            or not isinstance(data['shortlists'], list) or len(data['shortlists']) > 30:
        raise ValueError('Place shortlists are damaged or unsupported')
    rows = [_clean(row) for row in data['shortlists']]
    if len({row['id'] for row in rows}) != len(rows):
        raise ValueError('Duplicate shortlist identities')
    return {**data, 'shortlists': rows}


@synchronized
def change(world_dir, command):
    before = read(world_dir)
    if type(command.get('revision')) is not int or command['revision'] != before['revision']:
        raise DocumentConflict('Shortlists changed in another window. Reload saved lists before saving again.')
    rows = before['shortlists']
    previous = next((row for row in rows if row['id'] == command.get('id')), None)
    action = command.get('action')
    if action not in ('create', 'update', 'delete'):
        raise ValueError('Unknown shortlist action')
    if action != 'create' and previous is None:
        raise ValueError('That shortlist no longer exists. Reload saved lists.')
    if action == 'delete':
        rows.remove(previous)
    else:
        if action == 'create' and len(rows) >= 30:
            raise ValueError('A world keeps up to 30 shortlists. Delete one first.')
        known = {row['id']: row['name'] for row in places(world_dir)}
        # Keep broken references reviewable without allowing new invented IDs.
        existing = {row['id']: row['name'] for row in (previous or {}).get('places', [])}
        ids = command.get('places')
        if not isinstance(ids, list) or not 1 <= len(ids) <= 200 \
                or any(not isinstance(key, str) or key not in known and key not in existing for key in ids):
            raise ValueError('Select 1 to 200 named places from this world')
        saved = _clean({'id': previous['id'] if previous else uuid.uuid4().hex,
                        'name': command.get('name'), 'criteria': command.get('criteria'),
                        'places': [{'id': key, 'name': known.get(key) or existing[key]} for key in ids]})
        if previous:
            rows[rows.index(previous)] = saved
        else:
            rows.append(saved)
    result = {**before, 'revision': before['revision'] + 1, 'shortlists': rows}
    if len((json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > MAX_BYTES:
        raise ValueError('Place shortlists exceed 512 KiB')
    atomic_write_json(str(_path(world_dir)), result)
    return result
