"""Author-reviewed ruler and motto moves between rebuilt realm slots."""
import copy
import json
import re
from pathlib import Path
from .manifest import read_json, atomic_write_json

FIELDS = ('motto', 'ruler')
FILE = 'world_canon_reconciliation.json'
LIMIT = 8 * 1024 * 1024


def read(directory, name):
    path = Path(directory)/name
    if not path.exists(): return {}
    if path.is_symlink() or path.stat().st_size > LIMIT: raise ValueError('Canon evidence is unavailable or too large')
    value = json.loads(path.read_text())
    if not isinstance(value, dict): raise ValueError('Invalid canon evidence')
    return value


def resolve(realms, key):
    matches = [r for r in realms if key in (r['id'], r['name'])]
    if not matches and re.fullmatch(r'C[1-9][0-9]*', key):
        index = int(key[1:])-1
        matches = realms[index:index+1]
    return matches[0]['id'] if len(matches) == 1 else None


def capture(before, after):
    from .name_baseline import inspect
    from .rebuild_drafts import signature
    try:
        if inspect(after)['status'] != 'verified': return {}
        generated = read(after, 'world_lore.generated.json').get('realms', [])
        if not isinstance(generated, list) or not generated: return {}
        realms = []
        for row in generated:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or not isinstance(row.get('name'), str): return {}
            realms.append({**{k: row[k] for k in ('id','name')}, 'capital': row.get('capital',''),
                           'fields': {k: row.get(k) for k in FIELDS}})
        if len({r['id'] for r in realms}) != len(realms): return {}
        copied = read(after, 'lore_overrides.json').get('realms', {})
        original = read(before, 'lore_overrides.json').get('realms', {})
        if not isinstance(copied, dict) or not isinstance(original, dict): return {}
        if any(not resolve(realms,key) for key in copied): return {}
        owner_keys = {}
        for key in copied:
            owner = resolve(realms, key)
            if owner in owner_keys:
                return {}
            owner_keys[owner] = key
        items = {}
        for key, value in original.items():
            if not isinstance(value, dict) or copied.get(key) != value: continue
            fields = {k: v for k,v in value.items() if k in FIELDS}
            if not fields or ('motto' in fields and not isinstance(fields['motto'], str)) or ('ruler' in fields and not isinstance(fields['ruler'], dict)): continue
            if len(json.dumps(fields,ensure_ascii=False).encode())>16384: continue
            owner = resolve(realms, key)
            # Name/ID ambiguity and unknown copied slots require manual repair.
            if not owner: continue
            items[key] = dict(fields=fields, copied_owner=owner,
                              remaining_fields=sorted(set(value)-set(fields)))
        return dict(version=1, signature=signature(after), realms=realms,
                    overrides=copied, owner_keys=owner_keys, items=items)
    except (OSError, ValueError, TypeError, KeyError, RecursionError): return {}


