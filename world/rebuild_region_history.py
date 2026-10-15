"""Bounded natural-region identity evidence from complete, same-grid footprints.

An ID is a rank, not identity. Any sufficient shared ground, including an
ambiguous split or merge, suppresses release. Resolution transitions stay open.
"""
from io import BytesIO
from pathlib import Path
import hashlib
import re
import uuid
import zipfile
import zlib

import numpy as np

from .freshness import digest
from .name_continuity import REGION_MAP, REGION_OVERLAP
from .rebuild_continuity import _position

MAX_CELLS = 2_000_000
MAX_ARRAY_BYTES = MAX_CELLS * 8 + 4096
MAX_SUBJECTS = 4096
ID_PATTERN = r'phys_[0-9]{4}'


def _array(archive, name):
    member = archive.getinfo(name + '.npy')
    if member.file_size > MAX_ARRAY_BYTES:
        raise ValueError('Natural-region raster exceeds its input bound')
    raw = archive.read(member)
    stream = BytesIO(raw)
    version = np.lib.format.read_magic(stream)
    if version == (1, 0):
        shape, _order, dtype = np.lib.format.read_array_header_1_0(stream)
    elif version == (2, 0):
        shape, _order, dtype = np.lib.format.read_array_header_2_0(stream)
    else:
        raise ValueError('Unsupported natural-region array version')
    if (len(shape) != 2 or any(size <= 0 for size in shape) or shape[0] * shape[1] > MAX_CELLS
            or dtype.kind not in 'biu' or dtype.itemsize > 8):
        raise ValueError('Invalid natural-region raster dimensions or type')
    return np.load(BytesIO(raw), allow_pickle=False)


def inventory(directory):
    """Require every raster region and land cell to have explicit saved coverage."""
    from .rebuild_geography_history import _read
    try:
        data = _read(directory, 'physiography.json')
        rows = data['regions']
        if (type(data.get('schema_version')) is not int or data['schema_version'] != 1
                or not isinstance(rows, list) or len(rows) > MAX_SUBJECTS
                or type(data.get('region_count')) is not int or data['region_count'] != len(rows)):
            raise ValueError('Invalid natural-region inventory')
        path = Path(directory) / 'world_data.npz'
        if path.is_symlink():
            raise ValueError('Natural-region evidence is a symlink')
        with zipfile.ZipFile(path) as archive:
            raster, land = _array(archive, REGION_MAP), _array(archive, 'land')
        if (raster.dtype.kind not in 'iu' or raster.shape != land.shape
                or not np.isin(land, (0, 1)).all() or (raster < -1).any()
                or (raster >= len(rows)).any() or not np.array_equal(raster >= 0, land.astype(bool))):
            raise ValueError('Incomplete natural-region raster coverage')
        subjects = {}
        flat = raster.reshape(-1)
        named_cells = np.flatnonzero(flat >= 0)
        ordered = named_cells[np.argsort(flat[named_cells], kind='stable')]
        counts = np.bincount(flat[named_cells].astype(np.int64), minlength=len(rows))
        offsets = np.concatenate(([0], np.cumsum(counts)))
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or row.get('id') != f'phys_{index:04d}':
                raise ValueError('Invalid natural-region rank')
            centre = row.get('centroid')
            position = _position({'lat': centre.get('latitude_deg'), 'lon': centre.get('longitude_deg')}) if isinstance(centre, dict) else None
            name = row.get('name')
            cells = ordered[offsets[index]:offsets[index + 1]]
            if (position is None or type(row.get('cells')) is not int or row['cells'] != len(cells)
                    or not len(cells) or name is not None and (
                        not isinstance(name, str) or not name.strip() or len(name) > 200)):
                raise ValueError('Invalid natural-region subject')
            subjects[row['id']] = dict(id=row['id'], bucket='physiography', name=name,
                position=list(position), cells=len(cells),
                footprint=hashlib.sha256(cells.astype('<i8').tobytes()).hexdigest())
        return dict(shape=list(raster.shape), subjects=subjects), raster
    except (OSError, ValueError, KeyError, TypeError, RecursionError, zipfile.BadZipFile,
            zlib.error, EOFError, RuntimeError, NotImplementedError):
        return None, None


def compare(before, after):
    from .rebuild_geography_history import _read
    a, old = inventory(before)
    b, new = inventory(after)
    available = a is not None and b is not None and a['shape'] == b['shape']
    overlaps = []
    if available and a['subjects'] and b['subjects']:
        inside = (old >= 0) & (new >= 0)
        count = len(b['subjects'])
        codes, sizes = np.unique(old[inside].astype(np.int64) * count + new[inside], return_counts=True)
        overlaps = [[f'phys_{int(code) // count:04d}', f'phys_{int(code) % count:04d}', int(size)]
                    for code, size in zip(codes, sizes)]
    old_rows, new_rows = (a or {}).get('subjects', {}), (b or {}).get('subjects', {})
    carried = {left for left, right, size in overlaps
               if size > REGION_OVERLAP * min(old_rows[left]['cells'], new_rows[right]['cells'])}
    try:
        manifest = _read(before, 'world.json')
    except (OSError, ValueError, TypeError):
        manifest = {}
    origin = dict(world=manifest.get('id') or Path(before).name, revision=manifest.get('active_revision'))
    evidence = dict(version=1, method='same-grid-shared-ground', overlap_fraction=REGION_OVERLAP,
        status='recorded' if available else 'unavailable',
        reason='' if available else 'Complete natural-region records and land-covered footprints on the same grid are unavailable; no disappearance is inferred.',
        shapes=dict(before=(a or {}).get('shape'), after=(b or {}).get('shape')),
        before={ident: dict(subject=row, binding=digest(row), source_identity=dict(
            entity_id=uuid.uuid5(uuid.NAMESPACE_URL, digest({**origin, 'subject': row})).hex,
            binding=digest(row))) for ident, row in old_rows.items()},
        after={ident: dict(subject=row, binding=digest(row)) for ident, row in new_rows.items()},
        overlaps=overlaps, unpaired=sorted(set(old_rows) - carried) if available else [])
    evidence['evidence_digest'] = digest(evidence)
    return evidence


