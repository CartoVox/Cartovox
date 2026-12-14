"""Recreate saved geography, peoples and canon without rerolling their simulation.

Portable records are ordinary ZIP members inside the rebuild NPZ, never Python
objects or caches. Map and book outputs are rebuilt from the saved public data.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import zipfile

import numpy as np

from .config import omit_unused_ring_choices
from .manifest import AUTHORITATIVE_FILES, atomic_write_json, read_json
from .publication import RECORD_FILES
from .windows_safe import atomic_write_bytes
from .ui_text import Text

MEMBER = 'cartovox_world'
MARKER = 'world_reproduction.json'
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_EXPANDED = 4 * 1024 * 1024 * 1024
MAX_FILES = 5000
REQUIRED = {'world_data.npz', 'world_config.json', 'world_summary.json', 'world_lore.json',
            'hydrology_graph.json'}
# Public simulation records and the author inputs which give their IDs meaning.
DATA_FILES = {name for name in RECORD_FILES | set(AUTHORITATIVE_FILES)
              if name.endswith(('.json', '.geojson', '.npz'))} | {
    'name_registry.json', 'name_choices.json', 'lexicon.json', 'nation_brief.json',
    'tectonic_intent.json', 'presentation.json', 'map_presentation.json',
    'world_roster.json', 'biogeographic_realms.json', 'rock_overrides.json', 'deposit_edits.json',
    'species_overrides.json', 'divisions_overrides.json', 'world_myths.json',
    'flat_world.json', 'flat_world.npz'}
DATA_FILES -= {'source_terrain_snapshot.npz', 'source_terrain_snapshot.npz.tectonics.npz',
               'source_terrain_snapshot.npz.mountains.npz', MARKER,
               'campaigns.json', 'regional_projects.json'}
DATA_FILES.update({'WORLDBOOK.md', 'vectors_bundle.zip', 'collection-card.json', 'map_views.json'})
MAP_NAME = re.compile(r'\d{2}_[a-zA-Z0-9_.-]+\.png\Z')
ASSET_NAME = re.compile(r'[\w.-]+\.(?:png|webp|svg|json)\Z')


class _BundleBuffer(io.BytesIO):
    def write(self, data):
        # Stop while compressing, before a large incompressible world can
        # allocate its entire expanded inventory only to fail at the end.
        if self.tell() + len(data) > MAX_BUNDLE:
            raise ValueError(f'The saved world exceeds {MAX_BUNDLE // 1024**2} MB; use a project backup.')
        return super().write(data)


def allowed(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name or str(path) != name:
        return False
    return (name in DATA_FILES or bool(MAP_NAME.fullmatch(name))
            or len(path.parts) == 2 and path.parts[0] in {'projection_sources', 'arms', 'city_plans', 'plates'}
            and bool(ASSET_NAME.fullmatch(path.name))
            or len(path.parts) == 3 and path.parts[:2] == ('plates', 'retired')
            and bool(ASSET_NAME.fullmatch(path.name)))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def atlas_source_fallback(world_dir):
    """A minimal atlas source, from the summary, for a world saved without one."""
    root = Path(world_dir)
    summary = read_json(str(root/'world_summary.json'), {})
    transport = read_json(str(root/'transport_source.json'), {})
    return json.dumps({'schema_version': 1,
        'hydrology': {'river_reaches': [], 'lake_nodes': (summary.get('standing_water') or {}).get('nodes') or [],
                      'deltas': summary.get('deltas') or []},
        'civilization': {'cradles': summary.get('cradles') or [],
            'secondary': summary.get('secondary_centres') or [], 'towns': summary.get('towns') or []},
        'settlement': transport.get('settlement') or {},
        'fantasy': {'regions': summary.get('places_of_power') or [], 'leylines': []}}).encode()


def _required_files(is_flat_sheet: bool) -> set[str]:
    if is_flat_sheet:
        return (REQUIRED - {'hydrology_graph.json'}) | {'flat_world.json', 'flat_world.npz'}
    return set(REQUIRED)


def pack(world_dir):
    root = Path(world_dir)
    required = _required_files((root / 'flat_world.json').is_file())
    if not all((root / name).is_file() for name in required):
        raise ValueError('This world lacks saved river, settlement or lore records. Rebuild it once, or export a terrain-only rebuild map.')
    names = set(name for name in DATA_FILES if (root / name).is_file())
    names.update(p.name for p in root.iterdir() if p.is_file() and MAP_NAME.fullmatch(p.name))
    for folder in ('projection_sources', 'arms', 'city_plans', 'plates', 'plates/retired'):
        if (root / folder).is_symlink():
            raise ValueError('A rebuild map cannot carry linked directories')
        if (root / folder).is_dir():
            names.update(p.relative_to(root).as_posix() for p in (root / folder).iterdir()
                         if p.is_file() and allowed(p.relative_to(root).as_posix()))
    if len(names) > MAX_FILES or sum((root/name).stat().st_size for name in names) > MAX_EXPANDED:
        raise ValueError('The saved world exceeds the rebuild-map limit; use a project backup.')
    fallback = None if (root/'atlas_source.json').is_file() else atlas_source_fallback(root)
    output = _BundleBuffer()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
        for name in sorted(names):
            if (root/name).is_symlink():
                raise ValueError('A rebuild map cannot carry linked files')
            # Stream large numerical/map files into the ZIP instead of
            # allocating another complete copy alongside the bundle.
            archive.write(root/name, name)
        if fallback is not None:
            archive.writestr('atlas_source.json', fallback)
    payload = output.getvalue()
    if len(payload) > MAX_BUNDLE:
        raise ValueError(f'The saved world exceeds {MAX_BUNDLE // 1024**2} MB; use a project backup.')
    return payload


def unpack(payload, *, elevation=None, land=None):
    """Validate the entire bundle before writing any files."""
    if len(payload) > MAX_BUNDLE:
        raise ValueError(f'Saved-world rebuild data exceeds {MAX_BUNDLE // 1024**2} MB')
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            names = [row.filename for row in entries]
            required = _required_files('flat_world.json' in names)
            if (len(entries) > MAX_FILES or len(names) != len(set(names))
                    or not required | {'atlas_source.json'} <= set(names) or any(not allowed(n) for n in names)
                    or sum(row.file_size for row in entries) > MAX_EXPANDED
                    or any(row.flag_bits & 1 or row.external_attr >> 28 == 0xA for row in entries)):
                raise ValueError('Invalid saved-world rebuild inventory')
            files = {row.filename: archive.read(row) for row in entries}
        for name, data in files.items():
            if name.endswith(('.json', '.geojson')):
                value = json.loads(data)
                if not isinstance(value, (dict, list)):
                    raise ValueError('Invalid saved-world JSON record')
            if name.endswith('.npz'):
                with zipfile.ZipFile(io.BytesIO(data)) as numerical:
                    if sum(row.file_size for row in numerical.infolist()) > MAX_EXPANDED:
                        raise ValueError('Saved-world numerical fields exceed the expanded limit')
        config = json.loads(files['world_config.json'])
        expected_shape = (config['height'], config['width'])
        if 'flat_world.json' in files:
            flat_grid = (json.loads(files['flat_world.json']) or {}).get('grid') or {}
            if flat_grid.get('height') and flat_grid.get('width'):
                expected_shape = (int(flat_grid['height']), int(flat_grid['width']))
        with np.load(io.BytesIO(files['world_data.npz']), allow_pickle=False) as arrays:
            heights, coast = arrays['elevation'], arrays['land']
            if (heights.ndim != 2 or heights.size > 16_777_216 or coast.shape != heights.shape
                    or not np.isfinite(heights).all() or heights.shape != expected_shape):
                raise ValueError('Invalid saved-world terrain grid')
            if elevation is not None and (not np.array_equal(heights, elevation)
                                          or not np.array_equal(coast, land)):
                raise ValueError('Saved-world records do not match this rebuild map')
            # Force decoding now; object arrays are never accepted.
            for key in arrays.files:
                if arrays[key].dtype.hasobject:
                    raise ValueError('Saved-world arrays cannot hold Python objects')
        return files
    except (OSError, KeyError, TypeError, zipfile.BadZipFile, EOFError) as exc:
        raise ValueError(f'The saved-world rebuild data could not be read: {exc}') from exc


def config_values(cfg):
    return json.loads(json.dumps({key: value for key, value in omit_unused_ring_choices(dataclasses.asdict(cfg)).items()
                                  if key != 'out_dir'}))


RELEASED = {'schema_version': 1, 'enabled': False}


def held(config, edits):
    """The marker that holds a world's features for these saved settings and edits."""
    from .config import load_saved_config
    cfg, _ = load_saved_config(config)
    return {'schema_version': 1, 'enabled': True, 'config': config_values(cfg),
            'author_edits': digest(edits),
            'note': 'Rivers, settlements, names and lore are held; rebuilds redraw the saved world.'}


