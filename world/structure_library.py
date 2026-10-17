"""Shared local reusable structures with immutable payloads and recoverable trash."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from types import SimpleNamespace
import uuid

from PIL import Image
from .paths import data_root
from .manifest import atomic_write_json
from .map_art import (clean_assets, ORIGINAL_NAME, ORIGINAL_STORED_BYTES, gather_originals,
                      adopt_originals as adopt, decode_originals, _verified_original)
from .map_objects import clean_objects, render_objects
from .windows_safe import replace_file

MAX_ENTRIES = 100
MAX_BYTES = 256 * 1024 * 1024
FILE_BYTES = 16 * 1024 * 1024
ID = re.compile(r'structure_[0-9a-f]{32}')
LOCK = threading.RLock()
FILES = {'entry.json', 'structure.json', 'preview.png'}


def allowed(name):
    """An entry holds its three files and the originals of its imported artwork."""
    return name in FILES or bool(ORIGINAL_NAME.fullmatch(name))


class Conflict(ValueError):
    pass


def text(value, limit, label, empty=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value) or (not empty and not value.strip()):
        raise ValueError(f'{label} needs printable text up to {limit} characters')
    return value.strip()


def clean_structure(raw):
    if not isinstance(raw, dict) or set(raw) != {'format', 'version', 'name', 'canvas_height', 'objects', 'assets'} or raw['format'] != 'atlas-map-structure' or type(raw['version']) is not int or raw['version'] != 1:
        raise ValueError('Choose an Atlas structure file (version 1)')
    height = raw['canvas_height']
    if isinstance(height, bool) or not isinstance(height, (int, float)) or not 500 <= height <= 2000:
        raise ValueError('Invalid source canvas proportions')
    assets = clean_assets(raw['assets'])
    items = clean_objects(raw['objects'], assets)
    if not items:
        raise ValueError('Select at least one object for a structure')
    if any(item['blend'] == 'erase' for item in items):
        raise ValueError('Structures cannot include Erase earlier artwork objects; use object masks')
    used = {item[key] for item in items for key in ('asset', 'texture') if item[key]}
    if any(asset['id'] not in used for asset in assets):
        raise ValueError('A structure may contain only artwork used by its objects')
    for item in items:
        item['layer'] = 'base'
    return {**raw, 'name': text(raw['name'], 80, 'Structure name'), 'objects': items, 'assets': assets}


def root():
    folder = Path(data_root()) / 'structure-library'
    if folder.is_symlink():
        raise ValueError('Structure library must not be a symbolic link')
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def folder(identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError('Invalid library structure ID')
    path = root() / identifier
    if path.is_symlink():
        raise ValueError('Structure entries must not be symbolic links')
    if not path.is_dir():
        raise FileNotFoundError('Library structure is missing; refresh the library')
    return path


def read_bytes(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Damaged or unsafe structure library file')
    return path.read_bytes()


def metadata(identifier):
    value = json.loads(read_bytes(folder(identifier) / 'entry.json', 16384))
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'id', 'revision', 'name', 'tags', 'source', 'created_at', 'trashed', 'objects', 'images', 'bytes', 'digest', 'preview_digest'} or value['id'] != identifier or value['format'] != 'atlas-structure-entry' or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Damaged structure library metadata')
    text(value['name'], 80, 'Name'); text(value['tags'], 160, 'Tags', True)
    if type(value['revision']) is not int or value['revision'] < 1 or type(value['trashed']) is not bool:
        raise ValueError('Damaged structure library revision')
    for key in ('digest', 'preview_digest'):
        if not isinstance(value[key], str) or not re.fullmatch(r'[a-f0-9]{64}', value[key]):
            raise ValueError('Damaged structure library checksum')
    if not isinstance(value['source'], dict) or set(value['source']) != {'kind','name'} or value['source']['kind'] not in ('selection','loaded'):
        raise ValueError('Damaged structure source')
    text(value['source']['name'], 120, 'Source')
    for key in ('created_at','objects','images','bytes'):
        if type(value[key]) is not int or value[key] < 0:
            raise ValueError('Damaged structure library counts')
    return value


def usage():
    count, total = 0, 0
    for path in root().iterdir():
        if path.is_symlink() or not path.is_dir() or not (ID.fullmatch(path.name) or path.name.startswith('.new-')):
            raise ValueError('Unexpected entry in structure library; repair it before saving')
        count += bool(ID.fullmatch(path.name))
        for child in path.iterdir():
            if child.is_symlink() or not child.is_file() or not allowed(child.name):
                raise ValueError('Unsafe structure library contents')
            total += child.stat().st_size
    return count, total


def listing():
    with LOCK:
        entries, damaged = [], []
        for path in root().glob('structure_*'):
            try:
                entries.append(metadata(path.name))
            except (OSError, ValueError, TypeError, KeyError):
                damaged.append(path.name)
        entries.sort(key=lambda row: (row['name'].casefold(), row['id']))
        count, size = usage()
        return {'entries': entries, 'damaged': damaged, 'count': count, 'bytes': size,
                'max_entries': MAX_ENTRIES, 'max_bytes': MAX_BYTES}


def read(identifier):
    with LOCK:
        info = metadata(identifier)
        raw = read_bytes(folder(identifier) / 'structure.json', FILE_BYTES)
        if hashlib.sha256(raw).hexdigest() != info['digest']:
            raise ValueError('Saved structure is damaged; the current map was not changed')
        value = clean_structure(json.loads(raw))
        value['name'] = info['name']
        return {'entry': info, 'structure': value}


def preview(identifier):
    with LOCK:
        info = metadata(identifier)
        raw = read_bytes(folder(identifier) / 'preview.png', 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != info['preview_digest']:
            raise ValueError('Structure preview is damaged')
        return raw


def thumbnail(spec):
    # Render original author proportions, then crop visible ink for a useful thumbnail.
    width = 384
    height = round(width * spec['canvas_height'] / 1000)
    window = SimpleNamespace(plan={'appearance': spec, 'resolution': {'width': width, 'height': height}},
                             size=(width, height), origin=(0, 0))
    image = Image.fromarray(render_objects(window, {}))
    bounds = image.getbbox()
    if bounds:
        image = image.crop(bounds)
    image.thumbnail((320, 240), Image.Resampling.LANCZOS)
    out = io.BytesIO(); image.save(out, format='PNG')
    return out.getvalue()


def _originals(spec, sources):
    """The originals a structure's artwork names, read from where they are kept
    (``map_art.gather_originals``); one found nowhere is let go."""
    return gather_originals(spec['assets'], sources)


def _encode(spec):
    data = json.dumps(spec, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > FILE_BYTES:
        raise ValueError('Structure exceeds 16 MiB')
    return data


def _write(stage, data, picture, originals):
    for name, content in (('structure.json', data), ('preview.png', picture), *originals.items()):
        with (stage/name).open('wb') as handle:
            handle.write(content); handle.flush(); os.fsync(handle.fileno())


def create(raw, tags='', source=None, originals_from=None, originals=None):
    """Save a structure; its artwork's originals come from ``originals_from``
    (the saving project's folder) or ``originals`` (name → bytes, from an
    archive), and are kept in the entry."""
    spec = clean_structure(raw)
    originals = _originals(spec, [originals_from, originals])
    data = json.dumps(spec, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > FILE_BYTES:
        raise ValueError('Structure exceeds 16 MiB')
    tags = text(tags, 160, 'Tags', True)
    source = source if source is not None else {'kind': 'loaded', 'name': spec['name']}
    if not isinstance(source, dict) or set(source) != {'kind', 'name'} or source['kind'] not in ('selection','loaded'):
        raise ValueError('Invalid structure source')
    source = {'kind': source['kind'], 'name': text(source['name'],120,'Source')}
    picture = thumbnail(spec)
    identifier = 'structure_' + uuid.uuid4().hex
    info = {'format': 'atlas-structure-entry', 'version': 1, 'id': identifier, 'revision': 1, 'name': spec['name'], 'tags': tags, 'source': source,
            'created_at': int(time.time()), 'trashed': False, 'objects': len(spec['objects']),
            'images': len(spec['assets']), 'bytes': len(data), 'digest': hashlib.sha256(data).hexdigest(),
            'preview_digest': hashlib.sha256(picture).hexdigest()}
    with LOCK:
        count, size = usage()
        extra = sum(len(value) for value in originals.values())
        if count >= MAX_ENTRIES or size + len(data) + len(picture) + extra + 16384 > MAX_BYTES:
            raise ValueError('Structure library is full (100 entries, 256 MiB, including trash). Export entries, then permanently remove unneeded trash.')
        stage = Path(tempfile.mkdtemp(prefix='.new-', dir=root()))
        try:
            _write(stage, data, picture, originals)
            atomic_write_json(str(stage/'entry.json'), info)
            replace_file(stage, root()/identifier)
        finally:
            if stage.exists(): shutil.rmtree(stage)
    return info


ARCHIVE_FORMAT = 'cartovox-structure-library'
# A request stays under the JSON body limit; the browser sends a library in
# batches of this many bytes and this many entries.
IMPORT_ENTRIES = 100
_IDENTITY: dict = {}  # (id, revision) -> identity, so batch after batch reads each entry once


def identity(spec, tags):
    """What makes two library entries the same structure: the file and its tags."""
    data = json.dumps([spec, tags], ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _known():
    known = {}
    for path in root().glob('structure_*'):
        try:
            info = metadata(path.name)
            key = (info['id'], info['revision'])
            if key not in _IDENTITY:
                _IDENTITY[key] = identity(read(info['id'])['structure'], info['tags'])
            known[_IDENTITY[key]] = info
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return known


def import_entries(items):
    """Add a batch of archived structures, skipping any the library already has.

    Every entry is checked before the first is written, and the library's
    own limits are checked for the whole batch, so a bad file adds nothing.
    An entry already here (same structure, same name, same tags, active or in
    trash) is skipped rather than copied twice.
    """
    if not isinstance(items, list) or not 1 <= len(items) <= IMPORT_ENTRIES:
        raise ValueError(f'Import 1–{IMPORT_ENTRIES} structures at a time')
    planned = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or not {'structure'} <= set(item) <= {'structure', 'tags', 'source', 'originals'}:
            raise ValueError(f'Archive entry {number} is not a saved structure')
        try:
            spec = clean_structure(item['structure'])
            tags = text(item.get('tags', ''), 160, 'Tags', True)
            source = item.get('source') or {'kind': 'loaded', 'name': spec['name']}
            if not isinstance(source, dict) or set(source) != {'kind', 'name'} or source['kind'] not in ('selection', 'loaded'):
                raise ValueError('Invalid structure source')
            source = {'kind': source['kind'], 'name': text(source['name'], 120, 'Source')}
            originals = decode_originals(item.get('originals', {}))
            if set(originals) != set(item.get('originals', {})):
                raise ValueError('Artwork original is corrupt or unreadable; nothing was imported')
            for asset in spec['assets']:
                # An entry that does not carry an original (an older or plain
                # structure file) brings that artwork as its working copy alone.
                if asset.get('original') and asset['original']['file'] not in originals:
                    del asset['original']
            _check_originals(spec, originals)
        except ValueError as error:
            raise ValueError(f'Archive entry {number}: {error}') from error
        data = json.dumps(spec, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
        if len(data) > FILE_BYTES:
            raise ValueError(f'Archive entry {number}: structure exceeds 16 MiB')
        planned.append((spec, tags, source, len(data) + sum(map(len, originals.values())), originals))
    with LOCK:
        known = _known()
        added, skipped, fresh = [], [], []
        for spec, tags, source, size, originals in planned:
            key = identity(spec, tags)
            if key in known:
                if known[key] is not None:
                    # A matching entry is only a successful transfer if its
                    # saved sources still exist; do not silently skip damage.
                    try:
                        read_portable(known[key]['id'])
                    except (OSError, ValueError) as error:
                        raise ValueError(f"Existing library structure {spec['name']}: {error}. Nothing was imported.") from error
                skipped.append(spec['name'])
                continue
            known[key] = None
            fresh.append((spec, tags, source, size, originals))
        count, total = usage()
        if count + len(fresh) > MAX_ENTRIES or total + sum(row[3] + 16384 + 262144 for row in fresh) > MAX_BYTES:
            raise ValueError(f'The structure library has room for {max(0, MAX_ENTRIES - count)} more entries '
                             f'and {max(0, MAX_BYTES - total) // 1048576} MiB; this batch needs more. Nothing was imported.')
        for spec, tags, source, _, originals in fresh:
            added.append(create(spec, tags, source, originals=originals))
        return {'added': added, 'skipped': skipped}


def update(body):
    with LOCK:
        info = metadata(body.get('id'))
        if type(body.get('revision')) is not int or body['revision'] != info['revision']:
            raise Conflict('Library entry changed in another window. Refresh before trying again.')
        action = body.get('action')
        path = folder(info['id'])
        if action == 'delete':
            if not info['trashed']:
                raise ValueError('Move the structure to trash before permanently removing it')
            # Never follow an unexpected library dependency while removing an entry.
            if any(p.is_symlink() or not p.is_file() or not allowed(p.name) for p in path.iterdir()):
                raise ValueError('Unsafe structure library contents')
            shutil.rmtree(path)
            return {'ok': True}
        if action == 'replace':
            return {'entry': _replace(info, path, body.get('structure'), body.get('originals_from'))}
        if action == 'metadata':
            info['name'] = text(body.get('name'),80,'Name')
            info['tags'] = text(body.get('tags',''),160,'Tags',True)
        elif action in ('trash', 'restore'):
            info['trashed'] = action == 'trash'
        else:
            raise ValueError('Unknown structure library action')
        info['revision'] += 1
        atomic_write_json(str(path/'entry.json'), info)
        return {'entry': info}


def _replace(info, path, raw, originals_from=None):
    """Save new parts over a library structure (its name, tags and trash state stay).

    The entry is rebuilt beside the old one and swapped in by renaming, so a
    reader sees the old structure or the new one, never half of each. Linked
    copies on maps keep the version they were laid down from until they are
    updated; the entry's digest is how they tell.
    """
    spec = clean_structure(raw)
    spec['name'] = info['name']
    originals = _originals(spec, [originals_from, path])
    data = _encode(spec)
    picture = thumbnail(spec)
    count, size = usage()
    old = sum(child.stat().st_size for child in path.iterdir())
    if size - old + len(data) + len(picture) + sum(map(len, originals.values())) + 16384 > MAX_BYTES:
        raise ValueError('Structure library is full (256 MiB, including trash). Permanently remove unneeded trash first.')
    info = {**info, 'revision': info['revision'] + 1, 'objects': len(spec['objects']), 'images': len(spec['assets']),
            'bytes': len(data), 'digest': hashlib.sha256(data).hexdigest(),
            'preview_digest': hashlib.sha256(picture).hexdigest()}
    stage = Path(tempfile.mkdtemp(prefix='.new-', dir=root()))
    retired = root() / f'.new-retired-{uuid.uuid4().hex}'
    try:
        _write(stage, data, picture, originals)
        atomic_write_json(str(stage/'entry.json'), info)
        replace_file(path, retired)
        replace_file(stage, path)
    finally:
        if stage.exists(): shutil.rmtree(stage)
        if retired.exists(): shutil.rmtree(retired)
    return info


def adopt_originals(identifier, project):
    """Copy a library structure's artwork originals beside a project's saved maps.

    A copy placed from the library names its originals by content, so they
    must be where that project's sheets look for them.
    """
    with LOCK:
        source = folder(identifier)
        result = read(identifier)
        payload = _read_required_originals(result['structure'], source)
        destination = Path(project) / 'map_documents'
        existing = {name: read_bytes(destination / name, ORIGINAL_STORED_BYTES)
                    if (destination / name).exists() else data for name, data in payload.items()}
        _check_originals(result['structure'], existing)
    return {'copied': adopt(payload, project)}


def originals_of(identifier):
    """A library structure's originals as data URLs, for a portable archive."""
    return read_portable(identifier)['originals']


