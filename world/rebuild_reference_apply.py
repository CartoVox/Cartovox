"""Reviewed campaign/regional ID changes, committed with an isolated rebuilt world."""
import base64
import copy
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from .manifest import atomic_write_json, read_json
from .windows_safe import replace_file

FIELDS = {'campaigns.json': ('campaigns', 'revealed_feature_ids'),
          'regional_projects.json': ('projects', 'inherited_feature_ids')}
JOURNAL = 'reference-application.json'
LIMIT = 8 * 1024 * 1024


def digest(raw): return hashlib.sha256(raw).hexdigest()


def file_bytes(path):
    if path.is_symlink() or path.stat().st_size > LIMIT:
        raise RuntimeError('Reference file is unavailable or too large. Build a fresh draft.')
    return path.read_bytes()


def capture_targets(directory):
    result = {'version': 1, 'files': {}}
    for name, (collection, field) in FIELDS.items():
        path = Path(directory)/name
        if not path.exists(): continue
        try:
            raw = file_bytes(path); data = json.loads(raw)
            items = data.get(collection, [])
            if not isinstance(items, list): raise ValueError()
            lists = {}
            for index, item in enumerate(items):
                values = item.get(field, [])
                if not isinstance(values, list) or any(not isinstance(v, str) for v in values): raise ValueError()
                lists[f'{name}#/{collection}/{index}/{field}'] = values
            result['files'][name] = {'sha256': digest(raw), 'lists': lists}
        except (OSError, ValueError, AttributeError, RuntimeError):
            result['files'][name] = {'error': 'This copied reference file cannot be checked. Build a fresh draft.'}
    return result


def decorate(report, selections, applied=False):
    targets = report.get('targets') or {}
    files = targets.get('files', {}) if targets.get('version') == 1 else {}
    groups = {}
    for row in report['rows']:
        row['selectable'] = False; row['selected'] = False
        row['application_hint'] = ''
        if row['kind'] not in ('campaign', 'region') or row['status'] != 'retarget': continue
        group, _, index = row['location'].rpartition('/')
        meta = files.get(group.split('#')[0], {})
        values = meta.get('lists', {}).get(group)
        if not values or not index.isdigit() or int(index) >= len(values) or values[int(index)] != row['feature_id']:
            row['application_hint'] = meta.get('error') or 'Build a new comparison draft to enable checked reference changes.'
            continue
        row['selectable'] = True
        row['selected'] = selections.get(row['location']) == row['target_feature_id']
        if row['selected']:
            entry = groups.setdefault(group, {'values': list(values), 'rows': []})
            entry['values'][int(index)] = row['target_feature_id']; entry['rows'].append(row)
    for entry in groups.values():
        if len(set(entry['values'])) != len(entry['values']):
            for row in entry['rows']:
                row['application_hint'] = 'Two entries would point to the same feature. Review the other entry and select its intended change, or remove this selection. Saving is blocked until this list has unique destinations.'
    from .rebuild_name_apply import decorate as decorate_names
    decorate_names(report, selections)
    from .rebuild_canon import decorate as decorate_canon
    decorate_canon(report, selections)
    selected = [r for r in report['rows'] if r['selected']]
    report['selection_count'] = len(selected)
    report['blocked_count'] = sum(bool(r['application_hint']) for r in selected)
    report['application_available'] = targets.get('version') == 1
    report['applied_count'] = len(selected) if applied else 0
    if applied:
        for row in selected:
            if row['kind'] == 'author_name':
                explanation = ('Archived the released authored records and refreshed lore and text/vector exports in the saved copy. Rendered map labels need refresh.' if row.get('name_resolution') == 'release' else 'Transferred the coupled authored name records and refreshed lore and text/vector exports in the saved copy. Rendered map labels need refresh.')
            elif row['kind'] == 'canon':
                singular = (row.get('canon_review') or {}).get('singular', 'realm')
                explanation = (f'Applied the reviewed {singular} canon fields and rebuilt lore in the saved copy. '
                               f'Generated and measured {singular} anchors stayed with their entities.')
            else:
                explanation = 'Updated this reference to the confirmed destination in the saved rebuilt copy. The original world was not changed.'
            row.update(status='applied', selectable=False, explanation=explanation)
    return report


def validate_files(target, report):
    from .rebuild_name_apply import validate as validate_names
    validate_names(target, report)
    from .rebuild_canon import validate as validate_canon
    validate_canon(target, report)
    selected = [r for r in report['rows'] if r.get('selected') and r['kind'] not in ('author_name','canon')]
    for name in {r['location'].split('#')[0] for r in selected}:
        if name not in FIELDS: raise ValueError('Unsupported reference file')
        if digest(file_bytes(Path(target)/name)) != report['targets']['files'][name]['sha256']:
            raise RuntimeError('The copied reference file changed since comparison. Remove its selections or build a fresh draft.')
    return selected


