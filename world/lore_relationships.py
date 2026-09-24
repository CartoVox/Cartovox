"""Reviewed directed relationships across recoverable authored lore batches."""
import copy
import json
import re
from . import lore_import as li
from .map_documents import synchronized
from .manifest import atomic_write_json

_PEOPLE = {'character', 'faction'}
#: Directed kinds: label, then the source and target record types each accepts
#: (None means any). web/lore-relationships.js mirrors this table.
TYPES = {
    'related_to': ('Related to', None, None),
    'member_of': ('Member of', {'character'}, {'faction'}),
    'located_in': ('Located in', None, {'place'}),
    'participated_in': ('Participated in', _PEOPLE, {'event'}),
    'allied_with': ('Allied with', _PEOPLE, _PEOPLE),
    'rival_of': ('Rival of', _PEOPLE, _PEOPLE),
    'kin_of': ('Kin of', {'character'}, {'character'}),
    'leads': ('Leads', {'character'}, {'faction'}),
    'rules': ('Rules', _PEOPLE, {'place', 'faction'}),
    'founded': ('Founded', _PEOPLE, {'place', 'faction'}),
    'caused': ('Caused', {'character', 'faction', 'event'}, {'event'}),
    'owns': ('Owns', _PEOPLE, {'item'}),
}
MAX_LINKS = 500
MAX_BYTES = 512 * 1024
HISTORY = 20
#: Optional words on a link: when it began and ended, in the world's own
#: dating ("Year 312", "the Long Winter"), and a note. Never part of its
#: identity, so the same two records and kind stay one relationship.
DETAILS = {'since': 60, 'until': 60, 'note': 500}


def details(values):
    """Checked details: trimmed, empty ones dropped, over-long refused by name."""
    if values is None:
        return {}
    if not isinstance(values, dict) or set(values) - set(DETAILS):
        raise ValueError('Relationship details are since, until and a note')
    out = {}
    for key, limit in DETAILS.items():
        value = values.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ValueError('Relationship details must be text')
        value = ' '.join(''.join(ch if ch.isprintable() else ' ' for ch in value).split()) if key != 'note' \
            else ''.join(ch for ch in value if ch.isprintable() or ch == '\n').strip()
        if len(value) > limit:
            raise ValueError(f"{'A note' if key == 'note' else key.capitalize()} can hold at most {limit} characters")
        if value:
            out[key] = value
    return out


def endpoints(report, source, target, kind):
    rows = {p['id']: p for p in report['pages'] if p['id'] in report['selected'] and p.get('entity_type', 'note') != 'note'}
    if not isinstance(source, str) or not isinstance(target, str) or source not in rows or target not in rows:
        raise ValueError('Choose two saved typed records in this batch')
    if source == target: raise ValueError('A record cannot link to itself')
    if not isinstance(kind, str) or kind not in TYPES: raise ValueError('Choose a supported relationship type')
    label, sources, targets = TYPES[kind]
    if sources and rows[source]['entity_type'] not in sources or targets and rows[target]['entity_type'] not in targets:
        raise ValueError('These record types do not support '+label.lower())
    return rows[source], rows[target]


def link_id(source, target, kind, target_batch=None):
    identity = [source, kind, target] if target_batch is None else [source, kind, target_batch, target]
    return 'relation-'+li.digest(li.encoded(identity))[:24]


def typed_rows(report):
    return {p['id']: p for p in report['pages'] if p['id'] in report['selected'] and p.get('entity_type', 'note') != 'note'}


def external_endpoints(report, target_report, source, target, kind):
    # Reuse the same type contract without equating page numbers across batches.
    a = typed_rows(report).get(source) if isinstance(source, str) else None
    b = typed_rows(target_report).get(target) if isinstance(target, str) else None
    if not a or not b or a.get('entity_type') not in li.ENTITY_TYPES or b.get('entity_type') not in li.ENTITY_TYPES: raise ValueError('Choose two saved typed records')
    endpoints(dict(pages=[dict(a,id='source'),dict(b,id='target')],selected=['source','target']), 'source', 'target', kind)
    return a,b


