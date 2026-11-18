"""Independent complete-model evidence for generated places of power.

P ranks locate saved rows; proximity, including ambiguous candidates, protects
continuity. An absent or incomplete inventory never establishes disappearance.
"""
from pathlib import Path
import re
import uuid

from .freshness import digest
from .name_continuity import REACH_KM
from .rebuild_continuity import _distance, _number, _position, metric_record, saved_metric
from .planar_grid import sheet_of

MAX_SUBJECTS = 4096
MAX_PAIR_CHECKS = 1_000_000
METHOD = 'complete-model-no-power-within-reach'
REACH = REACH_KM['powers']


def _placed(row):
    """A power as placed. Its prose and labels follow reviewed renames in the
    summary (a story pin's words may name a town), so only their presence
    and kind are cross-checked against the model, not their wording."""
    if not isinstance(row, dict):
        return row
    return {key: '' if isinstance(value, str) and key != 'kind' else value for key, value in row.items()}


def inventory(directory):
    """Cross-check the complete model, summary labels and generated name sites."""
    from .rebuild_geography_history import _read
    try:
        model = _read(directory, 'atlas_source.json')
        summary = _read(directory, 'world_summary.json')
        sites = _read(directory, 'name_sites.json')
        rows = model['fantasy']['regions']
        labels = summary['names']['powers']
        points = sites['sites']['powers']
        if (type(model.get('schema_version')) is not int or model['schema_version'] != 2
                or type(sites.get('schema_version')) is not int or sites['schema_version'] != 2
                or not isinstance(rows, list) or len(rows) > MAX_SUBJECTS
                or not isinstance(labels, dict) or set(labels) != {f'P{i}' for i in range(1, len(rows) + 1)}
                or not isinstance(points, dict)):
            raise ValueError('Incomplete power model or labels')
        # The summary producer omits this key for an explicitly empty model.
        summary_rows = summary.get('places_of_power', [] if not rows else None)
        if not isinstance(summary_rows, list) or list(map(_placed, summary_rows)) != list(map(_placed, rows)):
            raise ValueError('Incomplete power summary')
        sheet = sheet_of(directory)
        result, expected = {}, {}
        for index, row in enumerate(rows, 1):
            ident = f'P{index}'
            name = labels[ident]
            if (not isinstance(row, dict) or _position(row, sheet) is None
                    or not isinstance(row.get('kind'), str) or not row['kind'].strip() or len(row['kind']) > 100
                    or not isinstance(name, str) or not name.strip() or len(name) > 200
                    or 'author_named' in row and type(row['author_named']) is not bool
                    or 'custom_lore' in row and not isinstance(row['custom_lore'], str)):
                raise ValueError('Malformed power record')
            # Cross-check exactly what the saved site producer emits. Even an
            # empty author description marks a custom pin, never a generated
            # identity for this advisory. Older site producers use truthiness.
            position = _position(row, sheet)
            if not (row.get('custom_lore') or row.get('author_named')):
                expected[ident] = position
            if 'custom_lore' not in row and not row.get('author_named'):
                result[ident] = dict(id=ident, bucket='powers', name=name, position=list(position), kind=row['kind'])
        if points.keys() != expected.keys():
            raise ValueError('Incomplete generated power sites')
        for ident, point in points.items():
            position = _position(dict(zip(('lat', 'lon'), point)), sheet) if isinstance(point, list) and len(point) == 2 else None
            # Sites are saved at four decimal places by name_continuity.
            rounded = _position(dict(zip(('lat', 'lon'), [round(value, 4) for value in expected[ident]])), sheet)
            if position is None or position != rounded:
                raise ValueError('Power model and named site disagree')
        return result
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def compare(before, after):
    from .rebuild_geography_history import _read
    a, b = inventory(before), inventory(after)
    try:
        manifest = _read(before, 'world.json')
        measure = metric_record(_read(before, 'world_config.json'))
    except (OSError, ValueError, TypeError, RecursionError):
        manifest, measure = {}, {"radius_km": None}
    metric = saved_metric(measure)
    available = (a is not None and b is not None and metric is not None
                 and len(a) * len(b) <= MAX_PAIR_CHECKS)
    origin = dict(world=manifest.get('id') or Path(before).name, revision=manifest.get('active_revision'))
    evidence = dict(version=1, method=METHOD, **measure, reach_km=REACH,
        status='recorded' if available else 'unavailable',
        reason='' if available else 'Complete power model, summary labels, generated sites, radius or bounded coverage are unavailable; no disappearance is inferred.',
        before={ident: dict(subject=row, binding=digest(row), source_identity=dict(
            entity_id=uuid.uuid5(uuid.NAMESPACE_URL, digest({**origin, 'subject': row})).hex,
            binding=digest(row))) for ident, row in (a or {}).items()},
        after={ident: dict(subject=row, binding=digest(row)) for ident, row in (b or {}).items()},
        unpaired=sorted(ident for ident, row in (a or {}).items() if available and not any(
            _distance(row['position'], other['position'], metric) <= REACH for other in b.values())))
    evidence['evidence_digest'] = digest(evidence)
    return evidence


