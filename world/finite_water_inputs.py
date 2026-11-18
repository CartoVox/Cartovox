"""Lossless grid and prepared forcing inputs for finite-water checkpoints.

This serializes the actual inputs, not reconstructed climate/display fields.
Repeated identical forcing steps share a stored group; their original order
and unit-interval amounts remain explicit. Checksums detect corruption, not
authenticity or physical qualification of a supplied scenario.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from types import MappingProxyType
import zipfile

import numpy as np

GRID_ARRAYS = ('cell_area_km2', 'dlon_km', 'lat2d', 'lon2d', 'xyz')
FORCING_NAMES = ('runoff_m3', 'rain_m', 'evaporation_m', 'seepage_m')
INPUT_NAMES = ('input_elevation_m', 'input_land',
               *(f'input_{name}' for name in GRID_ARRAYS), 'forcing_step_index',
               *(f'forcing_{name}' for name in FORCING_NAMES))
STATE_NAMES = ('depth_m', 'origin_depth_m', 'cycle_start_depth_m', 'totals_m3')
DEFAULT_MAX_BYTES = 512 * 1024**2
MAX_CELLS = 5760 * 2880  # current application's configured generation range
MAX_STEPS = 100000


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def update_array(digest, name, array):
    values = np.ascontiguousarray(array)
    digest.update(canonical_json([name, values.shape, values.dtype.str]).encode())
    digest.update(memoryview(values).cast('B'))


def input_digest(descriptor, fields):
    digest = hashlib.sha256(canonical_json({key: value for key, value in descriptor.items() if key != 'sha256'}).encode())
    for name in INPUT_NAMES: update_array(digest, name, fields[name])
    if descriptor['schema_version'] == 2:
        update_array(digest, 'input_sealed', fields['input_sealed'])
    return digest.hexdigest()


def snapshot_grid(grid):
    """Copy the actual Grid fields used by native routing and cell volumes."""
    from .sphere import Grid
    if type(grid) is not Grid or any(getattr(getattr(grid, name), '__func__', None) is not getattr(Grid, name)
                                   for name in ('gradient', 'neighbors8', 'roll_x', 'roll_y')):
        raise ValueError('Finite water persistence requires the recorded Grid implementation')
    values = {'radius_km': float(grid.radius_km), 'dlat_km': float(grid.dlat_km)}
    if not all(math.isfinite(value) and value > 0 for value in values.values()):
        raise ValueError('Finite water grid metrics must be finite and positive')
    shape = (grid.h, grid.w)
    for name in GRID_ARRAYS:
        array = np.array(getattr(grid, name), dtype='<f8', copy=True, order='C')
        wanted = (*shape, 3) if name == 'xyz' else shape
        if array.shape != wanted:
            raise ValueError('Finite water grid fields must match native geometry')
        if not np.isfinite(array).all() or (name in ('cell_area_km2', 'dlon_km') and (array <= 0).any()):
            raise ValueError('Finite water grid fields must be finite with positive metrics')
        array.setflags(write=False); values[name] = array
    return MappingProxyType(values)


def check_limit(max_bytes):
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError('Finite water archive byte budget must be a positive integer')


def pack_inputs(geometry, cycle, *, max_bytes=DEFAULT_MAX_BYTES):
    """Canonical exact groups; refuse oversized copies before stacking."""
    check_limit(max_bytes)
    if geometry.land.size > MAX_CELLS:
        raise ValueError('Finite water dimensions exceed the checkpoint bounds')
    unique = []; indices = []; identities = {}
    if not 0 < len(cycle.steps) <= MAX_STEPS:
        raise ValueError('Finite water forcing step count exceeds the checkpoint bound')
    for step in cycle.steps:
        digest = hashlib.sha256()
        for name in FORCING_NAMES:
            update_array(digest, name, step[name])
        key = digest.digest()
        if key not in identities:
            identities[key] = len(unique); unique.append(step)
        indices.append(identities[key])
    # Reserve bounded scalar metadata and all 17 NPY headers as well as data.
    # Otherwise a maximum-length legal label can create a file its reader
    # refuses at the very same caller-supplied byte budget.
    size = geometry.land.size * (8 * (3 + 1 + 4 + 3 + 4 * len(unique)) + 1) + 80 + len(indices) * 8 + 65536 + 17 * (4096 + 12)
    if geometry.sealed is not None:
        size += geometry.sealed.nbytes + 4096 + 12
    if size > max_bytes:
        raise ValueError('Finite water archive exceeds the configured byte budget')
    fields = {'input_elevation_m': geometry.elevation, 'input_land': geometry.land,
              **{f'input_{name}': geometry.grid_inputs[name] for name in GRID_ARRAYS},
              'forcing_step_index': np.asarray(indices, dtype='<i8'),
              **{f'forcing_{name}': np.stack([step[name] for step in unique]) for name in FORCING_NAMES}}
    if geometry.sealed is not None:
        fields['input_sealed'] = geometry.sealed
    for array in fields.values(): array.setflags(write=False)
    descriptor = {'schema_version': 2 if geometry.sealed is not None else 1, 'grid_radius_km': geometry.grid_inputs['radius_km'],
                  'grid_dlat_km': geometry.grid_inputs['dlat_km'], 'forcing_groups': len(unique)}
    return fields, {**descriptor, 'sha256': input_digest(descriptor, fields)}


def unpack_inputs(context, descriptor, fields):
    """Rebuild native routing from exact fields, never a rendered/rounded map."""
    from .sphere import Grid
    from .depression_storage import StorageGeometry
    from .lake_forcing import StorageCycle
    shape = tuple(context['shape'])
    radius, dlat = descriptor['grid_radius_km'], descriptor['grid_dlat_km']
    if (not all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in (radius, dlat))
            or descriptor.get('schema_version') != (2 if 'input_sealed' in fields else 1)):
        raise ValueError('Saved finite water grid descriptor is malformed')
    indices = fields['forcing_step_index']
    groups = descriptor['forcing_groups']
    if ((indices < 0).any() or (indices >= groups).any()
            or not np.array_equal(np.unique(indices), np.arange(groups))):
        raise ValueError('Saved finite water forcing group order is malformed')
    for name in FORCING_NAMES:
        values = fields[f'forcing_{name}']
        if (not np.isfinite(values).all() or (values < 0).any()
                or (name == 'runoff_m3' and np.any(values[:, ~fields['input_land']]))):
            raise ValueError('Saved finite water forcing must be finite nonnegative native fields')
    paved = fields.get('input_sealed')
    if paved is not None and (not paved.any() or np.any(paved & ~fields['input_land'])):
        raise ValueError('Saved storm drains require a footprint on land')
    grid = Grid(shape[1], shape[0], radius)
    grid.dlat_km = dlat
    for name in GRID_ARRAYS: setattr(grid, name, fields[f'input_{name}'])
    grid.total_area_km2 = float(grid.cell_area_km2.sum())
    geometry = StorageGeometry(grid, fields['input_elevation_m'], fields['input_land'],
                               ocean_level_m=context['ocean_level_m'], sealed=paved)
    prepared = tuple(MappingProxyType({name: fields[f'forcing_{name}'][index]
                                      for name in FORCING_NAMES}) for index in range(groups))
    cycle = StorageCycle(tuple(context['season_names']), tuple(context['season_weights']),
                         context['steps_per_season'], tuple(prepared[index] for index in indices),
                         context['liquid_source'])
    return geometry, cycle


def handle_digest(handle):
    digest = hashlib.sha256()
    while chunk := handle.read(1024 * 1024): digest.update(chunk)
    return digest.hexdigest()


def read_checkpoint(path, *, source_identity, runtime, expected_context=None, max_bytes=DEFAULT_MAX_BYTES):
    """Bounded metadata/header preflight before arrays or native grid allocate."""
    check_limit(max_bytes)
    path = Path(path)
    if path.is_symlink(): raise ValueError('Finite water checkpoint must not be a symbolic link')
    with path.open('rb') as handle:
        before = os.fstat(handle.fileno()); revision = handle_digest(handle); handle.seek(0)
        with zipfile.ZipFile(handle) as archive:
            names = [info.filename for info in archive.infolist()]
            inputs = (*INPUT_NAMES, 'input_sealed') if 'input_sealed.npy' in names else INPUT_NAMES
            expected = {name + '.npy' for name in (*STATE_NAMES, *inputs, 'metadata')}
            if len(names) != len(expected) or set(names) != expected:
                raise ValueError('Finite water checkpoint archive fields are invalid; self-contained schema2 is required')
            headers = {}
            for name in (*STATE_NAMES, *inputs, 'metadata'):
                info = archive.getinfo(name + '.npy')
                with archive.open(info) as member:
                    version = np.lib.format.read_magic(member)
                    reader = { (1, 0): np.lib.format.read_array_header_1_0,
                               (2, 0): np.lib.format.read_array_header_2_0 }.get(version)
                    if reader is None: raise ValueError('Unsupported finite water array header version')
                    shape, _, dtype = reader(member, max_header_size=4096)
                    header_size = member.tell()
                if info.file_size != header_size + math.prod(shape) * dtype.itemsize:
                    raise ValueError('Finite water checkpoint array shape, type or length is invalid')
                headers[name] = shape, dtype
            shape, dtype = headers['metadata']
            if shape != () or dtype.kind != 'U' or not 0 < dtype.itemsize <= 65536:
                raise ValueError('Finite water checkpoint metadata is malformed')
            # Allocate only the bounded scalar metadata before input shapes/limits.
            with archive.open('metadata.npy') as member:
                manifest = json.loads(str(np.lib.format.read_array(member, allow_pickle=False).item()))
            if not isinstance(manifest, dict): raise ValueError('Saved finite water metadata is malformed')
            context, descriptor = manifest.get('context'), manifest.get('inputs')
            if not isinstance(context, dict) or not isinstance(descriptor, dict):
                raise ValueError('Saved finite water native input descriptor is missing')
            if (context.get('schema_version') != 2 or context.get('source_modules') != source_identity
                    or context.get('runtime') != runtime or (expected_context is not None and context != expected_context)):
                raise ValueError('Saved finite water context does not match terrain, forcing, time or solver')
            if descriptor.get('schema_version') != (2 if 'input_sealed' in inputs else 1):
                raise ValueError('Saved finite water footprint and input version disagree')
            shape = context.get('shape'); count = context.get('steps_per_season'); seasons = context.get('season_names')
            groups = descriptor.get('forcing_groups')
            if (not isinstance(shape, list) or len(shape) != 2 or any(type(n) is not int or n <= 0 for n in shape)
                    or math.prod(shape) > MAX_CELLS or type(count) is not int or count <= 0
                    or not isinstance(seasons, list) or not 0 < len(seasons) * count <= MAX_STEPS
                    or type(groups) is not int or not 0 < groups <= len(seasons) * count):
                raise ValueError('Saved finite water dimensions exceed the checkpoint bounds')
            shape = tuple(shape); steps = len(seasons) * count
            weights = context.get('season_weights'); year = context.get('year_seconds'); ocean = context.get('ocean_level_m')
            if (any(type(name) is not str or not name.strip() for name in seasons) or len(set(seasons)) != len(seasons)
                    or not isinstance(weights, list) or len(weights) != len(seasons)
                    or any(type(w) not in (int, float) or not math.isfinite(w) or not 0 < w <= 1 for w in weights)
                    or not math.isclose(math.fsum(weights), 1., rel_tol=0., abs_tol=1e-12)
                    or type(year) not in (int, float) or not math.isfinite(year) or year <= 0
                    or type(ocean) not in (int, float) or not math.isfinite(ocean)
                    or not isinstance(context.get('liquid_source'), str) or not context['liquid_source']):
                raise ValueError('Saved finite water forcing time/source descriptor is malformed')
            for name, (actual, dtype) in headers.items():
                if name == 'metadata': continue
                wanted = ((5, 2) if name == 'totals_m3' else (steps,) if name == 'forcing_step_index'
                          else (*shape, 3) if name == 'input_xyz'
                          else (groups, *shape) if name.startswith('forcing_') else shape)
                wanted_type = np.dtype('bool') if name in ('input_land', 'input_sealed') else np.dtype('<i8') if name == 'forcing_step_index' else np.dtype('<f8')
                if actual != wanted or dtype != wanted_type:
                    raise ValueError('Finite water checkpoint array shape, type or length is invalid')
            if sum(info.file_size for info in archive.infolist()) > max_bytes:
                raise ValueError('Finite water archive exceeds the configured byte budget')
        handle.seek(0)
        with np.load(handle, allow_pickle=False) as archive:
            fields = {name: archive[name] for name in (*STATE_NAMES, *inputs)}
            for value in fields.values(): value.setflags(write=False)
        after = os.fstat(handle.fileno())
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError('Finite water checkpoint changed while loading')
    if descriptor.get('sha256') != input_digest(descriptor, fields):
        raise ValueError('Saved finite water native input checksum disagrees')
    return manifest, fields, revision