def decorate(report, selections):
    evidence = report.get('canon_evidence') or {}
    total = 0
    selected_rows = []
    for row in report['rows']:
        if row['kind'] != 'canon' or row['owner'] != 'realms': continue
        item = evidence.get('items', {}).get(row['feature_id'])
        if evidence.get('version') != 1 or not item: continue
        options = []
        for realm in evidence['realms']:
            if realm['id'] == item['copied_owner']: continue
            owner_key = evidence.get('owner_keys', {}).get(realm['id'])
            owner_value = evidence.get('overrides', {}).get(owner_key, {}) if owner_key else {}
            occupied_fields = sorted(set(item['fields']) & set(owner_value)) \
                if isinstance(owner_value, dict) else sorted(item['fields'])
            owner_item = evidence.get('items', {}).get(owner_key)
            coordinated = bool(occupied_fields and owner_item and
                               set(occupied_fields) <= set(owner_item['fields']))
            blocked = bool(occupied_fields and not coordinated)
            reason = ''
            if coordinated:
                reason = (f"Currently owns authored {', '.join(occupied_fields)}. "
                          f"Also move {owner_key}'s canon to complete a coordinated swap or chain.")
            elif blocked:
                reason = ('This destination has authored ruler or motto fields that '
                          'cannot be moved safely with this comparison.')
            options.append(dict(id=realm['id'], name=realm['name'], capital=realm['capital'],
                                fields=realm['fields'], owner_key=owner_key,
                                occupied_fields=occupied_fields,
                                coordinated=coordinated, blocked=blocked, reason=reason))
        target = selections.get(row['location'], '')
        selected = target.startswith('@canon:')
        target = target[7:] if selected else ''
        choice = next((r for r in options if r['id']==target), None)
        row.update(canon_review=dict(**item, options=options, target=target),
                   selected=selected, selectable=True, application_hint='')
        row['status']='canon_review'
        row['explanation'] = 'Explicit author decision: move this copied ruler and/or motto to a rebuilt realm. Settlement matches do not establish realm identity.'
        if selected:
            total += 1; row['status']='canon_transfer'
            row['target_name'] = choice['name'] if choice else target
            selected_rows.append(row)

    # Simulate the whole author-selected plan. Every source field is vacated
    # before any destination is filled, allowing explicit swaps and chains
    # without making the first reviewed move destructive or order-dependent.
    slots = {}
    for key, value in evidence.get('overrides', {}).items():
        owner = resolve(evidence.get('realms', []), key)
        if owner and isinstance(value, dict):
            for field in FIELDS:
                if field in value:
                    slots[(owner, field)] = key
    moves = []
    move_rows = []
    for row in selected_rows:
        review = row['canon_review']
        choice = next((option for option in review['options']
                       if option['id'] == review['target']), None)
        if not choice or choice['blocked']:
            row['application_hint'] = ('The selected realm is unavailable or has '
                                       'canon that this comparison cannot move safely.')
            continue
        for field in review['fields']:
            if slots.get((review['copied_owner'], field)) == row['feature_id']:
                slots.pop((review['copied_owner'], field), None)
        moves.append(dict(source_key=row['feature_id'],
                          source_realm=review['copied_owner'],
                          target_realm=review['target'],
                          target_name=choice['name'],
                          fields=sorted(review['fields'])))
        move_rows.append(row)
    incoming = {}
    for row, move in zip(move_rows, moves):
        conflicts = []
        required_owners = []
        for field in move['fields']:
            slot = (move['target_realm'], field)
            if slot in slots:
                required_owners.append(slots[slot])
                conflicts.append(field)
            elif slot in incoming:
                conflicts.append(field)
            incoming[slot] = row
        row['canon_review']['required_owners'] = sorted(set(required_owners))
        if conflicts:
            row['application_hint'] = (
                f"The destination still owns authored {', '.join(conflicts)}. "
                'Move that owner elsewhere, or remove a competing move.')
    # Mark every participant in a duplicate incoming-field collision.
    arrivals = {}
    for row in selected_rows:
        review = row['canon_review']
        for field in review['fields']:
            arrivals.setdefault((review['target'], field), []).append(row)
    for (target, field), contenders in arrivals.items():
        if len(contenders) > 1:
            for row in contenders:
                row['application_hint'] = (
                    f"More than one selected record would assign {field} to {target}. "
                    'Choose different destinations or remove a move.')
    ready = bool(selected_rows) and not any(row['application_hint'] for row in selected_rows)
    plan = dict(ready=ready, moves=moves)
    for row in selected_rows:
        row['canon_review']['plan'] = plan
    report['canon_transfer_count']=total
    report['canon_coordinated_count'] = sum(
        bool(next((option for option in row['canon_review']['options']
                   if option['id'] == row['canon_review']['target']), {}).get('occupied_fields'))
        for row in selected_rows)


def rows(report): return [r for r in report['rows'] if r['kind']=='canon' and r.get('selected')]


