"""Shared local reusable artwork with immutable payloads and recoverable trash."""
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
import uuid

from PIL import Image
from .paths import data_root
from .manifest import atomic_write_json
from .map_art import (clean_assets, decode, ORIGINAL_NAME, ORIGINAL_STORED_BYTES, gather_originals,
                      adopt_originals as adopt, encode_originals, decode_originals)
from .windows_safe import replace_file

MAX_ENTRIES = 500
MAX_BYTES = 128 * 1024 * 1024
FILE_BYTES = 400 * 1024
ID = re.compile(r'artwork_[0-9a-f]{32}')
LOCK = threading.RLock()
FILES = {'entry.json', 'artwork.json', 'preview.png'}


def allowed(name):
    """An entry holds its three files and, for artwork imported larger than a
    working copy, that artwork's original."""
    return name in FILES or bool(ORIGINAL_NAME.fullmatch(name))


class Conflict(ValueError):
    pass


def text(value, limit, label, empty=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value) or (not empty and not value.strip()):
        raise ValueError(f'{label} needs printable text up to {limit} characters')
    return value.strip()


def clean_artwork(raw):
    return clean_assets([raw])[0]


def root():
    folder = Path(data_root()) / 'artwork-library'
    if folder.is_symlink():
        raise ValueError('Artwork library must not be a symbolic link')
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def folder(identifier):
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError('Invalid library artwork ID')
    path = root() / identifier
    if path.is_symlink():
        raise ValueError('Artwork entries must not be symbolic links')
    if not path.is_dir():
        raise FileNotFoundError('Library artwork is missing; refresh the library')
    return path


def read_bytes(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Damaged or unsafe artwork library file')
    return path.read_bytes()


def metadata(identifier):
    value = json.loads(read_bytes(folder(identifier) / 'entry.json', 16384))
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'id', 'revision', 'name', 'tags', 'source', 'created_at', 'trashed', 'pack', 'bytes', 'digest', 'preview_digest'} or value['id'] != identifier or value['format'] != 'atlas-artwork-entry' or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Damaged artwork library metadata')
    text(value['name'], 80, 'Name'); text(value['tags'], 160, 'Tags', True)
    text(value['pack'], 40, 'Pack', True)
    if type(value['revision']) is not int or value['revision'] < 1 or type(value['trashed']) is not bool:
        raise ValueError('Damaged artwork library revision')
    for key in ('digest', 'preview_digest'):
        if not isinstance(value[key], str) or not re.fullmatch(r'[a-f0-9]{64}', value[key]):
            raise ValueError('Damaged artwork library checksum')
    if not isinstance(value['source'], dict) or set(value['source']) != {'kind','name'} or value['source']['kind'] not in ('map',):
        raise ValueError('Damaged artwork source')
    text(value['source']['name'], 120, 'Source')
    for key in ('created_at','bytes'):
        if type(value[key]) is not int or value[key] < 0:
            raise ValueError('Damaged artwork library counts')
    return value


def usage():
    count, total = 0, 0
    for path in root().iterdir():
        if path.is_symlink() or not path.is_dir() or not (ID.fullmatch(path.name) or path.name.startswith('.new-')):
            raise ValueError('Unexpected entry in artwork library; repair it before saving')
        count += bool(ID.fullmatch(path.name))
        for child in path.iterdir():
            if child.is_symlink() or not child.is_file() or not allowed(child.name):
                raise ValueError('Unsafe artwork library contents')
            total += child.stat().st_size
    return count, total


def listing():
    with LOCK:
        entries, damaged = [], []
        for path in root().glob('artwork_*'):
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
        raw = read_bytes(folder(identifier) / 'artwork.json', FILE_BYTES)
        if hashlib.sha256(raw).hexdigest() != info['digest']:
            raise ValueError('Saved artwork is damaged; the current map was not changed')
        value = clean_artwork(json.loads(raw))
        for key in ('name', 'tags', 'pack'):
            value[key] = info[key]
        return {'entry': info, 'artwork': value}


