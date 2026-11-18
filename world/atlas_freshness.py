"""Saved-sheet provenance and coherent atlas editions.

Fingerprints describe saved inputs, not revision timestamps or display caches.
File hashes are memoized by filesystem identity; the records themselves are
portable across backups, copies and a restored previous world.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from .manifest import BRIEF_NAME, atomic_write_json, load_json, load_world_brief
from .freshness import canonical_json, digest as _hash, file_hash, stat_stamp
from .sheet_files import find_sheet, sheet_name, sheet_stem

PROVENANCE_FILE = 'atlas-provenance.json'
BINDING_INPUTS = (
    'world_data.npz', 'world_config.json', 'world_summary.json', 'world_lore.json',
    'world.json', BRIEF_NAME, 'atlas_source.json', 'presentation.json', PROVENANCE_FILE,
    'physiography.json', 'divisions.json', 'lore_overrides.json',
    'city_plans/city_plans.json', 'walls.json', 'atlas_label_edits.json',
    'atlas_plate_edits.json',
    # Regional names letter the author's own regions and renamed natural ones.
    'own_regions.json', 'name_registry.json',
)


class AtlasSourceChanged(ValueError):
    pass


class AtlasNeedsReview(ValueError):
    pass


def _json(world_dir, name):
    try:
        value = load_json(os.path.join(world_dir, name))
        return value if isinstance(value, dict) else {'invalid': True}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {'unreadable': True}


def _ground(value):
    if isinstance(value, list):
        return [_ground(row) for row in value]
    if not isinstance(value, dict):
        return value
    return {key: _ground(row) for key, row in value.items()
            if key not in ('name', 'title', 'names', 'world_name', 'etymology')
            and not key.endswith('_names')}


#: Keys of world_config.json that say where the world is kept, not how it is
#: drawn. A new world is built in a provisional folder and renamed after its
#: name once its plates are stamped, which rewrites ``out_dir``: counted as
#: ground, every plate of every new world read "Needs refresh" the moment it
#: opened (the example world included).
CONFIG_LOCATION_KEYS = ('out_dir',)


def _config_ground(world_dir):
    config = _ground(_json(world_dir, 'world_config.json'))
    for key in CONFIG_LOCATION_KEYS:
        config.pop(key, None)
    return config


def sources(world_dir):
    summary = _json(world_dir, 'world_summary.json')
    ground = {
        'fields': file_hash(os.path.join(world_dir, 'world_data.npz')),
        'config': _config_ground(world_dir),
        'linework': _ground(_json(world_dir, 'atlas_source.json')),
        'projection': _json(world_dir, 'presentation.json').get('projection', 'equirectangular'),
    }
    walls = _json(world_dir, 'walls.json')
    if walls:
        # The author's walls, named on the plates (world/walls.py); only a
        # world that has one counts them, so the rest keep their fingerprint.
        ground['walls'] = walls
    ground = _hash(ground)
    lettering = summary.get('names') or {}
    edits = _json(world_dir, 'atlas_label_edits.json')
    if edits:
        # The author's lettering corrections (world/atlas_label_edits.py)
        # change what the named sheets say; a world without any keeps the
        # fingerprint it had.
        lettering = {'names': lettering, 'label_edits': edits}
    labels = _hash(lettering)
    return {'ground': ground, 'labels': labels}


def binding_fingerprint(world_dir, plates):
    """Every saved input read by front matter, the key, index or plates."""
    manifest = _json(world_dir, 'world.json')
    summary = _json(world_dir, 'world_summary.json')
    summary = canonical_json('world_summary.json', summary)
    return _hash({
        'source': sources(world_dir), 'summary': summary,
        # The brief keeps its old place in the record (it used to be the
        # manifest's copy), so an edition bound before stays current.
        'manifest': {**{key: manifest.get(key) for key in ('name', 'seed', 'preset')},
                     'brief': load_world_brief(world_dir)},
        'lore': _json(world_dir, 'world_lore.json'),
        'reference_inputs': {name: _json(world_dir, name) for name in (
            'physiography.json', 'divisions.json', 'lore_overrides.json',
            'city_plans/city_plans.json')},
        # The author's plates list: order, titles and deletions bind too.
        **({'plate_edits': _json(world_dir, 'atlas_plate_edits.json')}
           if _json(world_dir, 'atlas_plate_edits.json') else {}),
        # The grid's marked lines are drawn over the World map, never on a
        # plate, so marking one leaves a bound edition current.
        'presentation': {key: value for key, value in _json(world_dir, 'presentation.json').items()
                         if key != 'graticule'},
        'provenance': _json(world_dir, PROVENANCE_FILE),
        'plates': {row['file']: file_hash(row['path']) for row in plates},
    })


class BindingProof:
    """Hash once; rehash only after a saved input or plate changes.

    The cheap signature includes provenance because a printed book explicitly
    binds it. A stat change still goes through the full canonical fingerprint,
    so unrelated manifest/summary bookkeeping can remain neutral.
    """
    def __init__(self, world_dir, plates):
        self.world_dir = world_dir
        self.signature = self._signature(plates)
        self.fingerprint = binding_fingerprint(world_dir, plates)

    def _signature(self, plates):
        return (
            tuple((name, stat_stamp(os.path.join(self.world_dir, name)))
                  for name in BINDING_INPUTS),
            tuple((row['file'], row['path'], stat_stamp(row['path'])) for row in plates),
        )

    def check(self, plates):
        signature = self._signature(plates)
        if signature == self.signature:
            return True
        if binding_fingerprint(self.world_dir, plates) != self.fingerprint:
            return False
        self.signature = signature
        return True


def stamp_plates(world_dir, records, *, expected=None):
    """Record only successfully published sheets from the captured inputs."""
    from .manifest import _REVISION_LOCK
    with _REVISION_LOCK:
        return _stamp_plates(world_dir, records, expected=expected)


def _stamp_plates(world_dir, records, *, expected=None):
    current = sources(world_dir)
    if expected is not None and expected != current:
        return False
    from .pdf_atlas import _world_facts
    from .atlas_plate_edits import load as load_plate_edits, plate_digest
    saved = _json(world_dir, PROVENANCE_FILE)
    rows = saved.get('plates') or {}
    facts = _world_facts(world_dir)
    plate_edits = load_plate_edits(world_dir)
    for record in records:
        relative = record.get('path')
        if not relative:
            continue
        path = os.path.join(world_dir, relative)
        digest = file_hash(path)
        if digest in ('missing', 'unreadable'):
            continue
        rows[os.path.basename(relative)] = {
            **current, 'image': digest, 'facts': facts,
            'title': record.get('title'), 'region': record.get('region'),
            'saved_at': datetime.now(timezone.utc).isoformat(),
        }
        # The author's edits to this plate (world/atlas_plate_edits.py) it
        # was drawn with; a plate never edited has none.
        edits = plate_digest(plate_edits, os.path.basename(relative))
        if edits:
            rows[os.path.basename(relative)]['plate_edits'] = edits
    atomic_write_json(os.path.join(world_dir, PROVENANCE_FILE), {'version': 1, 'plates': rows})
    return True


def _sheet_file(world_dir, stem):
    """The file name a plate is kept under: as found on disk, else as it would be drawn."""
    found = find_sheet(os.path.join(world_dir, 'plates', str(stem or '')))
    return os.path.basename(found) if found else sheet_name(str(stem or ''))


def freshness(world_dir, plates, *, labelled=True):
    from .atlas_plate_edits import load as load_plate_edits, plate_digest
    saved = _json(world_dir, PROVENANCE_FILE).get('plates') or {}
    current = sources(world_dir)
    plate_edits = load_plate_edits(world_dir)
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
        elif source.get('plate_edits') != plate_digest(plate_edits, plate['file']):
            status, reason = 'older', 'Your plate edits are not drawn on this sheet yet.'
        else:
            status, reason = 'current', 'Matches the saved drawing inputs.'
        # An explicit legacy warning remains authoritative for named sheets.
        if labelled and health.get('maps_stale'):
            status, reason = 'older', 'Map labels need refreshing after a canon change.'
        rows.append({'file': plate['file'], 'title': plate['title'],
                     'status': status, 'reason': reason, 'saved_at': source.get('saved_at'),
                     'revision': (source.get('facts') or {}).get('revision')})
    summary = _json(world_dir, 'world_summary.json')
    # By stem: a record may name a sheet .png that is now drawn as .webp.
    present = {sheet_stem(row['file']) for row in rows}
    for row in summary.get('atlas_plates') or []:
        is_named = str(row.get('variant') or 'named') != 'unlabelled'
        filename = os.path.basename(str(row.get('path') or '')) or _sheet_file(world_dir, row.get('file'))
        if is_named == labelled and sheet_stem(filename) not in present:
            rows.append({'file': filename, 'title': row.get('title') or row.get('file'),
                         'status': 'not_drawn', 'reason': 'The recorded sheet file is missing; redraw it from saved inputs.'})
            present.add(sheet_stem(filename))
    render = summary.get('atlas_render') or {}
    for row in render.get('deferred') or []:
        output = row.get('label_output') or (render.get('selection') or {}).get('label_output') or 'both'
        if output == ('unlabelled' if labelled else 'named'):
            continue
        filename = _sheet_file(world_dir, str(row.get('file') or '') + ('' if labelled else '-unlabelled'))
        if sheet_stem(filename) in present:
            continue
        rows.append({'file': filename,
                     'title': row.get('title') or row.get('file'), 'status': 'not_drawn',
                     'reason': row.get('deferred_reason') or row.get('reason') or 'This requested sheet has not been drawn.'})
        present.add(sheet_stem(filename))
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
