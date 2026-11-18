"""Exact finite-water checkpoints on a native forcing cycle.

This connects replacement solver state, time, budgets and graph records. It
does not adopt that solver as production Hydrology or import proxy lake masks.
Snapshots use lossless float64 pools and explicit discrete time. A checksum is
corruption detection, not authentication or independent physical calibration.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json
import math
import os
import sys
from pathlib import Path
import tempfile

import numpy as np

from .coupled_lake_storage import advance_coupled_storage
from .depression_storage import _initial_storage
from .document_lock import document_lock
from .lake_channel_flow import validate_channel_flow
from .finite_water_inputs import DEFAULT_MAX_BYTES, pack_inputs, unpack_inputs, read_checkpoint
from .windows_safe import publish_new, replace_file


SCHEMA_VERSION = 2
BUDGET_NAMES = ('runoff_m3', 'direct_rain_m3', 'evaporation_m3', 'seepage_m3', 'ocean_m3')
FORCING_NAMES = ('runoff_m3', 'rain_m', 'evaporation_m', 'seepage_m')
SOURCE_MODULES = ('finite_water_state', 'finite_water_inputs', 'coupled_lake_storage', 'lake_channel_flow',
                  'reservoir_exchange', 'depression_storage', 'depression_paths',
                  'depression_hierarchy', 'drain_outfalls', 'surface_flow', 'surface_topology',
                  'surface_water_boundary', 'sphere', 'lake_forcing')
ARRAY_NAMES = ('depth_m', 'origin_depth_m', 'cycle_start_depth_m', 'totals_m3')
SCOPE = ('Coupled liquid-only reference with prescribed seasonal forcing; not '
         'lake ice/thermal physics, returned groundwater or a permanent lake forecast.')


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _update_array(digest, name, array):
    values = np.ascontiguousarray(array)
    digest.update(_json([name, values.shape, values.dtype.str]).encode())
    digest.update(memoryview(values).cast('B'))


def _readonly(array):
    result = np.array(array, dtype='<f8', order='C', copy=True)
    result.setflags(write=False)
    return result


def _depth(geometry, value):
    array = np.asarray(value)
    if array.shape != geometry.land.shape or array.dtype != np.dtype('<f8'):
        raise ValueError('Finite water state requires native lossless float64 pool depths')
    _initial_storage(geometry, array)
    return array


def _volume(geometry, depth):
    return math.fsum(depth.ravel() * geometry.areas)


def _source_identity():
    if getattr(sys, 'frozen', False):
        # Frozen applications need not contain readable .py files. Bind the
        # actual installed executable bytes, not just a reusable version tag.
        with Path(sys.executable).open('rb') as handle:
            return {'frozen_executable_sha256': _handle_digest(handle)}
    return {name: hashlib.sha256(Path(__file__).with_name(name + '.py').read_bytes()).hexdigest()
            for name in SOURCE_MODULES}


@dataclass(frozen=True)
class FiniteWaterState:
    depth_m: np.ndarray
    origin_depth_m: np.ndarray
    cycle_start_depth_m: np.ndarray
    totals_m3: np.ndarray  # five compensated (sum, correction) pairs
    completed_steps: int
    context_sha256: str


class WaterStateConflict(ValueError):
    """The on-disk checkpoint changed since its revision was read."""


class FiniteWaterSession:
    """A native cycle bound to one solver/source/terrain/time context.

    Source arrays must already have been prepared at the production hydrology
    boundary. No precipitation partition or seasonal interpolation happens
    here. Every operation rechecks the binding, so unlocked/mutated source or
    geometry arrays cannot silently continue a different trajectory.
    """
    def __init__(self, geometry, cycle, *, year_seconds):
        if isinstance(year_seconds, (bool, np.bool_)) or np.ndim(year_seconds) != 0:
            raise ValueError('Finite water time requires positive finite year seconds')
        self.year_seconds = float(year_seconds)
        if not math.isfinite(self.year_seconds) or self.year_seconds <= 0:
            raise ValueError('Finite water time requires positive finite year seconds')
        self.geometry, self.cycle = geometry, cycle
        self._context_json = _json(self._context())
        self.context_sha256 = hashlib.sha256(self._context_json.encode()).hexdigest()

    @classmethod
    def from_hydrology(cls, hydrology, *, steps_per_season=1, ocean_level_m=0.):
        """Snapshot real sources at hydrology completion, before compaction.

        The existing display mask/depth is deliberately not an initial state.
        Rain/snow, sealed runoff and exact season proofs come from the shared
        production source adapter; the caller must then start explicit pools.
        """
        from .depression_storage import StorageGeometry
        from .lake_forcing import prepare_hydrology_storage_cycle
        geometry = StorageGeometry(hydrology.g, hydrology.elev, hydrology.land, ocean_level_m=ocean_level_m,
                                   sealed=hydrology.sealed)
        cycle = prepare_hydrology_storage_cycle(geometry, hydrology, steps_per_season=steps_per_season)
        seconds = float(hydrology.cfg.year_length_days) * float(hydrology.cfg.day_length_hours) * 3600.
        return cls(geometry, cycle, year_seconds=seconds)

    @classmethod
    def restore(cls, path, *, max_bytes=DEFAULT_MAX_BYTES):
        """Restore a self-contained native context/state, with no external world.

        Exact prepared inputs are loaded, not re-derived from archived climate.
        Byte budgets bound archive allocations, not all routing/workspace RAM.
        Changed solver/runtime and schema1 files need their original context;
        there is no implicit migration from rounded inputs or different laws.
        """
        manifest, fields, revision = read_checkpoint(path, source_identity=_source_identity(),
            runtime={'python_cache_tag': sys.implementation.cache_tag, 'numpy': np.__version__}, max_bytes=max_bytes)
        geometry, cycle = unpack_inputs(manifest['context'], manifest['inputs'], fields)
        session = cls(geometry, cycle, year_seconds=manifest['context']['year_seconds'])
        state = session._loaded_state(manifest, fields)
        return session, state, revision

    def _context(self):
        g, cycle = self.geometry, self.cycle
        names, weights = tuple(cycle.season_names), tuple(cycle.season_weights)
        n = cycle.steps_per_season
        if (type(n) is not int or n <= 0 or not names or len(set(names)) != len(names)
                or any(type(name) is not str or not name.strip() for name in names)
                or len(weights) != len(names)
                or not all(not isinstance(w, (bool, np.bool_)) and math.isfinite(w) and 0 < w <= 1 for w in weights)
                or not math.isclose(math.fsum(weights), 1., rel_tol=0., abs_tol=1e-12)
                or len(cycle.steps) != len(names) * n or not isinstance(cycle.liquid_source, str)
                or not cycle.liquid_source):
            raise ValueError('Finite water needs a complete native forcing cycle and source label')
        ground = hashlib.sha256()
        ground.update(_json({key: g.grid_inputs[key] for key in ('radius_km', 'dlat_km')}).encode())
        for name in ('cell_area_km2', 'dlon_km', 'lat2d', 'lon2d', 'xyz'):
            _update_array(ground, f'grid:{name}', g.grid_inputs[name])
        for name, array in (('elevation', g.elevation), ('land', g.land), ('areas_m2', g.areas),
                            ('surface_heads', g.surface_heads), ('adjacent', g.adjacent),
                            ('terminal', g.terminal), ('terminal_node', g.terminal_node), ('sinks', g._sinks),
                            ('owner', g.hierarchy.owner), ('cell_order', g.hierarchy._cell_order),
                            ('start', g.hierarchy._start), ('stop', g.hierarchy._stop),
                            ('native_receiver', g.flow.receiver), ('native_order', g.flow.order),
                            ('native_flat_distance', g.flow.flat_distance), ('split_order', g.split_flow.order),
                            ('receiver_a', g.split_flow.receiver_a), ('receiver_b', g.split_flow.receiver_b),
                            ('fraction_a', g.split_flow.fraction_a), ('fraction_b', g.split_flow.fraction_b),
                            ('layer_cells', g.split_flow._layer_cells), ('layer_offsets', g.split_flow._layer_offsets)):
            _update_array(ground, name, array)
        ground.update(_json([[asdict(node) for node in g.hierarchy.nodes],
                             [asdict(junction) for junction in g.hierarchy.junctions]]).encode())
        if g.sealed is not None:
            _update_array(ground, 'sealed', g.sealed)
            ground.update(_json(g.outfall_crests).encode())
        source = hashlib.sha256()
        for index, step in enumerate(cycle.steps):
            if set(step) != set(FORCING_NAMES):
                raise ValueError('Finite water forcing fields are incomplete')
            for name in FORCING_NAMES:
                array = np.asarray(step[name])
                if (array.shape != g.land.shape or array.dtype != np.dtype('<f8')
                        or not np.isfinite(array).all() or (array < 0).any()
                        or (name == 'runoff_m3' and np.any(array[~g.land]))):
                    raise ValueError('Finite water forcing must be finite nonnegative native float64')
                _update_array(source, f'{index}:{name}', array)
        return {'schema_version': SCHEMA_VERSION, 'integrator': 'coupled-liquid-reference',
                'scope': SCOPE, 'shape': list(g.land.shape), 'geometry_sha256': ground.hexdigest(),
                'ocean_level_m': g.ocean_level_m, 'forcing_sha256': source.hexdigest(),
                'season_names': names, 'season_weights': weights, 'steps_per_season': n,
                'liquid_source': cycle.liquid_source, 'year_seconds': self.year_seconds,
                'source_modules': _source_identity(),
                'runtime': {'python_cache_tag': sys.implementation.cache_tag, 'numpy': np.__version__}}

    def _bound(self):
        if _json(self._context()) != self._context_json:
            raise ValueError('Finite water terrain, forcing, time or solver context changed')

    def start(self, *, initial_depth_m=0.):
        self._bound()
        value = np.asarray(initial_depth_m)
        if value.shape == () and value.dtype.kind in 'iuf' and value == 0:
            value = np.zeros(self.geometry.land.shape, dtype='<f8')
        else:
            _depth(self.geometry, value)
        depth = _readonly(value)
        return FiniteWaterState(depth, depth, depth, _readonly(np.zeros((5, 2))), 0, self.context_sha256)

    def clock(self, completed_steps):
        if type(completed_steps) is not int or not 0 <= completed_steps <= 2**63 - 1:
            raise ValueError('Finite water clock requires a nonnegative signed-64-bit step count')
        count = len(self.cycle.steps)
        year, index = divmod(completed_steps, count)
        season, substep = divmod(index, self.cycle.steps_per_season)
        elapsed = math.fsum((year, math.fsum(self.cycle.season_weights[:season]),
                             self.cycle.season_weights[season] * substep / self.cycle.steps_per_season))
        seconds = elapsed * self.year_seconds
        if not math.isfinite(seconds):
            raise ValueError('Finite water elapsed time exceeds finite numeric range')
        return {'completed_steps': completed_steps, 'completed_cycles': year,
                'next_season': self.cycle.season_names[season], 'next_substep': substep,
                'elapsed_years': elapsed, 'elapsed_seconds': seconds,
                'clock_basis': 'discrete cycle/season/substep; elapsed floats are derived'}

    def validate(self, state):
        self._bound()
        if not isinstance(state, FiniteWaterState) or state.context_sha256 != self.context_sha256:
            raise ValueError('Finite water state does not match this native context')
        self.clock(state.completed_steps)
        for name in ARRAY_NAMES[:3]:
            _depth(self.geometry, getattr(state, name))
        totals = np.asarray(state.totals_m3)
        if totals.shape != (5, 2) or totals.dtype != np.dtype('<f8') or not np.isfinite(totals).all():
            raise ValueError('Finite water cumulative budgets are malformed')
        budget = [math.fsum(pair) for pair in totals]
        if not all(math.isfinite(value) and value >= 0 for value in budget):
            raise ValueError('Finite water cumulative budgets must be finite and nonnegative')
        origin, final = _volume(self.geometry, state.origin_depth_m), _volume(self.geometry, state.depth_m)
        residual = math.fsum((origin, *totals[:2].ravel(), *(-totals[2:]).ravel(), -final))
        supplied = math.fsum((origin, *totals[:2].ravel()))
        if abs(residual) / max(supplied, 1.) > 1e-10:
            raise ValueError('Finite water cumulative budget does not close with stored pools')
        if state.completed_steps == 0 and (np.any(totals) or not np.array_equal(state.depth_m, state.origin_depth_m)):
            raise ValueError('Finite water origin cannot contain elapsed fluxes or changed storage')
        if state.completed_steps < len(self.cycle.steps) and not np.array_equal(state.cycle_start_depth_m, state.origin_depth_m):
            raise ValueError('Finite water first cycle must start at its declared origin')
        return {'initial_storage_m3': origin, 'final_storage_m3': final,
                **dict(zip(BUDGET_NAMES, budget)), 'relative_closure': abs(residual) / max(supplied, 1.)}

    def summary(self, state):
        budget = self.validate(state)
        assessment = None
        if state.completed_steps and state.completed_steps % len(self.cycle.steps) == 0:
            difference = float(np.max(np.abs(state.depth_m - state.cycle_start_depth_m)))
            scale = max(1., float(np.max(np.abs(self.geometry.elevation))),
                        float(np.max(state.depth_m)), float(np.max(state.cycle_start_depth_m)))
            tolerance = float(min(.01, 64 * np.finfo(float).eps * scale))
            assessment = {'maximum_cycle_change_m': difference, 'periodic_tolerance_m': tolerance,
                          'numerically_periodic': bool(difference <= tolerance),
                          'scope': 'Last complete supplied cycle only; not physical equilibrium or permanence'}
        return {'clock': self.clock(state.completed_steps), 'budget': budget,
                'initial_condition': 'explicit-empty' if not state.origin_depth_m.any() else 'explicit-level-pools',
                'annual_assessment': assessment, 'scope': SCOPE}

    def advance(self, state, *, steps=1, record_channel_flow=True, max_events=100000):
        self.validate(state)
        if type(steps) is not int or steps <= 0:
            raise ValueError('Finite water advance requires a positive integer step count')
        self.clock(state.completed_steps + steps)
        current = state; records = []
        for _ in range(steps):
            index = current.completed_steps % len(self.cycle.steps)
            start = current.depth_m if index == 0 else current.cycle_start_depth_m
            forcing = self.cycle.steps[index]
            result = advance_coupled_storage(self.geometry, current.depth_m, **forcing,
                record_channel_flow=record_channel_flow, record_spills=record_channel_flow, max_events=max_events)
            if record_channel_flow:
                validate_channel_flow(self.geometry, result, forcing['runoff_m3'])
            totals = current.totals_m3.copy()
            for index, name in enumerate(BUDGET_NAMES):
                value = getattr(result, name); previous, correction = totals[index]
                total = previous + value
                error = (previous - total) + value if abs(previous) >= abs(value) else (value - total) + previous
                totals[index] = total, math.fsum((correction, error))
            current = FiniteWaterState(result.depth_m, state.origin_depth_m, start, _readonly(totals),
                                       current.completed_steps + 1, self.context_sha256)
            records.append(result)
        self.validate(current)
        return current, tuple(records)

    def _manifest(self, state, *, inputs=None):
        if inputs is None:
            _, inputs = pack_inputs(self.geometry, self.cycle)
        body = {'context': json.loads(self._context_json), 'context_sha256': self.context_sha256,
                'inputs': inputs,
                **self.summary(state)}
        digest = hashlib.sha256(_json(body).encode())
        for name in ARRAY_NAMES:
            _update_array(digest, name, getattr(state, name))
        return {**body, 'payload_sha256': digest.hexdigest()}

    def save(self, path, state, *, expected_sha256=None, max_bytes=DEFAULT_MAX_BYTES):
        """Atomic local revision update; failures preserve the previous snapshot.

        New paths are created exclusively. Replacing an existing snapshot
        requires its loaded file digest. Cooperative local writers share the
        project document lock; this is not a distributed sync-client lock.
        """
        self.validate(state)
        fields, descriptor = pack_inputs(self.geometry, self.cycle, max_bytes=max_bytes)
        manifest = self._manifest(state, inputs=descriptor)
        metadata = _json(manifest)
        if len(metadata) > 65536 // 4:
            raise ValueError('Finite water checkpoint metadata exceeds its reader bound')
        path = Path(path)
        if path.name == 'world_data.npz' or path.suffix != '.npz' or path.is_symlink():
            raise ValueError('Finite water checkpoint needs its own nonsymlink NPZ path')
        path.parent.mkdir(parents=True, exist_ok=True)
        def check_revision():
            if path.exists():
                if expected_sha256 is None or _file_digest(path) != expected_sha256:
                    raise WaterStateConflict('Finite water checkpoint changed or already exists')
            elif expected_sha256 is not None:
                raise WaterStateConflict('Finite water checkpoint revision is missing')
        with document_lock(path.parent):
            check_revision()
            descriptor, temporary = tempfile.mkstemp(prefix='.water-', suffix='.npz', dir=path.parent)
            try:
                with os.fdopen(descriptor, 'wb') as handle:
                    np.savez_compressed(handle, metadata=np.asarray(metadata),
                                        **{name: getattr(state, name) for name in ARRAY_NAMES}, **fields)
                    handle.flush(); os.fsync(handle.fileno())
                written_digest = _file_digest(temporary)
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

    def _loaded_state(self, manifest, fields):
        if not isinstance(manifest, dict) or manifest.get('context_sha256') != self.context_sha256:
            raise ValueError('Saved finite water context does not match terrain, forcing, time or solver')
        clock = manifest.get('clock')
        if not isinstance(clock, dict):
            raise ValueError('Saved finite water clock is missing')
        state = FiniteWaterState(**{name: fields[name] for name in ARRAY_NAMES},
                                 completed_steps=clock.get('completed_steps'), context_sha256=self.context_sha256)
        _, descriptor = pack_inputs(self.geometry, self.cycle, max_bytes=2**63 - 1)
        if manifest != self._manifest(state, inputs=descriptor):
            raise ValueError('Saved finite water metadata, budgets or payload checksum disagree')
        return state

    def load(self, path, *, max_bytes=DEFAULT_MAX_BYTES):
        """Load into an existing exact context; all stored inputs are verified."""
        self._bound()
        manifest, fields, revision = read_checkpoint(path, source_identity=_source_identity(),
            runtime={'python_cache_tag': sys.implementation.cache_tag, 'numpy': np.__version__},
            expected_context=json.loads(self._context_json), max_bytes=max_bytes)
        return self._loaded_state(manifest, fields), revision


def _handle_digest(handle):
    digest = hashlib.sha256()
    while chunk := handle.read(1024 * 1024):
        digest.update(chunk)
    return digest.hexdigest()


def _file_digest(path):
    if Path(path).is_symlink():
        raise WaterStateConflict('Finite water checkpoint became a symbolic link')
    with Path(path).open('rb') as handle:
        return _handle_digest(handle)
