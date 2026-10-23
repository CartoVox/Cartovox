"""Qualified translation of legacy numeric-import author inputs, before rebuild."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import os

from .terrain_datum import generation_config, _level


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()


def _digest(path):
    try:
        with open(path, 'rb') as source:
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(block)
            return digest.hexdigest()
    except FileNotFoundError:
        return None


@dataclass
class DatumMigration:
    config: object
    overrides: dict
    record: dict
    input_digests: dict

    def verify_inputs(self, world_dir):
        for name, digest in self.input_digests.items():
            if _digest(os.path.join(world_dir, name)) != digest:
                raise ValueError(f'World changed during datum migration: {name}; retry the update')


def prepare(cfg, overrides, world_dir, *, capture_inputs=True):
    """Return a read-only migration plan or None for an already sea-zero world.

    Refused modes are not silently dropped, even when currently disabled: they
    must retain meaning if the author enables them after an update.
    """
    level = _level(cfg.sea_level_m)
    if level == 0.:
        return None
    normalized = generation_config(cfg)
    if cfg.terrain_complete_world or getattr(cfg, 'land_relief', 'generated') != 'generated':
        raise ValueError('Legacy datum migration needs review of completed or levelled terrain')
    if not isinstance(overrides, dict):
        raise ValueError('Legacy datum migration requires object-shaped author edits')
    from .region_briefs import terrain_operations
    briefs = [dict(row, enabled=True) for row in overrides.get('region_briefs', [])]
    if any(op.get('mode') != 'protect' for op in terrain_operations(briefs)):
        raise ValueError('Legacy datum migration needs review of region terrain instructions')
    converted = deepcopy(overrides)
    changes = []
    for index, op in enumerate(converted.get('elevation_nudges', [])):
        if not isinstance(op, dict):
            raise ValueError('Legacy datum migration requires object-shaped sculpt edits')
        mode = str(op.get('mode', 'delta'))
        absolute = []
        if mode in ('flatten', 'plateau'):
            if 'target_m' in op:
                absolute.append('target_m')
        elif mode in ('coast', 'footprint_target'):
            op.setdefault('target_m', 0.)
            absolute.append('target_m')
        elif mode == 'footprint_delta':
            absolute += [key for key in ('floor_m', 'ceiling_m') if op.get(key) is not None]
        elif mode == 'stroke':
            from .sculpt_stroke import validate_stroke
            original_params = validate_stroke(op)
            tool = op.get('tool')
            if (str(op.get('affect') or 'all') != 'all' or op.get('keep_coast')
                    or tool not in ('raise', 'lower', 'smooth', 'flatten', 'land', 'sea',
                                    'cliff', 'noise', 'mountains')):
                raise ValueError(f'Legacy datum migration needs review of sculpt edit {index+1}: {tool}')
            if tool in ('flatten', 'land', 'sea'):
                # The old engine clamps targets. Translate the height it
                # actually used, not an out-of-range raw request.
                op['target_m'] = original_params['target_m']
                absolute.append('target_m')
        # A built island's height is above the sea, whatever the datum.
        elif mode not in ('delta', 'basin', 'smooth', 'roughen', 'range', 'protect', 'footprint_smooth',
                          'built_island'):
            raise ValueError(f'Legacy datum migration needs review of sculpt edit {index+1}: {mode}')
        for key in absolute:
            before = float(op[key]); after = before-level
            if not math.isfinite(before) or not math.isfinite(after):
                raise ValueError('Legacy datum migration requires finite sculpt heights')
            op[key] = after
            changes.append({'edit_id': op.get('id'), 'index': index, 'field': key,
                            'before_m': before, 'after_m': after})
        if mode == 'stroke':
            params = validate_stroke(op)
            if absolute and params['target_m'] != op['target_m']:
                raise ValueError('Legacy datum migration puts a sculpt target outside the supported height range')
    names = ['world_config.json', 'overrides.json', 'terrain_preservation.npz',
             'world_data.npz', 'terrain_import_recipe.json']
    if capture_inputs:
        from .terrain_import import _resolve_source
        names.append(_resolve_source(cfg))
    return DatumMigration(normalized, converted, {
        'schema_version': 1, 'source_world_sea_level_m': level, 'world_sea_level_m': 0.,
        'method': 'translate qualified author inputs, then fully resimulate',
        'changes': changes, 'original_overrides_sha256': _fingerprint(overrides),
        'converted_overrides_sha256': _fingerprint(converted),
    }, {name: _digest(os.path.join(world_dir, name)) for name in names}
       if capture_inputs else {})
