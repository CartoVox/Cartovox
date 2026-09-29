"""Read-only author-name reconciliation evidence; never rewrite names or prose."""
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

LIMIT = 8 * 1024 * 1024
ID = re.compile(r'[Cst][1-9][0-9]*')


def name(value):
    return value if isinstance(value, str) and value.strip() and len(value) <= 200 else None


def folded(value): return ' '.join(unicodedata.normalize('NFC', value).split()).casefold()


def capture(directory):
    result = dict(version=1, cities={}, generated={}, choices={}, renames={}, warnings=[])
    def read(filename, optional=False):
        path = Path(directory)/filename
        if not path.exists():
            if not optional: result['warnings'].append(f'{filename}: no saved evidence.')
            return {}
        try:
            if path.is_symlink() or path.stat().st_size > LIMIT: raise ValueError()
            value = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(value, dict): raise ValueError()
            return value
        except (OSError, ValueError, RecursionError):
            result['warnings'].append(f'{filename}: unavailable or malformed.'); return {}
    def names(value):
        if not isinstance(value, dict): return {}
        return {key: val for key, val in value.items() if ID.fullmatch(key) and name(val)}
    summary = read('world_summary.json')
    result['cities'] = names((summary.get('names') or {}).get('cities')) if isinstance(summary.get('names', {}), dict) else {}
    registry = read('name_registry.json').get('records') or []
    records = defaultdict(list)
    if isinstance(registry, list):
        for record in registry:
            if not isinstance(record, dict):
                result['warnings'].append('name_registry.json: malformed generated-name record.'); continue
            if isinstance(record, dict) and record.get('type') == 'cities' and isinstance(record.get('feature_id'), str):
                records[record['feature_id']].append(record.get('generated'))
    else: result['warnings'].append('Name registry records are malformed.')
    result['generated'] = {key: values[0] for key, values in records.items() if ID.fullmatch(key) and len(values) == 1 and name(values[0])}
    choices = read('name_choices.json', optional=True).get('entities') or {}
    if isinstance(choices, dict):
        for key, value in choices.items():
            if key.startswith('cities:') and ID.fullmatch(key[7:]):
                selected = name(value.get('selected')) if isinstance(value, dict) else None
                result['choices'][key[7:]] = dict(selected=selected, locked=isinstance(value, dict) and value.get('locked') is True)
                if not selected: result['warnings'].append('A city name choice has no usable authored value.')
    else: result['warnings'].append('Name choices are malformed.')
    overrides = read('lore_overrides.json', optional=True).get('renames') or {}
    if isinstance(overrides, dict):
        cities = overrides.get('cities') or {}
        if isinstance(cities, dict):
            result['renames'] = {key: name(value) for key, value in cities.items()}
            if any(value is None for value in result['renames'].values()): result['warnings'].append('A city rename override has no usable authored value.')
        else: result['warnings'].append('City rename overrides are malformed.')
    else: result['warnings'].append('Rename overrides are malformed.')
    from .name_baseline import inspect
    baseline = inspect(directory)
    result['generation_baseline'] = {key: baseline[key] for key in ('status', 'message', 'files') if key in baseline}
    if baseline['status'] == 'verified':
        result['generated'] = names(baseline['generated_names'].get('cities'))
        result['lore_names'] = names(baseline['lore_names'].get('cities'))
    elif baseline['status'] == 'invalid':
        result['generated'] = {}
        result['warnings'].append(baseline['message'])
    from .rebuild_name_apply import capture as application_evidence
    result['application'] = application_evidence(directory)
    result['warnings'] = sorted(set(result['warnings']))
    return result


