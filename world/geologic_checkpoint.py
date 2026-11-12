"""Versioned local Deep Time continuation; numeric NPZ and allow-listed JSON only.

Checkpoints belong to the exact solver source/NumPy version that created them.
They resume the terminal era with the original forcing clock, never reconstruct
missing model memory from a raster or execute deserialised Python objects.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import marshal
import os
import platform
import sys
import types
import zipfile

import numpy as np

from .geologic_history import (CycleConfig, GeologicCycle, GeologicHistory,
                               GeologicSnapshot, GeologicState)
from .geologic_mantle import MantleDriver
from .manifest import atomic_savez_compressed, atomic_write_json
from .sphere import Grid, Noise3D

VERSION = 1
JSON_FILE = 'continuation.json'
ARRAY_FILE = 'continuation.npz'
MAX_BYTES = 256 * 1024 * 1024
CYCLE_FIELDS = set('''initial_mask supercontinent_centre assembly_target
painted_plates plate_rotation plate_seed_xyz plate_reach continent_plate_id
plate_euler_xyz plate_speed_deg_myr plate_group_id aloof_plates plumes
_suture_contact_km _collision_clock _convergence_from _group_tenure _group_history
_supercontinent_rifts _last_rift_myr _degassing_reference _degassing_ratio
_weathering_reference _weathering_ratio _carbon_factor _last_glacial_epoch
_sinking _slab_pull _welded_at _head_hits _plume_rifts _plume_births _next_track_myr
igneous_provinces _marker_xyz _marker_plate _marker_ref _marker_lip _marker_myr
_drive_reference _drive_torques _last_orbital_state painted_numbers
continental_plate_count plate_base_speed plate_hint_heading speed_plates course_plates
_ocean_share _held_reach'''.split())
MANTLE_FIELDS = {'insulation_myr', 'slab_myr', 'hot', 'cold', 'background'}
CLASSES = {cls.__name__: cls for cls in (CycleConfig, GeologicHistory,
                                       GeologicSnapshot, GeologicState)}


def _portable_code(code):
    """Code identity is independent of checkout/bundle paths and line layout."""
    constants = tuple(_portable_code(item) if isinstance(item, types.CodeType) else item
                      for item in code.co_consts)
    return code.replace(co_filename='', co_firstlineno=0, co_linetable=b'', co_consts=constants)


def source_signature():
    runtime = np.__version__ + platform.machine() + platform.system() + sys.implementation.cache_tag
    digest = hashlib.sha256(runtime.encode())
    # SourceFileLoader and PyInstaller's frozen loader both expose the original
    # module code without requiring loose .py files or executing imported data.
    for name in ('geologic_checkpoint', 'geologic_history', 'geologic_mantle', 'sphere', 'orbit', 'analysis', 'measurements'):
        module = sys.modules[f'{__package__}.{name}']
        loader = getattr(getattr(module, '__spec__', None), 'loader', None)
        getter = getattr(loader, 'get_code', None)
        code = getter(module.__name__) if getter else None
        if not isinstance(code, types.CodeType):
            raise ValueError('The installed solver cannot provide a compatible continuation code signature.')
        digest.update(marshal.dumps(_portable_code(code)))
    return digest.hexdigest()


def _file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _encode(value, arrays):
    if isinstance(value, np.ndarray):
        if value.dtype.kind not in 'biuf' or not np.isfinite(value).all():
            raise ValueError('checkpoint arrays must contain finite numeric values')
        key = f'a{len(arrays)}'
        arrays[key] = value
        return {'array': key}
    if isinstance(value, np.generic):
        return _encode(value.item(), arrays)
    if dataclasses.is_dataclass(value):
        return {'class': type(value).__name__, 'fields': {
            row.name: _encode(getattr(value, row.name), arrays)
            for row in dataclasses.fields(value)}}
    if isinstance(value, dict):
        return {'dict': [[_encode(k, arrays), _encode(v, arrays)] for k, v in value.items()]}
    if isinstance(value, (tuple, list, set)):
        return {type(value).__name__: [_encode(v, arrays) for v in value]}
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    raise ValueError(f'unsupported checkpoint value: {type(value).__name__}')


def _decode(value, arrays, depth=0, seen=None):
    if seen is None:
        seen = set()
    if depth > 32:
        raise ValueError('checkpoint is nested too deeply')
    if not isinstance(value, dict):
        if value is None or isinstance(value, (str, bool, int)):
            return value
        if isinstance(value, float) and math.isfinite(value):
            return value
        raise ValueError('invalid checkpoint scalar')
    if set(value) == {'array'}:
        key = value['array']
        if key in seen:
            raise ValueError('checkpoint repeats an array reference')
        seen.add(key)
        return arrays[key].copy()
    if set(value) == {'class', 'fields'} and value['class'] in CLASSES:
        cls = CLASSES[value['class']]
        if set(value['fields']) != {f.name for f in dataclasses.fields(cls)}:
            raise ValueError('incompatible checkpoint fields')
        return cls(**{k: _decode(v, arrays, depth + 1, seen) for k, v in value['fields'].items()})
    if len(value) == 1:
        tag, rows = next(iter(value.items()))
        if tag == 'dict':
            return {_decode(k, arrays, depth + 1, seen): _decode(v, arrays, depth + 1, seen) for k, v in rows}
        if tag in ('list', 'tuple', 'set'):
            decoded = [_decode(v, arrays, depth + 1, seen) for v in rows]
            return {'list': list, 'tuple': tuple, 'set': set}[tag](decoded)
    raise ValueError('unsupported checkpoint structure')


def _aligned(cycle):
    return all(abs(cycle.state.time_myr / interval - round(cycle.state.time_myr / interval)) < 1e-7
               for interval in (cycle.cfg.step_myr, cycle.cfg.snapshot_interval_myr))


def save_checkpoint(cycle, history, directory):
    """Save only complete, snapshot-aligned terminal checkpoints in staging."""
    if not _aligned(cycle):
        return {'available': False, 'reason': 'The final era is between regular simulation or snapshot boundaries.'}
    unexpected = set(vars(cycle)) - CYCLE_FIELDS - {'cfg', 'grid', 'rng', 'noise', 'state', 'mantle', '_plume_life_rng',
                                                    '_warped_grid'}
    if unexpected:
        raise ValueError(f'unversioned cycle memory: {sorted(unexpected)}')
    try:
        signature = source_signature()
    except (ValueError, ImportError, OSError) as exc:
        return {'available': False, 'reason': str(exc)}
    arrays = {}
    payload = {
        'config': cycle.cfg, 'history': history, 'state': cycle.state,
        'cycle': {k: v for k, v in vars(cycle).items() if k in CYCLE_FIELDS},
        'rng': cycle.rng.bit_generator.state,
        'plume_rng': (cycle._plume_life_rng.bit_generator.state if cycle.mantle else None),
        'mantle': ({k: getattr(cycle.mantle, k) for k in MANTLE_FIELDS} if cycle.mantle else None),
        'mantle_rng': (cycle.mantle.rng.bit_generator.state if cycle.mantle else None),
    }
    encoded = _encode(payload, arrays)
    if sum(a.nbytes for a in arrays.values()) > MAX_BYTES:
        return {'available': False, 'reason': 'This history exceeds the bounded continuation checkpoint size.'}
    atomic_savez_compressed(os.path.join(directory, ARRAY_FILE), **arrays)
    with open(os.path.join(directory, ARRAY_FILE), 'rb') as stream:
        array_hash = hashlib.sha256(stream.read()).hexdigest()
    history_path = os.path.join(directory, 'history_data.npz')
    history_hash = _file_hash(history_path) if os.path.isfile(history_path) else None
    atomic_write_json(os.path.join(directory, JSON_FILE), {
        'history_arrays_sha256': history_hash,
        'version': VERSION, 'source': signature, 'arrays_sha256': array_hash,
        'payload': encoded})
    return {'available': True, 'version': VERSION, 'terminal_age_myr': cycle.state.time_myr,
            'scope': 'Terminal checkpoint; original forcing clock retained; the source history stays unchanged.'}


def _rng(state):
    if state.get('bit_generator') != 'PCG64':
        raise ValueError('unsupported checkpoint random generator')
    rng = np.random.default_rng()
    rng.bit_generator.state = state
    return rng


def load_checkpoint(directory):
    """Read bounded same-source local state, refusing legacy and incompatible runs."""
    path = os.path.join(directory, JSON_FILE)
    if not os.path.isfile(path):
        raise ValueError('This history has no continuation checkpoint. Start a new cycle to enable continuation.')
    if os.path.getsize(path) > 16 * 1024 * 1024:
        raise ValueError('continuation metadata exceeds the size limit')
    with open(path, encoding='utf-8') as stream:
        metadata = json.load(stream)
    if metadata.get('version') != VERSION or metadata.get('source') != source_signature():
        raise ValueError('This checkpoint uses a different solver version. Keep its eras or start a new cycle.')
    if metadata.get('history_arrays_sha256') is not None:
        history_path = os.path.join(directory, 'history_data.npz')
        if not os.path.isfile(history_path) or _file_hash(history_path) != metadata['history_arrays_sha256']:
            raise ValueError('checkpoint does not match the saved history arrays')
    path = os.path.join(directory, ARRAY_FILE)
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError('continuation arrays exceed the size limit')
    with open(path, 'rb') as stream:
        if hashlib.sha256(stream.read()).hexdigest() != metadata.get('arrays_sha256'):
            raise ValueError('continuation arrays do not match their metadata')
    with zipfile.ZipFile(path) as archive:
        if (len(archive.infolist()) > 10000
                or sum(item.file_size for item in archive.infolist()) > MAX_BYTES):
            raise ValueError('expanded continuation arrays exceed the size limit')
        # Check NPY header allocation sizes before NumPy allocates an array.
        for item in archive.infolist():
            with archive.open(item) as entry:
                version = np.lib.format.read_magic(entry)
                if version == (1, 0):
                    shape, _, dtype = np.lib.format.read_array_header_1_0(entry)
                elif version == (2, 0):
                    shape, _, dtype = np.lib.format.read_array_header_2_0(entry)
                else:
                    raise ValueError('unsupported continuation array format')
                size = math.prod(shape) * dtype.itemsize
                if dtype.kind not in 'biuf' or size > item.file_size or size > MAX_BYTES:
                    raise ValueError('invalid continuation array size or type')
    with np.load(path, allow_pickle=False) as saved:
        arrays = {key: saved[key] for key in saved.files}
    if any(a.dtype.kind not in 'biuf' or not np.isfinite(a).all() for a in arrays.values()):
        raise ValueError('continuation arrays must contain finite numeric values')
    payload = _decode(metadata['payload'], arrays)
    cfg = payload['config'].validate()
    if cfg.height > 180 or cfg.width > 360 or len(payload['history'].snapshots) > 100:
        raise ValueError('continuation exceeds the supported history size')
    cycle = GeologicCycle.__new__(GeologicCycle)
    cycle.cfg = cfg
    cycle.grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    cycle.noise = Noise3D(cfg.seed + 7001)
    if not set(payload['cycle']) <= CYCLE_FIELDS:
        raise ValueError('unsupported cycle fields')
    cycle.__dict__.update(payload['cycle'])
    cycle.state = payload['state']
    cycle.rng = _rng(payload['rng'])
    cycle.mantle = None
    if payload['mantle'] is not None:
        if set(payload['mantle']) != MANTLE_FIELDS:
            raise ValueError('unsupported mantle fields')
        cycle.mantle = MantleDriver(cycle.grid, cycle.initial_mask.astype(float))
        cycle.mantle.__dict__.update(payload['mantle'])
        cycle.mantle.rng = _rng(payload['mantle_rng'])
        cycle._plume_life_rng = _rng(payload['plume_rng'])
    history = payload['history']
    expected = dataclasses.replace(cfg, duration_myr=cycle.state.time_myr,
        lookahead_myr=cfg.lookahead_myr + cycle.state.time_myr - cfg.duration_myr)
    if history.config != expected:
        raise ValueError('checkpoint history does not match the original forcing configuration')
    if not history.snapshots or history.snapshots[-1].age_myr != cycle.state.time_myr or not _aligned(cycle):
        raise ValueError('checkpoint does not belong to the terminal saved era')
    for state in [cycle.state] + [s.state for s in history.snapshots]:
        for row in dataclasses.fields(GeologicState):
            a = getattr(state, row.name)
            # The crust's episode record is a stack of rasters, one per episode.
            if isinstance(a, np.ndarray) and a.shape[:2] != (cfg.height, cfg.width):
                raise ValueError('checkpoint raster dimensions do not match its configuration')
    return cycle, history


def continue_checkpoint(directory, extra_myr, *, cancel_callback=None, progress_callback=None):
    """Resume the same solver; caller saves a new immutable history on success."""
    cycle, history = load_checkpoint(directory)
    extra = float(extra_myr)
    cfg = cycle.cfg
    target = cycle.state.time_myr + extra
    if (not math.isfinite(extra) or extra <= 0 or extra > 400
            or target / cfg.step_myr > 400 or target / cfg.snapshot_interval_myr > 80
            or any(abs(extra / d - round(extra / d)) > 1e-7
                   for d in (cfg.step_myr, cfg.snapshot_interval_myr))):
        raise ValueError('Continue by up to 400 Myr in whole snapshot and step intervals, within 400 steps and 80 eras.')
    history = cycle.run(history=history, end_myr=target,
                        cancel_callback=cancel_callback, progress_callback=progress_callback)
    return cycle, history
