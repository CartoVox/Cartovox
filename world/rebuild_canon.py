"""Author-reviewed lore moves between rebuilt canon entities."""
import copy
import json
import re
from pathlib import Path
from .manifest import read_json, atomic_write_json

SCHEMAS = {
    'realms': {
        'label': 'Realm', 'singular': 'realm',
        # Every realm field an author writes as prose: the JSON editor can set
        # any of them, and a rebuild used to carry only the motto and ruler.
        # Allies, rivals and disputes are lists of names (world/diplomacy.py).
        'paths': (('motto',), ('ruler',), ('government_type',), ('government_desc',), ('government',),
                  ('strategic_strength',), ('strategic_vulnerability',),
                  ('allies',), ('rivals',), ('disputes',)),
        'context': (('Capital', 'capital'),),
    },
    'cultures': {
        'label': 'Culture', 'singular': 'culture',
        'paths': tuple((field,) for field in (
            'architecture', 'attire', 'diet', 'taboos', 'military', 'burial')),
        'context': (('Hearth', 'primary_hearth'), ('Environment', 'environment')),
    },
    'religions': {
        'label': 'Faith', 'singular': 'faith',
        'paths': tuple((field,) for field in (
            'domain', 'holy_symbol', 'clergy_title', 'primary_doctrine',
            'commandment')),
        'context': (('Sacred site', 'sacred_site'),),
    },
    'places_of_power': {
        'label': 'Place of power', 'singular': 'place of power',
        'paths': tuple((field,) for field in (
            'origin_legend', 'supernatural_phenomenon', 'rumored_relic')) + (
                ('system', 'cost'), ('system', 'constraint'),
                ('system', 'failure_mode')),
        'context': (('Kind', 'kind'), ('Location', 'location')),
    },
}
#: Canon fields that are lists of names rather than prose.
LIST_PATHS = {('allies',), ('rivals',), ('disputes',)}
FILE = 'world_canon_reconciliation.json'
ARCHIVE_VERSION = 2
LIMIT = 8 * 1024 * 1024
MISSING = object()


def read(directory, name):
    path = Path(directory)/name
    if not path.exists(): return {}
    if path.is_symlink() or path.stat().st_size > LIMIT: raise ValueError('Canon evidence is unavailable or too large')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict): raise ValueError('Invalid canon evidence')
    return value


def resolve(records, key, bucket='realms'):
    matches = [r for r in records if key in (r['id'], r['name'])]
    if not matches and bucket in ('realms', 'cultures') and re.fullmatch(r'C[1-9][0-9]*', key):
        index = int(key[1:])-1
        matches = records[index:index+1]
    if not matches and bucket == 'places_of_power' and re.fullmatch(r'P[1-9][0-9]*', key):
        wanted = 'poi_' + key[1:]
        matches = [row for row in records if row['id'] == wanted]
    return matches[0]['id'] if len(matches) == 1 else None


def _label(path): return '.'.join(path)


def _get(value, path, default=MISSING):
    current = value
    for part in path:
        if not isinstance(current, dict) or part not in current: return default
        current = current[part]
    return current


def _occupied(value, path):
    current = value
    for part in path[:-1]:
        if not isinstance(current, dict): return True
        if part not in current: return False
        current = current[part]
    return not isinstance(current, dict) or path[-1] in current


def _put(value, path, detail):
    current = value
    for part in path[:-1]:
        child = current.get(part)
        if not isinstance(child, dict): child = {}; current[part] = child
        current = child
    current[path[-1]] = copy.deepcopy(detail)


def _drop(value, path):
    parents = []
    current = value
    for part in path[:-1]:
        if not isinstance(current, dict) or not isinstance(current.get(part), dict): return
        parents.append((current, part)); current = current[part]
    if isinstance(current, dict): current.pop(path[-1], None)
    for parent, part in reversed(parents):
        if isinstance(parent.get(part), dict) and not parent[part]: parent.pop(part)