def read_state(folder, report):
    path = folder / '.import' / 'relationships.json'
    if path.is_symlink() or path.parent.is_symlink(): raise ValueError('Relationship state must not be a symbolic link')
    if not path.exists(): return dict(version=1, links=[], undo=[], redo=[])
    if path.stat().st_size > MAX_BYTES: raise ValueError('Relationship history exceeds 512 KiB')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict) or set(data) != {'version', 'links', 'undo', 'redo'} or type(data['version']) is not int or data['version'] not in (1,2):
        raise ValueError('Unsupported relationship state')
    if not isinstance(data['undo'], list) or not isinstance(data['redo'], list) or len(data['undo'])+len(data['redo']) > HISTORY:
        raise ValueError('Invalid relationship history')
    for links in [data['links'], *data['undo'], *data['redo']]:
        if not isinstance(links, list) or len(links) > MAX_LINKS: raise ValueError('Use at most 500 relationships per batch')
        seen = set()
        for link in links:
            base = {'id', 'source', 'target', 'type'}
            external = {'target_batch', 'target_name', 'target_type', 'target_batch_title'}
            if not isinstance(link, dict) or set(link) - set(DETAILS) not in (base, base|external): raise ValueError('Invalid relationship')
            if details({key: link[key] for key in DETAILS if key in link}) != {key: link[key] for key in DETAILS if key in link}:
                raise ValueError('Invalid relationship details')
            foreign = link.get('target_batch')
            if set(link) - set(DETAILS) == base|external and foreign is None: raise ValueError('Invalid relationship target batch')
            if foreign is not None:
                if data['version'] != 2 or not isinstance(foreign,str) or not re.fullmatch(r'lore-[a-f0-9]{32}',foreign) or foreign == report['id']:
                    raise ValueError('Invalid relationship target batch')
                if not isinstance(link['target'],str) or not re.fullmatch(r'[1-9][0-9]{0,2}',link['target']): raise ValueError('Invalid target record ID')
                if any(not isinstance(link[k],str) or len(link[k])>500 for k in ('target_name','target_type','target_batch_title')):
                    raise ValueError('Invalid relationship target description')
                external_endpoints(report, dict(pages=[dict(id=link['target'],entity_type=link['target_type'])],selected=[link['target']]), link['source'],link['target'],link['type'])
            else:
                endpoints(report, link['source'], link['target'], link['type'])
            identifier = link_id(link['source'], link['target'], link['type'], foreign)
            if link['id'] != identifier or identifier in seen: raise ValueError('Duplicate or invalid relationship identity')
            seen.add(identifier)
    return data


def export_records(report, state):
    prefix = 'imported_'+report['id']+'_'
    return [dict(id=report['id']+'_'+link['id'], source=prefix+link['source'], target='imported_'+link.get('target_batch',report['id'])+'_'+link['target'], type=link['type'],
                 **{key: link[key] for key in DETAILS if key in link}) for link in state['links']]


def proposal(report, revision, source, target, kind, extra=None):
    a, b = endpoints(report, source, target, kind)
    extra = details(extra)
    identity = [report['id'], revision, source, target, kind] + ([extra] if extra else [])
    return dict(token=li.digest(li.encoded(identity)), revision=revision,
                source=dict(id=source, name=a['title'], type=a['entity_type']),
                target=dict(id=target, name=b['title'], type=b['entity_type']), type=kind, label=TYPES[kind][0],
                details=extra)


def reviewed_proposal(root, report, revision, source, target, kind, target_batch=None, target_revision=None, extra=None):
    if target_batch is None or target_batch == report['id']:
        return proposal(report,revision,source,target,kind,extra)
    folder = li.batch_folder(root,target_batch)
    if not folder.is_dir(): raise li.Conflict('Target batch is missing or trashed. Refresh relationship targets before reviewing again.')
    current = li.revision(folder)
    target_report = li.report_at(folder)
    read_state(folder,target_report)
    a,b = external_endpoints(report,target_report,source,target,kind)
    extra = details(extra)
    # On save, bind the token to the reviewed revision; the caller checks freshness.
    expected = current if target_revision is None else target_revision
    identity = [report['id'],revision,source,target_batch,expected,target,kind] + ([extra] if extra else [])
    return dict(token=li.digest(li.encoded(identity)),
                revision=revision,target_revision=expected,
                source=dict(id=source,name=a['title'],type=a['entity_type']),
                target=dict(id=target,name=b['title'],type=b['entity_type'],batch_id=target_batch,batch_title=target_report['files'][0]['name']),
                type=kind,label=TYPES[kind][0],current_target_revision=current,details=extra)


