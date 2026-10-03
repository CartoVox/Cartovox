"""Saved-sheet provenance and coherent atlas editions.

Fingerprints describe saved inputs, not revision timestamps or display caches.
File hashes are memoized by filesystem identity; the records themselves are
portable across backups, copies and a restored previous world.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from datetime import datetime, timezone

from .manifest import atomic_write_json

PROVENANCE_FILE = 'atlas-provenance.json'


class AtlasSourceChanged(ValueError):
    pass


class AtlasNeedsReview(ValueError):
    pass


def _json(world_dir, name):
    try:
        with open(os.path.join(world_dir, name), encoding='utf-8') as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {'invalid': True}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {'unreadable': True}


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=128)
def _file_hash(path, size, mtime, ctime, inode):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def file_hash(path):
    try:
        stat = os.stat(path)
        return _file_hash(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unreadable'


def _ground(value):
    if isinstance(value, list):
        return [_ground(row) for row in value]
    if not isinstance(value, dict):
        return value
    return {key: _ground(row) for key, row in value.items()
            if key not in ('name', 'title', 'names', 'world_name', 'etymology')
            and not key.endswith('_names')}


def sources(world_dir):
    summary = _json(world_dir, 'world_summary.json')
    ground = _hash({
        'fields': file_hash(os.path.join(world_dir, 'world_data.npz')),
        'config': _ground(_json(world_dir, 'world_config.json')),
        'linework': _ground(_json(world_dir, 'atlas_source.json')),
        'projection': _json(world_dir, 'presentation.json').get('projection', 'equirectangular'),
    })
    labels = _hash(summary.get('names') or {})
    return {'ground': ground, 'labels': labels}


def binding_fingerprint(world_dir, plates):
    """Every saved input read by front matter, the key, index or plates."""
    manifest = _json(world_dir, 'world.json')
    summary = _json(world_dir, 'world_summary.json')
    summary = {key: value for key, value in summary.items()
               if key not in ('build_timings', 'atlas_edition')}
    return _hash({
        'source': sources(world_dir), 'summary': summary,
        'manifest': {key: manifest.get(key) for key in ('name', 'seed', 'preset', 'brief')},
        'lore': _json(world_dir, 'world_lore.json'),
        'reference_inputs': {name: _json(world_dir, name) for name in (
            'physiography.json', 'divisions.json', 'lore_overrides.json',
            'city_plans/city_plans.json')},
        'presentation': _json(world_dir, 'presentation.json'),
        'provenance': _json(world_dir, PROVENANCE_FILE),
        'plates': {row['file']: file_hash(row['path']) for row in plates},
    })


def stamp_plates(world_dir, records, *, expected=None):
    """Record only successfully published sheets from the captured inputs."""
    current = sources(world_dir)
    if expected is not None and expected != current:
        return False
    from .pdf_atlas import _world_facts
    saved = _json(world_dir, PROVENANCE_FILE)
    rows = saved.get('plates') or {}
    for record in records:
        relative = record.get('path')
        if not relative:
            continue
        path = os.path.join(world_dir, relative)
        digest = file_hash(path)
        if digest in ('missing', 'unreadable'):
            continue
        rows[os.path.basename(relative)] = {
            **current, 'image': digest, 'facts': _world_facts(world_dir),
            'title': record.get('title'), 'region': record.get('region'),
            'saved_at': datetime.now(timezone.utc).isoformat(),
        }
    atomic_write_json(os.path.join(world_dir, PROVENANCE_FILE), {'version': 1, 'plates': rows})
    return True


def freshness(world_dir, plates, *, labelled=True):
    saved = _json(world_dir, PROVENANCE_FILE).get('plates') or {}
    current = sources(world_dir)
    health = _json(world_dir, 'world.json').get('health') or {}
    rows = []
    for plate in plates:
        source = saved.get(plate['file']) or {}
        if not source or source.get('image') != file_hash(plate['path']):
            status, reason = 'unknown', 'This sheet has no verified saved-input record.'
        elif source.get('ground') != current['ground']:
            status, reason = 'older', 'The saved ground or drawing inputs have changed.'
        elif labelled and source.get('labels') != current['labels']:
            status, reason = 'older', 'The saved names have changed since this sheet was drawn.'
        else:
            status, reason = 'current', 'Matches the saved drawing inputs.'
        # An explicit legacy warning remains authoritative for named sheets.
        if labelled and health.get('maps_stale'):
            status, reason = 'older', 'Map labels need refreshing after a canon change.'
        rows.append({'file': plate['file'], 'title': plate['title'],
                     'status': status, 'reason': reason, 'saved_at': source.get('saved_at'),
                     'revision': (source.get('facts') or {}).get('revision')})
    summary = _json(world_dir, 'world_summary.json')
    present = {row['file'] for row in rows}
    for row in summary.get('atlas_plates') or []:
        is_named = str(row.get('variant') or 'named') != 'unlabelled'
        filename = os.path.basename(str(row.get('path') or str(row.get('file') or '') + '.png'))
        if is_named == labelled and filename not in present:
            rows.append({'file': filename, 'title': row.get('title') or row.get('file'),
                         'status': 'not_drawn', 'reason': 'The recorded sheet file is missing; redraw it from saved inputs.'})
            present.add(filename)
    for row in (summary.get('atlas_render') or {}).get('deferred') or []:
        rows.append({'file': str(row.get('file') or '') + '.png',
                     'title': row.get('title') or row.get('file'), 'status': 'not_drawn',
                     'reason': row.get('reason') or 'This requested sheet has not been drawn.'})
    available = [row for row in rows if row['status'] != 'not_drawn']
    status = ('not_drawn' if not available else 'older' if any(row['status'] == 'older' for row in available)
              else 'unknown' if any(row['status'] == 'unknown' for row in available) else 'current')
    return {'status': status, 'plates': rows,
            'current': bool(available) and all(row['status'] == 'current' for row in available),
            'not_drawn': sum(row['status'] == 'not_drawn' for row in rows),
            'can_refresh': bool(rows) and os.path.isfile(os.path.join(world_dir, 'atlas_source.json')),
            'message': {'current': 'Saved sheets match the current drawing inputs.',
                        'older': 'These are older saved sheets. Refresh before binding a current edition.',
                        'unknown': 'The provenance of these saved sheets is unverified. Refresh or explicitly bind the saved sheets.',
                        'not_drawn': 'No sheets are available for this lettering.'}[status]}


def older_facts(world_dir, plates):
    """Use the recorded edition identity only when every sheet agrees."""
    saved = _json(world_dir, PROVENANCE_FILE).get('plates') or {}
    facts = [saved.get(row['file'], {}).get('facts') for row in plates]
    if facts and facts[0] and all(row == facts[0] for row in facts):
        return dict(facts[0])
    return {'name': 'Saved atlas sheets', 'thesis': '', 'seed': None,
            'grid': (None, None), 'preset': '', 'revision': ''}


def saved_editions(world_dir, fingerprint=None):
    directory = os.path.join(world_dir, 'exports')
    if not os.path.isdir(directory):
        return []
    rows = []
    for name in sorted(os.listdir(directory)):
        if not name.startswith('atlas-') or not name.endswith('.pdf'):
            continue
        record = _json(directory, name + '.json')
        from .pdf_atlas import plate_sequence
        labelled = record.get('labelled', '-unlabelled' not in name)
        current_fingerprint = binding_fingerprint(world_dir, plate_sequence(world_dir, labelled=labelled))
        image_matches = record.get('pdf_hash') == file_hash(os.path.join(directory, name))
        status = ('unknown' if not image_matches or not record.get('source_fingerprint')
                  else 'current' if record['source_fingerprint'] == current_fingerprint else 'older')
        rows.append({'file': name, 'status': status, 'saved_at': record.get('saved_at'),
                     'edition': record.get('edition', 'unknown')})
    return rows
