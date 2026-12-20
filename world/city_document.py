"""City documents (Delta V15): validate, read and write a city's folder.

A city is a folder (docs/design/city-builder-v15.md §5.2)::

    city.json                 header: frame, terrain index, intent, plan, districts
    terrain/height.i16.gz     int16 decimetres, row-major, gzipped
    terrain/water.json        water bodies and cliffs
    districts/<id>.cvd.gz     one chunk per district (web/cartovox-city-doc.js)
    names.json                names, keyed by place for buildings, otherwise by feature id
    gazetteer.md              its streets, places and addresses, as the page listed them

A world's city lives at ``<world>/cities/<place_id>/`` (owner decision D3); a
blank city at ``data_root()/cities/<city_id>/``. Every chunk is checked against
the sha256 its district records over the raw (uncompressed) bytes, so the
header and the chunks on disk always describe the same city.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import time
from typing import Any
from uuid import uuid4
import zlib

import numpy as np

from .document_lock import document_lock
from .manifest import atomic_write_json
from .paths import data_root
from .windows_safe import atomic_write_bytes, rename_path

FORMAT = 'cartovox-city'
VERSION = 1
CHUNK_FORMAT = 'cartovox-city-chunk'
CHUNK_VERSION = 1
ENGINE_ID = 'cartovox-city'
MAGIC = b'CVD1'

#: Container limits, the same as LIMITS in web/cartovox-city-doc.js. They cap
#: the container, never the plan: a city inside the population cap (owner
#: decision D2) always fits them.
MAX_POPULATION = 2_000_000
MAX_DOCUMENT_FEATURES = 2_500_000
MAX_CHUNK_FEATURES = 100_000           # a district is at most 1.5 km² (web/cartovox-city-districts.js)
MAX_CHUNK_BYTES = 64 * 1024 * 1024        # one gzipped chunk
MAX_RAW_CHUNK_BYTES = 256 * 1024 * 1024   # the same chunk, uncompressed
MAX_DISTRICTS = 4096
MAX_HEADER_BYTES = 16 * 1024 * 1024
MAX_SIDE_FILE_BYTES = 32 * 1024 * 1024    # water.json, names.json
#: The street and address gazetteer saved beside a city (web/city-gazetteer.js).
GAZETTEER_FILE = 'gazetteer.md'
MAX_GAZETTEER_BYTES = 4 * 1024 * 1024
MAX_TERRAIN_SIDE = 8192
MAX_NAME = 80
#: "About this city": the few lines the author writes (author.about).
MAX_ABOUT = 1000
BASE_FILE = 'terrain/base.i16.gz'

DTYPES = {'u8': np.uint8, 'u16': np.uint16, 'i16': np.int16,
          'u32': np.uint32, 'i32': np.int32, 'f32': np.float32}
#: Feature classes and their columns, in file order.
CLASSES = {
    'streets': [('offsets', 'u32'), ('coords', 'f32'), ('serial', 'u32'), ('class', 'u8'),
                ('role', 'u8'), ('flags', 'u8'), ('width', 'f32')],
    'blocks': [('offsets', 'u32'), ('coords', 'f32'), ('serial', 'u32'), ('ward', 'u8')],
    'lots': [('offsets', 'u32'), ('coords', 'f32'), ('serial', 'u32'), ('block', 'u32'), ('flags', 'u8')],
    'buildings': [('offsets', 'u32'), ('coords', 'f32'), ('serial', 'u32'), ('lot', 'u32'),
                  ('kind', 'u8'), ('storeys', 'u8'), ('roof', 'u8'), ('material', 'u8'),
                  ('angle', 'f32'), ('range_offsets', 'u32'), ('ranges', 'f32')],
    'props': [('coords', 'f32'), ('serial', 'u32'), ('kind', 'u8'), ('size', 'f32')],
}
CITY_ID = re.compile(r'city_[0-9a-f]{32}')
PLACE_ID = re.compile(r'[A-Za-z0-9_.-]{1,80}')
DISTRICT_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')


class CityConflict(RuntimeError):
    """The city was saved by someone else since the revision the caller read."""


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and np.isfinite(value)


def _whole(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _box(value: Any, label: str) -> None:
    if not (isinstance(value, list) and len(value) == 4 and all(_finite(v) for v in value)):
        raise ValueError(f'{label} must be four numbers')


_LABEL_FACES = frozenset({'serif', 'capitals', 'sans', 'legible', 'script'})


def _validate_town_lettering(author: dict) -> None:
    """The same lettering and label-edit rules as web/cartovox-city-doc.js."""
    lettering = author.get('lettering')
    if lettering is not None:
        if not isinstance(lettering, dict):
            raise ValueError('Town lettering is an object')
        if 'face' in lettering and lettering['face'] not in _LABEL_FACES:
            raise ValueError('Choose one of the bundled faces')
        tracking = lettering.get('tracking')
        if (('halo' in lettering and not isinstance(lettering['halo'], bool))
                or ('shadow' in lettering and not isinstance(lettering['shadow'], bool))
                or ('tracking' in lettering and not (_finite(tracking) and -.2 <= tracking <= 1))):
            raise ValueError('Town lettering is an object')
    labels = author.get('labels')
    if labels is None:
        return
    if not isinstance(labels, dict) or len(labels) > 200:
        raise ValueError('Label edits are an object of at most 200 names')
    for key, edit in labels.items():
        at = edit.get('at') if isinstance(edit, dict) else None
        if not (isinstance(key, str) and re.fullmatch(r'[0-9a-f]{8}', key) and isinstance(edit, dict)
                and isinstance(at, list) and len(at) == 2 and all(_finite(v) for v in at)
                and isinstance(edit.get('kind'), str) and edit['kind']):
            raise ValueError('A label edit needs its anchor, its place and its kind')
        if 'text' in edit and (not isinstance(edit['text'], str) or len(edit['text']) > 80):
            raise ValueError('A label edit needs its anchor, its place and its kind')
        if 'sizeMm' in edit and not (_finite(edit['sizeMm']) and 0 < edit['sizeMm'] <= 40):
            raise ValueError('A label edit needs its anchor, its place and its kind')
        if 'along' in edit and not (_finite(edit['along']) and 0 <= edit['along'] <= 1):
            raise ValueError('A label edit needs its anchor, its place and its kind')
        if 'hide' in edit and not isinstance(edit['hide'], bool):
            raise ValueError('A label edit needs its anchor, its place and its kind')
        if 'face' in edit and edit['face'] not in _LABEL_FACES:
            raise ValueError('Choose one of the bundled faces')


def _validate_key_places(author: dict) -> None:
    """The key's choice of places, as validateKeyPlaces in web/cartovox-city-doc.js."""
    key = author.get('keyPlaces')
    if key is None:
        return
    message = 'The places in the key are a choice and two lists of at most 200 places'
    if not isinstance(key, dict) or ('only' in key and key['only'] not in ('all', 'mine')):
        raise ValueError(message)
    for name in ('omit', 'add'):
        if name not in key:
            continue
        rows = key[name]
        if not isinstance(rows, list) or len(rows) > 200:
            raise ValueError(message)
        for row in rows:
            at = row.get('at') if isinstance(row, dict) else None
            if not (isinstance(row, dict) and isinstance(row.get('id'), str) and 0 < len(row['id']) <= 120
                    and isinstance(row.get('kind'), str) and 0 < len(row['kind']) <= 40
                    and isinstance(at, list) and len(at) == 2 and all(_finite(v) for v in at)):
                raise ValueError(message)