def validate(evidence):
    if (not isinstance(evidence, dict) or type(evidence.get('version')) is not int or evidence['version'] != 1
            or evidence.get('method') != 'same-grid-shared-ground'
            or type(evidence.get('overlap_fraction')) is not float or not 0 < evidence['overlap_fraction'] <= 1
            or not isinstance(evidence.get('status'), str) or evidence['status'] not in {'recorded', 'unavailable'}
            or not isinstance(evidence.get('reason'), str) or not isinstance(evidence.get('shapes'), dict)
            or any(not isinstance(evidence.get(side), dict) or len(evidence[side]) > MAX_SUBJECTS for side in ('before', 'after'))
            or not isinstance(evidence.get('overlaps'), list) or len(evidence['overlaps']) > MAX_CELLS
            or not isinstance(evidence.get('unpaired'), list)
            or any(not isinstance(key, str) for key in evidence['unpaired'])
            or len(set(evidence['unpaired'])) != len(evidence['unpaired'])
            or not set(evidence['unpaired']) <= evidence['before'].keys()
            or evidence.get('evidence_digest') != digest({key: value for key, value in evidence.items() if key != 'evidence_digest'})):
        raise ValueError('Invalid saved natural-region comparison')
    for side in ('before', 'after'):
        shape = evidence['shapes'].get(side)
        if shape is not None and (not isinstance(shape, list) or len(shape) != 2
                or any(type(value) is not int or value <= 0 for value in shape) or shape[0] * shape[1] > MAX_CELLS):
            raise ValueError('Invalid saved natural-region grid')
        for ident, record in evidence[side].items():
            row = record.get('subject') if isinstance(record, dict) else None
            if (not isinstance(ident, str) or not re.fullmatch(ID_PATTERN, ident) or not isinstance(row, dict)
                    or row.get('id') != ident or row.get('bucket') != 'physiography'
                    or row.get('name') is not None and (not isinstance(row['name'], str) or not row['name'].strip() or len(row['name']) > 200)
                    or not isinstance(row.get('position'), list) or len(row['position']) != 2
                    or _position(dict(zip(('lat', 'lon'), row['position']))) is None
                    or type(row.get('cells')) is not int or not 0 < row['cells'] <= MAX_CELLS
                    or not re.fullmatch(r'[a-f0-9]{64}', str(row.get('footprint', '')))
                    or record.get('binding') != digest(row)):
                raise ValueError('Invalid saved natural-region subject')
            if side == 'before':
                identity = record.get('source_identity')
                if (not isinstance(identity, dict) or identity.get('binding') != digest(row)
                        or not re.fullmatch(r'[a-f0-9]{32}', str(identity.get('entity_id', '')))):
                    raise ValueError('Invalid saved natural-region identity')
    seen, totals, carried = set(), {'before': {}, 'after': {}}, set()
    for overlap in evidence['overlaps']:
        if (not isinstance(overlap, list) or len(overlap) != 3 or any(not isinstance(key, str) for key in overlap[:2])
                or overlap[0] not in evidence['before'] or overlap[1] not in evidence['after']
                or type(overlap[2]) is not int or overlap[2] <= 0 or tuple(overlap[:2]) in seen):
            raise ValueError('Invalid saved natural-region overlap')
        left, right, size = overlap
        seen.add((left, right))
        for side, ident in (('before', left), ('after', right)):
            totals[side][ident] = totals[side].get(ident, 0) + size
            if totals[side][ident] > evidence[side][ident]['subject']['cells']:
                raise ValueError('Invalid saved natural-region overlap size')
        # The share the event was compared with, so a later retune never
        # invalidates saved history.
        if size > evidence['overlap_fraction'] * min(evidence['before'][left]['subject']['cells'], evidence['after'][right]['subject']['cells']):
            carried.add(left)
    if evidence['status'] == 'recorded':
        if (evidence['shapes'].get('before') is None or evidence['shapes']['before'] != evidence['shapes'].get('after')
                or set(evidence['unpaired']) != set(evidence['before']) - carried):
            raise ValueError('Invalid saved natural-region correspondence')
    elif evidence['unpaired'] or evidence['overlaps']:
        raise ValueError('Unavailable natural-region evidence cannot infer release')


def final_evidence(directory, evidence):
    validate(evidence)
    if evidence['status'] == 'recorded':
        current, _raster = inventory(directory)
        expected = dict(shape=evidence['shapes']['after'], subjects={ident: row['subject'] for ident, row in evidence['after'].items()})
        if current != expected:
            raise RuntimeError('The draft natural-region evidence changed after comparison. Build a fresh draft.')