def enable(world_dir):
    from .override import get_world_overrides
    atomic_write_json(os.path.join(world_dir, MARKER), held(
        read_json(os.path.join(world_dir, 'world_config.json'), {}), get_world_overrides(world_dir)))


def enabled(world_dir):
    return (read_json(os.path.join(world_dir, MARKER), {}) or {}).get('enabled') is True


def disable(world_dir):
    atomic_write_json(os.path.join(world_dir, MARKER), RELEASED)


def restore(world_dir, payload, *, terrain_filename):
    from .config import load_saved_config, SCHEMA_VERSION_FIELD, CONFIG_SCHEMA_VERSION
    from .build_stamp import STAMP_FIELD, read_stamp
    files = unpack(payload)
    config = json.loads(files.pop('world_config.json'))
    # A portable record cannot make the renderer read a sender's filesystem.
    for key in list(config):
        if key.endswith('_path'):
            config[key] = ''
    config.update(out_dir=world_dir, terrain_heightmap_path=terrain_filename,
                  terrain_ground='as_supplied', sea_level_m=0.0, terrain_source_sea_level_m=0.0)
    cfg, _ = load_saved_config(config)
    cfg = dataclasses.replace(cfg, out_dir=world_dir)
    for name, data in files.items():
        target = Path(world_dir) / name
        # The generation directory is new; reject links even in direct callers.
        if any((Path(world_dir)/part).is_symlink()
               for part in (PurePosixPath(name), *PurePosixPath(name).parents)
               if str(part) != '.'):
            raise ValueError('Cannot restore saved-world records through a linked directory')
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(str(target), data)
    saved_config = omit_unused_ring_choices(dataclasses.asdict(cfg))
    saved_config[SCHEMA_VERSION_FIELD] = CONFIG_SCHEMA_VERSION
    if read_stamp(config) is not None:
        saved_config[STAMP_FIELD] = read_stamp(config)
    atomic_write_json(os.path.join(world_dir, 'world_config.json'), saved_config)
    enable(world_dir)
    return cfg


