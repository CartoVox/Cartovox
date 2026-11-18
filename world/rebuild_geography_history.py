"""Bounded named-site comparisons; missing evidence never proves removal.

These are the measured feature buckets already tracked by name_continuity.
Only an old site with no same-kind candidate within the generator's reach
is released. Nearby ambiguous sites, renamed sites and reused labels stay quiet.
"""
from pathlib import Path
import json
import re
import uuid

from .freshness import digest
from .name_continuity import FEATURE_LISTS, ID_PATTERNS, REACH_KM
from .rebuild_continuity import _distance, _number, _position, metric_record, saved_metric
from .planar_grid import sheet_of

BUCKETS = tuple(row[0] for row in FEATURE_LISTS)
# The summary carries the world's whole lore: 11-15 MB on worlds of every
# default size. The bound only turns away a file no build wrote.
MAX_INPUT_BYTES = 256 * 1024 * 1024
MAX_SUBJECTS = 4096
MAX_PAIR_CHECKS = 1_000_000


def _read(directory, filename):
    path = Path(directory) / filename
    if path.is_symlink():
        raise ValueError('Named geography evidence is a symlink')
    with path.open('rb') as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError('Named geography evidence exceeds its input bound')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('Named geography evidence is malformed')
    return value


def inventory(directory):
    """Explicit empty buckets are covered; absent/partial legacy buckets are not."""
    result = {}
    try:
        saved = _read(directory, 'name_sites.json')
        summary = _read(directory, 'world_summary.json')
        if type(saved.get('schema_version')) is not int or saved['schema_version'] != 2:
            raise ValueError('Named geography sites need schema version 2')
        sites, names = saved['sites'], summary['names']
        if not isinstance(sites, dict) or not isinstance(names, dict):
            raise ValueError('Named geography inventories are malformed')
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {bucket: None for bucket in BUCKETS}
    sheet = sheet_of(directory)
    for bucket in BUCKETS:
        points, labels = sites.get(bucket), names.get(bucket)
        if (not isinstance(points, dict) or not isinstance(labels, dict)
                or points.keys() != labels.keys() or len(points) > MAX_SUBJECTS):
            result[bucket] = None
            continue
        rows = {}
        for ident, point in points.items():
            name = labels[ident]
            position = (_position({'lat': point[0], 'lon': point[1]}, sheet)
                        if isinstance(point, list) and len(point) == 2 else None)
            if (not isinstance(ident, str) or not re.fullmatch(ID_PATTERNS[bucket], ident) or not isinstance(name, str)
                    or not name.strip() or len(name) > 200 or position is None):
                rows = None
                break
            rows[ident] = dict(id=ident, name=name, bucket=bucket, position=list(position))
        result[bucket] = rows
    return result


def compare(before, after):
    old, new = inventory(before), inventory(after)
    try:
        manifest = _read(before, 'world.json')
        measure = metric_record(_read(before, 'world_config.json'))
    except (OSError, ValueError, TypeError, RecursionError):
        manifest, measure = {}, {"radius_km": None}
    metric = saved_metric(measure)
    origin = dict(world=manifest.get('id') or Path(before).name,
                  revision=manifest.get('active_revision'))
    buckets = {}
    for bucket in BUCKETS:
        a, b = old[bucket], new[bucket]
        available = (a is not None and b is not None and metric is not None
                     and len(a) * len(b) <= MAX_PAIR_CHECKS)
        unpaired = []
        if available:
            for ident, subject in a.items():
                # An ambiguous nearby candidate is also enough to stay quiet.
                if not any(_distance(subject['position'], row['position'], metric) <= REACH_KM[bucket]
                           for row in b.values()):
                    unpaired.append(ident)
        records = {ident: dict(subject=subject, binding=digest(subject), source_identity=dict(
            entity_id=uuid.uuid5(uuid.NAMESPACE_URL, digest({**origin, 'subject': subject})).hex,
            binding=digest(subject))) for ident, subject in (a or {}).items()}
        buckets[bucket] = dict(status='recorded' if available else 'unavailable', reach_km=REACH_KM[bucket],
            reason='' if available else 'Named sites, labels, radius or bounded comparison coverage are unavailable; no disappearance is inferred.',
            before=records, after={ident: dict(subject=row, binding=digest(row)) for ident, row in (b or {}).items()},
            unpaired=sorted(unpaired))
    from .rebuild_region_history import compare as compare_regions
    from .rebuild_power_history import compare as compare_powers
    evidence = dict(version=1, method='no-same-kind-site-within-reach', **measure,
                    buckets=buckets, natural_regions=compare_regions(before, after), powers=compare_powers(before, after))
    evidence['evidence_digest'] = digest(evidence)
    return evidence


