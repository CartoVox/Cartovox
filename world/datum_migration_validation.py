"""Check historical height translations without claiming present-day replay.

The original author edits need not remain unchanged after a migration. Their
recorded hashes identify that historical operation, not the current edits or
terrain. Scientific exports deliberately remove those hashes and edit IDs.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re

FILE = 'terrain_datum_migration.json'
METHOD = 'translate qualified author inputs, then fully resimulate'
SCOPE = ('Historical author-height translations; does not prove current terrain '
         'replay, unchanged author edits, or physical model calibration.')


def _number(value, label):
    if type(value) not in (int, float):
        raise ValueError(f'{label} must be a finite number of metres')
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f'{label} must be a finite number of metres') from error
    if not math.isfinite(result):
        raise ValueError(f'{label} must be a finite number of metres')
    return result


def validate_record(record):
    """Validate schema-1 arithmetic; return a public, explicit allowlist.

    Equality uses the producer's float64 subtraction followed by JSON's round
    trip. No tolerance may conceal a different requested height or datum.
    Unknown/private report keys are never copied into the public projection.
    """
    if not isinstance(record, dict):
        raise ValueError('Datum migration evidence must be an object')
    if type(record.get('schema_version')) is not int or record['schema_version'] != 1:
        raise ValueError('Unsupported datum migration evidence version')
    if record.get('method') != METHOD:
        raise ValueError('Unsupported datum migration method')
    source = _number(record.get('source_world_sea_level_m'), 'Source world sea level')
    target = _number(record.get('world_sea_level_m'), 'Delivered world sea level')
    if source == 0. or target != 0.:
        raise ValueError('Datum migration must translate a nonzero source to sea-zero heights')
    for key in ('original_overrides_sha256', 'converted_overrides_sha256'):
        if not isinstance(record.get(key), str) or not re.fullmatch('[a-f0-9]{64}', record[key]):
            raise ValueError(f'Invalid historical author-edit fingerprint: {key}')
    if not isinstance(record.get('changes'), list):
        raise ValueError('Datum migration changes must be a list')
    changes = []
    seen = set()
    for change in record['changes']:
        if not isinstance(change, dict):
            raise ValueError('Each datum migration change must be an object')
        index, field = change.get('index'), change.get('field')
        if type(index) is not int or index < 0:
            raise ValueError('Datum migration edit indices must be nonnegative integers')
        if field not in ('target_m', 'floor_m', 'ceiling_m'):
            raise ValueError('Datum migration must name an absolute author-height field')
        if (index, field) in seen:
            raise ValueError('Datum migration repeats an author-height change')
        seen.add((index, field))
        before = _number(change.get('before_m'), 'Original author height')
        after = _number(change.get('after_m'), 'Translated author height')
        if after != before-source:
            raise ValueError('Recorded author height does not match the datum translation')
        changes.append(dict(index=index, field=field, before_m=before, after_m=after))
    return dict(schema_version=1, method=METHOD, source_world_sea_level_m=source,
                world_sea_level_m=target, changes=changes, scope=SCOPE)


def read_public_record(root):
    """Read only existing local evidence; do not synthesize a missing history."""
    path = Path(root) / FILE
    if path.is_symlink():
        raise ValueError('Datum migration evidence must not be a symlink')
    if not path.exists():
        return None
    return validate_record(json.loads(path.read_text(encoding='utf-8')))


def current_datum_recorded(config):
    """Check the current settings separately from the historical source recipe."""
    if not isinstance(config, dict):
        raise ValueError('Saved world settings must be an object')
    if 'sea_level_m' not in config:
        return False
    if _number(config['sea_level_m'], 'Current world sea level') != 0.:
        raise ValueError('A migrated world still declares a nonzero delivered sea level')
    return True


def saved_check(root):
    """Expose malformed migration history as an actionable integrity failure."""
    from .scientific_validation import InvariantResult
    evidence = {'file': FILE, 'scope': SCOPE}
    try:
        public = read_public_record(root)
        if public is None:
            return None
        evidence.update(source_world_sea_level_m=public['source_world_sea_level_m'],
                        world_sea_level_m=public['world_sea_level_m'],
                        translated_height_count=len(public['changes']))
        path = Path(root) / 'world_config.json'
        config = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        if not current_datum_recorded(config):
            return InvariantResult('terrain.datum_migration', 'warning',
                'Historical height translations agree; the current world datum is not recorded', evidence)
    except (OSError, ValueError, TypeError, OverflowError) as error:
        return InvariantResult('terrain.datum_migration', 'error', str(error), evidence)
    return InvariantResult('terrain.datum_migration', 'pass',
        'Historical author-height translations agree with their recorded datum; current settings use sea zero', evidence)