def decorate(report):
    evidence = report.get('name_evidence') or {}
    source_names = defaultdict(list)
    for row in report['rows']:
        if row['kind'] == 'author_name' and row.get('category') == 'settlement': source_names[row['feature_id']].append(row)
    cities = evidence.get('cities', {})
    by_name = defaultdict(list)
    for key, value in cities.items(): by_name[folded(value)].append(key)
    for row in report['rows']:
        if row['kind'] != 'author_name': continue
        preview = dict(author_name=row.get('author_name'), effects=[], issues=[], coupled_sources=[], available=evidence.get('version') == 1)
        baseline = evidence.get('generation_baseline') or {}
        preview['baseline_status'] = baseline.get('status', 'missing')
        preview['baseline_message'] = baseline.get('message', 'This older review has no generation baseline; recorded fallback labels remain unverified.')
        row['name_review'] = preview
        def issue(code, message): preview['issues'].append(dict(code=code, message=message))
        if not preview['available']:
            issue('older_report', 'Name-transfer evidence is unavailable for this older report. Build a new comparison draft.'); continue
        if row.get('category') != 'settlement':
            issue('unsupported', 'Only exact saved settlement IDs have name-transfer evidence. Resolve name-based keys and other entity types separately.'); continue
        author = name(row.get('author_name')); original = row['feature_id']; target = row.get('target_feature_id')
        if not author:
            issue('missing_name', 'This record has no usable authored name (nonempty text up to 200 characters). Review its saved value.'); continue
        siblings = source_names[original]
        preview['coupled_sources'] = [r['location'] for r in siblings if r['location'] != row['location']]
        if len({r.get('author_name') for r in siblings}) > 1:
            issue('source_disagreement', 'The saved name choice and rename override disagree. Resolve the authored name before transferring either record.')
        if not target:
            issue('identity_required', 'Confirm the intended settlement identity before reviewing a name destination.'); continue
        preview.update(destination_feature_id=target, destination_name=cities.get(target), generated_fallback=evidence.get('generated', {}).get(original))
        if evidence.get('warnings'):
            issue('incomplete_evidence', 'Some copied naming files are missing or unreadable. Check the evidence coverage before proceeding.')
        if target not in cities:
            issue('missing_destination', 'The confirmed destination has no saved map name. Rebuild its naming evidence.'); continue
        preview['lore_input_name'] = evidence.get('lore_names', {}).get(original)
        if row.get('name_resolution') == 'release':
            preview['released_author_name'] = author
            author = evidence.get('generated', {}).get(original)
            if not author:
                issue('missing_fallback', 'No verified generated fallback is available for this owner.'); continue
            preview['generated_fallback'] = author
            preview['notice'] = 'Archive the copied authored records and restore the generated fallback. This does not confirm an identity or change the original world.'
        changed = {target: author}
        if original != target:
            fallback = preview['generated_fallback']
            if original not in cities:
                issue('missing_original', 'The old saved ID has no rebuilt map-name entry. Review how the copied name should be released.')
            elif not fallback:
                issue('missing_fallback', 'No unique generated name is recorded for the old saved ID. Do not invent its replacement.')
            else: changed[original] = fallback
            if target in evidence.get('choices', {}) or target in evidence.get('renames', {}):
                locked = evidence.get('choices', {}).get(target, {}).get('locked')
                issue('occupied_destination', 'The destination already has '+('a locked authored name' if locked else 'an authored name')+'. Review both owners before replacing it.')
        for key, value in changed.items():
            old = cities.get(key)
            if old is None or old == value: continue
            preview['effects'].append(dict(feature_id=key, before=old, after=value, role='release_old_id' if row.get('name_resolution') == 'release' else 'destination' if key == target else 'release_old_id'))
            duplicates = [k for k in by_name[folded(value)][:22] if k != key and folded(changed.get(k, cities[k])) == folded(value)]
            duplicates += [k for k, proposed in changed.items() if k != key and folded(cities.get(k, '')) != folded(value) and folded(proposed) == folded(value)]
            if duplicates: issue('duplicate_name', f'The proposed name for {key} is also used by '+', '.join(sorted(set(duplicates))[:20])+'. Text references would be ambiguous.')
            if len(by_name[folded(old)]) > 1:
                issue('ambiguous_old_text', f'Multiple rebuilt settlements currently share the name at {key}. A global text replacement cannot reliably identify the intended place.')
            if old in evidence.get('renames', {}):
                issue('name_based_override', f'A name-based rename override also addresses {old}. Review its ownership before changing this label.')
        if row.get('name_resolution') == 'release': continue
        if not preview['effects']: preview['notice'] = 'The saved map label already matches this proposal. Lore, exports and override ownership still need review.'
        else: preview['notice'] = 'These are proposed label changes only. Generated lore, author overrides, text/vector exports, name registry, city plans and rendered map labels must be reconciled together before transfer.'
    return report
