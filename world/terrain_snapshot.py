"""Portable, lossless terrain foundations, including the author's saved sculpting.

A snapshot bakes terrain operations once. Their records remain available for
inspection; unchanged operations are not added to the captured ground again.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np

from .manifest import atomic_write_json, load_manifest, read_json
from .windows_safe import atomic_write_bytes

KIND = 'cartovox-rebuild-map'
FILENAME = 'source_terrain_snapshot.npz'
MAX_METADATA = 8 * 1024 * 1024


def signature(operation):
    ignored = {'baked_terrain', 'enabled', 'id', 'schema_version', 'geometry', 'domain', 'action', 'name'}
    value = {k: v for k, v in operation.items() if k not in ignored}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def baked(operation):
    return operation.get('baked_terrain') == signature(operation)


def bake_edits(edits):
    from .edit_schema import normalise_overrides
    from .region_briefs import normalise_region, terrain_operations
    edits = normalise_overrides(edits)
    for row in edits['elevation_nudges']:
        if row.get('mode') != 'protect' and row.get('enabled', True):
            row['baked_terrain'] = signature(row)
    for index, row in enumerate(edits['region_briefs']):
        region = normalise_region(row, index)
        if region and region.get('enabled', True):
            unbaked = {key: value for key, value in region.items() if key != 'baked_terrain'}
            operations = terrain_operations([unbaked])
            if any(op.get('mode') != 'protect' for op in operations):
                row['baked_terrain'] = signature(region)
            else:
                # A kept area still protects against later Sculpt work;
                # mineral, story and climate-only regions bake no heights.
                row.pop('baked_terrain', None)
    return edits


def drawn_geometry(raw):
    from .drawn_rivers import (normalise_rivers, normalise_labels, normalise_realms,
                               normalise_cities, normalise_roads)
    if not isinstance(raw, dict):
        return None
    geometry = {key: normaliser(raw.get(key)) for key, normaliser in (
        ('rivers', normalise_rivers), ('labels', normalise_labels),
        ('realms', normalise_realms), ('cities', normalise_cities),
        ('roads', normalise_roads), ('sea_lanes', normalise_roads))}
    if not any(geometry.values()):
        return None
    return {**geometry, 'rivers_mode': 'generated' if raw.get('rivers_mode') == 'generated' else 'author',
            'roads_adopted': raw.get('roads_adopted') is True,
            'rivers_adopted': raw.get('rivers_adopted') is True,
            **({'source': raw['source']} if raw.get('source') in {'geojson', 'azgaar', 'merak'} else {})}


def read_metadata(archive):
    """Read JSON only, never pickle or paths supplied by an archive."""
    if 'cartovox_rebuild' not in archive.files:
        return None
    value = archive['cartovox_rebuild']
    if value.ndim != 0 or value.dtype.kind not in 'US' or value.nbytes > MAX_METADATA:
        raise ValueError('Invalid CartoVox rebuild metadata')
    raw = json.loads(str(value.item()))
    if not isinstance(raw, dict) or raw.get('kind') != KIND or raw.get('schema_version') != 1:
        raise ValueError('Unsupported CartoVox rebuild map')
    from .edit_schema import EDIT_BUCKETS, normalise_overrides
    edits = raw.get('author_edits') or {}
    if not isinstance(edits, dict):
        raise ValueError('Invalid rebuild map author edits')
    raw['author_edits'] = normalise_overrides({k: edits[k] for k in EDIT_BUCKETS if k in edits})
    # No arbitrary file writes, paths or application settings from the map.
    return {'kind': KIND, 'schema_version': 1, 'author_edits': raw['author_edits'],
            'source_world': str(raw.get('source_world') or '')[:160],
            'drawn_canvas': drawn_geometry(raw.get('drawn_canvas')),
            'seed': raw.get('seed') if type(raw.get('seed')) is int and 0 <= raw['seed'] < 2**63 else None}


def capture(world_dir, guide=None, *, preserve_world=False):
    from .override import get_world_overrides
    with np.load(os.path.join(world_dir, 'world_data.npz'), allow_pickle=False) as saved:
        elevation = np.asarray(saved['elevation'], dtype=np.float32)
        land = np.asarray(saved['land'], dtype=np.uint8)
        plates = np.asarray(saved['plate_id'], dtype=np.int16) if 'plate_id' in saved.files else None
    if elevation.ndim != 2 or land.shape != elevation.shape or not np.isfinite(elevation).all():
        raise ValueError('This world has no complete saved terrain')
    if guide is not None:
        plates = guide['plate_id']
    metadata = {'kind': KIND, 'schema_version': 1,
                'source_world': (load_manifest(world_dir) or {}).get('name', ''),
                'seed': (read_json(os.path.join(world_dir, 'world_config.json'), {}) or {}).get('seed'),
                'author_edits': bake_edits(get_world_overrides(world_dir)),
                'drawn_canvas': drawn_geometry((read_json(os.path.join(world_dir, 'terrain_import_recipe.json'), {}) or {}).get('drawn_canvas'))}
    arrays = {'elevation': elevation, 'authored_land': land,
              'cartovox_rebuild': np.array(json.dumps(metadata, allow_nan=False))}
    if plates is not None:
        validate_saved_plates(plates)
        arrays['plate_id'] = plates
    if preserve_world:
        if guide is not None:
            raise ValueError('Apply plate changes before keeping the full world.')
        from .world_reproduction import MEMBER, pack
        arrays[MEMBER] = np.frombuffer(pack(world_dir), dtype=np.uint8)
    output = io.BytesIO()
    np.savez_compressed(output, **arrays)
    return output.getvalue()


def validate_saved_plates(ids):
    ids = np.asarray(ids)
    values = np.unique(ids)
    if (ids.ndim != 2 or ids.dtype.kind not in 'iu' or not 2 <= len(values) <= 64
            or not np.array_equal(values, np.arange(len(values)))):
        raise ValueError('Saved plate regions must have 2–64 consecutive integer ids')


def plate_guide(ids, land):
    validate_saved_plates(ids)
    ids = np.asarray(ids, dtype=np.int16)
    if ids.shape != land.shape:
        raise ValueError('Rebuild plate regions must match the terrain grid')
    return {'plate_id': ids, 'authored_land': np.asarray(land, bool),
            'report': {'schema_version': 1, 'kind': 'tectonic', 'format': 'plate-colors',
                       'plate_count': int(ids.max()) + 1, 'regional': False,
                       'supplied_height_priority': True, 'rebuild_snapshot': True,
                       'summary': 'Saved plate regions; motion and boundary types are simulated.'}}


def export(world_dir, *, preserve_world=False):
    path = os.path.join(world_dir, 'exports', 'rebuild-map.npz')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_bytes(path, capture(world_dir, preserve_world=preserve_world))
    return path


# All files changed before a rebuild commits. The caller restores these on
# cancellation/failure; revisions also capture them for the author's Undo.
FOUNDATION_FILES = ('world_config.json', 'overrides.json', FILENAME,
                    FILENAME + '.tectonics.npz', 'terrain_import_recipe.json', 'world_reproduction.json',
                    'atlas_source.json')


def install(world_dir, data):
    from .tectonic_guide import write_sidecar
    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        meta = read_metadata(archive)
        if meta is None:
            raise ValueError('A saved terrain snapshot is required')
        guide = plate_guide(archive['plate_id'], archive['authored_land']) if 'plate_id' in archive.files else None
        preserve = 'cartovox_world' in archive.files
        if preserve:
            from .world_reproduction import unpack
            records = unpack(archive['cartovox_world'].tobytes(),
                             elevation=archive['elevation'], land=archive['authored_land'])
    cfg = read_json(os.path.join(world_dir, 'world_config.json'), {})
    if not cfg:
        raise ValueError('This world has no saved configuration')
    atomic_write_bytes(os.path.join(world_dir, FILENAME), data)
    sidecar = os.path.join(world_dir, FILENAME + '.tectonics.npz')
    if guide:
        write_sidecar(sidecar, guide)
    elif os.path.exists(sidecar):
        os.unlink(sidecar)
    cfg.update(terrain_heightmap_path=FILENAME, terrain_ground='as_supplied',
               terrain_image_mode='auto', terrain_sea_level_auto=False,
               terrain_source_sea_level_m=0.0, sea_level_m=0.0, terrain_sea_level_fraction=0.5,
               terrain_complete_world=False, geologic_foundation_path='')
    if guide:
        cfg['tectonic_intent_path'] = ''
    atomic_write_json(os.path.join(world_dir, 'world_config.json'), cfg)
    atomic_write_json(os.path.join(world_dir, 'overrides.json'), meta['author_edits'])
    atomic_write_json(os.path.join(world_dir, 'terrain_import_recipe.json'), {
        'source_filename': FILENAME, 'using_kind': 'elevation-metres',
        'sea_level': 0.0, 'operations': [], 'world_completion': {'enabled': False},
        'outcome': {'id': 'as_supplied', 'ground': 'as_supplied'},
        'rebuild_snapshot': True,
        **({'drawn_canvas': meta['drawn_canvas']} if meta.get('drawn_canvas') else {})})
    from .world_reproduction import enable, disable
    if preserve and not os.path.isfile(os.path.join(world_dir, 'atlas_source.json')):
        atomic_write_bytes(os.path.join(world_dir, 'atlas_source.json'), records['atlas_source.json'])
    (enable if preserve else disable)(world_dir)


def remember_files(world_dir):
    return {name: (Path(world_dir, name).read_bytes() if Path(world_dir, name).exists() else None)
            for name in FOUNDATION_FILES}


def restore_files(world_dir, previous):
    for name, data in previous.items():
        path = Path(world_dir, name)
        if data is not None:
            atomic_write_bytes(str(path), data)
        elif path.exists():
            path.unlink()
