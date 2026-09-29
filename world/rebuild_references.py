"""Bounded, read-only reference impact evidence for isolated rebuild reviews."""
import copy
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

FILES = ('lore_overrides.json', 'name_choices.json', 'campaigns.json', 'regional_projects.json', 'world_lore.json')
MAX_ROWS = 5000


def capture(directory):
    from .manifest import read_json
    from . import scene_projects
    directory = Path(directory)
    manifest = read_json(str(directory/'world.json'), {}) or {}
    rows, warnings, omitted = [], [], 0

    def add(kind, owner, location, feature, category=None, **extra):
        nonlocal omitted
        if not isinstance(feature, str) or not feature or len(feature) > 200:
            omitted += 1; return
        if len(rows) >= MAX_ROWS: omitted += 1; return
        rows.append(dict(kind=kind, owner=str(owner)[:160], location=location, feature_id=feature,
                         category=category, **extra))

    def pointer(value): return str(value).replace('~', '~0').replace('/', '~1')

    for name in FILES:
        file = directory/name
        if not file.exists(): continue
        try:
            if file.is_symlink() or file.stat().st_size > 8*1024*1024: raise ValueError()
            data = json.loads(file.read_text(encoding='utf-8'))
            if not isinstance(data, dict): raise ValueError()
            if name == 'lore_overrides.json':
                renames = data.get('renames') or {}
                if not isinstance(renames, dict): raise ValueError()
                for bucket, values in renames.items():
                    if not isinstance(values, dict): continue
                    for key, value in values.items():
                        add('author_name', f'{bucket}: {value}', f'{name}#/renames/{pointer(bucket)}/{pointer(key)}', key,
                            'settlement' if bucket == 'cities' and re.fullmatch(r'[Cst][1-9][0-9]*', key) else 'unsupported',
                            author_name=value if isinstance(value, str) and len(value) <= 200 else None)
                for bucket in ('realms', 'cultures', 'religions', 'places_of_power'):
                    values = data.get(bucket) or {}
                    if not isinstance(values, dict): raise ValueError()
                    for key in values: add('canon', bucket, f'{name}#/{bucket}/{pointer(key)}', key, 'unsupported')
            elif name == 'name_choices.json':
                values = data.get('entities') or {}
                if not isinstance(values, dict): raise ValueError()
                for key, choice in values.items():
                    bucket, _, feature = key.partition(':')
                    add('author_name', key, f'{name}#/entities/{pointer(key)}', feature or key,
                        'settlement' if bucket == 'cities' and re.fullmatch(r'[Cst][1-9][0-9]*', feature) else 'unsupported',
                        author_name=choice.get('selected') if isinstance(choice, dict) and isinstance(choice.get('selected'), str) and len(choice['selected']) <= 200 else None)
            elif name in ('campaigns.json', 'regional_projects.json'):
                collection, field, kind = ('campaigns', 'revealed_feature_ids', 'campaign') if name == 'campaigns.json' else ('projects', 'inherited_feature_ids', 'region')
                items = data.get(collection) or []
                if not isinstance(items, list): raise ValueError()
                for i, item in enumerate(items):
                    if not isinstance(item, dict) or not isinstance(item.get(field, []), list): raise ValueError()
                    for j, feature in enumerate(item.get(field, [])):
                        add(kind, item.get('name') or item.get('title') or item.get('id') or kind,
                            f'{name}#/{collection}/{i}/{field}/{j}', feature)
            else:
                def walk(value, path='', depth=0):
                    if depth > 32: warnings.append('Deep lore references were not scanned.'); return
                    if isinstance(value, dict):
                        if 'feature_id' in value: add('lore', value.get('name') or 'Lore reference', name+'#'+path+'/feature_id', value['feature_id'])
                        for key, child in value.items():
                            if isinstance(child, (list, dict)): walk(child, path+'/'+pointer(key), depth+1)
                    elif isinstance(value, list):
                        for i, child in enumerate(value): walk(child, path+'/'+str(i), depth+1)
                walk(data)
        except (OSError, ValueError, TypeError, RecursionError): warnings.append(f'{name}: unavailable or malformed; coverage is incomplete.')
    try:
        for folder in sorted(scene_projects.root().glob('scene_*')):
            try:
                if folder.is_symlink(): raise ValueError()
                scene = scene_projects.metadata(folder)
                link = scene.get('link') or {}
                if not manifest.get('id') or link.get('world_id') != manifest.get('id'): continue
                issue = ''
                if link.get('world_created_at') != manifest.get('created_at'): issue = 'The scene references a different creation of this world.'
                elif link.get('world_revision') != manifest.get('active_revision'): issue = 'The scene references an older world revision.'
                add('scene', scene['name'], f"scene:{folder.name}/link", link.get('feature_id') or '(world context)',
                    'context' if not link.get('feature_id') else None, scene_id=folder.name,
                    region_id=link.get('region_id') or '', binding_issue=issue,
                    source_link=copy.deepcopy(link), link_revision=scene.get('link_revision', 0))
            except (OSError, ValueError, KeyError): warnings.append(f'{folder.name}: scene context could not be inspected.')
    except (OSError, ValueError): warnings.append('Scene library unavailable; scene coverage is incomplete.')
    return dict(schema_version=1, source_world_id=manifest.get('id'), captured_at=time.time(), rows=rows, warnings=sorted(set(warnings)), omitted=omitted)


