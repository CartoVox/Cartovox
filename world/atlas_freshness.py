"""Saved-sheet provenance and coherent atlas editions.

Fingerprints describe saved inputs, not revision timestamps or display caches.
File hashes are memoized by filesystem identity; the records themselves are
portable across backups, copies and a restored previous world.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache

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


@lru_cache(maxsize=16)
def _regional_lettering(world_dir, stamps):
    from .atlas_regions import _renames, letters_region
    from .own_regions import load

    natural = _json(world_dir, 'physiography.json').get('regions') or []
    renamed = _renames(world_dir) if natural else {}
    names = {f"lands:{row['id']}": renamed.get(row['id'], row['name'])
             for row in natural if letters_region(row)}
    try:
        own = load(world_dir)
    except (OSError, ValueError):
        own = {}
    regions = own.get('regions') or []
    names.update({f"own_regions:{row['id']}": row['name'] for row in regions})
    geometry = _hash(([(row['id'], row['parts'], row.get('plate')) for row in regions],
                      own.get('natural') or [])) if regions or own.get('natural') else None
    return names, geometry


def _lettering(world_dir, summary):
    from .atlas_label_edits import normalise

    names = summary.get('names') or {}
    refs = {'world': names.get('world')}
    for bucket in ('cities', 'realms', 'continents', 'ranges', 'powers', 'built',
                   'deserts', 'rivers', 'rivers_far'):
        refs.update({f'{bucket}:{key}': text for key, text in (names.get(bucket) or {}).items()})
    # These names are read from the positioned sites by the renderer.
    for bucket, initial in (('ocean', 'O'), ('water', 'W'), ('lake', 'K')):
        refs.update({f'{bucket}s:{initial}{index}': row.get('name')
                     for index, row in enumerate(names.get(f'{bucket}_sites') or [], 1)})
    refs.update({f"built:{row['id']}": (names.get('built') or {}).get(row['id']) or row.get('name')
                 for row in names.get('built_sites') or [] if row.get('id')})
    regional, geometry = _regional_lettering(
        os.path.realpath(world_dir),
        tuple(stat_stamp(os.path.join(world_dir, file))
              for file in ('physiography.json', 'name_registry.json', 'own_regions.json')))
    refs.update(regional)
    raw_edits = _json(world_dir, 'atlas_label_edits.json')
    global_labels = _hash({'names': names, 'label_edits': raw_edits} if raw_edits else names)
    regional_labels = _hash((regional, geometry)) if regional or geometry else None
    return {
        'digest': global_labels, 'names': refs, 'edits': normalise(raw_edits),
        'region_geometry': geometry, 'regional_digest': regional_labels,
        # The palette supplies the atlas-wide cartouche inks and lettering.
        'title_style': _json(world_dir, 'world_config.json').get('palette', 'atlas'),
    }


def _plate_labels(lettering, file, refs, title_ref):
    from .atlas_label_edits import plate_stem

    names = lettering['names']
    edits = lettering['edits']
    return _hash({
        'world': names.get('world'),
        'names': {key: names.get(key) for key in refs},
        'title': (title_ref, names.get(title_ref)),
        'title_style': lettering['title_style'],
        'categories': edits['categories'],
        'edits': edits['plates'].get(plate_stem(file)),
        'region_geometry': lettering['region_geometry'],
    })


def _sources(world_dir, lettering):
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
    current = {'ground': ground, 'labels': lettering['digest']}
    if lettering['regional_digest'] is not None:
        current['regional_labels'] = lettering['regional_digest']
    return current


def sources(world_dir):
    return _sources(world_dir, _lettering(world_dir, _json(world_dir, 'world_summary.json')))


def _labels_current(source, lettering, filename):
    refs = source.get('name_refs')
    if isinstance(refs, list):
        return source.get('labels') == _plate_labels(lettering, filename, refs, source.get('title_ref'))
    return source.get('labels') == lettering['digest']


def label_refresh_plates(world_dir):
    """The stems of drawn named plates whose lettering inputs have changed."""
    summary = _json(world_dir, 'world_summary.json')
    lettering = _lettering(world_dir, summary)
    saved = _json(world_dir, PROVENANCE_FILE).get('plates') or {}
    stale = (_json(world_dir, 'world.json').get('health') or {}).get('maps_stale')
    result = []
    for row in summary.get('atlas_plates') or []:
        if row.get('variant') == 'unlabelled' or row.get('label_mode') == 'none':
            continue
        stem = str(row.get('file') or '')
        if not stem:
            continue
        path = find_sheet(os.path.join(world_dir, 'plates', stem))
        if not path:
            continue
        filename = os.path.basename(path)
        proof = saved.get(filename) or {}
        if ('name_refs' not in proof and stale) or not _labels_current(proof, lettering, filename):
            result.append(stem)
    return tuple(dict.fromkeys(result))


def label_refresh_finished(world_dir, *, expected=None, no_matching_names=False):
    from .document_lock import document_lock
    from .manifest import update_manifest
    from .ui_text import Text

    reason = (Text('The changed names did not appear on any drawn atlas plate.')
              if no_matching_names else Text('Atlas labels match the current canon.'))
    with document_lock(world_dir, timeout=None):
        if expected is not None and sources(world_dir) != expected:
            return False
        health = _json(world_dir, 'world.json').get('health') or {}
        update_manifest(world_dir, {'health': {
            **health, 'maps_stale': False, 'reason': reason, 'i18n': {'reason': reason.message()},
            'atlas_label_notice': reason.message() if no_matching_names else None,
        }})
        return True


def pending_label_refresh():
    import time
    from .ui_text import Text

    reason = Text("Canon names changed; textual exports are current and raster map labels can be refreshed when ready.")
    return {'maps_stale': True, 'reason': reason, 'i18n': {'reason': reason.message()},
            'atlas_label_notice': None, 'labels_changed': time.time()}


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
    lettering = _lettering(world_dir, _json(world_dir, 'world_summary.json'))
    current = _sources(world_dir, lettering)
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
        filename = os.path.basename(relative)
        proof = rows[filename] = {
            **current, 'image': digest, 'facts': facts,
            'title': record.get('title'), 'region': record.get('region'),
            'saved_at': datetime.now(timezone.utc).isoformat(),
        }
        audit = record.get('label_audit') or {}
        refs = audit.get('name_refs')
        if isinstance(refs, list):
            title_ref = record.get('title_ref') or audit.get('title_ref')
            proof.update(name_refs=refs, title_ref=title_ref,
                         labels=_plate_labels(lettering, filename, refs, title_ref))
        # The author's edits to this plate (world/atlas_plate_edits.py) it
        # was drawn with; a plate never edited has none.
        edits = plate_digest(plate_edits, filename)
        if edits:
            proof['plate_edits'] = edits
    atomic_write_json(os.path.join(world_dir, PROVENANCE_FILE), {'version': 1, 'plates': rows})
    return True


def _sheet_file(world_dir, stem):
    """The file name a plate is kept under: as found on disk, else as it would be drawn."""
    found = find_sheet(os.path.join(world_dir, 'plates', str(stem or '')))
    return os.path.basename(found) if found else sheet_name(str(stem or ''))


def freshness(world_dir, plates, *, labelled=True):
    from .atlas_plate_edits import load as load_plate_edits, plate_digest
    saved = _json(world_dir, PROVENANCE_FILE).get('plates') or {}
    summary = _json(world_dir, 'world_summary.json')
    lettering = _lettering(world_dir, summary)
    current = _sources(world_dir, lettering)
    plate_edits = load_plate_edits(world_dir)
    health = _json(world_dir, 'world.json').get('health') or {}
    rows = []
    for plate in plates:
        source = saved.get(plate['file']) or {}
        if not source or source.get('image') != file_hash(plate['path']):
            status, reason = 'unknown', 'This sheet has no verified saved-input record.'
        elif source.get('ground') != current['ground']:
            status, reason = 'older', 'The saved ground or drawing inputs have changed.'
        elif labelled and not _labels_current(source, lettering, plate['file']):
            status, reason = 'older', 'The saved names have changed since this sheet was drawn.'
        elif source.get('plate_edits') != plate_digest(plate_edits, plate['file']):
            status, reason = 'older', 'Your plate edits are not drawn on this sheet yet.'
        else:
            status, reason = 'current', 'Matches the saved drawing inputs.'
        # Older records without a placed-label ledger use the world warning.
        if labelled and 'name_refs' not in source and health.get('maps_stale'):
            status, reason = 'older', 'Map labels need refreshing after a canon change.'
        rows.append({'file': plate['file'], 'title': plate['title'],
                     'status': status, 'reason': reason, 'saved_at': source.get('saved_at'),
                     'revision': (source.get('facts') or {}).get('revision')})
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