def choose(folder, state, payload):
    from .rebuild_identity import project, review_state
    version = payload.get('review_version'); location = payload.get('location'); selected = payload.get('selected')
    if 'canon_target' in payload:
        from .rebuild_canon import choose as choose_canon
        return choose_canon(folder,state,payload)
    if 'name_resolution' in payload:
        from .rebuild_name_owner import choose as choose_owner
        return choose_owner(folder, state, payload)
    if type(version) is not int or version < 0 or type(selected) is not bool or not isinstance(location, str):
        raise ValueError('Choose a reference and whether to include its change, with a valid review version')
    report = (project(state) or {}).get('reference_impact')
    row = next((r for r in (report or {}).get('rows', []) if r['location'] == location), None)
    if row and row.get('canon_review'): raise ValueError('Use the explicit realm canon destination review')
    if not row or selected and not row.get('selectable'): raise ValueError('Choose an eligible reference or non-conflicting settlement name with a different confirmed ID')
    choices = dict(state.get('reference_selections') or {})
    related = [row]
    if row['kind'] == 'author_name':
        locations = (row.get('name_review', {}).get('group') or {}).get('locations')
        related = [r for r in report['rows'] if r['kind'] == 'author_name' and r.get('category') == 'settlement'
                   and (r['location'] in locations if locations else r['feature_id'] == row['feature_id'])]
    desired = {r['location']: ('@release' if r.get('name_resolution') == 'release' else r.get('target_feature_id')) if selected else None for r in related}
    review = copy.deepcopy(review_state(state))
    if all(choices.get(key) == value for key, value in desired.items()): return
    if review['version'] != version: raise RuntimeError('The match review changed elsewhere. Refresh drafts before selecting references.')
    for key, value in desired.items():
        if selected: choices[key] = value
        else: choices.pop(key, None)
    proposed = copy.deepcopy(state); proposed['reference_selections'] = choices
    if selected: validate_files(Path(folder)/'world', project(proposed)['reference_impact'])
    review['version'] += 1
    state.update(reference_selections=choices, identity_review=review, cleared_reference_selections=0)


def write_bytes(path, raw):
    descriptor, temporary = tempfile.mkstemp(prefix='.reference-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        replace_file(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def restore(folder, state):
    folder = Path(folder); journal = folder/JOURNAL
    if not journal.exists(): return
    if journal.is_symlink() or journal.stat().st_size > 3*LIMIT: raise RuntimeError('Invalid reference recovery journal')
    value = read_json(str(journal))
    if not isinstance(value, dict) or value.get('draft_id') != state['id'] or not isinstance(value.get('files'), dict):
        raise RuntimeError('Invalid reference recovery journal')
    originals = {}
    for name, item in value['files'].items():
        if name not in FIELDS: raise RuntimeError('Invalid reference recovery file')
        raw = base64.b64decode(item['before'], validate=True)
        if digest(file_bytes(folder/'world'/name)) not in (digest(raw), item['after_sha256']):
            raise RuntimeError('A reference file changed during recovery. Keep this draft for manual recovery.')
        originals[name] = raw
    for name, raw in originals.items(): write_bytes(folder/'world'/name, raw)
    journal.unlink()


def apply(folder, state, *, names_prepared=False):
    from .rebuild_identity import project
    folder = Path(folder); report = (project(state) or {}).get('reference_impact')
    if not report or not state.get('reference_selections'): return
    if report['selection_count'] != len(state['reference_selections']):
        raise RuntimeError('A selected reference no longer has a confirmed destination. Review selections again.')
    if report['blocked_count']: raise RuntimeError('Selected references have duplicate destinations. Resolve the reference collisions before saving.')
    if names_prepared:
        reference_report = copy.deepcopy(report)
        reference_report['rows'] = [r for r in report['rows'] if r['kind'] not in ('author_name','canon')]
        rows = validate_files(folder/'world', reference_report)
    else:
        rows = validate_files(folder/'world', report)
    originals = {}; documents = {}
    for row in rows:
        name, pointer = row['location'].split('#', 1)
        collection, field = FIELDS[name]
        match = re.fullmatch(r'/' + collection + r'/(\d+)/' + field + r'/(\d+)', pointer)
        if not match: raise ValueError('Invalid selected reference location')
        if name not in documents:
            originals[name] = file_bytes(folder/'world'/name); documents[name] = json.loads(originals[name])
        documents[name][collection][int(match[1])][field][int(match[2])] = row['target_feature_id']
    outputs = {name: (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode('utf-8') for name, value in documents.items()}
    if any(len(raw) > LIMIT for raw in outputs.values()): raise RuntimeError('The updated reference file exceeds its size limit')
    atomic_write_json(str(folder/JOURNAL), {'draft_id': state['id'], 'files': {
        name: {'before': base64.b64encode(originals[name]).decode('ascii'), 'after_sha256': digest(raw)} for name, raw in outputs.items()}})
    for name, raw in outputs.items(): write_bytes(folder/'world'/name, raw)