def validate_header(header: Any) -> dict:
    """The rules validateHeader in web/cartovox-city-doc.js checks."""
    if not isinstance(header, dict):
        raise ValueError('A city document is an object')
    if header.get('format') != FORMAT or header.get('version') != VERSION:
        raise ValueError('Use a CartoVox city document v1')
    if not (isinstance(header.get('id'), str) and PLACE_ID.fullmatch(header['id'])):
        raise ValueError('A city id is 1-80 letters, digits, ., - or _')
    name = header.get('name')
    if not (isinstance(name, str) and name.strip() and len(name) <= MAX_NAME):
        raise ValueError('A city name is 1-80 characters')
    if not _whole(header.get('seed'), 0, 2147483647):
        raise ValueError('The city seed must be a whole number')
    engine = header.get('engine')
    if not (isinstance(engine, dict) and engine.get('id') == ENGINE_ID and isinstance(engine.get('version'), str)):
        raise ValueError('The city names the engine that planned it')
    people = header.get('population')
    if not (isinstance(people, dict) and _whole(people.get('target'), 1, MAX_POPULATION)
            and _whole(people.get('placed'), 0, MAX_POPULATION)):
        raise ValueError(f'A city holds 1 to {MAX_POPULATION:,} people')
    frame = header.get('frame')
    if not (isinstance(frame, dict) and frame.get('units') == 'm' and frame.get('axes') == 'x-east-y-south'):
        raise ValueError('A city frame is in metres, x east and y south')
    _box(frame.get('extent'), 'The frame extent')
    if not (frame['extent'][2] > 0 and frame['extent'][3] > 0):
        raise ValueError('The frame extent must have a size')
    if frame.get('site') is not None and not isinstance(frame.get('site'), dict):
        raise ValueError('A city site is an object or null')
    terrain = header.get('terrain')
    if not isinstance(terrain, dict):
        raise ValueError('A city carries its terrain index')
    if not (_finite(terrain.get('cell_m')) and terrain['cell_m'] > 0):
        raise ValueError('The terrain cell size must be positive')
    origin = terrain.get('origin')
    if not (isinstance(origin, list) and len(origin) == 2 and all(_finite(v) for v in origin)):
        raise ValueError('The terrain origin is two numbers')
    for key in ('cols', 'rows'):
        if not _whole(terrain.get(key), 1, MAX_TERRAIN_SIDE):
            raise ValueError(f'The terrain grid is 1 to {MAX_TERRAIN_SIDE:,} cells a side')
    if terrain.get('height') != 'terrain/height.i16.gz' or terrain.get('water') != 'terrain/water.json':
        raise ValueError('The terrain files have fixed names')
    # The ground under the author's terrain edits, when the city has any.
    if terrain.get('base', BASE_FILE) != BASE_FILE:
        raise ValueError('The terrain files have fixed names')
    author = header.get('author')
    if author is not None and not (isinstance(author, dict) and isinstance(author.get('locks', []), list)):
        raise ValueError("A city's author settings are an object, its locks a list")
    if isinstance(author, dict):
        _validate_town_lettering(author)
        _validate_key_places(author)
        about = author.get('about')
        if about is not None and not (isinstance(about, str) and len(about) <= MAX_ABOUT):
            raise ValueError(f"A city's description is at most {MAX_ABOUT:,} characters")
    if author and 'buildings' in author:
        from .city_uses import validate_buildings
        validate_buildings(author['buildings'])
    if not isinstance(header.get('intent'), dict):
        raise ValueError('A city carries its intent')
    plan = header.get('plan')
    # A sketch (drawn ground and intent, not yet planned) has no districts.
    if not (isinstance(plan, dict) and isinstance(plan.get('districts'), list)):
        raise ValueError('A city plan lists its districts')
    if len(plan['districts']) > MAX_DISTRICTS:
        raise ValueError(f'A city has at most {MAX_DISTRICTS:,} districts')
    seen, features = set(), 0
    for district in plan['districts']:
        if not (isinstance(district, dict) and isinstance(district.get('id'), str)
                and DISTRICT_ID.fullmatch(district['id'])):
            raise ValueError('Each district has a short id')
        if district['id'] in seen:
            raise ValueError('District ids must be unique')
        seen.add(district['id'])
        if district.get('chunk') != f"districts/{district['id']}.cvd.gz":
            raise ValueError('A district chunk is stored as districts/<id>.cvd.gz')
        if not (isinstance(district.get('sha256'), str) and re.fullmatch(r'[0-9a-f]{64}', district['sha256'])):
            raise ValueError('Each district records the sha256 of its chunk')
        if not _whole(district.get('revision'), 0, 2**31):
            raise ValueError('Each district has a revision')
        _box(district.get('bbox'), 'A district box')
        counts = district.get('counts')
        if not (isinstance(counts, dict) and all(_whole(counts.get(cls), 0, MAX_CHUNK_FEATURES) for cls in CLASSES)):
            raise ValueError('Each district counts its features')
        features += sum(counts[cls] for cls in CLASSES)
    if features > MAX_DOCUMENT_FEATURES:
        raise ValueError(f'A city holds at most {MAX_DOCUMENT_FEATURES:,} features')
    if not _whole(header.get('revision'), 0, 2**31):
        raise ValueError('A city has a revision')
    return header


