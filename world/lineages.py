"""Author-editable faith origins and language-family trees.

Known family assignments group a world's speech communities; they do not
assert a historical ancestor between unrelated naming families. Authored
branches are canon edits and survive regeneration with their stable IDs.
"""
from __future__ import annotations

import copy
import re

MAX_NODES = 500
KINDS = {'religions': ('Faith', 'Folk', 'Organized', 'Sect', 'Heresy', 'Cult'),
         'languages': ('Family', 'Proto-language', 'Language', 'Dialect')}


def _text(value, limit=120):
    return str(value or '').strip()[:limit]


def clean_overrides(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError('Lineages must contain religion and language trees')
    result = {}
    for kind in KINDS:
        record = value.get(kind) or {}
        if not isinstance(record, dict):
            raise ValueError('Invalid lineage edits')
        added, edits = record.get('added') or [], record.get('edits') or {}
        if not isinstance(added, list) or not isinstance(edits, dict) or len(added) + len(edits) > MAX_NODES:
            raise ValueError('A tree supports at most 500 branches and edits')
        cleaned = {'added': [], 'edits': {}}
        def fields(row, new=False):
            if not isinstance(row, dict):
                raise ValueError('Each branch must have a name and parents')
            out = {}
            for key in ('name', 'kind', 'description'):
                if key in row:
                    out[key] = _text(row[key], 2000 if key == 'description' else 120)
            if new and not out.get('name'):
                raise ValueError('Give the new branch a name')
            if 'kind' in out and out['kind'] not in KINDS[kind]:
                raise ValueError('Choose a branch type from this tree')
            if 'parent_ids' in row or new:
                parents = row.get('parent_ids') or []
                if not isinstance(parents, list) or len(parents) > 4 or not all(isinstance(p, str) for p in parents):
                    raise ValueError('Choose up to four parent branches')
                out['parent_ids'] = list(dict.fromkeys(parents))
            return out
        ids = set()
        for row in added:
            identifier = _text(row.get('id')) if isinstance(row, dict) else ''
            if not re.fullmatch(r'author_[a-zA-Z0-9_-]{1,80}', identifier) or identifier in ids:
                raise ValueError('New branches need unique author IDs')
            ids.add(identifier)
            cleaned['added'].append({'id': identifier, **fields(row, True)})
        for identifier, row in edits.items():
            if not isinstance(identifier, str) or len(identifier) > 120:
                raise ValueError('Invalid branch identity')
            cleaned['edits'][identifier] = fields(row)
        result[kind] = cleaned
    return result


def base(lore, names):
    from .names import family_label
    religions = [{'id': str(r.get('id') or r['name']), 'name': r['name'],
                  'kind': r.get('kind') or 'Faith', 'parent_ids': list(r.get('parent_ids') or []),
                  'description': r.get('description') or '',
                  'suggested': r.get('canon_status') not in ('author_canon', 'canon'),
                  # A generated faith question the author has not answered:
                  # the tree calls it one, as the Compendium does.
                  'question': (r.get('canon_status') not in ('author_canon', 'canon')
                               and not r.get('primary_doctrine')
                               and str(r['name']).startswith('Faith question for ')),
                  'followers': list(r.get('followers') or [])}
                 for r in lore.get('religions') or [] if r.get('name') and r.get('source') != 'lineage-author']
    languages, families = [], {}
    cultures = {c.get('id'): c for c in lore.get('cultures') or []}
    for index, realm in enumerate(lore.get('realms') or [], 1):
        key = f'C{index}'
        family = (names.get('languages') or {}).get(key)
        if not family:
            continue
        root = 'family:' + str(family)
        families[root] = {'id': root, 'name': family_label(family), 'kind': 'Family', 'parent_ids': [],
                          'description': 'Naming family used by these speech communities.', 'suggested': False}
        culture = cultures.get(realm.get('culture_id')) or {}
        languages.append({'id': 'language:' + str(realm.get('id') or key),
                          'name': culture.get('naming_language') or f"{family_label(family)} of {realm.get('name') or key}",
                          'kind': 'Language', 'parent_ids': [root], 'description': '',
                          'suggested': False, 'realm_id': realm.get('id'), 'naming_family': family})
    return {'religions': religions, 'languages': [*families.values(), *languages]}


def build(lore, names=None, overrides=None, *, strict=False, religion_renames=None):
    nodes = base(lore, names or {})
    edits = clean_overrides(overrides)
    warnings = []
    for kind, rows in nodes.items():
        record = edits.get(kind) or {}
        rows.extend({**copy.deepcopy(row), 'suggested': False, 'authored': True}
                    for row in record.get('added') or [])
        by_id = {row['id']: row for row in rows}
        if len(rows) != len(by_id) or len(rows) > MAX_NODES:
            raise ValueError('Tree branch IDs must be unique; at most 500 nodes are supported')
        for identifier, fields in (record.get('edits') or {}).items():
            if identifier not in by_id:
                warnings.append(f'An edited {kind} branch is absent from this world: {identifier}')
                continue
            by_id[identifier].update(copy.deepcopy(fields))
            by_id[identifier]['authored'] = True
        if kind == 'religions':
            for row in rows:
                renamed = (religion_renames or {}).get(row['id'])
                if renamed:
                    row['name'] = _text(renamed)
                    row['authored'] = True
        for row in rows:
            missing = [p for p in row['parent_ids'] if p not in by_id]
            if missing and strict:
                raise ValueError('A parent branch no longer exists. Choose an existing parent.')
            if missing:
                warnings.append(f"{row['name']} has a missing parent; shown as a root until relinked.")
                row['parent_ids'] = [p for p in row['parent_ids'] if p in by_id]
        # Iterative topological sort avoids recursion limits on uploaded trees.
        pending = set(by_id)
        resolved = set()
        while pending:
            ready = {i for i in pending if set(by_id[i]['parent_ids']) <= resolved}
            if not ready:
                raise ValueError('A hierarchy cannot contain a cycle or be its own ancestor')
            pending -= ready
            resolved |= ready
    return {'trees': nodes, 'warnings': warnings, 'kinds': {k: list(v) for k, v in KINDS.items()}}


def apply(lore, overrides, names=None, religion_renames=None):
    record = clean_overrides(overrides)
    if not any(r.get('added') or r.get('edits') for r in record.values()):
        return
    tree = build(lore, names, record, religion_renames=religion_renames)
    existing = {str(r.get('id') or r.get('name')): r for r in lore.get('religions') or []}
    for node in tree['trees']['religions']:
        row = existing.get(node['id'])
        if row is None:
            row = {'id': node['id'], 'source': 'lineage-author', 'canon_status': 'author_canon',
                   'followers': [], 'field_status': {'name': 'author'}}
            lore.setdefault('religions', []).append(row)
        if node.get('authored'):
            row.update({key: node.get(key) for key in ('name', 'kind', 'parent_ids', 'description')})
            from .lore_status import mark_author_fields
            mark_author_fields(row, (record.get('religions', {}).get('edits', {}).get(node['id']) or {}).keys())
            if (religion_renames or {}).get(node['id']):
                mark_author_fields(row, ['name'])
    lore['lineages'] = tree
