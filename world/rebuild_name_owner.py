"""Explicit, reversible release proposals for copied names without a destination."""
import copy
from pathlib import Path


def choose(folder, state, payload):
    from .rebuild_identity import project, review_state
    from .rebuild_drafts import signature
    resolution, version = payload.get('name_resolution'), payload.get('review_version')
    if resolution not in ('release', 'keep') or type(version) is not int or version < 0:
        raise ValueError('Choose whether to keep the copied name or review its release, with a valid review version')
    report = (project(state) or {}).get('reference_impact') or {}
    row = next((r for r in report.get('rows', []) if r['location'] == payload.get('location')), None)
    if not row or not row.get('can_review_name_owner'):
        raise ValueError('Only a settlement name owner without a confirmed destination can be released')
    decisions = dict(state.get('name_owner_decisions') or {})
    desired = 'release' if resolution == 'release' else None
    if decisions.get(row['feature_id']) == desired: return
    review = copy.deepcopy(review_state(state))
    if review['version'] != version:
        raise RuntimeError('The match review changed elsewhere. Refresh drafts before reviewing name ownership.')
    if desired:
        evidence = report.get('name_evidence') or {}
        application = evidence.get('application') or {}
        if (application.get('version') != 1 or evidence.get('generation_baseline', {}).get('status') != 'verified'
                or signature(Path(folder)/'world') != application.get('signature')):
            raise RuntimeError('Build a fresh comparison with verified naming evidence before releasing a copied name.')
        decisions[row['feature_id']] = desired
    else: decisions.pop(row['feature_id'], None)
    review['version'] += 1
    state.update(name_owner_decisions=decisions, identity_review=review,
                 cleared_reference_selections=len(state.get('reference_selections') or {}), reference_selections={})
