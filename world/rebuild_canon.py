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
        items = {}
        for key, value in original.items():
            if not isinstance(value, dict) or copied.get(key) != value: continue
            fields = {k: v for k,v in value.items() if k in FIELDS}
            if not fields or ('motto' in fields and not isinstance(fields['motto'], str)) or ('ruler' in fields and not isinstance(fields['ruler'], dict)): continue
            if len(json.dumps(fields,ensure_ascii=False).encode())>16384: continue
            owner = resolve(realms, key)
            # Name/ID ambiguity and unknown copied slots require manual repair.
            if not owner: continue
            peers = [k for k in copied if resolve(realms,k) == owner]
            if len(peers) != 1: continue
            items[key] = dict(fields=fields, copied_owner=owner, remaining_fields=sorted(set(value)-set(fields)))
        return dict(version=1, signature=signature(after), realms=realms, overrides=copied, items=items)
    except (OSError, ValueError, TypeError, KeyError, RecursionError): return {}


def decorate(report, selections):
    evidence = report.get('canon_evidence') or {}
    total = 0; destinations = {}
    for row in report['rows']:
        if row['kind'] != 'canon' or row['owner'] != 'realms': continue
        item = evidence.get('items', {}).get(row['feature_id'])
        if evidence.get('version') != 1 or not item: continue
        options = []
        for realm in evidence['realms']:
            if realm['id'] == item['copied_owner']: continue
            occupied = [key for key, value in evidence['overrides'].items()
                        if resolve(evidence['realms'],key) == realm['id'] and
                        (not isinstance(value,dict) or any(k in value for k in item['fields']))]
            options.append(dict(id=realm['id'], name=realm['name'], capital=realm['capital'], fields=realm['fields'],
                                blocked=bool(occupied), reason='This destination already has authored ruler or motto fields. No fields will be overwritten.' if occupied else ''))
        target = selections.get(row['location'], '')
        selected = target.startswith('@canon:')
        target = target[7:] if selected else ''
        choice = next((r for r in options if r['id']==target), None)
        row.update(canon_review=dict(**item, options=options, target=target), selected=selected, selectable=True,
                   application_hint='' if not selected or choice and not choice['blocked'] else 'The selected realm destination is unavailable or occupied.')
        row['status']='canon_review'
        row['explanation'] = 'Explicit author decision: move this copied ruler and/or motto to a rebuilt realm. Settlement matches do not establish realm identity.'
        if selected:
            total += 1; row['status']='canon_transfer'
            row['target_name'] = choice['name'] if choice else target
            for field in item['fields']: destinations.setdefault((target,field), []).append(row)
    for rows in destinations.values():
        if len(rows)>1:
            for row in rows: row['application_hint']='Selected canon records compete for the same realm field. Remove a selection before saving.'
    report['canon_transfer_count']=total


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
    if target and (not choice or choice['blocked']): raise ValueError('Choose an available realm without conflicting authored fields')
    selections=dict(state.get('reference_selections') or {}); desired='@canon:'+target if target else None
    if selections.get(row['location'])==desired: return
    review=copy.deepcopy(review_state(state))
    if review['version']!=version: raise RuntimeError('The review changed elsewhere. Refresh before choosing canon destinations.')
    if target: selections[row['location']]=desired
    else: selections.pop(row['location'],None)
    proposed={**state,'reference_selections':selections}
    if target: validate(Path(folder)/'world',project(proposed)['reference_impact'])
    review['version']+=1
    state.update(reference_selections=selections,identity_review=review,cleared_reference_selections=0)


def apply(directory,state):
    from .rebuild_identity import project
    report=project(state)['reference_impact']; selected=rows(report)
    if not selected:return
    overrides=read(directory,'lore_overrides.json'); entries=overrides['realms']; moves=[]
    for row in selected:
        review=row['canon_review'];source=row['feature_id'];target=review['target']
        values=entries[source]
        if any(values.get(k)!=v for k,v in review['fields'].items()): raise RuntimeError('The copied canon fields changed')
        for field in review['fields']: values.pop(field)
        if not values:entries.pop(source)
        destination=entries.setdefault(target,{})
        if any(k in destination for k in review['fields']):raise RuntimeError('Canon destination is occupied')
        destination.update(copy.deepcopy(review['fields']))
        moves.append(dict(source_key=source,target_realm=target,fields=review['fields']))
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
