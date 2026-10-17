"""Bounded, revision-safe public finite-water archives and direct readers.

These are exported observations, not resumable forcing/state checkpoints.
Checksums and independent field consistency detect corruption; they do not
authenticate a publisher or independently qualify the underlying simulation.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections import deque
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from types import MappingProxyType
import zipfile

import numpy as np

from .document_lock import document_lock
from .finite_hydrology import (FiniteHydrologyObservation, SCHEMA_VERSION,
    GRAPH_SCHEMA_VERSION, _identity, _source_identity)
from .finite_river_display import FiniteRiverDisplay
from .finite_water_inputs import MAX_CELLS, MAX_STEPS, GRID_ARRAYS, check_limit
from .finite_water_state import (_json, _handle_digest, _file_digest,
    _source_identity as numerical_identity, WaterStateConflict)
from .lake_display import LakeDisplaySelection
from .windows_safe import publish_new, replace_file


MAX_METADATA_BYTES = 8 * 1024**2
DEFAULT_MAX_BYTES = 512 * 1024**2
NATIVE_FLOATS = ('elevation_m', 'water_depth_m', 'origin_depth_m', 'cycle_start_depth_m')
NATIVE_BOOLS = ('land', 'water', 'river_ink', 'channel_exclusion')
DISPLAY_FLOATS = ('end_fraction', 'mean_discharge_m3s', 'drawing_source_area_m2',
                  'drawing_source_cells', 'drawing_convergence')
CSR_NAMES = ('cells', 'edges', 'upstream', 'downstream')


def _schemas(headers):
    """Derive dimensions from bounded independent headers, never metadata claims."""
    shape = headers['finite_land'][0]
    if len(shape) != 2 or any(type(n) is not int or n <= 0 for n in shape) or math.prod(shape) > MAX_CELLS:
        raise ValueError('Finite observation native dimensions are invalid')
    edges = headers['finite_channel_edges'][0]
    volumes = headers['finite_runoff_volume_m3'][0]
    display = headers['finite_display_edge_indices'][0]
    offsets = headers['finite_reach_cells_offsets'][0]
    if (len(edges) != 2 or edges[1] != 2 or not 0 <= edges[0] <= 9 * math.prod(shape)
            or len(volumes) != 2 or volumes[1] != edges[0] or not 0 <= volumes[0] <= MAX_STEPS
            or len(display) != 1 or not 0 <= display[0] <= edges[0]
            or len(offsets) != 1 or not 1 <= offsets[0] <= edges[0] + 1):
        raise ValueError('Finite observation graph dimensions are invalid')
    e, length, d, reaches = edges[0], volumes[0], display[0], offsets[0] - 1
    expected = {**{f'finite_{name}': (shape, '<f8') for name in NATIVE_FLOATS},
        **{f'finite_{name}': (shape, '|b1') for name in NATIVE_BOOLS},
        'finite_lake_id': (shape, '<i4'), 'finite_ocean_level_m': ((), '<f8'),
        'finite_budget_totals_m3': ((5, 2), '<f8'), 'finite_channel_edges': ((e, 2), '<i8'),
        'finite_runoff_volume_m3': ((length, e), '<f8'), 'finite_spill_volume_m3': ((length, e), '<f8'),
        'finite_display_edge_indices': ((d,), '<i8'), 'finite_display_edges': ((d, 2), '<i8'),
        **{f'finite_display_{name}': ((d,), '<f8') for name in DISPLAY_FLOATS},
        **{f'finite_interval_{name}_step': ((length,), '<i8') for name in ('start', 'end')},
        'finite_interval_duration_seconds': ((length,), '<f8'),
        **{f'finite_grid_{name}': ((*shape, 3) if name == 'xyz' else shape, '<f8') for name in GRID_ARRAYS},
        **{f'finite_grid_{name}': ((), '<f8') for name in ('radius_km', 'dlat_km')}}
    for name in CSR_NAMES:
        expected[f'finite_reach_{name}_offsets'] = ((reaches + 1,), '<i8')
        actual = headers[f'finite_reach_{name}'][0]
        bound = e + reaches if name == 'cells' else e if name == 'edges' else 9 * e
        if len(actual) != 1 or not 0 <= actual[0] <= bound:
            raise ValueError('Finite observation reach dimensions are invalid')
        expected[f'finite_reach_{name}'] = (actual, '<i8')
    if set(headers) != set(expected):
        raise ValueError('Finite observation archive fields are invalid')
    for name, (wanted, dtype) in expected.items():
        if headers[name] != (wanted, np.dtype(dtype)):
            raise ValueError('Finite observation array shape or type is invalid: ' + name)
    return shape, e, length, d, reaches


def _metadata(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result: raise ValueError('Duplicate finite observation metadata key')
            result[key] = value
        return result
    def invalid(value): raise ValueError('Nonfinite finite observation metadata')
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    if (not isinstance(value, dict) or type(value.get('observation_schema')) is not int
            or value['observation_schema'] != SCHEMA_VERSION or value.get('schema_version') != GRAPH_SCHEMA_VERSION
            or value.get('model') != 'Finite hydrology observation'
            or value.get('derived_sources') != _source_identity()
            or value.get('numerical_sources') != numerical_identity()):
        raise ValueError('Finite observation schema or source identity is unsupported; regenerate from exact progress')
    for key in ('context_sha256', 'geometry_sha256', 'public_fields_sha256'):
        if type(value.get(key)) is not str or len(value[key]) != 64 or any(c not in '0123456789abcdef' for c in value[key]):
            raise ValueError('Finite observation identity is malformed')
    return value


def _grid(fields):
    from .sphere import Grid
    shape = fields['finite_land'].shape
    grid = Grid(shape[1], shape[0], float(fields['finite_grid_radius_km']))
    for name in (*GRID_ARRAYS, 'dlat_km'): setattr(grid, name, fields['finite_grid_' + name])
    return grid


def _facts(fields, meta, shape, e, length, d, reaches):
    """Independent extensive quantities, endpoint masks, clock, DAG and CSR checks."""
    for name, values in fields.items():
        if values.dtype.kind == 'f' and not np.isfinite(values).all():
            raise ValueError('Finite observation fields must be finite')
    land = fields['finite_land']; z = fields['finite_elevation_m']; depth = fields['finite_water_depth_m']
    area = fields['finite_grid_cell_area_km2'] * 1e6
    for name in ('finite_grid_cell_area_km2', 'finite_grid_dlon_km', 'finite_grid_radius_km', 'finite_grid_dlat_km'):
        if np.any(fields[name] <= 0): raise ValueError('Finite observation grid metrics must be positive')
    for name in ('water_depth_m', 'origin_depth_m', 'cycle_start_depth_m'):
        values = fields['finite_' + name]
        if np.any(values < 0) or np.any(values[~land]):
            raise ValueError('Finite observation depths must be nonnegative land pools')
    ids = fields['finite_lake_id']; wet = depth > 0
    if (not np.array_equal(wet, fields['finite_water']) or not np.array_equal(ids > 0, wet)
            or np.any(ids < 0)):
        raise ValueError('Finite observation endpoint masks disagree')
    pools = meta['lake_snapshot']['pools']
    numbers, counts = np.unique(ids[wet], return_counts=True)
    if [p['id'] for p in pools] != numbers.tolist():
        raise ValueError('Finite observation pool identities disagree')
    # Group once, rather than scanning a million cells for each small pool.
    order = np.argsort(ids[wet], kind='stable'); labels = ids[wet][order]
    _, starts = np.unique(labels, return_index=True)
    heads = (z[wet] + depth[wet])[order]; weights = area[wet][order]; depths = depth[wet][order]
    if starts.size:
        lows = np.minimum.reduceat(heads, starts); highs = np.maximum.reduceat(heads, starts)
        areas = np.add.reduceat(weights, starts); volumes = np.add.reduceat(weights * depths, starts)
        maximum = np.maximum.reduceat(depths, starts)
        for index, pool in enumerate(pools):
            if (type(pool['id']) is not int or type(pool['cell_count']) is not int
                    or pool['cell_count'] != int(counts[index])
                    or not math.isclose(highs[index], lows[index], rel_tol=1e-12, abs_tol=1e-8)):
                raise ValueError('Finite observation pool cells or heads disagree')
            for key, actual in (('level_m', lows[index]), ('head_spread_m', highs[index] - lows[index]),
                    ('area_m2', areas[index]), ('volume_m3', volumes[index]), ('maximum_depth_m', maximum[index])):
                if type(pool[key]) not in (int, float) or not math.isclose(pool[key], actual, rel_tol=1e-12, abs_tol=1e-8):
                    raise ValueError('Finite observation pool quantities disagree')
    volume = math.fsum((area * depth).ravel())
    if not math.isclose(meta['lake_snapshot']['volume_m3'], volume, rel_tol=1e-12, abs_tol=1e-8):
        raise ValueError('Finite observation total lake volume disagrees')
    window = meta['observed_window']; clock = meta['summary']['clock']
    start, end = window['start_step'], window['end_step']
    if (type(start) is not int or type(end) is not int or not 0 <= start <= end <= 2**63 - 1
            or end - start != length or clock['completed_steps'] != end
            or meta['lake_snapshot']['completed_steps'] != end
            or type(window['complete_cycle']) is not bool
            or len(window['intervals']) != length):
        raise ValueError('Finite observation elapsed clock disagrees')
    if (not np.array_equal(fields['finite_interval_start_step'], np.arange(start, end, dtype='<i8'))
            or not np.array_equal(fields['finite_interval_end_step'], np.arange(start + 1, end + 1, dtype='<i8'))):
        raise ValueError('Finite observation interval step fields disagree')
    durations = fields['finite_interval_duration_seconds']
    if np.any(durations <= 0): raise ValueError('Finite observation interval durations must be positive')
    for index, interval in enumerate(window['intervals']):
        if (interval['start_step'] != start + index or interval['end_step'] != start + index + 1
                or interval['duration_seconds'] != durations[index]):
            raise ValueError('Finite observation interval metadata disagrees')
    budget = meta['summary']['budget']; totals = fields['finite_budget_totals_m3']
    values = [math.fsum(pair) for pair in totals]
    initial = math.fsum((area * fields['finite_origin_depth_m']).ravel())
    residual = math.fsum((initial, *totals[:2].ravel(), *(-totals[2:]).ravel(), -volume))
    supply = math.fsum((initial, *totals[:2].ravel()))
    for key, actual in zip(('initial_storage_m3', 'final_storage_m3', 'runoff_m3', 'direct_rain_m3',
                           'evaporation_m3', 'seepage_m3', 'ocean_m3'), (initial, volume, *values)):
        if actual < 0 or not math.isclose(budget[key], actual, rel_tol=1e-12, abs_tol=1e-8):
            raise ValueError('Finite observation cumulative budget disagrees')
    if abs(residual) / max(supply, 1.) > 1e-10:
        raise ValueError('Finite observation cumulative water budget does not close')
    edges = fields['finite_channel_edges']; size = land.size
    if edges.size:
        first, second = edges.T; keys = first * size + second
        if np.any(edges < 0) or np.any(edges >= size) or np.any(first == second) or np.any(np.diff(keys) <= 0):
            raise ValueError('Finite observation channel edges are invalid')
        from .surface_topology import neighbours
        adjacent = neighbours(_grid(fields))
        heads = np.where(land, z, float(fields['finite_ocean_level_m'])).ravel()
        if not np.any(adjacent[:, first] == second, axis=0).all() or np.any(heads[second] > heads[first]):
            raise ValueError('Finite observation dry channel edges must descend adjacent cells')
        # Native-index Kahn check: no optional SciPy dependency in the reader.
        incoming = np.bincount(second, minlength=size)
        outgoing = np.bincount(first, minlength=size)
        offsets = np.r_[0, np.cumsum(outgoing)]
        active = (incoming + outgoing) > 0
        ready = deque(np.flatnonzero(active & (incoming == 0)).tolist())
        visited = 0
        while ready:
            cell = ready.popleft(); visited += 1
            targets = second[offsets[cell]:offsets[cell + 1]]
            incoming[targets] -= 1
            ready.extend(targets[incoming[targets] == 0].tolist())
        if visited != np.count_nonzero(active):
            raise ValueError('Finite observation channel graph contains a cycle')
    runoff = fields['finite_runoff_volume_m3']; spill = fields['finite_spill_volume_m3']
    if np.any(runoff < 0) or np.any(spill < 0) or (e and not np.any(runoff + spill > 0, axis=0).all()):
        raise ValueError('Finite observation edge volumes are invalid')
    rows = {}
    for name in CSR_NAMES:
        offsets = fields[f'finite_reach_{name}_offsets']; values = fields[f'finite_reach_{name}']
        limit = size if name == 'cells' else e if name == 'edges' else reaches
        if offsets[0] != 0 or offsets[-1] != len(values) or np.any(np.diff(offsets) < 0) or np.any(values < 0) or np.any(values >= limit):
            raise ValueError('Finite observation reach CSR is invalid')
        rows[name] = offsets, values
    if (not np.array_equal(np.diff(rows['cells'][0]), np.diff(rows['edges'][0]) + 1)
            or not np.array_equal(np.sort(rows['edges'][1]), np.arange(e))):
        raise ValueError('Finite observation reach paths do not partition the graph')
    # Compare flattened path segments to the independent edge table at once.
    cells = rows['cells'][1]; offsets = rows['cells'][0]
    internal = np.ones(len(cells), dtype=bool); internal[offsets[1:] - 1] = False
    if not np.array_equal(np.column_stack((cells[internal], cells[np.flatnonzero(internal) + 1])), edges[rows['edges'][1]]):
        raise ValueError('Finite observation reach paths and edges disagree')
    starts_at = {}; ends_at = {}
    for index in range(reaches):
        starts_at.setdefault(int(cells[offsets[index]]), []).append(index)
        ends_at.setdefault(int(cells[offsets[index + 1] - 1]), []).append(index)
    for index in range(reaches):
        incoming = ends_at.get(int(cells[offsets[index]]), [])
        outgoing = starts_at.get(int(cells[offsets[index + 1] - 1]), [])
        for name, expected in (('upstream', incoming), ('downstream', outgoing)):
            off, values = rows[name]
            if not np.array_equal(values[off[index]:off[index + 1]], expected):
                raise ValueError('Finite observation reciprocal reach links disagree')
    graph = meta['channel_graph']
    if graph['edge_count'] != e or graph['reach_count'] != reaches:
        raise ValueError('Finite observation graph counts disagree')
    indices = fields['finite_display_edge_indices']; selected = fields['finite_display_edges']
    if np.any(indices < 0) or np.any(indices >= e) or np.any(np.diff(indices) <= 0) or not np.array_equal(selected, edges[indices]):
        raise ValueError('Finite observation river selection disagrees')
    display = meta['river_display']; fractions = fields['finite_display_end_fraction']
    if length:
        if display['start_step'] != end - 1 or display['end_step'] != end or display['model_version'] != 1:
            raise ValueError('Finite observation display clock disagrees')
        rate = (runoff[-1, indices] + spill[-1, indices]) / durations[-1]
        if not np.isfinite(rate).all() or not np.array_equal(rate, fields['finite_display_mean_discharge_m3s']):
            raise ValueError('Finite observation river mean rates disagree')
        policy = display['policy']
        if policy['excluded_sha256'] != hashlib.sha256(fields['finite_channel_exclusion'].tobytes()).hexdigest():
            raise ValueError('Finite observation drawing exclusion identity disagrees')
        for name in ('minimum_drainage_km2', 'minimum_source_cells', 'minimum_convergence', 'minimum_mean_discharge_m3s'):
            if type(policy[name]) not in (int, float) or not math.isfinite(policy[name]) or policy[name] < 0:
                raise ValueError('Finite observation drawing policy is invalid')
    elif d or display['model_version'] is not None:
        raise ValueError('Finite observation cannot invent unelapsed rivers')
    ink = np.zeros(size, dtype=bool)
    if any(np.any(fields['finite_display_' + name] < 0) for name in DISPLAY_FLOATS[2:]):
        raise ValueError('Finite observation drawing proxies must be nonnegative')
    if d:
        first, second = selected.T; ink[first] = True
        if (not land.ravel()[first].all() or wet.ravel()[first].any()
                or fields['finite_channel_exclusion'].ravel()[selected].any()
                or np.any(fractions <= 0) or np.any(fractions > 1)):
            raise ValueError('Finite observation river support or clipping disagrees')
        receiving = wet.ravel()[second] | ~land.ravel()[second]
        head = np.where(land.ravel()[second], z.ravel()[second] + depth.ravel()[second], float(fields['finite_ocean_level_m']))
        endpoint = z.ravel()[first] + (z.ravel()[second] - z.ravel()[first]) * fractions
        if not np.allclose(endpoint[receiving], head[receiving], rtol=1e-12, atol=1e-8) or np.any(fractions[~receiving] != 1):
            raise ValueError('Finite observation river shoreline disagrees')
    if not np.array_equal(ink.reshape(shape), fields['finite_river_ink']):
        raise ValueError('Finite observation river mask disagrees')


@dataclass(frozen=True)
class SavedFiniteObservation:
    _fields: object
    _metadata_json: str
    _descriptor_json: str
    _sha256: str
    finite_river_display: object
    recorded_array_bytes: int
    finite_hydrology_schema: int = SCHEMA_VERSION
    elev = FiniteHydrologyObservation.elev
    land = FiniteHydrologyObservation.land
    water = FiniteHydrologyObservation.water
    lake = FiniteHydrologyObservation.lake
    lake_depth = FiniteHydrologyObservation.lake_depth
    lake_id = FiniteHydrologyObservation.lake_id
    is_river = FiniteHydrologyObservation.is_river
    channel_exclusion_mask = FiniteHydrologyObservation.channel_exclusion_mask
    salt_pan = FiniteHydrologyObservation.salt_pan

    @property
    def finite_water_context_sha256(self): return json.loads(self._metadata_json)['context_sha256']

    def validate(self, grid=None, elevation=None, land=None):
        metadata = _metadata(self._metadata_json)
        if (self.finite_hydrology_schema != SCHEMA_VERSION
                or metadata['public_fields_sha256'] != self._sha256
                or _json({key: value for key, value in metadata.items()
                          if key not in ('public_fields_sha256', 'recorded_array_bytes')}) != self._descriptor_json
                or any(value.flags.writeable for value in self._fields.values())
                or _identity(self._descriptor_json, self._fields) != self._sha256):
            raise ValueError('Saved finite observation public fields changed')
        display = self.finite_river_display; facts = metadata['river_display']
        if (display is None) != (facts['model_version'] is None):
            raise ValueError('Saved finite observation display and endpoint disagree')
        if display is not None and (
                display.context_sha256 != metadata['context_sha256']
                or display.geometry_sha256 != metadata['geometry_sha256']
                or display.start_step != facts['start_step'] or display.end_step != facts['end_step']
                or display.model_version != facts['model_version'] or display.scope != facts['scope']
                or dict(display.selection_policy) != facts['policy']
                or any(not np.array_equal(getattr(display, name), self._fields['finite_display_' + name])
                       for name in ('edge_indices', 'edges', *DISPLAY_FLOATS))
                or any(not np.array_equal(getattr(display, attr), self._fields['finite_' + name])
                       for attr, name in (('native_elevation_m', 'elevation_m'), ('native_land', 'land'),
                                          ('endpoint_depth_m', 'water_depth_m'), ('excluded_mask', 'channel_exclusion')))
                or any(not np.array_equal(display.native_grid_inputs[name], self._fields['finite_grid_' + name])
                       for name in (*GRID_ARRAYS, 'radius_km', 'dlat_km'))):
            raise ValueError('Saved finite observation display and endpoint disagree')
        if grid is not None and ((grid.h, grid.w) != self.land.shape or any(
                not np.array_equal(getattr(grid, name), self._fields['finite_grid_' + name])
                for name in (*GRID_ARRAYS, 'radius_km', 'dlat_km'))):
            raise ValueError('Saved finite observation and rendered grid disagree')
        if elevation is not None and not np.array_equal(elevation, self.elev):
            raise ValueError('Saved finite observation and rendered terrain disagree')
        if land is not None and not np.array_equal(land, self.land):
            raise ValueError('Saved finite observation and rendered land disagree')
        return metadata

    def manifest(self): return self.validate()

    def export_fields(self):
        self.validate()
        metadata = np.frombuffer(self._metadata_json.encode(), dtype='uint8')
        return {**self._fields, 'finite_metadata': metadata}

    def grid(self):
        self.validate()
        return _grid(self._fields)

    def lake_display(self, grid, *, profile='balanced'):
        metadata = self.validate(grid); count = len(metadata['lake_snapshot']['pools'])
        return LakeDisplaySelection(self.water, self.salt_pan, {
            'schema_version': 1, 'profile': 'finite-observed', 'requested_profile': profile,
            'context_sha256': metadata['context_sha256'],
            'completed_steps': metadata['summary']['clock']['completed_steps'],
            'lake_count': count, 'displayed_count': count, 'hidden_count': 0,
            'scope': 'Every observed liquid cell; no annual size, residence, salt or permanence inference',
            'scientific_data_unchanged': True})


def load_observation(path, *, expected_context_sha256=None, max_bytes=DEFAULT_MAX_BYTES):
    """Preflight every NPY header/byte bound, then independently check shared facts."""
    check_limit(max_bytes); path = Path(path)
    if path.is_symlink(): raise ValueError('Finite observation archive must not be a symbolic link')
    try:
        with path.open('rb') as handle:
            before = os.fstat(handle.fileno()); revision = _handle_digest(handle); handle.seek(0)
            with zipfile.ZipFile(handle) as archive:
                names = [info.filename for info in archive.infolist()]
                if len(names) != len(set(names)) or any(not name.endswith('.npy') for name in names):
                    raise ValueError('Finite observation archive entries are invalid')
                headers = {}
                for info in archive.infolist():
                    with archive.open(info) as member:
                        version = np.lib.format.read_magic(member)
                        reader = {(1, 0): np.lib.format.read_array_header_1_0,
                                  (2, 0): np.lib.format.read_array_header_2_0}.get(version)
                        if reader is None: raise ValueError('Unsupported finite observation NPY header')
                        shape, fortran, dtype = reader(member, max_header_size=4096)
                        if fortran or dtype.hasobject or info.file_size != member.tell() + math.prod(shape) * dtype.itemsize:
                            raise ValueError('Finite observation array header is invalid')
                    headers[info.filename[:-4]] = shape, dtype
                shape, dtype = headers.pop('finite_metadata')
                if len(shape) != 1 or not 0 < shape[0] <= MAX_METADATA_BYTES or dtype != np.dtype('uint8'):
                    raise ValueError('Finite observation metadata bound is invalid')
                dimensions = _schemas(headers)
                if sum(info.file_size for info in archive.infolist()) > max_bytes:
                    raise ValueError('Finite observation archive exceeds the configured byte budget')
                with archive.open('finite_metadata.npy') as member:
                    raw = np.lib.format.read_array(member, allow_pickle=False).tobytes().decode('utf-8')
                metadata = _metadata(raw)
                if expected_context_sha256 is not None and metadata['context_sha256'] != expected_context_sha256:
                    raise ValueError('Finite observation belongs to a different water context')
                if metadata['fields'] != {name: {'shape': list(shape), 'dtype': dtype.str}
                                          for name, (shape, dtype) in headers.items()}:
                    raise ValueError('Finite observation field descriptors disagree')
            handle.seek(0)
            with np.load(handle, allow_pickle=False) as archive:
                fields = {name: archive[name] for name in headers}
            after = os.fstat(handle.fileno())
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('Finite observation archive changed while loading')
        descriptor = _json({key: value for key, value in metadata.items()
                            if key not in ('public_fields_sha256', 'recorded_array_bytes')})
        if _identity(descriptor, fields) != metadata['public_fields_sha256']:
            raise ValueError('Finite observation public field checksum disagrees')
        _facts(fields, metadata, *dimensions)
    except (KeyError, TypeError, IndexError, AssertionError, OverflowError, zipfile.BadZipFile) as error:
        raise ValueError('Malformed finite observation archive') from error
    for values in fields.values(): values.setflags(write=False)
    grid = MappingProxyType({name: fields['finite_grid_' + name] for name in (*GRID_ARRAYS, 'radius_km', 'dlat_km')})
    display = metadata['river_display']
    saved_bytes = sum(values.nbytes for values in fields.values()) + len(raw.encode())
    river = None if display['model_version'] is None else FiniteRiverDisplay(
        metadata['context_sha256'], metadata['geometry_sha256'], display['start_step'], display['end_step'],
        *(fields['finite_display_' + name] for name in ('edge_indices', 'edges', 'end_fraction', 'mean_discharge_m3s',
           'drawing_source_area_m2', 'drawing_source_cells', 'drawing_convergence')),
        fields['finite_elevation_m'], fields['finite_land'], fields['finite_water_depth_m'],
        fields['finite_channel_exclusion'], grid, MappingProxyType(display['policy']), saved_bytes,
        scope=display['scope'])
    result = SavedFiniteObservation(MappingProxyType(fields), _json(metadata), descriptor,
                                    metadata['public_fields_sha256'], river, saved_bytes)
    result.validate()
    return result, revision


def save_observation(path, observation, *, expected_sha256=None, max_bytes=DEFAULT_MAX_BYTES):
    """Verify the written product before atomic local publication; preserve conflicts."""
    check_limit(max_bytes)
    if not isinstance(observation, (FiniteHydrologyObservation, SavedFiniteObservation)):
        raise ValueError('Finite observation writer requires a typed product')
    fields = observation.export_fields()
    if fields['finite_metadata'].nbytes > MAX_METADATA_BYTES or sum(v.nbytes for v in fields.values()) + len(fields) * 4108 > max_bytes:
        raise ValueError('Finite observation archive exceeds the configured byte budget')
    path = Path(path)
    if path.name == 'world_data.npz' or path.suffix != '.npz' or path.is_symlink():
        raise ValueError('Finite observation needs a separate nonsymlink NPZ path')
    path.parent.mkdir(parents=True, exist_ok=True)
    def check_revision():
        if path.exists():
            if expected_sha256 is None or _file_digest(path) != expected_sha256:
                raise WaterStateConflict('Finite observation changed or already exists')
        elif expected_sha256 is not None:
            raise WaterStateConflict('Finite observation revision is missing')
    with document_lock(path.parent):
        check_revision()
        descriptor, temporary = tempfile.mkstemp(prefix='.water-observation-', suffix='.npz', dir=path.parent)
        try:
            with os.fdopen(descriptor, 'wb') as handle:
                np.savez_compressed(handle, **fields); handle.flush(); os.fsync(handle.fileno())
            _loaded, written_digest = load_observation(temporary,
                expected_context_sha256=observation.finite_water_context_sha256, max_bytes=max_bytes)
            observation.validate()
            check_revision()
            if expected_sha256 is None:
                publish_new(temporary, path)
            else:
                replace_file(temporary, path)
        except BaseException:
            try: os.unlink(temporary)
            except OSError: pass
            raise
    return written_digest