def link_proposal(report, state, revision, source):
    """`Related to` for every record the page's own wiki links name, uniquely.

    Only a link that resolved to exactly one typed record in this batch counts;
    an ambiguous or unresolved one, a note, the page itself and a record it is
    already related to are listed as skipped with the reason, never guessed.
    """
    rows = typed_rows(report)
    if not isinstance(source, str) or source not in rows:
        raise ValueError('Choose a saved typed record in this batch')
    page = rows[source]
    targets, skipped, seen = [], [], set()
    existing = {(link['source'], link['target']) for link in state['links'] if 'target_batch' not in link}
    for link in page.get('links') or []:
        name = link.get('target')
        pages = link.get('pages') or []
        if link.get('status') != 'unique' or len(pages) != 1:
            skipped.append(dict(target=name, reason='unresolved' if link.get('status') == 'unresolved'
                                else 'ambiguous or outside this batch'))
            continue
        target = pages[0]
        if target == source or target in seen:
            continue
        if target not in rows:
            skipped.append(dict(target=name, reason='not a typed record'))
            continue
        if (source, target) in existing:
            skipped.append(dict(target=name, reason='already related'))
            continue
        seen.add(target)
        targets.append(dict(id=target, name=rows[target]['title'], type=rows[target]['entity_type']))
    token = li.digest(li.encoded([report['id'], revision, source, 'related_to', [row['id'] for row in targets]]))
    return dict(token=token, revision=revision, type='related_to', label=TYPES['related_to'][0],
                source=dict(id=source, name=page['title'], type=page['entity_type']),
                targets=targets, skipped=skipped)


@synchronized
def preview_links(root, identifier, expected, source):
    folder = li.batch_folder(root, identifier)
    revision = li.revision(folder)
    if revision != expected: raise li.Conflict('This batch changed. Reopen it before reviewing relationships.')
    report = li.report_at(folder)
    return link_proposal(report, read_state(folder, report), revision, source)


@synchronized
def preview(root, identifier, expected, source, target, kind, target_batch=None, extra=None):
    folder = li.batch_folder(root, identifier)
    revision = li.revision(folder)
    if revision != expected: raise li.Conflict('This batch changed. Reopen it before reviewing relationships.')
    report = li.report_at(folder)
    read_state(folder, report)
    return reviewed_proposal(root, report, revision, source, target, kind, target_batch, extra=extra)


@synchronized
def change(root, identifier, expected, *, operation='add', source=None, target=None, kind=None, token=None, relationship_id=None, target_batch=None, target_revision=None, extra=None):
    folder = li.batch_folder(root, identifier)
    revision = li.revision(folder); report = li.report_at(folder); state = read_state(folder, report)
    if operation == 'add':
        foreign = target_batch if target_batch != identifier else None
        reviewed = reviewed_proposal(root,report,expected,source,target,kind,foreign,target_revision,extra)
        if not isinstance(token, str) or token != reviewed['token']: raise li.Conflict('Review this exact relationship before saving it.')
        link = dict(id=link_id(source,target,kind,foreign),source=source,target=target,type=kind)
        if foreign:
            if not isinstance(target_revision,str): raise li.Conflict('Review the target batch before saving.')
            link.update(target_batch=foreign,target_name=reviewed['target']['name'],target_type=reviewed['target']['type'],target_batch_title=reviewed['target']['batch_title'])
        link.update(reviewed['details'])
        # A repeated reviewed save after a lost response does not duplicate a link.
        if any(saved['id']==link['id'] for saved in state['links']): return dict(**li.read(root,identifier), already_saved=True)
        if foreign and reviewed['current_target_revision'] != target_revision:
            raise li.Conflict('Target batch changed. Refresh relationship targets and review again.')
    if operation == 'add-links':
        proposal = link_proposal(report, state, expected, source)
        if not isinstance(token, str) or token != proposal['token']:
            raise li.Conflict('Review these relationships again before saving them.')
        if not proposal['targets']: raise ValueError('No mentioned records to relate')
    if revision != expected: raise li.Conflict('This batch changed. Reopen it before changing relationships.')
    before = copy.deepcopy(state['links'])
    if operation == 'add':
        if len(before) >= MAX_LINKS: raise ValueError('Use at most 500 relationships per batch')
        state['links'].append(link)
    elif operation == 'add-links':
        # One step: every reviewed link, or none if the batch has no room.
        if len(before) + len(proposal['targets']) > MAX_LINKS: raise ValueError('Use at most 500 relationships per batch')
        state['links'] = before + [dict(id=link_id(source, row['id'], 'related_to'), source=source,
                                        target=row['id'], type='related_to') for row in proposal['targets']]
    elif operation == 'remove':
        if not isinstance(relationship_id,str) or not any(x['id']==relationship_id for x in before): raise ValueError('Choose a saved relationship to remove')
        state['links'] = [x for x in before if x['id'] != relationship_id]
    elif operation == 'describe':
        # Dates and a note on a saved link: the link itself, its endpoints and
        # its kind, cannot change here, so there is nothing to review.
        if not isinstance(relationship_id,str) or not any(x['id']==relationship_id for x in before): raise ValueError('Choose a saved relationship to describe')
        words = details(extra)
        state['links'] = [({**{k: v for k, v in x.items() if k not in DETAILS}, **words} if x['id'] == relationship_id else x) for x in before]
        if state['links'] == before: return dict(**li.read(root,identifier), already_saved=True)
    elif operation in ('undo', 'redo'):
        if not state[operation]: raise ValueError('No relationship change to '+operation)
        state['redo' if operation=='undo' else 'undo'].append(before)
        state['links'] = state[operation].pop()
    else: raise ValueError('Unknown relationship operation')
    if operation in ('add','add-links','remove','describe'):
        state['undo'] = (state['undo']+[before])[-HISTORY:];state['redo'] = []
    if operation == 'add' and foreign: state['version'] = 2
    path = folder / '.import' / 'relationships.json'
    size = len((json.dumps(state,indent=2,ensure_ascii=False)+'\n').encode('utf-8'))
    total = sum(p.stat().st_size for row in li.list_batches(root)['batches'] for _,p in li.tree_files(li.batch_folder(root,row['id'],row['trash'])))
    if size > MAX_BYTES or total-(path.stat().st_size if path.exists() else 0)+size > li.MAX_STORE: raise ValueError('Relationship storage budget exceeded')
    atomic_write_json(str(path),state)
    return dict(**li.read(root,identifier), already_saved=False)


