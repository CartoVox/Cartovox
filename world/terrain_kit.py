"""A small, aligned terrain handoff made from a saved world's own fields.

No simulation or resolution change: the metre grid and categorical coastline
are authoritative, while the pictures are explicitly labelled presentation.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import tempfile
import zipfile

import numpy as np
from PIL import Image, PngImagePlugin

from .heightmap import heightmap_levels, heightmap_png, heightmap_pnginfo
from .manifest import MANIFEST_NAME, load_manifest, read_json

SOURCES = ('world_data.npz', 'world_config.json', 'world_summary.json',
           MANIFEST_NAME, 'world_features.geojson')


class NotReady(ValueError):
    """A world is being rebuilt or its saved sources changed during export."""


def _ready(root: Path):
    from .jobs import REGISTRY
    manifest = load_manifest(str(root)) or {}
    if manifest.get('project_status', 'completed') != 'completed':
        raise NotReady('Finish saving this world before exporting its Terrain kit.')
    status = REGISTRY.status_snapshot(manifest.get('id') or root.name, '', 0)
    if status.get('status') in ('running', 'queued'):
        raise NotReady('Wait for this world’s running job before exporting its Terrain kit.')
    return manifest


def _stamp(root: Path):
    result = []
    for name in SOURCES:
        path = root / name
        if path.is_symlink():
            raise ValueError('Terrain kit sources must be files inside this world.')
        if path.is_file():
            stat = path.stat()
            result.append((name, stat.st_size, stat.st_mtime_ns, stat.st_ino))
    return tuple(result)


def _png(values, description):
    info = PngImagePlugin.PngInfo()
    info.add_text('Software', 'CartoVox')
    info.add_text('Projection', 'Equirectangular')
    info.add_text('Description', description)
    stream = io.BytesIO()
    Image.fromarray(values).save(stream, format='PNG', pnginfo=info)
    return stream.getvalue()


def export(world_dir: str) -> str:
    """Return a unique ZIP with native heights, masks and available pictures."""
    root = Path(world_dir)
    manifest = _ready(root)
    before = _stamp(root)
    config = read_json(str(root / 'world_config.json'), {}) or {}
    from .datum_migration_validation import current_datum_recorded
    try:
        current_datum_recorded(config)
    except ValueError as exc:
        raise ValueError('This world has an unsupported elevation datum. Use Update to this version '
                         'to migrate a legacy nonzero sea level before exporting a Terrain kit. '
                         'Its saved elevations have not been changed.') from exc
    path = root / 'world_data.npz'
    if not path.is_file():
        raise FileNotFoundError('This world has no saved terrain to export.')
    assets = {}
    notes = []
    with np.load(path, allow_pickle=False) as data:
        elevation = np.asarray(data['elevation'])
        if (elevation.ndim != 2 or min(elevation.shape) < 2
                or elevation.dtype.kind not in 'fiu' or not np.isfinite(elevation).all()):
            raise ValueError('Terrain kit needs a finite, two-dimensional elevation grid.')
        if 'land' not in data.files:
            raise ValueError('Terrain kit needs the saved coastline; rebuild this older world first.')
        saved_land = np.asarray(data['land'])
        if (saved_land.dtype.kind not in 'biu' or not np.isin(saved_land, (0, 1)).all()
                or saved_land.shape != elevation.shape):
            raise ValueError('The saved coastline and elevation grid do not match.')
        land = saved_land.astype(bool)
        stream = io.BytesIO()
        np.save(stream, elevation, allow_pickle=False)
        assets['elevation_m.npy'] = stream.getvalue()
        # Ground under ice, matching the lossless grid, rather than a surface
        # that an importer could mistake for an additional thickness of rock.
        levels, scale = heightmap_levels(elevation, 16)
        scale['ground'] = 'bed'
        stream = io.BytesIO()
        heightmap_png(levels, scale).save(stream, format='PNG', pnginfo=heightmap_pnginfo(scale))
        assets['heightmap_16bit.png'] = stream.getvalue()
        assets['land_mask.png'] = _png(land.astype(np.uint8) * 255,
                                      'White = saved land (including inland water), black = ocean. Categorical coastline.')
        for field, filename in (('is_river', 'river_mask.png'), ('lake', 'lake_mask.png')):
            if field not in data.files:
                notes.append(f'{filename} omitted: this world has no saved {field} field.')
                continue
            values = np.asarray(data[field])
            if values.shape != land.shape or not np.isfinite(values).all():
                raise ValueError(f'The saved {field} grid does not match the terrain.')
            assets[filename] = _png(values.astype(bool).astype(np.uint8) * 255,
                                    f'White = saved {field} cells, black = other cells. Native grid.')
        # Existing classifier owns the interpretation; never invent a second
        # climate model just to put a colour map in this bundle.
        from .koppen import REQUIRED_FIELDS, KOPPEN_CLASSES, classify_saved_world
        climate_legend = None
        if REQUIRED_FIELDS.issubset(data.files):
            classes = classify_saved_world(str(root))
            if classes.shape != land.shape:
                raise ValueError('The climate and terrain grids do not match.')
            colours = np.asarray([row[2] for row in KOPPEN_CLASSES], dtype=np.uint8)
            rgb = np.full((*land.shape, 3), (24, 52, 98), dtype=np.uint8)
            valid = land & (classes >= 0) & (classes < len(colours))
            rgb[valid] = colours[classes[valid]]
            assets['climate_koppen.png'] = _png(rgb, 'Saved-world Köppen classification; categorical colours, annual climate.')
            climate_legend = [{'code': code, 'name': name, 'rgb': list(rgb)}
                              for code, name, rgb in KOPPEN_CLASSES]
        else:
            notes.append('climate_koppen.png omitted: the saved seasonal climate fields are incomplete.')
        # The natural-colour painter is shared with the map browser.
        if 'biome_id' in data.files:
            from .natural_colour import native_rgb, paint, source_spec
            from .species_ranges import saved_radius_km
            spec = source_spec(data)
            radius_km = saved_radius_km(str(root))
            rgb = paint(native_rgb(data, season='annual', spec=spec, radius_km=radius_km,
                                    world_dir=str(root)),
                        elevation, land, radius_km=radius_km)
            assets['natural_colour.png'] = _png(rgb, 'Natural-colour presentation of saved fields; annual view, not measured imagery.')
            notes.append(spec['reading_note'])
        else:
            notes.append('natural_colour.png omitted: saved biome fields are missing.')
    features = root / 'world_features.geojson'
    if features.is_file():
        if features.stat().st_size > 64 * 1024 * 1024:
            raise ValueError('The saved water features exceed the Terrain kit size limit.')
        document = json.loads(features.read_text(encoding='utf-8'))
        if (not isinstance(document, dict) or document.get('type') != 'FeatureCollection'
                or not isinstance(document.get('features'), list)
                or not all(isinstance(feature, dict) and isinstance(feature.get('properties'), (dict, type(None)))
                           for feature in document['features'])):
            raise ValueError('The saved water feature export is not a GeoJSON feature collection.')
        water = [feature for feature in document.get('features', [])
                 if (feature.get('properties') or {}).get('type') in
                 ('River', 'River Reach', 'Lake', 'Lake Node')]
        assets['water_features.geojson'] = (json.dumps(
            {'type': 'FeatureCollection', 'features': water}, ensure_ascii=False,
            allow_nan=False) + '\n').encode()
        notes.append('water_features.geojson contains saved river geometry and lake nodes where available; lake nodes are not shoreline polygons.')
    else:
        notes.append('water_features.geojson omitted: no saved feature export is available.')
    from desktop.version import APP_VERSION
    metadata = {
        'schema_version': 1, 'kind': 'cartovox-terrain-kit',
        'exporter_version': APP_VERSION, 'source_revision': manifest.get('active_revision'),
        'width': int(elevation.shape[1]), 'height': int(elevation.shape[0]),
        'projection': 'equirectangular', 'extent_degrees': [-180, -90, 180, 90],
        'row_order': 'north to south', 'column_order': 'west to east',
        'radius_km': config.get('radius_km', 6100.0), 'sea_level_m': 0,
        'ground': 'bed', 'heightmap_scale': scale, 'climate_legend': climate_legend,
        'files': {name: {'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
                  for name, content in assets.items()}, 'notes': notes,
    }
    assets['terrain_kit.json'] = (json.dumps(metadata, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
    assets['README.txt'] = (
        'CartoVox Terrain kit\n\n'
        'All grids use the saved simulation resolution and the same global frame.\n'
        'elevation_m.npy: lossless saved ground elevations in metres, including the seabed\n'
        'and rock under ice. Ocean datum is 0 m. The categorical land_mask.png is\n'
        'authoritative: inland basins can lie below zero without being ocean.\n'
        'heightmap_16bit.png: the same ground, quantised to 65536 grey levels.\n'
        'Its PNG metadata and terrain_kit.json give the metre scale and sea-level grey.\n'
        'Use nearest-neighbour resizing for masks and climate classes. Larger pictures\n'
        'do not add simulated terrain detail. Natural colour is presentation.\n'
        'This kit is a terrain handoff; use Rebuild map for authored terrain features,\n'
        'a world recipe for generation settings, or a project backup for the whole project.\n\n'
        + '\n'.join(notes) + '\n').encode()
    if before != _stamp(root):
        raise NotReady('The saved world changed during export. Retry with its latest revision.')
    _ready(root)
    folder = root / '.export-cache'
    if folder.is_symlink():
        raise ValueError('Terrain kit exports must stay inside this world.')
    folder.mkdir(exist_ok=True)
    handle = tempfile.NamedTemporaryFile(prefix='terrain-kit-', suffix='.zip', dir=folder, delete=False)
    target = Path(handle.name)
    handle.close()
    try:
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for name, content in assets.items():
                bundle.writestr(name, content)
        if before != _stamp(root):
            raise NotReady('The saved world changed during export. Retry with its latest revision.')
        _ready(root)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return str(target)