def validate(directory, report):
    if not rows(report): return
    from .rebuild_drafts import signature
    evidence = report.get('canon_evidence') or {}
    if evidence.get('version') != 1 or signature(directory) != evidence['signature']:
        raise RuntimeError('The copied world changed since canon review. Build a fresh draft or remove canon selections.')
    if any(r.get('application_hint') or not r.get('canon_review') for r in rows(report)):
        raise RuntimeError('Selected canon transfers have unresolved conflicts')


def choose(folder,state,payload):
    from .rebuild_identity import project,review_state
    target=payload.get('canon_target'); version=payload.get('review_version')
    if not isinstance(target,str) or type(version) is not int: raise ValueError('Choose a realm destination with a valid review version')
    report=project(state)['reference_impact']
    row=next((r for r in report['rows'] if r['location']==payload.get('location') and r.get('canon_review')),None)
    if not row: raise ValueError('This canon record needs a fresh comparison with verified realm evidence')
    choice=next((r for r in row['canon_review']['options'] if r['id']==target),None)
    if target and (not choice or choice['blocked']):
        raise ValueError('Choose a realm whose canon is empty or can join a coordinated move')
    selections=dict(state.get('reference_selections') or {}); desired='@canon:'+target if target else None
    if selections.get(row['location'])==desired: return
    review=copy.deepcopy(review_state(state))
    if review['version']!=version: raise RuntimeError('The review changed elsewhere. Refresh before choosing canon destinations.')
    if target: selections[row['location']]=desired
    else: selections.pop(row['location'],None)
    if target:
        from .rebuild_drafts import signature
        evidence = report.get('canon_evidence') or {}
        if evidence.get('version') != 1 or signature(Path(folder)/'world') != evidence.get('signature'):
            raise RuntimeError('The copied world changed since canon review. Build a fresh draft.')
    review['version']+=1
    state.update(reference_selections=selections,identity_review=review,cleared_reference_selections=0)


def apply(directory,state):
    from .rebuild_identity import project
    report=project(state)['reference_impact']; selected=rows(report)
    if not selected:return
    overrides=read(directory,'lore_overrides.json'); entries=overrides['realms']; moves=[]
    prepared = []
    for row in selected:
        review=row['canon_review'];source=row['feature_id'];target=review['target']
        values=entries[source]
        if any(values.get(k)!=v for k,v in review['fields'].items()): raise RuntimeError('The copied canon fields changed')
        choice = next(option for option in review['options'] if option['id'] == target)
        prepared.append((row, source, target, choice.get('owner_key') or target,
                         copy.deepcopy(review['fields'])))
    # Vacate every reviewed source before filling any destination. This is the
    # same atomic rule used by settlement-name swaps and chains.
    for row, source, target, destination_key, fields in prepared:
        values=entries[source]
        for field in fields: values.pop(field)
        if not values:entries.pop(source)
    for row, source, target, destination_key, fields in prepared:
        destination=entries.setdefault(destination_key,{})
        if any(k in destination for k in fields):raise RuntimeError('Canon destination is occupied')
        destination.update(fields)
        moves.append(dict(source_key=source, source_realm=row['canon_review']['copied_owner'],
                          target_realm=target, destination_key=destination_key,
                          fields=fields))
    archive=read(directory,FILE)
    history=archive.get('reviews',[])
    if not isinstance(history,list):raise RuntimeError('Invalid canon reconciliation archive')
    history.append(dict(draft_id=state['id'],moves=moves))
    record=dict(version=1,reviews=history)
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
    # Ruler/motto review must not rewrite generated-name provenance.
    if raw is not None: registry.write_bytes(raw)
    else: registry.unlink(missing_ok=True)
    if 'name_registry' in summary: after['name_registry']=summary['name_registry']
    else: after.pop('name_registry',None)
    atomic_write_json(str(directory/'world_summary.json'),after)