def relationship_context(root, report, state):
    """Resolve links without making missing targets invalidate the owning batch.

    Scan bounded import metadata, never recursively call li.read. A corrupt unrelated
    batch is reported and omitted, so users can still remove or recover dangling links.
    """
    catalog = {}; warnings = []; saved_states = {}
    for row in li.list_batches(root)['batches']:
        key = row['id']
        if row.get('error'):
            warnings.append(dict(batch_id=key,message='Batch unavailable; repair or restore its backup.'))
            continue
        try:
            folder = li.batch_folder(root,key,row['trash'])
            other_report = report if key == report['id'] else li.report_at(folder)
            other_state = state if key == report['id'] else read_state(folder,other_report)
            records = []
            for page in typed_rows(other_report).values():
                records.append(dict(id=page['id'],title=page['title'],entity_type=page['entity_type'],aliases=page.get('aliases',[]),
                                    source_name=other_report['files'][page['source']]['name'],row=page['row']))
            catalog[key] = dict(id=key,title=row['title'],trash=row['trash'],records=records)
            saved_states[key] = other_state
        except (OSError,ValueError,KeyError,TypeError):
            warnings.append(dict(batch_id=key,message='Relationship metadata unavailable; repair or restore its backup.'))
    unavailable = {item['batch_id'] for item in warnings}
    def endpoint(batch_id,page_id,fallback=None):
        batch = catalog.get(batch_id)
        page = next((p for p in batch['records'] if p['id']==page_id),None) if batch else None
        status = ('trashed' if batch['trash'] else 'active') if page else ('unavailable' if batch_id in unavailable else 'missing')
        return dict(batch_id=batch_id,id=page_id,name=page['title'] if page else (fallback or {}).get('target_name','Missing record'),
                    type=page['entity_type'] if page else (fallback or {}).get('target_type',''),
                    batch_title=batch['title'] if batch else (fallback or {}).get('target_batch_title',batch_id),status=status)
    links=[]
    for owner,owned in saved_states.items():
        for link in owned['links']:
            destination=link.get('target_batch',owner)
            if owner != report['id'] and destination != report['id']: continue
            links.append(dict(id=link['id'],owner=owner,type=link['type'],source=endpoint(owner,link['source']),target=endpoint(destination,link['target'],link),
                              **{key: link[key] for key in DETAILS if key in link}))
    return dict(batches=list(catalog.values()),links=links,warnings=warnings)
