"""Reviewed directed relationships within one recoverable authored lore batch."""
import copy
import json
from . import lore_import as li
from .map_documents import synchronized
from .manifest import atomic_write_json

TYPES = {
    'related_to': ('Related to', None, None),
    'member_of': ('Member of', {'character'}, {'faction'}),
    'located_in': ('Located in', None, {'place'}),
    'participated_in': ('Participated in', {'character', 'faction'}, {'event'}),
}
MAX_LINKS = 500
MAX_BYTES = 512 * 1024
HISTORY = 20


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


def link_id(source, target, kind):
    return 'relation-'+li.digest(li.encoded([source, kind, target]))[:24]


def read_state(folder, report):
    path = folder / '.import' / 'relationships.json'
    if path.is_symlink() or path.parent.is_symlink(): raise ValueError('Relationship state must not be a symbolic link')
    if not path.exists(): return dict(version=1, links=[], undo=[], redo=[])
    if path.stat().st_size > MAX_BYTES: raise ValueError('Relationship history exceeds 512 KiB')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict) or set(data) != {'version', 'links', 'undo', 'redo'} or type(data['version']) is not int or data['version'] != 1:
        raise ValueError('Unsupported relationship state')
    if not isinstance(data['undo'], list) or not isinstance(data['redo'], list) or len(data['undo'])+len(data['redo']) > HISTORY:
        raise ValueError('Invalid relationship history')
    for links in [data['links'], *data['undo'], *data['redo']]:
        if not isinstance(links, list) or len(links) > MAX_LINKS: raise ValueError('Use at most 500 relationships per batch')
        seen = set()
        for link in links:
            if not isinstance(link, dict) or set(link) != {'id', 'source', 'target', 'type'}: raise ValueError('Invalid relationship')
            endpoints(report, link['source'], link['target'], link['type'])
            identifier = link_id(link['source'], link['target'], link['type'])
            if link['id'] != identifier or identifier in seen: raise ValueError('Duplicate or invalid relationship identity')
            seen.add(identifier)
    return data


def export_records(report, state):
    prefix = 'imported_'+report['id']+'_'
    return [dict(id=report['id']+'_'+link['id'], source=prefix+link['source'], target=prefix+link['target'], type=link['type']) for link in state['links']]


def proposal(report, revision, source, target, kind):
    a, b = endpoints(report, source, target, kind)
    return dict(token=li.digest(li.encoded([report['id'], revision, source, target, kind])), revision=revision,
                source=dict(id=source, name=a['title'], type=a['entity_type']),
                target=dict(id=target, name=b['title'], type=b['entity_type']), type=kind, label=TYPES[kind][0])


@synchronized
def preview(root, identifier, expected, source, target, kind):
    folder = li.batch_folder(root, identifier)
    revision = li.revision(folder)
    if revision != expected: raise li.Conflict('This batch changed. Reopen it before reviewing relationships.')
    report = li.report_at(folder)
    read_state(folder, report)
    return proposal(report, revision, source, target, kind)


@synchronized
def change(root, identifier, expected, *, operation='add', source=None, target=None, kind=None, token=None, relationship_id=None):
    folder = li.batch_folder(root, identifier)
    revision = li.revision(folder); report = li.report_at(folder); state = read_state(folder, report)
    if operation == 'add':
        reviewed = proposal(report, expected, source, target, kind)
        if not isinstance(token, str) or token != reviewed['token']: raise li.Conflict('Review this exact relationship before saving it.')
        link = dict(id=link_id(source,target,kind),source=source,target=target,type=kind)
        # A repeated reviewed save after a lost response does not duplicate a link.
        if link in state['links']: return dict(**li.read(root,identifier), already_saved=True)
    if revision != expected: raise li.Conflict('This batch changed. Reopen it before changing relationships.')
    before = copy.deepcopy(state['links'])
    if operation == 'add':
        if len(before) >= MAX_LINKS: raise ValueError('Use at most 500 relationships per batch')
        state['links'].append(link)
    elif operation == 'remove':
        if not isinstance(relationship_id,str) or not any(x['id']==relationship_id for x in before): raise ValueError('Choose a saved relationship to remove')
        state['links'] = [x for x in before if x['id'] != relationship_id]
    elif operation in ('undo', 'redo'):
        if not state[operation]: raise ValueError('No relationship change to '+operation)
        state['redo' if operation=='undo' else 'undo'].append(before)
        state['links'] = state[operation].pop()
    else: raise ValueError('Unknown relationship operation')
    if operation in ('add','remove'):
        state['undo'] = (state['undo']+[before])[-HISTORY:];state['redo'] = []
    path = folder / '.import' / 'relationships.json'
    size = len((json.dumps(state,indent=2,ensure_ascii=False)+'\n').encode('utf-8'))
    total = sum(p.stat().st_size for row in li.list_batches(root)['batches'] for _,p in li.tree_files(li.batch_folder(root,row['id'],row['trash'])))
    if size > MAX_BYTES or total-(path.stat().st_size if path.exists() else 0)+size > li.MAX_STORE: raise ValueError('Relationship storage budget exceeded')
    atomic_write_json(str(path),state)
    return dict(**li.read(root,identifier), already_saved=False)
