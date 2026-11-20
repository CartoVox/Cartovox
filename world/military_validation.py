"""Check declared military suggestions against shared population and author canon."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .manifest import load_json


def check_saved_military(world_dir, *, local=False, prime=None):
    from .scientific_validation import InvariantResult
    from .population import saved_reference
    from .regiments import MODEL_VERSION, generated, apply, total, clean_overrides
    from .lore_override import get_lore_overrides
    root = Path(world_dir)
    key = 'lore.military_evidence'
    issues = []
    try:
        lore = load_json(root/'world_lore.json')
        declared = lore.get('military_reference')
        if declared is None:
            return InvariantResult(key, 'warning', 'Legacy armies have no shared population budget', {})
        if declared.get('version') != MODEL_VERSION:
            return InvariantResult(key, 'warning', 'Military suggestion model differs from this version', {})
        if not (root/'world_summary.json').exists():
            return InvariantResult(key, 'warning', 'Summary not retained; military source comparison unavailable', {})
        summary = load_json(root/'world_summary.json')
        division = json.loads((root/'provinces.json').read_text(encoding='utf-8'))
        from .publication_cache import ResultMemo
        partitions = (ResultMemo(root, 'check-population-parcels', read=local)
                      if local or prime is not None else None)
        reference = saved_reference(str(root), summary, lore, independent=True,
                                    flood_memo=partitions, prime_flood=prime is not None)
        saved_population = declared.get('population')
        if reference is not None:
            # Verification text is local availability metadata, not the model.
            expected = {k: v for k, v in reference.items() if k != 'verification'}
            actual = {k: v for k, v in (saved_population or {}).items() if k != 'verification'}
            if expected != actual:
                issues.append('Population reference disagrees with saved ground and recorded routes')
            if summary.get('population_reference') != saved_population:
                issues.append('Summary and lore population references disagree')
        elif saved_population is not None:
            issues.append('Population basis is not supported by a retained reference')
        evidence = {}
        expected_rows = generated(lore, summary, division.get('realms') or {}, summary.get('names'),
                                  population=reference, evidence=evidence)
        for realm_id, row in evidence.items():
            saved = (declared.get('realms') or {}).get(realm_id) or {}
            if any(saved.get(k) != v for k, v in row.items()):
                issues.append(f'{realm_id}: military budget disagrees with reference population or government')
        overrides = get_lore_overrides(str(root)).get('regiments')
        edits = clean_overrides(overrides)['edits']
        ids = {row['id'] for row in expected_rows}
        # A retained author formation is an explicit exception, not evidence
        # for the suggestion. Its unchanged counts cannot be independently
        # regenerated; explicit authored unit edits can still be checked.
        for row in lore.get('regiments') or []:
            if row.get('retained_author_formation') and row['id'] in edits and row['id'] not in ids:
                expected_rows.append(copy.deepcopy(row))
        expected_lore = {**lore, 'regiments': expected_rows}
        apply(expected_lore, overrides, summary.get('names'))
        expected_by_id = {row['id']: row for row in expected_lore['regiments']}
        actual_rows = lore.get('regiments') or []
        if len(actual_rows) != len({row['id'] for row in actual_rows}) or set(expected_by_id) != {row['id'] for row in actual_rows}:
            issues.append('Military formations disagree with the suggestion and saved author choices')
        for row in actual_rows:
            wanted = expected_by_id.get(row['id']) or {}
            for field in ('units', 'station', 'name', 'notes', 'authored', 'total'):
                if row.get(field) != wanted.get(field):
                    issues.append(f"{row['id']}.{field} disagrees with the suggestion or saved author choices")
            if row.get('total') != total(row.get('kind'), row.get('units') or {}):
                issues.append(f"{row['id']}: personnel total disagrees with its units")
        if (summary.get('lore') or {}).get('regiments') != actual_rows:
            issues.append('Summary and lore military formations disagree')
        missing = reference is None or not (root/'world_data.npz').is_file()
        if partitions is not None and not issues and not missing and partitions.next != partitions.old:
            if prime is None:
                partitions.save()
            else:
                prime.append(partitions)
        return InvariantResult(key, 'error' if issues else 'warning' if missing else 'pass',
            'Military evidence is inconsistent' if issues else 'Military suggestions agree with population and author choices' if not missing
            else 'Military arithmetic agrees; numerical population evidence unavailable',
            {'model_version': MODEL_VERSION, 'formations': len(actual_rows), 'issues': issues})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return InvariantResult(key, 'error', 'Military evidence could not be checked', {'issues': [str(exc)]})