def _extract(value, schema):
    fields = {}
    for path in schema['paths']:
        detail = _get(value, path)
        if detail is MISSING: continue
        if path == ('ruler',):
            if not isinstance(detail, dict): continue
            detail = {key: val for key, val in detail.items() if key != 'field_status'}
            if not detail: continue
        elif path == ('government',):
            from .government import normalise
            try:
                detail = normalise(detail)
            except (TypeError, ValueError):
                continue
        elif path in LIST_PATHS:
            if not isinstance(detail, list) or not all(isinstance(item, str) for item in detail):
                continue
        elif detail is not None and not isinstance(detail, str):
            continue
        fields[_label(path)] = copy.deepcopy(detail)
    return fields


def _remaining(value, moved):
    remaining = []
    moved_paths = {tuple(field.split('.')) for field in moved}
    for key, detail in value.items():
        path = (key,)
        if path in moved_paths: continue
        nested = [parts for parts in moved_paths if parts[:1] == path and len(parts) > 1]
        if nested and isinstance(detail, dict):
            remaining.extend(f'{key}.{subkey}' for subkey in detail
                             if (key, subkey) not in moved_paths and subkey != 'field_status')
        else:
            remaining.append(key)
    return sorted(remaining)


def _records(generated, bucket, schema):
    source = generated.get(bucket, [])
    if not isinstance(source, list) or not source: return []
    rows = []
    for row in source:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not row['id'] or not isinstance(row.get('name'), str)):
            return []
        context = [{'label': label, 'value': row.get(field)}
                   for label, field in schema['context'] if row.get(field) not in (None, '')]
        rows.append(dict(id=row['id'], name=row['name'], context=context,
                         fields={_label(path): copy.deepcopy(_get(row, path, None))
                                 for path in schema['paths']}))
    return rows if len({row['id'] for row in rows}) == len(rows) else []


def _bucket(evidence, name):
    if evidence.get('version') == 2:
        return (evidence.get('buckets') or {}).get(name)
    if evidence.get('version') == 1 and name == 'realms':
        records = [dict(id=row['id'], name=row['name'],
                        context=[{'label': 'Capital', 'value': row.get('capital')}]
                        if row.get('capital') else [], fields=row.get('fields') or {})
                   for row in (evidence.get('realms') or [])
                   if isinstance(row, dict) and row.get('id') and row.get('name')]
        owner_keys = copy.deepcopy(evidence.get('owner_keys') or {})
        if not owner_keys:
            for key in (evidence.get('overrides') or {}):
                owner = resolve(records, key, name)
                if owner and owner not in owner_keys: owner_keys[owner] = key
        items = copy.deepcopy(evidence.get('items') or {})
        for item in items.values():
            item.setdefault('field_paths', sorted(item.get('fields') or {}))
        return dict(**SCHEMAS[name], records=records,
                    overrides=evidence.get('overrides') or {},
                    owner_keys=owner_keys, items=items)
    return None


def capture(before, after):
    from .name_baseline import inspect
    from .rebuild_drafts import signature
    try:
        if inspect(after)['status'] != 'verified': return {}
        generated = read(after, 'world_lore.generated.json')
        copied_all = read(after, 'lore_overrides.json')
        original_all = read(before, 'lore_overrides.json')
        buckets = {}
        for name, schema in SCHEMAS.items():
            records = _records(generated, name, schema)
            copied = copied_all.get(name, {}); original = original_all.get(name, {})
            if not records or not isinstance(copied, dict) or not isinstance(original, dict): continue
            if any(not resolve(records, key, name) for key in copied): continue
            owner_keys = {}
            for key in copied:
                owner = resolve(records, key, name)
                if owner in owner_keys: owner_keys = {}; break
                owner_keys[owner] = key
            if copied and not owner_keys: continue
            items = {}
            for key, value in original.items():
                if not isinstance(value, dict) or copied.get(key) != value: continue
                fields = _extract(value, schema)
                if not fields or len(json.dumps(fields, ensure_ascii=False).encode()) > 16384: continue
                owner = resolve(records, key, name)
                if not owner: continue
                items[key] = dict(fields=fields, field_paths=sorted(fields),
                                  copied_owner=owner,
                                  remaining_fields=_remaining(value, fields))
            if items:
                buckets[name] = dict(label=schema['label'], singular=schema['singular'],
                                     records=records, overrides=copied,
                                     owner_keys=owner_keys, items=items)
        return dict(version=2, signature=signature(after), buckets=buckets)
    except (OSError, ValueError, TypeError, KeyError, RecursionError): return {}