HELD = ('This world is preserving its rivers, settlements and lore. Choose World overview → Rebuild settings → '
        'Keep terrain only to re-simulate features before changing simulation settings or Sculpt edits.')


def check_edits(world_dir, cfg, edits):
    marker = read_json(os.path.join(world_dir, MARKER), {}) or {}
    current = config_values(cfg)
    changed = any(current.get(k) != v for k,v in marker.get('config', {}).items())
    if changed or digest(edits) != marker.get('author_edits'):
        raise ValueError(HELD)


def check_submission(world_dir, overrides, *, merge_existing=True):
    """Refuse a Sculpt submission a held world could only fail on, before any job starts."""
    if not enabled(world_dir):
        return
    from .override import _resolve_override_submission
    edits = _resolve_override_submission(world_dir, overrides, merge_existing=merge_existing)
    if digest(edits) != (read_json(os.path.join(world_dir, MARKER), {}) or {}).get('author_edits'):
        raise ValueError(HELD)


def rebuild(cfg, *, log_callback=None, progress_callback=None, cancel_callback=None,
            commit_callback=None, begin=True, atlas_enabled=False, atlas_plan=None,
            atlas_stop_callback=None, **_unused):
    """Rebuild presentation from exact saved simulation and canon records."""
    from . import publication, render
    from .deferred_atlas import _saved_atlas_inputs
    root = Path(cfg.out_dir)
    log = log_callback or (lambda *_: None)
    progress = progress_callback or (lambda *_: None)
    cancel = cancel_callback or (lambda: None)
    # Load and validate everything the redraw needs before crossing the write boundary.
    values = _saved_atlas_inputs(str(root))
    lore = read_json(str(root/'world_lore.json'), None)
    if not isinstance(lore, dict):
        raise ValueError('This world has no saved lore to preserve')
    cancel()
    record = publication.begin(str(root)) if begin else None
    committed = False
    try:
        if commit_callback:
            commit_callback()
        if begin or commit_callback is None:
            publication.writing(str(root))
        committed = True
        from .stage_checkpoint import discard
        discard(str(root))
        log('[rebuild] preserving saved rivers, settlements, names and lore; redrawing maps and books')
        progress(.1, Text("Recreating the saved world…"))
        grid, land, height = values['grid'], values['land'], values['elevation']
        hyd, civ, settle = values['hydrology'], values['civilization'], values['settlement']
        names, summary = values['names'], values['summary']
        with np.load(root/'world_data.npz', allow_pickle=False) as fields:
            ice = fields['ice_thickness_m'] if 'ice_thickness_m' in fields.files else None
            ground = fields['ground_surface'] if 'ground_surface' in fields.files else None
            civ.suitability = fields['suitability']
            hyd.is_major_river = fields['is_major_river'] if 'is_major_river' in fields.files else hyd.is_river
        relief = render.render_relief(grid, cfg, height, land, hyd, str(root/'01_relief.png'),
            names=names, biome_id=values['biome_id'], canopy=values['canopy'],
            ground_surface=ground, ice_thickness=ice)
        (root/'projection_sources').mkdir(exist_ok=True)
        relief.save(root/'projection_sources/01_relief.png')
        render.render_globes(grid, relief, str(root/'03_globes.png'))
        progress(.4, Text("Redrawing saved rivers and settlements…"))
        image = render.render_biomes(grid, cfg, height, land, hyd, values['biome_id'], values['canopy'],
            str(root/'02_biomes.png'), ground_surface=ground, ice_thickness=ice)
        image.save(root/'projection_sources/02_biomes.png')
        render.render_civilization(grid, land, civ, hyd, str(root/'12_civilisation.png'),
                                  names=names, settlement=settle, cfg=cfg, elev=height)
        render.render_landmarks_routes(grid, height, land, civ, hyd, str(root/'20_landmarks_routes.png'),
                                      names=names, settlement=settle, fantasy=values['fantasy'], cfg=cfg)
        progress(.7, Text("Rebuilding the saved lore and handbooks…"))
        from .codex import build_codex_vault
        from .handbook import build_handbooks
        build_codex_vault(str(root), lore, summary)
        build_handbooks(str(root), lore, summary)
        if atlas_enabled:
            from .deferred_atlas import render_saved_atlas_variants
            render_saved_atlas_variants(str(root), missing_only=False,
                label_output=(atlas_plan or {}).get('label_output') or 'both',
                quality=(atlas_plan or {}).get('quality') or '',
                stop_callback=atlas_stop_callback,
                atlas_options=dict(atlas_plan or {}), progress_callback=progress, log_callback=log)
            summary = read_json(str(root/'world_summary.json'), summary)
        # Keep the world name and every lore/settlement/river record byte-for-byte.
        # Reproduction provenance is separate from simulation or authored canon.
        from .upsample import invalidate_scaled_cache
        invalidate_scaled_cache(str(root))
        from .build_stamp import current_stamp
        marker = read_json(str(root/MARKER), {})
        marker['redrawn_with'] = current_stamp()
        atomic_write_json(str(root/MARKER), marker)
        publication.finish(str(root), numerical=True, summary=True)
        progress(1.0, Text("Saved world recreated"))
        return summary
    except BaseException:
        if begin:
            publication.abandon(str(root), record, committed=committed)
        raise
