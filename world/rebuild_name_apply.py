"""Checked settlement-name transfers inside a disposable acceptance copy."""
import copy
from pathlib import Path
from .manifest import atomic_write_json, read_json, json_safe
from .rebuild_name_review import ID, folded
from .name_reconciliation import FILE
from .ui_text import Text
from .windows_safe import remove_tree


def capture(directory):
    from .name_baseline import inspect
    from .rebuild_drafts import signature
    baseline = inspect(directory)
    if baseline['status'] != 'verified': return {}
    if (Path(directory)/FILE).exists():
        return {'error': 'Build a new comparison to capture a fresh generation before transferring more names.'}
    # Display buckets can share words with city names. Such replacements cannot
    # distinguish the city from a realm, culture, river or other named feature.
    reserved = []
    for names in (baseline['generated_names'], baseline['lore_names']):
        for bucket, values in names.items():
            if bucket in {'cities', 'etymology', 'tongues', 'language_intent', 'languages'}: continue
            values = values.values() if isinstance(values, dict) else [values]
            reserved.extend(value for value in values if isinstance(value, str))
    summary = read_json(str(Path(directory)/'world_summary.json'), {}) or {}
    for bucket, values in (summary.get('names') or {}).items():
        if bucket in {'cities', 'etymology', 'tongues', 'language_intent', 'languages'}: continue
        values = values.values() if isinstance(values, dict) else [values]
        reserved.extend(value for value in values if isinstance(value, str))
    return {'version': 1, 'signature': signature(directory), 'reserved_names': sorted(set(reserved))}


def decorate(report, selections):
    evidence = report.get('name_evidence') or {}; application = evidence.get('application') or {}
    groups = {}
    for row in report['rows']:
        if row['kind'] == 'author_name' and row.get('category') == 'settlement':
            groups.setdefault(row['feature_id'], []).append(row)
    from .rebuild_name_groups import decorate as decorate_groups
    decorate_groups(groups, evidence)
    reserved = {folded(value) for value in application.get('reserved_names', [])}
    selected_groups = {}
    for original, rows in groups.items():
        for row in rows:
            preview = row['name_review']; target = row.get('target_feature_id')
            hint = ''
            if row['status'] not in ('retarget', 'release_name'): hint = 'Confirm a different settlement ID to transfer this name.'
            elif application.get('version') != 1: hint = application.get('error') or 'Build a new comparison draft with verified naming inputs to enable transfers.'
            elif preview['issues']: hint = 'Resolve the name conflicts shown in the preview before transferring this name.'
            elif not all(evidence.get('lore_names', {}).get(key) for key in (original, target)):
                hint = 'The generation baseline has no lore-input name for both settlements.'
            group = preview.get('group') or {}
            participants = set(group.get('source_ids', [original])) | {target}
            participants.update(move['destination_id'] for move in group.get('moves', []) if move['destination_id'])
            labels = [effect[key] for effect in preview['effects'] for key in ('before', 'after')]
            labels += [evidence.get(bucket, {}).get(key, '') for bucket in ('lore_names', 'generated') for key in participants]
            label_set = {folded(label) for label in labels if label}
            if any(folded(value) in label_set for bucket in ('cities', 'lore_names', 'generated')
                   for key, value in evidence.get(bucket, {}).items() if key not in participants):
                hint = 'A changed label is also used by another settlement in the naming baseline. Resolve this ambiguous prose before transferring it.'
            if any(len(values) != len(set(values)) for values in (
                    [folded(value) for key, value in evidence.get(bucket, {}).items() if key in participants]
                    for bucket in ('cities', 'lore_names', 'generated'))):
                hint = 'Related settlements share a name in the generation baseline. Resolve this ambiguous prose before moving them together.'
            if any(ID.fullmatch(label) or folded(label) in reserved for label in labels if label):
                hint = 'A changed label is also another named feature or a saved feature ID. Its text cannot be transferred unambiguously.'
            if (original in evidence.get('choices', {}) and evidence['choices'][original].get('selected') != row.get('author_name')
                    or original in evidence.get('renames', {}) and evidence['renames'][original] != row.get('author_name')):
                hint = 'The copied name records disagree with the original authored name. Build a new comparison after resolving the names.'
            if (row['location'].startswith('name_choices.json#') and original not in evidence.get('choices', {})
                    or row['location'].startswith('lore_overrides.json#') and original not in evidence.get('renames', {})):
                hint = 'A related authored name record is missing from the copied world. Build a fresh comparison.'
            row['selectable'] = not hint
            row['application_hint'] = hint
            row['selected'] = selections.get(row['location']) == ('@release' if row.get('name_resolution') == 'release' else target) and bool(target)
            preview['transfer_available'] = not hint
            if row['selected']: selected_groups[original] = rows
    for original, group_rows in groups.items():
        component = group_rows[0]['name_review'].get('group') or {}
        related = [row for key in component.get('source_ids', [original]) for row in groups[key]]
        if any(row['application_hint'] for row in related):
            for row in related:
                row['selectable'] = False
                row['name_review']['transfer_available'] = False
                if not row['application_hint']: row['application_hint'] = 'Resolve the related saved name record before transferring this name.'
        if any(row['selected'] for row in related) and not all(row['selected'] for row in related):
            for row in related: row['application_hint'] = 'Select or remove every related name move together.'
    final = dict(evidence.get('cities') or {})
    for group_rows in selected_groups.values():
        for effect in group_rows[0]['name_review']['effects']: final[effect['feature_id']] = effect['after']
    by_name = {}
    for key, value in final.items(): by_name.setdefault(folded(value), []).append(key)
    for group_rows in selected_groups.values():
        if any(len(by_name[folded(e['after'])]) > 1 for e in group_rows[0]['name_review']['effects']):
            for row in group_rows: row['application_hint'] = 'Selected names would create duplicate labels. Remove the conflicting transfer before saving.'
    report['name_transfer_count'] = len(selected_groups)
    report['name_release_count'] = sum(rows[0].get('name_resolution') == 'release' for rows in selected_groups.values())
    return report