def preview(identifier):
    with LOCK:
        info = metadata(identifier)
        raw = read_bytes(folder(identifier) / 'preview.png', 1024 * 1024)
        if hashlib.sha256(raw).hexdigest() != info['preview_digest']:
            raise ValueError('Artwork preview is damaged')
        return raw


def thumbnail(spec):
    image, _ = decode(spec['data'])
    image.thumbnail((240, 240), Image.Resampling.LANCZOS)
    out = io.BytesIO(); image.save(out, format='PNG')
    return out.getvalue()


def create(raw, source=None, originals_from=None, originals=None):
    """Save artwork; its original, if it has one, comes from ``originals_from``
    (the saving project's folder) or ``originals`` (name → bytes, from an
    archive) and is kept in the entry. One found in neither is let go."""
    spec = clean_artwork(raw)
    kept = gather_originals([spec], [originals_from, originals])
    data = json.dumps(spec, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > FILE_BYTES:
        raise ValueError('Artwork file exceeds 400 KiB')
    source = source if source is not None else {'kind': 'map', 'name': spec['name']}
    if not isinstance(source, dict) or set(source) != {'kind', 'name'} or source['kind'] not in ('map',):
        raise ValueError('Invalid artwork source')
    source = {'kind': source['kind'], 'name': text(source['name'],120,'Source')}
    picture = thumbnail(spec)
    identifier = 'artwork_' + uuid.uuid4().hex
    info = {'format': 'atlas-artwork-entry', 'version': 1, 'id': identifier, 'revision': 1, 'name': spec['name'], 'tags': spec['tags'], 'pack': spec['pack'], 'source': source,
            'created_at': int(time.time()), 'trashed': False, 'bytes': len(data), 'digest': hashlib.sha256(data).hexdigest(),
            'preview_digest': hashlib.sha256(picture).hexdigest()}
    with LOCK:
        count, size = usage()
        if count >= MAX_ENTRIES or size + len(data) + len(picture) + sum(map(len, kept.values())) + 16384 > MAX_BYTES:
            raise ValueError('Artwork library is full (500 entries, 128 MiB, including trash). Export entries, then permanently remove unneeded trash.')
        stage = Path(tempfile.mkdtemp(prefix='.new-', dir=root()))
        try:
            for name, content in (('artwork.json', data), ('preview.png', picture), *kept.items()):
                with (stage/name).open('wb') as handle:
                    handle.write(content); handle.flush(); os.fsync(handle.fileno())
            atomic_write_json(str(stage/'entry.json'), info)
            replace_file(stage, root()/identifier)
        finally:
            if stage.exists(): shutil.rmtree(stage)
    return info


ARCHIVE_FORMAT = 'cartovox-artwork-library'
IMPORT_ENTRIES = 500
_IDENTITY: dict = {}  # (id, revision) -> identity, so batch after batch reads each entry once


def identity(spec):
    """What makes two library entries the same artwork: image, name, pack and tags."""
    data = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _known():
    known = {}
    for path in root().glob('artwork_*'):
        try:
            info = metadata(path.name)
            key = (info['id'], info['revision'])
            if key not in _IDENTITY:
                _IDENTITY[key] = identity(read(info['id'])['artwork'])
            known[_IDENTITY[key]] = info
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return known


def import_entries(items):
    """Add a batch of archived artwork, skipping any the library already has.

    Every entry is checked before the first is written, and the library's
    own limits are checked for the whole batch, so a bad file adds nothing.
    An entry already here (same image and details, active or in trash) is
    skipped rather than copied twice.
    """
    if not isinstance(items, list) or not 1 <= len(items) <= IMPORT_ENTRIES:
        raise ValueError(f'Import 1–{IMPORT_ENTRIES} artwork entries at a time')
    planned = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or not {'artwork'} <= set(item) <= {'artwork', 'source', 'originals'}:
            raise ValueError(f'Archive entry {number} is not saved artwork')
        try:
            spec = clean_artwork(item['artwork'])
            source = item.get('source') or {'kind': 'map', 'name': spec['name']}
            if not isinstance(source, dict) or set(source) != {'kind', 'name'} or source['kind'] not in ('map',):
                raise ValueError('Invalid artwork source')
            source = {'kind': source['kind'], 'name': text(source['name'], 120, 'Source')}
            originals = decode_originals(item.get('originals', {}))
        except ValueError as error:
            raise ValueError(f'Archive entry {number}: {error}') from error
        data = json.dumps(spec, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
        if len(data) > FILE_BYTES:
            raise ValueError(f'Archive entry {number}: artwork file exceeds 400 KiB')
        planned.append((spec, source, len(data) + sum(map(len, originals.values())), originals))
    with LOCK:
        known = _known()
        added, skipped, fresh = [], [], []
        for spec, source, size, originals in planned:
            key = identity(spec)
            if key in known:
                skipped.append(spec['name'])
                continue
            known[key] = None
            fresh.append((spec, source, size, originals))
        count, total = usage()
        if count + len(fresh) > MAX_ENTRIES or total + sum(row[2] + 16384 + 131072 for row in fresh) > MAX_BYTES:
            raise ValueError(f'The artwork library has room for {max(0, MAX_ENTRIES - count)} more entries '
                             f'and {max(0, MAX_BYTES - total) // 1048576} MiB; this batch needs more. Nothing was imported.')
        for spec, source, _, originals in fresh:
            added.append(create(spec, source, originals=originals))
        return {'added': added, 'skipped': skipped}


def add_painted(look=None):
    """Add the painted stamp set (``map_painted_stamps.LIBRARY_SET``) to the
    library, in the colours of ``look`` (a map look's id) or the Illustrated
    look's own. Entries already here are skipped, as an import skips them."""
    from .map_appearance import MAP_STYLES
    from .map_painted_stamps import library_artworks
    if look is not None and look not in MAP_STYLES:
        raise ValueError('Unknown map look for the painted stamps')
    return import_entries(library_artworks({'map_style': look, 'appearance': {}} if look else None))


def update(body):
    with LOCK:
        info = metadata(body.get('id'))
        if type(body.get('revision')) is not int or body['revision'] != info['revision']:
            raise Conflict('Library entry changed in another window. Refresh before trying again.')
        action = body.get('action')
        path = folder(info['id'])
        if action == 'delete':
            if not info['trashed']:
                raise ValueError('Move the artwork to trash before permanently removing it')
            # Never follow an unexpected library dependency while removing an entry.
            if any(p.is_symlink() or not p.is_file() or not allowed(p.name) for p in path.iterdir()):
                raise ValueError('Unsafe artwork library contents')
            shutil.rmtree(path)
            return {'ok': True}
        if action == 'metadata':
            info['name'] = text(body.get('name'),80,'Name')
            info['tags'] = text(body.get('tags',''),160,'Tags',True)
            info['pack'] = text(body.get('pack',''),40,'Pack',True)
        elif action in ('trash', 'restore'):
            info['trashed'] = action == 'trash'
        else:
            raise ValueError('Unknown artwork library action')
        info['revision'] += 1
        atomic_write_json(str(path/'entry.json'), info)
        return {'entry': info}


def adopt_originals(identifier, project):
    """Copy a library artwork's original beside a project's saved maps, where
    its sheets look for it."""
    with LOCK:
        source = folder(identifier)
        payload = {child.name: read_bytes(child, ORIGINAL_STORED_BYTES) for child in sorted(source.iterdir())
                   if ORIGINAL_NAME.fullmatch(child.name)}
    return {'copied': adopt(payload, project)}


def originals_of(identifier):
    """A library artwork's original as a data URL, for a portable archive."""
    with LOCK:
        source = folder(identifier)
        return encode_originals(source, [child.name for child in sorted(source.iterdir())
                                         if ORIGINAL_NAME.fullmatch(child.name)])