def project(snapshot, continuity, target_id, selections=None, applied=False, name_owner_decisions=None):
    if not snapshot or snapshot.get('schema_version') != 1: return None
    result = copy.deepcopy(snapshot)
    mapping = defaultdict(list)
    for row in continuity['rows']:
        if 'before' in row: mapping[row['before']['id']].append(row)
    for reference in result['rows']:
        matches = [row for row in mapping[reference['feature_id']] if reference['category'] in (None, row['category'])]
        reference['target_world_id'] = target_id
        if reference.get('binding_issue'):
            reference.update(status='unresolved', explanation=reference['binding_issue']); continue
        if reference['category'] == 'context':
            reference.update(status='context', explanation='This scene remains linked to the original world. Review its world and regional context separately.'); continue
        if reference['category'] == 'unsupported' or not matches:
            reference.update(status='unsupported', explanation='No supported saved entity evidence resolves this reference. Review it manually; names and reused IDs are not proof of identity.'); continue
        if len(matches) != 1:
            reference.update(status='unresolved', explanation='More than one original record uses this ID. Choose an unambiguous identity first.'); continue
        row = matches[0]
        reference['original_name'] = row['before']['name']
        if row.get('decision') != 'confirm' or not row.get('reviewable') or not row.get('can_confirm'):
            reference.update(status='unresolved', explanation='Confirm the intended entity correspondence first. A rejected, unmatched or unreviewed record has no confirmed destination.'); continue
        reference.update(target_feature_id=row['after']['id'], target_name=row['after']['name'],
                         entity_id=row['source_identity']['entity_id'])
        if reference['kind'] in ('scene', 'lore'):
            reference.update(status='context', explanation='A confirmed entity destination is available. Review the scene context or regenerated lore before reconnecting it.'); continue
        changed = row['before']['id'] != row['after']['id']
        reference.update(status='retarget' if changed else 'same_id', explanation=
            'The copied reference still uses the original ID. It needs a reviewed retarget to the confirmed rebuilt ID.' if changed else
            'The confirmed identity keeps this ID. Review its rebuilt name and location before relying on the copied reference.')
    for reference in result['rows']:
        eligible = (reference['kind'] == 'author_name' and reference.get('category') == 'settlement'
                    and reference['status'] in ('unresolved', 'unsupported'))
        reference['can_review_name_owner'] = eligible
        if eligible and (name_owner_decisions or {}).get(reference['feature_id']) == 'release':
            reference.update(status='release_name', name_resolution='release', target_feature_id=reference['feature_id'],
                             explanation='Proposed release of this copied name. Its authored records will be archived in the rebuilt copy; no entity identity is confirmed. Include the reviewed changes separately to apply them.')
    from .rebuild_name_review import decorate as name_review
    name_review(result)
    from .rebuild_reference_apply import decorate
    decorate(result, selections or {}, applied)
    result['counts'] = dict(Counter(row['status'] for row in result['rows']))
    return result