def rows(report):
    return [row for row in report['rows'] if row['kind'] == 'author_name' and row.get('selected')]


def validate(directory, report):
    if not rows(report): return
    from .rebuild_drafts import signature
    application = report.get('name_evidence', {}).get('application') or {}
    if application.get('version') != 1 or signature(directory) != application.get('signature'):
        raise RuntimeError('The copied world changed since name comparison. Remove the name selections or build a fresh draft.')
    if any(row.get('application_hint') or not row.get('selectable') for row in rows(report)):
        raise RuntimeError('Selected author names have unresolved conflicts. Review the transfers before saving.')


def apply(directory, state):
    from .rebuild_identity import project, inventory, binding, FILE as identity_file
    from .name_baseline import inspect
    from .naming import apply_name_choices, write_name_registry
    from .lore_override import (_rewrite_derived_exports, _rewrite_value,
                                _replace_text, _rewrite_references, reapply_to_world)
    directory = Path(directory); report = project(state)['reference_impact']
    selected = rows(report)
    if not selected: return
    evidence = report['name_evidence']; baseline = inspect(directory)
    if baseline['status'] != 'verified': raise RuntimeError('Name transfer requires its verified generation baseline')
    originals = inventory(directory)
    choices = read_json(str(directory/'name_choices.json'), {}) or {}
    overrides = read_json(str(directory/'lore_overrides.json'), {}) or {}
    entities = choices.setdefault('entities', {}); renames = overrides.setdefault('renames', {}).setdefault('cities', {})
    restored = {}; changes = {}; transfers = []; removed = {}; released = []
    # Vacate every reviewed source before assigning any destination.
    for original in dict.fromkeys(row['feature_id'] for row in selected):
        removed[original] = (entities.pop('cities:'+original, None), renames.pop(original, None))
    for original in dict.fromkeys(row['feature_id'] for row in selected):
        row = next(row for row in selected if row['feature_id'] == original)
        target = row['target_feature_id']; author = row['author_name']
        if row.get('name_resolution') == 'release':
            choice, previous = removed[original]
            if choice is not None and (not isinstance(choice, dict) or choice.get('selected') != author): raise RuntimeError('The copied authored name changed')
            if previous is not None and previous != author: raise RuntimeError('The copied rename override changed')
            if choice is None and previous is None: raise RuntimeError('The copied authored name is missing')
            released.append(dict(feature_id=original, name=author, choice=choice, rename=previous,
                                 generated_fallback=evidence['generated'][original]))
            restored[original] = evidence['generated'][original]
            changes.update({effect['feature_id']: effect['after'] for effect in row['name_review']['effects']})
            continue
        if target in renames or 'cities:'+target in entities: raise RuntimeError('The destination already owns an authored name')
        choice, previous = removed[original]
        if choice is not None:
            if not isinstance(choice, dict) or choice.get('selected') != author: raise RuntimeError('The copied authored name changed')
            entities['cities:'+target] = choice
        if previous is not None and previous != author: raise RuntimeError('The copied rename override changed')
        if choice is None and previous is None: raise RuntimeError('The copied authored name is missing')
        renames[target] = author
        restored[original] = evidence['generated'][original]
        changes.update({effect['feature_id']: effect['after'] for effect in row['name_review']['effects']})
        transfers.append({'from': original, 'to': target, 'name': author, 'entity_id': row['entity_id']})
    record = {'version': 1, 'baseline_files': baseline['files'], 'restored_cities': restored,
              'draft_id': state['id'], 'transfers': transfers, 'released_names': released}
    import json
    from .name_reconciliation import LIMIT
    if len(json.dumps(json_safe(record), indent=2, ensure_ascii=False, default=str, allow_nan=False).encode('utf-8')) + 1 > LIMIT:
        raise RuntimeError('The name reconciliation archive is too large. Review fewer names in this copy.')
    atomic_write_json(str(directory/FILE), record)
    atomic_write_json(str(directory/'name_choices.json'), choices)
    atomic_write_json(str(directory/'lore_overrides.json'), overrides)
    summary = read_json(str(directory/'world_summary.json'))
    subs = {evidence['cities'][key]: label for key, label in changes.items() if evidence['cities'][key] != label}
    # Only generated summary content is relabelled here. Lore is rebuilt from its
    # baseline plus author overlays, keeping author-owned notes out of this pass.
    updated = _rewrite_value({key: value for key, value in summary.items() if key not in {'names', 'lore', 'name_registry'}}, subs)
    updated.update({key: summary[key] for key in ('names', 'lore', 'name_registry') if key in summary})
    if 'lore' in updated:
        updated['lore'] = copy.deepcopy(updated['lore'])
        _rewrite_references(updated['lore'], subs)
    updated['names'] = apply_name_choices(summary['names'], {'entities': {'cities:'+key: {'selected': value} for key, value in changes.items()}})
    atomic_write_json(str(directory/'world_summary.json'), updated)
    _rewrite_derived_exports(str(directory), subs)
    reapply_to_world(str(directory), strict=True, refresh_city_plans=True)
    summary = read_json(str(directory/'world_summary.json'))
    summary['name_registry'] = write_name_registry(str(directory), baseline['generated_names'], state['seed'], canonical_names=summary['names'])
    atomic_write_json(str(directory/'world_summary.json'), summary)
    # Rebind the already-validated ledger to labels only. Any geometry, endpoint,
    # tier or other evidence change aborts the whole disposable publication.
    current = inventory(directory); ledger = read_json(str(directory/identity_file))
    if current.keys() != originals.keys(): raise RuntimeError('Name transfer changed the entity inventory')
    for key, item in originals.items():
        expected = copy.deepcopy(item['subject'])
        if item['category'] == 'settlement': expected['name'] = changes.get(expected['id'], expected['name'])
        else: expected['name'] = _replace_text(expected['name'], subs)
        if current[key]['subject'] != expected or ledger['records'][key]['binding'] != item['binding']:
            raise RuntimeError('Name transfer changed more than reviewed entity labels')
        ledger['records'][key]['binding'] = binding(expected)
    atomic_write_json(str(directory/identity_file), ledger)
    manifest = read_json(str(directory/'world.json'))
    reason = Text('Reviewed settlement names were transferred. Lore and text/vector exports are current; refresh rendered map labels.')
    # The sidecar says the reason in the reader's language (world/ui_text.py).
    manifest.setdefault('health', {}).update(maps_stale=True, reason=reason,
                                             i18n={'reason': reason.message()})
    atomic_write_json(str(directory/'world.json'), manifest)