def validate(evidence):
    if (not isinstance(evidence, dict) or type(evidence.get('version')) is not int or evidence['version'] != 1
            or evidence.get('method') != METHOD
            or _number(evidence.get('reach_km')) is None or _number(evidence['reach_km']) <= 0
            or not isinstance(evidence.get('status'), str) or evidence['status'] not in {'recorded', 'unavailable'}
            or not isinstance(evidence.get('reason'), str)
            or any(not isinstance(evidence.get(side), dict) or len(evidence[side]) > MAX_SUBJECTS for side in ('before', 'after'))
            or not isinstance(evidence.get('unpaired'), list) or any(not isinstance(key, str) for key in evidence['unpaired'])
            or len(set(evidence['unpaired'])) != len(evidence['unpaired'])
            or not set(evidence['unpaired']) <= evidence['before'].keys()
            or evidence.get('evidence_digest') != digest({key: value for key, value in evidence.items() if key != 'evidence_digest'})):
        raise ValueError('Invalid saved power comparison')
    for side in ('before', 'after'):
        for ident, record in evidence[side].items():
            row = record.get('subject') if isinstance(record, dict) else None
            if (not isinstance(ident, str) or not re.fullmatch(r'P[1-9][0-9]*', ident)
                    or not isinstance(row, dict) or row.get('id') != ident or row.get('bucket') != 'powers'
                    or not isinstance(row.get('name'), str) or not row['name'].strip() or len(row['name']) > 200
                    or not isinstance(row.get('kind'), str) or not row['kind'].strip() or len(row['kind']) > 100
                    or not isinstance(row.get('position'), list) or len(row['position']) != 2
                    or _position(dict(zip(('lat', 'lon'), row['position']))) is None
                    or record.get('binding') != digest(row)):
                raise ValueError('Invalid saved power subject')
            if side == 'before':
                identity = record.get('source_identity')
                if (not isinstance(identity, dict) or identity.get('binding') != digest(row)
                        or not re.fullmatch(r'[a-f0-9]{32}', str(identity.get('entity_id', '')))):
                    raise ValueError('Invalid saved power identity')
    if evidence['status'] == 'recorded':
        metric = saved_metric(evidence)
        if metric is None or len(evidence['before']) * len(evidence['after']) > MAX_PAIR_CHECKS:
            raise ValueError('Invalid saved power coverage')
        # Each event is checked against the reach it was compared with, so
        # a later retune never invalidates saved history.
        reach = _number(evidence['reach_km'])
        expected = {ident for ident, record in evidence['before'].items() if not any(
            _distance(record['subject']['position'], other['subject']['position'], metric) <= reach
            for other in evidence['after'].values())}
        if set(evidence['unpaired']) != expected:
            raise ValueError('Invalid saved power correspondence')
    elif evidence['unpaired']:
        raise ValueError('Unavailable power evidence cannot infer release')


def final_evidence(directory, evidence):
    validate(evidence)
    if evidence['status'] == 'recorded' and inventory(directory) != {
            ident: record['subject'] for ident, record in evidence['after'].items()}:
        raise RuntimeError('The draft power evidence changed after comparison. Build a fresh draft.')