def decorate(report, selections):
    evidence = report.get('canon_evidence') or {}
    total = 0
    selected_rows = []
    for row in report['rows']:
        if row['kind'] != 'canon' or row['owner'] not in SCHEMAS: continue
        bucket = _bucket(evidence, row['owner'])
        item = (bucket or {}).get('items', {}).get(row['feature_id'])
        if not bucket or not item: continue
        options = []
        for record in bucket['records']:
            if record['id'] == item['copied_owner']: continue
            owner_key = bucket.get('owner_keys', {}).get(record['id'])
            owner_value = bucket.get('overrides', {}).get(owner_key, {}) if owner_key else {}
            occupied_fields = [field for field in item['field_paths']
                               if _occupied(owner_value, tuple(field.split('.')))]
            owner_item = bucket.get('items', {}).get(owner_key)
            coordinated = bool(occupied_fields and owner_item and
                               set(occupied_fields) <= set(owner_item['field_paths']))
            blocked = bool(occupied_fields and not coordinated)
            reason = ''
            if coordinated:
                reason = (f"Currently owns authored {', '.join(occupied_fields)}. "
                          f"Also move {owner_key}'s {bucket['singular']} canon to complete "
                          'a coordinated swap or chain.')
            elif blocked:
                reason = ('This destination has overlapping authored fields that '
                          'cannot be moved safely with this comparison.')
            options.append(dict(id=record['id'], name=record['name'],
                                context=record['context'], fields=record['fields'],
                                owner_key=owner_key,
                                occupied_fields=occupied_fields,
                                coordinated=coordinated, blocked=blocked, reason=reason))
        target = selections.get(row['location'], '')
        selected = target.startswith('@canon:')
        target = target[7:] if selected else ''
        choice = next((r for r in options if r['id']==target), None)
        owner_record = next((record for record in bucket['records']
                             if record['id'] == item['copied_owner']), None)
        row.update(canon_review=dict(**item, bucket=row['owner'], label=bucket['label'],
                                     singular=bucket['singular'], options=options, target=target),
                   original_name=owner_record['name'] if owner_record else row.get('original_name'),
                   selected=selected, selectable=True, application_hint='')
        row['status']='canon_review'
        row['explanation'] = (f"Explicit author decision: move the supported authored "
                              f"{bucket['singular']} fields to another rebuilt "
                              f"{bucket['singular']}. Generated and measured anchors stay put.")
        if selected:
            total += 1; row['status']='canon_transfer'
            row['target_name'] = choice['name'] if choice else target
            selected_rows.append(row)

    # Simulate the whole author-selected plan. Every source field is vacated
    # before any destination is filled, allowing explicit swaps and chains
    # without making the first reviewed move destructive or order-dependent.
    slots = {}
    for name in SCHEMAS:
        bucket = _bucket(evidence, name)
        if not bucket: continue
        for key, value in bucket.get('overrides', {}).items():
            owner = resolve(bucket.get('records', []), key, name)
            if owner and isinstance(value, dict):
                for path in SCHEMAS[name]['paths']:
                    if _occupied(value, path):
                        slots[(name, owner, _label(path))] = key
    moves = []
    move_rows = []
    for row in selected_rows:
        review = row['canon_review']
        choice = next((option for option in review['options']
                       if option['id'] == review['target']), None)
        if not choice or choice['blocked']:
            row['application_hint'] = ('The selected destination is unavailable or has '
                                       'canon that this comparison cannot move safely.')
            continue
        for field in review['field_paths']:
            slot = (review['bucket'], review['copied_owner'], field)
            if slots.get(slot) == row['feature_id']: slots.pop(slot, None)
        moves.append(dict(source_key=row['feature_id'],
                          bucket=review['bucket'], label=review['label'],
                          source_entity=review['copied_owner'],
                          target_entity=review['target'],
                          target_name=choice['name'],
                          fields=sorted(review['field_paths'])))
        move_rows.append(row)
    incoming = {}
    for row, move in zip(move_rows, moves):
        conflicts = []
        required_owners = []
        for field in move['fields']:
            slot = (move['bucket'], move['target_entity'], field)
            if slot in slots:
                key = slots[slot]
                required_owners.append(dict(
                    key=key, label=f"{row['canon_review']['label']} {key}",
                    location=f"lore_overrides.json#/{move['bucket']}/{key.replace('~','~0').replace('/','~1')}"))
                conflicts.append(field)
            elif slot in incoming:
                conflicts.append(field)
            incoming[slot] = row
        row['canon_review']['required_owners'] = list({owner['location']: owner
                                                       for owner in required_owners}.values())
        if conflicts:
            row['application_hint'] = (
                f"The destination still owns authored {', '.join(conflicts)}. "
                'Move that owner elsewhere, or remove a competing move.')
    # Mark every participant in a duplicate incoming-field collision.
    arrivals = {}
    for row in selected_rows:
        review = row['canon_review']
        for field in review['fields']:
            arrivals.setdefault((review['bucket'], review['target'], field), []).append(row)
    for (_, target, field), contenders in arrivals.items():
        if len(contenders) > 1:
            for row in contenders:
                row['application_hint'] = (
                    f"More than one selected record would assign {field} to {target}. "
                    'Choose different destinations or remove a move.')
    ready = bool(selected_rows) and not any(row['application_hint'] for row in selected_rows)
    plan = dict(ready=ready, moves=moves)
    report['canon_transfer_count']=total
    report['canon_transfer_counts'] = {
        name: sum(row['canon_review']['bucket'] == name for row in selected_rows)
        for name in SCHEMAS
        if any(row['canon_review']['bucket'] == name for row in selected_rows)
    }
    report['canon_coordinated_count'] = sum(
        bool(next((option for option in row['canon_review']['options']
                   if option['id'] == row['canon_review']['target']), {}).get('occupied_fields'))
        for row in selected_rows)
    if report['canon_coordinated_count'] or any(row['application_hint'] for row in selected_rows):
        for row in selected_rows: row['canon_review']['plan'] = plan