def _align8(n: int) -> int:
    return (n + 7) & ~7


def check_chunk(raw: bytes, district: dict | None = None, *, read_columns: dict | None = None) -> dict:
    """Read a raw chunk's header and check every column against its counts.

    With ``district`` (the header's entry), the chunk must also be that
    district's: its id, its counts and its sha256.
    """
    if len(raw) < 8 or raw[:4] != MAGIC:
        raise ValueError('This is not a CartoVox city chunk')
    length = struct.unpack_from('<I', raw, 4)[0]
    if 8 + length > len(raw):
        raise ValueError('The chunk header runs past the chunk')
    try:
        head = json.loads(raw[8:8 + length].decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError('The chunk header is not readable') from error
    if not isinstance(head, dict) or head.get('format') != CHUNK_FORMAT or head.get('version') != CHUNK_VERSION:
        raise ValueError('Use a CartoVox city chunk v1')
    counts = head.get('counts') or {}
    if not all(_whole(counts.get(cls), 0, MAX_CHUNK_FEATURES) for cls in CLASSES):
        raise ValueError('The chunk counts its features')
    if sum(counts[cls] for cls in CLASSES) > MAX_CHUNK_FEATURES:
        raise ValueError(f'A district holds at most {MAX_CHUNK_FEATURES:,} features')
    columns: dict[str, np.ndarray] = {}
    at = _align8(8 + length)
    for item in head.get('arrays') or []:
        if not (isinstance(item, list) and len(item) == 3 and isinstance(item[0], str)
                and item[1] in DTYPES and _whole(item[2], 0, MAX_RAW_CHUNK_BYTES)):
            raise ValueError('The chunk lists a column it cannot read')
        name, dtype, count = item
        size = count * np.dtype(DTYPES[dtype]).itemsize
        if at + size > len(raw):
            raise ValueError('A chunk column runs past the chunk')
        columns[name] = np.frombuffer(raw, dtype=np.dtype(DTYPES[dtype]).newbyteorder('<'), count=count, offset=at)
        at = _align8(at + size)
    if at != len(raw):
        raise ValueError('The chunk has bytes no column accounts for')
    for cls, spec in CLASSES.items():
        n = counts[cls]
        for column, dtype in spec:
            values = columns.get(f'{cls}.{column}')
            if values is None or values.dtype != np.dtype(DTYPES[dtype]):
                raise ValueError(f'The chunk is missing {cls}.{column}')
        if f'{cls}.offsets' in columns:
            offsets = columns[f'{cls}.offsets']
            if len(offsets) != n + 1 or offsets[0] != 0 or (n and np.any(np.diff(offsets.astype(np.int64)) < 0)):
                raise ValueError(f'{cls}.offsets do not match the features')
            if len(columns[f'{cls}.coords']) != 2 * int(offsets[-1]):
                raise ValueError(f'{cls}.coords do not match the offsets')
        elif len(columns[f'{cls}.coords']) != 2 * n:
            raise ValueError(f'{cls}.coords must hold one point per feature')
        for column, _ in spec:
            if column in ('offsets', 'coords', 'range_offsets', 'ranges'):
                continue
            if len(columns[f'{cls}.{column}']) != n:
                raise ValueError(f'{cls}.{column} must hold one value per feature')
        if not np.all(np.isfinite(columns[f'{cls}.coords'])):
            raise ValueError(f'{cls} has a coordinate that is not a number')
    if district is not None:
        if head.get('district') != district['id']:
            raise ValueError(f"The chunk for {district['id']} names another district")
        if {cls: counts[cls] for cls in CLASSES} != {cls: district['counts'][cls] for cls in CLASSES}:
            raise ValueError(f"The chunk for {district['id']} does not hold the features its district counts")
        if hashlib.sha256(raw).hexdigest() != district['sha256']:
            raise ValueError(f"The chunk for {district['id']} is not the one its district records")
    if read_columns is not None:
        read_columns.update(columns)
    return head


def _gunzip(data: bytes, limit: int, label: str) -> bytes:
    """Decompress with a ceiling, so a small upload cannot expand without bound."""
    try:
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        out = inflater.decompress(data, limit + 1)
        if len(out) > limit or inflater.unconsumed_tail:
            raise ValueError(f'{label} is too large once unpacked')
        if not inflater.eof:
            raise ValueError(f'{label} is incomplete')
        return out
    except zlib.error as error:
        raise ValueError(f'{label} is not gzip data') from error


def _base64(value: Any, label: str, limit: int) -> bytes:
    if not isinstance(value, str) or len(value) > limit * 4 // 3 + 8:
        raise ValueError(f'{label} is missing or too large')
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError(f'{label} is not base64') from error


def _side_file(value: Any, label: str) -> bytes:
    if not isinstance(value, dict):
        raise ValueError(f'{label} is an object')
    data = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if len(data) > MAX_SIDE_FILE_BYTES:
        raise ValueError(f'{label} is too large')
    return data


def _water(value: Any) -> dict:
    if not (isinstance(value, dict) and value.get('format') == 'cartovox-city-water' and value.get('version') == 1
            and isinstance(value.get('bodies'), list) and isinstance(value.get('cliffs', []), list)):
        raise ValueError('City water is a CartoVox city water v1 object')
    for body in value['bodies']:
        if not (isinstance(body, dict) and isinstance(body.get('id'), str)
                and body.get('kind') in ('sea', 'lake', 'river', 'canal', 'pond', 'salt')):
            raise ValueError('Each water body has an id and a kind')
    return value


def _gazetteer(value: Any) -> bytes:
    """The city's street and address gazetteer, as the page wrote it (Markdown text)."""
    if not isinstance(value, str):
        raise ValueError('A city gazetteer is text')
    data = value.encode('utf-8')
    if len(data) > MAX_GAZETTEER_BYTES:
        raise ValueError('The city gazetteer is too long to keep')
    if any(ord(ch) < 32 and ch not in '\n\t' for ch in value):
        raise ValueError('A city gazetteer is plain text')
    return data


def read_gazetteer(folder: Path) -> str | None:
    """The gazetteer saved with a city (gazetteer.md), or None when it has none."""
    path = folder / GAZETTEER_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_GAZETTEER_BYTES:
        return None
    return path.read_text(encoding='utf-8', errors='replace')


def _names(value: Any) -> dict:
    if value is None:
        return {'version': 1, 'names': {}}
    if not (isinstance(value, dict) and value.get('version') == 1 and isinstance(value.get('names'), dict)
            and all(isinstance(k, str) and isinstance(v, str) and len(v) <= 200 for k, v in value['names'].items())):
        raise ValueError('City names are a version 1 object of feature ids to names')
    return value


def _live_names(table: dict) -> dict:
    """Expose current ids to the editor. Old id-only tables already have this form.

    Building records share a place across the label, inn sign and keeper.
    The saved feature is the binding for this revision only. Unbound names
    keep their coordinates instead of acquiring an unrelated house.
    """
    places = table.get('places')
    if not isinstance(places, dict):
        return table
    aliases = {}
    remaining = {}
    for key, record in places.items():
        feature = record.get('feature') if isinstance(record, dict) else None
        if (isinstance(feature, str) and re.fullmatch(r'[\w-]{1,64}:building:[0-9]{1,10}', feature)
                and re.fullmatch(r'[0-9a-f]{8}(?:~[0-9]+)?', key)):
            for suffix in ('', ':sign', ':keeper'):
                aliases[key + suffix] = feature + suffix
        else:
            remaining[key] = record
    result = {**table, 'names': {aliases.get(k, k): v for k, v in table['names'].items()}}
    if isinstance(table.get('locked'), list):
        result['locked'] = [aliases.get(k, k) for k in table['locked'] if isinstance(k, str)]
    if remaining:
        result['places'] = remaining
    else:
        result.pop('places')
    return result


# ---- where cities live -----------------------------------------------------

def blank_root() -> Path:
    return Path(data_root()) / 'cities'


def world_root(world_dir: str | os.PathLike) -> Path:
    return Path(world_dir) / 'cities'


def _inside(parent: Path, identifier: str) -> Path:
    if parent.is_symlink():
        raise ValueError('Cities must stay inside their library')
    folder = parent / identifier
    if folder.is_symlink():
        raise ValueError('Cities must stay inside their library')
    return folder


def folder_for(city_id: str, world_dir: str | None = None) -> Path:
    """The folder of an existing city; FileNotFoundError when there is none."""
    if world_dir is not None:
        if not (isinstance(city_id, str) and PLACE_ID.fullmatch(city_id)) or city_id in ('.', '..'):
            raise ValueError('Invalid place id')
        folder = _inside(world_root(world_dir), city_id)
    else:
        if not (isinstance(city_id, str) and CITY_ID.fullmatch(city_id)):
            raise ValueError('Invalid city id')
        folder = _inside(blank_root(), city_id)
    if not (folder / 'city.json').is_file():
        raise FileNotFoundError('City not found')
    return folder


def _lock_target(world_dir: str | None) -> Path:
    if world_dir is not None:
        return Path(world_dir)
    root = blank_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


# ---- reading ---------------------------------------------------------------

def _read_json(path: Path, limit: int) -> Any:
    if path.is_symlink() or path.stat().st_size > limit:
        raise ValueError(f'{path.name} is damaged or too large')
    return json.loads(path.read_text(encoding='utf-8'))


def read_header(folder: Path) -> dict:
    return validate_header(_read_json(folder / 'city.json', MAX_HEADER_BYTES))


def read(folder: Path) -> dict:
    """The header, its water and its names: what a client fetches first."""
    header = read_header(folder)
    water = _read_json(folder / 'terrain' / 'water.json', MAX_SIDE_FILE_BYTES)
    names_path = folder / 'names.json'
    names = _read_json(names_path, MAX_SIDE_FILE_BYTES) if names_path.is_file() else {'version': 1, 'names': {}}
    return {'document': header, 'water': water, 'names': _live_names(names)}


def read_terrain(folder: Path, layer: str | None = None) -> bytes:
    """The gzipped heights: the ground as edited, or (``layer='base'``) the ground under
    the author's terrain edits."""
    if layer in (None, '', 'height'):
        return (folder / 'terrain' / 'height.i16.gz').read_bytes()
    if layer != 'base':
        raise ValueError('A city terrain layer is height or base')
    if not read_header(folder)['terrain'].get('base'):
        raise FileNotFoundError('This city has no edited ground')
    return (folder / BASE_FILE).read_bytes()


def read_chunk(folder: Path, district_id: str) -> bytes:
    if not (isinstance(district_id, str) and DISTRICT_ID.fullmatch(district_id)):
        raise ValueError('Invalid district id')
    header = read_header(folder)
    if not any(d['id'] == district_id for d in header['plan']['districts']):
        raise FileNotFoundError('This city has no such district')
    path = folder / 'districts' / f'{district_id}.cvd.gz'
    if path.is_symlink():
        raise ValueError('Cities must stay inside their library')
    return path.read_bytes()


def summary(folder: Path, header: dict | None = None) -> dict:
    header = header or read_header(folder)
    site = header['frame'].get('site') or {}
    stored = sum(p.stat().st_size for p in folder.rglob('*') if p.is_file())
    return {'id': header['id'], 'name': header['name'], 'population': header['population']['placed'],
            'target': header['population']['target'], 'revision': header['revision'],
            'districts': len(header['plan']['districts']), 'world_id': site.get('world_id'),
            'place_id': site.get('place_id'), 'stored_bytes': stored,
            'updated_at': (folder / 'city.json').stat().st_mtime}


def listing(world_dir: str | None = None) -> list[dict]:
    root = world_root(world_dir) if world_dir is not None else blank_root()
    if not root.is_dir() or root.is_symlink():
        return []
    rows = []
    for folder in sorted(root.iterdir()):
        if folder.name.startswith('.') or folder.is_symlink() or not (folder / 'city.json').is_file():
            continue
        try:
            rows.append(summary(folder))
        except (OSError, ValueError):
            # A damaged city is skipped by the list, not fatal to it.
            continue
    rows.sort(key=lambda row: -row['updated_at'])
    return rows


def gazetteers(world_dir: str) -> list[tuple[str, str]]:
    """Every saved city of a world that keeps a gazetteer: [(city name, text)], by name."""
    rows = []
    for row in listing(world_dir):
        text = read_gazetteer(world_root(world_dir) / row['id'])
        if text and text.strip():
            rows.append((str(row.get('name') or row['id']), text))
    rows.sort(key=lambda row: row[0].casefold())
    return rows


# ---- writing ---------------------------------------------------------------

def _prepare(body: dict, *, previous: dict | None) -> tuple[dict, dict]:
    """Check a save body; return the header and the files it writes."""
    if not isinstance(body, dict):
        raise ValueError('A city save is an object')
    header = body.get('document')
    if not isinstance(header, dict):
        raise ValueError('A city save carries its document')
    header = dict(header)
    header['revision'] = previous['revision'] if previous else 0
    validate_header(header)
    terrain = body.get('terrain')
    files: dict[str, bytes] = {}
    if terrain is not None:
        if not isinstance(terrain, dict):
            raise ValueError('City terrain is an object')
        height_gz = _base64(terrain.get('height'), 'The terrain heights', MAX_CHUNK_BYTES)
        cells = header['terrain']['cols'] * header['terrain']['rows']
        if len(_gunzip(height_gz, 2 * cells, 'The terrain heights')) != 2 * cells:
            raise ValueError('The terrain heights do not match the grid')
        files['terrain/height.i16.gz'] = height_gz
        files['terrain/water.json'] = _side_file(_water(terrain.get('water')), 'City water')
        if header['terrain'].get('base'):
            base_gz = _base64(terrain.get('base'), 'The ground under the terrain edits', MAX_CHUNK_BYTES)
            if len(_gunzip(base_gz, 2 * cells, 'The ground under the terrain edits')) != 2 * cells:
                raise ValueError('The ground under the terrain edits does not match the grid')
            files[BASE_FILE] = base_gz
    elif previous is None:
        raise ValueError('A new city carries its terrain')
    elif any(previous['terrain'].get(k) != header['terrain'].get(k) for k in ('cell_m', 'origin', 'cols', 'rows', 'base')):
        raise ValueError('A changed terrain grid is saved with its heights')
    chunks = body.get('chunks') or {}
    if not isinstance(chunks, dict):
        raise ValueError('City chunks are an object of district ids')
    known = {d['id']: d for d in header['plan']['districts']}
    before = {d['id']: d for d in (previous or {}).get('plan', {}).get('districts', [])}
    for district_id, encoded in chunks.items():
        district = known.get(district_id)
        if district is None:
            raise ValueError(f'The chunk {district_id} has no district')
        gz = _base64(encoded, f'The chunk for {district_id}', MAX_CHUNK_BYTES)
        if len(gz) > MAX_CHUNK_BYTES:
            raise ValueError(f'The chunk for {district_id} is too large')
        check_chunk(_gunzip(gz, MAX_RAW_CHUNK_BYTES, f'The chunk for {district_id}'), district)
        files[district['chunk']] = gz
    for district_id, district in known.items():
        if district['chunk'] in files:
            continue
        # A district not sent must be the one already saved.
        if before.get(district_id, {}).get('sha256') != district['sha256']:
            raise ValueError(f'The chunk for {district_id} must be sent: it changed')
    if 'names' in body or previous is None:
        files['names.json'] = _side_file(_names(body.get('names')), 'City names')
    if body.get('gazetteer') is not None:
        files[GAZETTEER_FILE] = _gazetteer(body['gazetteer'])
    return header, files


def portable_save(body):
    """Validate a complete city snapshot independently of its source library."""
    import base64
    import gzip
    if not isinstance(body, dict) or set(body) != {"document", "names", "terrain", "chunks"}:
        raise ValueError("A city save carries its document")
    header, _files = _prepare(body, previous=None)
    if header["frame"].get("site") or header.get("recipe", {}).get("worldContext"):
        raise ValueError("This recipe refers to files or worlds outside the submission.")
    # Re-encode compressed members from verified bytes; omit gzip comments and filenames.
    def compress(value, limit):
        raw = _gunzip(_base64(value, "City data", MAX_CHUNK_BYTES), limit, "City data")
        return base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")

    terrain = body["terrain"]
    shape = header["terrain"]
    cells = 2 * shape["cols"] * shape["rows"]
    return {"document": {**header, "id": "shared-city", "revision": 0},
            "names": _names(body["names"]),
            "terrain": {"height": compress(terrain["height"], cells), "water": _water(terrain["water"]),
                        **({"base": compress(terrain["base"], cells)} if shape.get("base") else {})},
            "chunks": {key: compress(value, MAX_RAW_CHUNK_BYTES) for key, value in body["chunks"].items()}}


def _write(folder: Path, header: dict, files: dict[str, bytes], *, revision: int) -> dict:
    (folder / 'terrain').mkdir(parents=True, exist_ok=True)
    (folder / 'districts').mkdir(parents=True, exist_ok=True)
    for relative, data in files.items():
        atomic_write_bytes(folder / relative, data)
    header = {**header, 'revision': revision}
    # The header goes last: until it lands the previous header still matches
    # every chunk it names, and after it every chunk it names is on disk.
    atomic_write_json(str(folder / 'city.json'), header, compact=True)
    base = folder / BASE_FILE
    if not header['terrain'].get('base') and base.is_file():
        base.unlink()
    keep = {Path(d['chunk']).name for d in header['plan']['districts']}
    for path in (folder / 'districts').iterdir():
        if path.name not in keep and path.is_file():
            path.unlink()
    return header


def create(body: dict, *, world_dir: str | None = None, place_id: str | None = None) -> dict:
    """Save a new city. A world's city takes its place id; a blank one a new id."""
    if world_dir is not None:
        if not (isinstance(place_id, str) and PLACE_ID.fullmatch(place_id)) or place_id in ('.', '..'):
            raise ValueError('A world city names its place')
        city_id = place_id
    else:
        city_id = 'city_' + uuid4().hex
    document = dict((body or {}).get('document') or {})
    document['id'] = city_id
    header, files = _prepare({**body, 'document': document}, previous=None)
    with document_lock(_lock_target(world_dir)):
        parent = world_root(world_dir) if world_dir is not None else blank_root()
        parent.mkdir(parents=True, exist_ok=True)
        folder = _inside(parent, city_id)
        if folder.exists():
            raise CityConflict('This place already has a city. Open it to change it.')
        staging = _inside(parent, f'.staging-{uuid4().hex}')
        staging.mkdir()
        try:
            saved = _write(staging, header, files, revision=1)
            rename_path(staging, folder)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return saved


def save(city_id: str, body: dict, *, world_dir: str | None = None) -> dict:
    """Save a changed city: its header and the chunks that changed."""
    base = (body or {}).get('base_revision')
    if not _whole(base, 0, 2**31):
        raise ValueError('A save names the revision it changes')
    with document_lock(_lock_target(world_dir)):
        folder = folder_for(city_id, world_dir)
        previous = read_header(folder)
        if previous['revision'] != base:
            raise CityConflict('This city was saved from another window since you opened it.')
        document = dict(body.get('document') or {})
        document['id'] = city_id
        header, files = _prepare({**body, 'document': document}, previous=previous)
        return _write(folder, header, files, revision=previous['revision'] + 1)


def trash(city_id: str, *, world_dir: str | None = None) -> None:
    """Move a city to its library's .trash folder, where it can be recovered."""
    with document_lock(_lock_target(world_dir)):
        folder = folder_for(city_id, world_dir)
        bin_ = _inside(folder.parent, '.trash')
        bin_.mkdir(exist_ok=True)
        rename_path(folder, bin_ / f'{city_id}-{int(time.time())}-{uuid4().hex[:8]}')
