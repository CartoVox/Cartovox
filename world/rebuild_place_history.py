"""Bounded accepted-rebuild evidence for named generated places without notes.

Comparisons supply correspondence; positional IDs never establish identity here.
The ledger is prepared in the private target, then published with that directory.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re

from .freshness import digest
from .manifest import atomic_write_json, load_manifest, set_aside

FILE = 'rebuild_place_history.json'
MAX_EVENTS = 32
MAX_BYTES = 8 * 1024 * 1024


def read_history(directory):
    path = Path(directory) / FILE
    try:
        if path.is_symlink():
            raise ValueError('Rebuild place history must not be a symlink')
        with path.open(encoding='utf-8') as stream:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError('Rebuild settlement history exceeds its saved size bound')
            data = json.load(stream)
    except FileNotFoundError:
        return None
    if (not isinstance(data, dict) or type(data.get('schema_version')) is not int
            or data['schema_version'] != 1 or not isinstance(data.get('events'), list)
            or len(data['events']) > MAX_EVENTS or type(data.get('discarded_events')) is not int
            or data['discarded_events'] < 0):
        raise ValueError('Invalid rebuild settlement history')
    from .rebuild_identity import binding
    seen = set()
    for event in data['events']:
        if (not isinstance(event, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(event.get('draft_id', '')))
                or event['draft_id'] in seen or event.get('status') not in {'recorded', 'unavailable'}
                or any(not isinstance(event.get(key), str) for key in ('source_world_id', 'source_revision', 'target_world_id', 'reason'))
                or any(not isinstance(event.get(key), dict) for key in ('before', 'after'))
                or not isinstance(event.get('unpaired'), list)
                or any(not isinstance(key, str) for key in event['unpaired'])
                or len(set(event['unpaired'])) != len(event['unpaired'])
                or not set(event['unpaired']) <= event['before'].keys()
                or event.get('evidence_digest') != digest({k: v for k, v in event.items() if k != 'evidence_digest'})):
            raise ValueError('Invalid saved rebuild settlement event')
        seen.add(event['draft_id'])
        if 'geography' in event:
            from .rebuild_geography_history import validate
            validate(event['geography'])
        for side in ('before', 'after'):
            for key, row in event[side].items():
                subject = row.get('subject') if isinstance(row, dict) else None
                if (not isinstance(key, str) or not isinstance(subject, dict)
                        or not isinstance(subject.get('id'), str) or not isinstance(subject.get('name'), str)
                        or row.get('binding') != binding(subject)):
                    raise ValueError('Invalid saved rebuild settlement subject')
                if side == 'before':
                    identity = row.get('source_identity')
                    if (not isinstance(identity, dict) or identity.get('binding') != binding(subject)
                            or not re.fullmatch(r'[a-f0-9]{32}', str(identity.get('entity_id', '')))):
                        raise ValueError('Invalid saved rebuild settlement identity')
    return data


def capture(directory, state):
    """Capture the final target after reviewed names/canon, before atomic publication."""
    from .rebuild_identity import binding, inventory, project, subject_key
    report = project(state) or {}
    rows = [row for row in report.get('rows', []) if row.get('category') == 'settlement']
    if report.get('identity_review_version') != 1:
        rows = []  # Older comparisons have no bound settlement identities.
    current = {key: row['subject'] for key, row in inventory(directory).items() if row['category'] == 'settlement'}
    counts = {side: Counter(subject_key('settlement', row[side]) for row in rows if side in row)
              for side in ('before', 'after')}
    before, after, unpaired = {}, {}, []
    unavailable = report.get('identity_review_version') != 1 or bool(report.get('missing_settlement_groups')) or bool(report.get('invalid_records'))
    has_names = bool((report.get('reference_impact') or {}).get('name_transfer_count'))
    for row in rows:
        for side in ('before', 'after'):
            if side not in row:
                continue
            subject = row[side]
            key = subject_key('settlement', subject)
            if counts[side][key] != 1:
                unavailable = True
                continue
            if subject.get('position') is None:
                unavailable = True
            if side == 'before':
                before[key] = {'subject': subject, 'binding': binding(subject), 'source_identity': row['source_identity']}
                if row['status'] == 'original_only' and 'after' not in row:
                    unpaired.append(key)
            else:
                actual = current.get(key)
                # Reviewed name transfers legitimately change only the name.
                expected = {k: v for k, v in subject.items() if not (has_names and k == 'name')}
                observed = {k: v for k, v in (actual or {}).items() if not (has_names and k == 'name')}
                if actual is None or expected != observed:
                    raise RuntimeError('The draft settlement evidence changed after comparison. Build a fresh draft.')
                after[key] = {'subject': actual, 'binding': binding(actual)}
    # Undeclared extra records cannot silently make a frozen disappearance true.
    if set(current) != set(after):
        if report.get('missing_settlement_groups') or report.get('identity_review_version') != 1:
            unavailable = True
        else:
            raise RuntimeError('The draft settlement inventory changed after comparison. Build a fresh draft.')
    event = {'draft_id': state['id'], 'source_world_id': state['source_id'],
             'source_revision': state['submission']['active_revision'], 'target_world_id': (load_manifest(str(directory)) or {}).get('id') or state['target_id'],
             'status': 'unavailable' if unavailable else 'recorded',
             'reason': 'Settlement comparison coverage is incomplete; no disappearance is inferred.' if unavailable else '',
             'before': before, 'after': after, 'unpaired': [] if unavailable else sorted(unpaired)}
    from .rebuild_geography_history import final_evidence
    geography = final_evidence(directory, state)
    if geography is not None:
        event['geography'] = geography
    event['evidence_digest'] = digest(event)
    try:
        data, damaged = read_history(directory), False
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        # A damaged or unreadable history never blocks an accept: it is kept
        # beside the ledger, which starts again from this comparison.
        data, damaged = None, True
    data = data or {'schema_version': 1, 'events': [], 'discarded_events': 0}
    previous = next((row for row in data['events'] if row['draft_id'] == event['draft_id']), None)
    if previous:
        if previous != event:
            raise RuntimeError('This rebuild history event already has different evidence')
        return data
    data['events'].append(event)
    while len(data['events']) > MAX_EVENTS or len((json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')) > MAX_BYTES:
        if len(data['events']) == 1:
            raise ValueError('This rebuild settlement comparison exceeds the saved history size bound')
        data['events'].pop(0)
        data['discarded_events'] += 1
    if damaged:
        set_aside(str(Path(directory) / FILE))
    atomic_write_json(str(Path(directory) / FILE), data)
    return data