def rows(report): return [r for r in report['rows'] if r['kind']=='canon' and r.get('selected')]


def validate(directory, report):
    if not rows(report): return
    from .rebuild_drafts import signature
    evidence = report.get('canon_evidence') or {}
    if evidence.get('version') not in (1, 2) or signature(directory) != evidence['signature']:
        raise RuntimeError('The copied world changed since canon review. Build a fresh draft or remove canon selections.')
    if any(r.get('application_hint') or not r.get('canon_review') for r in rows(report)):
        raise RuntimeError('Selected canon transfers have unresolved conflicts')


def choose(folder,state,payload):
    from .rebuild_identity import project,review_state
    target=payload.get('canon_target'); version=payload.get('review_version')
    if not isinstance(target,str) or type(version) is not int: raise ValueError('Choose a canon destination with a valid review version')
    report=project(state)['reference_impact']
    row=next((r for r in report['rows'] if r['location']==payload.get('location') and r.get('canon_review')),None)
    if not row: raise ValueError('This canon record needs a fresh comparison with verified lore evidence')
    choice=next((r for r in row['canon_review']['options'] if r['id']==target),None)
    if target and (not choice or choice['blocked']):
        raise ValueError('Choose an entity whose canon is empty or can join a coordinated move')
    selections=dict(state.get('reference_selections') or {}); desired='@canon:'+target if target else None
    if selections.get(row['location'])==desired: return
    review=copy.deepcopy(review_state(state))
    if review['version']!=version: raise RuntimeError('The review changed elsewhere. Refresh before choosing canon destinations.')
    if target: selections[row['location']]=desired
    else: selections.pop(row['location'],None)
    if target:
        from .rebuild_drafts import signature
        evidence = report.get('canon_evidence') or {}
        if evidence.get('version') not in (1, 2) or signature(Path(folder)/'world') != evidence.get('signature'):
            raise RuntimeError('The copied world changed since canon review. Build a fresh draft.')
    review['version']+=1
    state.update(reference_selections=selections,identity_review=review,cleared_reference_selections=0)