def _check_originals(spec, payload):
    """Every referenced source must arrive intact, at its declared resolution."""
    references = {}
    for asset in spec['assets']:
        reference = asset.get('original')
        if reference:
            name, side = reference['file'], reference['side']
            if name in references and references[name] != side:
                raise ValueError('Artwork original resolution references disagree')
            references[name] = side
    if set(references) != set(payload):
        raise ValueError('Artwork original is missing or unreferenced; portable structures must carry every original')
    for name, side in references.items():
        data = _verified_original(payload[name], name)
        try:
            if data is None:
                raise ValueError('Artwork original checksum or PNG is corrupt')
            with Image.open(io.BytesIO(data)) as image:
                if getattr(image, 'n_frames', 1) != 1:
                    raise ValueError('Artwork original must be a single PNG image')
                if image.size != (side, side):
                    raise ValueError('Artwork original resolution does not match its reference')
                image.load()
        except (OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise ValueError('Artwork original PNG is corrupt or unreadable') from error


def read_portable(identifier):
    """One locked snapshot of the structure and its exact original bytes."""
    import base64
    with LOCK:
        result = read(identifier)
        source = folder(identifier)
        payload = _read_required_originals(result['structure'], source)
        result['originals'] = {name: 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
                               for name, data in sorted(payload.items())}
        return result


def _read_required_originals(spec, source):
    payload = {}
    expected = {asset['original']['file'] for asset in spec['assets'] if asset.get('original')}
    for name in expected:
        try:
            payload[name] = read_bytes(source / name, ORIGINAL_STORED_BYTES)
        except (OSError, ValueError) as error:
            raise ValueError('Artwork original is missing or unreadable; its source cannot be preserved') from error
    _check_originals(spec, payload)
    return payload