STAGE = 'name-application'


def cleanup(folder):
    import shutil
    path = Path(folder)/STAGE
    if path.is_symlink(): raise RuntimeError('Invalid name-transfer staging directory')
    if path.exists(): remove_tree(path)


def prepare(folder, state):
    import shutil
    from .rebuild_identity import project
    from .rebuild_drafts import signature
    folder = Path(folder); source = folder/'world'
    report = project(state)['reference_impact']
    validate(source, report)
    from .rebuild_canon import validate as validate_canon
    validate_canon(source, report)
    evidence = report["name_evidence"]["application"] if rows(report) else report["canon_evidence"]
    cleanup(folder)
    size = sum(path.stat().st_size for path in source.rglob('*') if path.is_file())
    if shutil.disk_usage(folder).free < size * 1.1 + 64 * 1024 * 1024:
        raise RuntimeError('Name transfer needs space for one temporary world copy and rebuilt exports. Free disk space or remove the name selections.')
    staging = folder/STAGE; staging.mkdir()
    try:
        shutil.copytree(source, staging/'world', copy_function=shutil.copy2,
                        ignore=shutil.ignore_patterns('.stage-cache', '.render-cache'))
        if signature(source) != evidence['signature']:
            raise RuntimeError('The copied world changed while preparing name transfer. Build a fresh draft.')
        return staging
    except Exception:
        cleanup(folder)
        raise