def apply(directory,state):
    from .rebuild_identity import project
    report=project(state)['reference_impact']; selected=rows(report)
    if not selected:return
    overrides=read(directory,'lore_overrides.json'); moves=[]
    prepared = []
    for row in selected:
        review=row['canon_review'];bucket=review.get('bucket','realms')
        entries=overrides[bucket];source=row['feature_id'];target=review['target']
        values=entries[source]
        if any(_get(values, tuple(field.split('.'))) != detail
               for field, detail in review['fields'].items()):
            raise RuntimeError('The copied canon fields changed')
        choice = next(option for option in review['options'] if option['id'] == target)
        prepared.append((row, bucket, source, target, choice.get('owner_key') or target,
                         copy.deepcopy(review['fields'])))
    # Vacate every reviewed source before filling any destination. This is the
    # same atomic rule used by settlement-name swaps and chains.
    for row, bucket, source, target, destination_key, fields in prepared:
        entries=overrides[bucket]
        values=entries[source]
        for field in fields: _drop(values, tuple(field.split('.')))
        if not values:entries.pop(source)
    for row, bucket, source, target, destination_key, fields in prepared:
        entries=overrides[bucket]
        destination=entries.setdefault(destination_key,{})
        if any(_occupied(destination, tuple(field.split('.'))) for field in fields):
            raise RuntimeError('Canon destination is occupied')
        for field, detail in fields.items(): _put(destination, tuple(field.split('.')), detail)
        moves.append(dict(bucket=bucket, source_key=source,
                          source_entity=row['canon_review']['copied_owner'],
                          target_entity=target, destination_key=destination_key,
                          source_realm=row['canon_review']['copied_owner'] if bucket=='realms' else None,
                          target_realm=target if bucket=='realms' else None,
                          fields=fields))
    archive=read(directory,FILE)
    history=archive.get('reviews',[])
    if not isinstance(history,list):raise RuntimeError('Invalid canon reconciliation archive')
    history.append(dict(draft_id=state['id'],moves=moves))
    record=dict(version=ARCHIVE_VERSION,reviews=history)
    if len((json.dumps(record,ensure_ascii=False,indent=2)+'\n').encode())>LIMIT:raise RuntimeError('Canon reconciliation archive is too large')
    atomic_write_json(str(Path(directory)/FILE),record)
    atomic_write_json(str(Path(directory)/'lore_overrides.json'),overrides)


def refresh(directory):
    from .lore_override import reapply_to_world
    from .rebuild_identity import inventory
    directory=Path(directory);before=inventory(directory)
    summary=read(directory,'world_summary.json')
    registry=directory/'name_registry.json';raw=registry.read_bytes() if registry.exists() else None
    reapply_to_world(str(directory),strict=True)
    after=read(directory,'world_summary.json')
    if inventory(directory)!=before or after.get('names')!=summary.get('names'):
        raise RuntimeError('Canon refresh changed entity labels or geography. Keep the draft for review.')
    # Canon-only review must not rewrite generated-name provenance.
    if raw is not None: registry.write_bytes(raw)
    else: registry.unlink(missing_ok=True)
    if 'name_registry' in summary: after['name_registry']=summary['name_registry']
    else: after.pop('name_registry',None)
    atomic_write_json(str(directory/'world_summary.json'),after)