def validate(evidence):
    if (not isinstance(evidence, dict) or type(evidence.get('version')) is not int
            or evidence['version'] != 1 or not isinstance(evidence.get('buckets'), dict)
            or evidence.get('method') != 'no-same-kind-site-within-reach'
            or not evidence['buckets'] or not set(evidence['buckets']) <= set(BUCKETS)
            or evidence.get('evidence_digest') != digest({k: v for k, v in evidence.items() if k != 'evidence_digest'})):
        raise ValueError('Invalid saved named-geography comparison')
    if 'natural_regions' in evidence:
        from .rebuild_region_history import validate as validate_regions
        validate_regions(evidence['natural_regions'])
    if 'powers' in evidence:
        from .rebuild_power_history import validate as validate_powers
        validate_powers(evidence['powers'])
    metric = saved_metric(evidence)
    for bucket, event in evidence['buckets'].items():
        if (not isinstance(event, dict) or not isinstance(event.get('status'), str)
                or event['status'] not in {'recorded', 'unavailable'}
                or any(not isinstance(event.get(side), dict) for side in ('before', 'after'))
                or any(len(event[side]) > MAX_SUBJECTS for side in ('before', 'after'))
                or _number(event.get('reach_km')) is None or _number(event['reach_km']) <= 0
                or event['status'] == 'recorded' and (
                    metric is None
                    or len(event['before']) * len(event['after']) > MAX_PAIR_CHECKS)
                or not isinstance(event.get('reason'), str)
                or not isinstance(event.get('unpaired'), list)
                or any(not isinstance(key, str) for key in event['unpaired'])
                or len(set(event['unpaired'])) != len(event['unpaired'])
                or not set(event['unpaired']) <= event['before'].keys()
                or event['status'] == 'unavailable' and event['unpaired']):
            raise ValueError('Invalid saved named-geography coverage')
        for side in ('before', 'after'):
            for ident, row in event[side].items():
                subject = row.get('subject') if isinstance(row, dict) else None
                if (not isinstance(ident, str) or not isinstance(subject, dict) or subject.get('id') != ident or subject.get('bucket') != bucket
                        or not re.fullmatch(ID_PATTERNS[bucket], ident)
                        or not isinstance(subject.get('name'), str) or not subject['name'].strip() or len(subject['name']) > 200
                        or not isinstance(subject.get('position'), list) or len(subject['position']) != 2
                        or _position(dict(zip(('lat', 'lon'), subject['position']))) is None
                        or row.get('binding') != digest(subject)):
                    raise ValueError('Invalid saved named-geography subject')
                if side == 'before':
                    identity = row.get('source_identity')
                    if (not isinstance(identity, dict) or identity.get('binding') != digest(subject)
                            or not re.fullmatch(r'[a-f0-9]{32}', str(identity.get('entity_id', '')))):
                        raise ValueError('Invalid saved named-geography identity')
        for ident in event['unpaired']:
            if any(_distance(event['before'][ident]['subject']['position'], row['subject']['position'],
                       metric) <= _number(event['reach_km']) for row in event['after'].values()):
                raise ValueError('Invalid saved named-geography correspondence')


def final_evidence(directory, state):
    evidence = (state.get('report') or {}).get('geography')
    if evidence is None:
        raise RuntimeError('This comparison was made by an earlier version of CartoVox. Build a fresh draft.')
    validate(evidence)
    if 'natural_regions' in evidence:
        from .rebuild_region_history import final_evidence as final_regions
        final_regions(directory, evidence['natural_regions'])
    if 'powers' in evidence:
        from .rebuild_power_history import final_evidence as final_powers
        final_powers(directory, evidence['powers'])
    current = inventory(directory)
    for bucket, event in evidence['buckets'].items():
        if event['status'] == 'recorded' and current[bucket] != {
                ident: row['subject'] for ident, row in event['after'].items()}:
            raise RuntimeError('The draft named geography evidence changed after comparison. Build a fresh draft.')
    return evidence
