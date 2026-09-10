"""Reviewed release of copied name choices from regenerated settlement IDs.

This overlay corrects generated lore in memory, before author overrides. It never
rewrites generation provenance or pins the released name as an author choice.
A fresh generation retires the overlay; revisions and backups retain it.
"""
import copy
import json
from pathlib import Path

FILE = 'world_name_reconciliation.json'
LIMIT = 1024 * 1024


def apply(directory, lore, baseline):
    from .lore_override import _rewrite_references
    from .rebuild_name_review import ID, name
    path = Path(directory)/FILE
    names = copy.deepcopy(baseline.get('lore_names') or {})
    if not path.exists() and not path.is_symlink(): return lore, names
    try:
        if path.is_symlink(): raise ValueError()
        with path.open('rb') as stream: raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT: raise ValueError()
        value = json.loads(raw)
        if (not isinstance(value, dict) or value.get('version') != 1
                or baseline.get('status') != 'verified'
                or value.get('baseline_files') != baseline.get('files')): raise ValueError()
        restored = value.get('restored_cities')
        if not isinstance(restored, dict) or not restored: raise ValueError()
        subs = {}
        for key, label in restored.items():
            if (not ID.fullmatch(key) or not name(label)
                    or baseline['generated_names'].get('cities', {}).get(key) != label
                    or key not in names.get('cities', {})): raise ValueError()
            old = names['cities'][key]
            if old != label: subs[old] = label
            names['cities'][key] = label
        result = copy.deepcopy(lore)
        _rewrite_references(result, subs)
        return result, names
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        raise RuntimeError('The saved name reconciliation no longer matches its generation baseline. Restore its revision or rebuild this copy before editing lore.') from error
