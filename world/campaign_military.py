"""Frozen, GM-owned campaign copies of saved military scenario records.

Reads committed lore only. A campaign token is never an order to a regiment,
a fleet, or a Living History force; source numbers remain unchanged.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections.abc import Mapping

from . import annotations as anno
from .manifest import load_json, load_manifest, read_shared_json

LIMITS = ('Saved military scenario suggestions or authored canon, copied for this campaign. '
          'Placement and movement do not command the force or update the saved military record.')
MAX_SOURCES = 2000
MAX_SAFE_COUNT = 9_007_199_254_740_991  # Exact JSON integers in the campaign browser.


def _json(path):
    try:
        value = load_json(path)
        return value if isinstance(value, Mapping) else None
    except (OSError, ValueError, TypeError):
        return None


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def identity(world_dir):
    manifest = load_manifest(world_dir) or {}
    created = manifest.get('created_at')
    return {'world_id': str(manifest.get('id') or os.path.basename(os.path.normpath(world_dir))),
            'world_created_at': created if type(created) is int and created > 0 else None,
            'revision': str(manifest.get('active_revision') or '')}


def clean_source(value):
    """Bounded optional provenance; unreadable references never erase a token."""
    if value is None:
        return None
    if not isinstance(value, Mapping) or (type(value.get('schema_version')) is not int or value.get('schema_version') != 1):
        raise ValueError('The saved military source reference could not be read.')
    snapshot = value.get('snapshot')
    if not isinstance(snapshot, Mapping) or snapshot.get('kind') not in ('army', 'fleet'):
        raise ValueError('The saved force snapshot could not be read.')
    units = snapshot.get('units')
    from .regiments import UNITS
    if (not isinstance(units, Mapping) or set(units) - set(UNITS[snapshot['kind']])
            or any(type(number) is not int or not 0 <= number <= MAX_SAFE_COUNT for number in units.values())):
        raise ValueError('The saved force numbers could not be read.')
    digest = value.get('source_hash')
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('The saved force fingerprint could not be read.')
    created = value.get('world_created_at')
    if type(created) is not int or created <= 0:
        raise ValueError('The saved force needs its source world identity.')
    cleaned = {key: anno.text(snapshot.get(key), limit) for key, limit in
               [('name', 120), ('realm_id', 80), ('realm_name', 120), ('station', 80),
                ('station_name', 120), ('notes', 2000)]}
    cleaned.update(kind=snapshot['kind'], units=dict(units))
    for key, limit in [('world_id', 80), ('source_id', 160)]:
        raw = value.get(key)
        if not isinstance(raw, str) or not raw or len(raw) > limit or anno.text(raw, limit) != raw:
            raise ValueError('The saved force source identity could not be read exactly.')
    result = {'schema_version': 1, 'world_id': anno.text(value.get('world_id'), 80),
              'world_created_at': created, 'source_id': anno.text(value.get('source_id'), 160),
              'source_hash': digest, 'captured_revision': anno.text(value.get('captured_revision'), 80),
              'captured_at': anno.timestamp(value.get('captured_at')), 'snapshot': cleaned}
    if not result['world_id'] or not result['source_id']:
        raise ValueError('The saved force needs its source identity.')
    return result


# Every campaign load and command reads the catalog, and building it parses
# the whole lore and summary: keep the last one per world while its files'
# stat is unchanged. Callers treat the answer as read-only.
_CATALOGS: dict = {}
_CATALOG_WORLDS = 8


def _stamp(world_dir):
    stamp = []
    for name in ('world.json', 'world_lore.json', 'world_summary.json', 'history_run.json'):
        try:
            info = os.stat(os.path.join(world_dir, name))
            stamp.append((info.st_mtime_ns, info.st_size, info.st_ino))
        except OSError:
            stamp.append(None)
    return tuple(stamp)


def catalog(world_dir):
    """Read actual saved military rows and saved station coordinates, never derive them."""
    folder = os.path.realpath(world_dir)
    stamp = _stamp(folder)
    held = _CATALOGS.get(folder)
    if held is not None and held[0] == stamp:
        return held[1]
    result = _catalog(world_dir)
    _CATALOGS.pop(folder, None)
    while len(_CATALOGS) >= _CATALOG_WORLDS:
        _CATALOGS.pop(next(iter(_CATALOGS)), None)
    _CATALOGS[folder] = (stamp, result)
    return result


def _catalog(world_dir):
    origin = identity(world_dir)
    lore = _json(os.path.join(world_dir, 'world_lore.json'))
    summary = read_shared_json(os.path.join(world_dir, 'world_summary.json'))
    summary = summary if isinstance(summary, Mapping) else None
    if lore is None:
        return {'sources': [], 'notice': 'Saved military lore is missing or unreadable. Open or rebuild its lore before placing a force.', 'identity': origin}
    if not origin['world_created_at']:
        return {'sources': [], 'notice': 'Saved world identity is missing. Open this world before placing a saved force.', 'identity': origin}
    from .force_quality import current_run, derive
    from .regiments import UNITS, describe
    # Each force's quality is read from its type and the Living History run
    # on every read, never written into the military lore.
    history, memo = current_run(world_dir), {}
    realm_rows = lore.get('realms') if isinstance(lore.get('realms'), list) else []
    realms = {str(row.get('id')): str(row.get('name') or '') for row in realm_rows if isinstance(row, Mapping)}
    places = {}
    for prefix, key in [('C', 'cradles'), ('s', 'secondary_centres'), ('t', 'towns')]:
        saved_places = (summary or {}).get(key)
        for index, row in enumerate(saved_places if isinstance(saved_places, list) else [], 1):
            if isinstance(row, Mapping):
                lat, lon = row.get('lat'), row.get('lon')
                if (type(lat) in (int, float) and type(lon) in (int, float)
                        and math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                    places[f'{prefix}{index}'] = {'lat': lat, 'lon': lon}
    rows, skipped, seen = [], 0, set()
    saved = lore.get('regiments')
    saved = saved if isinstance(saved, list) else []
    skipped += max(0, len(saved) - MAX_SOURCES)
    for row in saved[:MAX_SOURCES]:
        source_id = row.get('id') if isinstance(row, Mapping) else None
        if (not isinstance(source_id, str) or not source_id or len(source_id) > 160
                or anno.text(source_id, 160) != source_id or row.get('kind') not in ('army', 'fleet') or source_id in seen):
            skipped += 1
            continue
        snapshot = {key: anno.text(row.get(key), limit) for key, limit in
                    [('name', 120), ('realm_id', 80), ('station', 80), ('station_name', 120), ('notes', 2000)]}
        snapshot.update(realm_name=anno.text(realms.get(str(row.get('realm_id'))), 120),
                        kind=row['kind'], units=row.get('units'))
        position = places.get(str(row.get('station')))
        try:
            digest = _hash({'record': row, 'position': position, 'realm_name': snapshot['realm_name']})
            source = clean_source({'schema_version': 1, **origin, 'source_id': row['id'],
                'source_hash': digest, 'captured_revision': origin['revision'], 'snapshot': snapshot})
        except (TypeError, ValueError, OverflowError):
            skipped += 1
            continue
        seen.add(str(row['id']))
        rows.append({'id': str(row['id']), 'name': snapshot['name'] or str(row['id']),
                     'kind': row['kind'], 'realm_name': snapshot['realm_name'],
                     'station_name': snapshot['station_name'], 'description': describe(row),
                     'position': position, 'source': source,
                     'quality': derive(row, lore, history['run'], history['note'], memo)})
    notice = LIMITS if rows else 'This saved world has no readable regiments or fleets. Add them in the military lore editor first.'
    if skipped:
        notice += f' {skipped} unreadable or duplicate saved military records were omitted.'
    return {'sources': rows, 'notice': notice, 'identity': origin}


def source_status(source, available):
    if (source['world_id'], source['world_created_at']) != (available['identity']['world_id'], available['identity']['world_created_at']):
        return {'state': 'other_world', 'detail': 'Copied from another world identity. This campaign snapshot is kept.'}
    current = next((row for row in available['sources'] if row['id'] == source['source_id']), None)
    if current is None:
        return {'state': 'missing', 'detail': 'The saved source is unavailable or removed. This campaign snapshot is kept.'}
    if current['source']['source_hash'] != source['source_hash'] or current['source']['snapshot'] != source['snapshot']:
        return {'state': 'changed', 'detail': 'The saved source changed since placement. This campaign snapshot is kept; it is not synchronized.'}
    return {'state': 'current', 'detail': 'Copied saved source still matches. Token position is campaign placement.'}


def place(world_dir, command, available=None):
    available = available or catalog(world_dir)
    row = next((row for row in available['sources'] if row['id'] == command.get('source_id')), None)
    if row is None:
        raise ValueError('That saved regiment or fleet is unavailable. Reload campaign sources and choose a current record.')
    if (command.get('source_world_id'), command.get('source_world_created_at')) != (row['source']['world_id'], row['source']['world_created_at']):
        raise ValueError('That saved force belongs to another world identity. Reload campaign sources.')
    if command.get('source_hash') != row['source']['source_hash']:
        raise ValueError('That saved regiment or fleet changed. Reload campaign sources before placing it.')
    if 'lat' in command or 'lon' in command:
        if 'lat' not in command or 'lon' not in command:
            raise ValueError('Choose both coordinates for campaign placement.')
        position = {'lat': anno.latitude(command['lat']), 'lon': anno.longitude(command['lon'])}
    else:
        position = row['position']
        if position is None:
            raise ValueError('The saved station has no coordinates. Choose placement on the campaign map.')
    source = {**row['source'], 'captured_at': int(time.time())}
    return {'name': row['name'], 'kind': row['kind'], **position,
            'player_visible': False, 'military_source': source}
