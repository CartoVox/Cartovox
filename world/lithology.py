"""Named bedrock candidates and independent surficial cover.

The rock layer refines saved parent-material provinces with a separate seeded
spatial field. It does not solve stratigraphy, metamorphic grade, burial or ore
reserves. Existing province IDs, soils and resource calculations stay stable.
"""
from __future__ import annotations


import json
import math
import os
import threading
import uuid
from pathlib import Path
from collections import OrderedDict

import numpy as np

from .freshness import stat_stamp
from .manifest import atomic_write_json
from .sphere import Grid, Noise3D
from .surface import BEDROCK_INDEX
from .ui_text import Text

MODEL_VERSION = 1
OVERRIDE_FILE = 'rock_overrides.json'
LOCK = threading.RLock()
_BASE_CACHE = OrderedDict()
_CACHE_LIMIT = 64 * 1024 * 1024
FIELD_NAMES = ('lithology_id', 'rock_family_id', 'surface_cover_id', 'present_ice_cover')


class RevisionConflict(ValueError):
    pass
# key, name, family, code, colour, formation context, useful material
ROCKS = (
    ('unknown', 'Undifferentiated bedrock', 0, 'Un', '#abb4bc', 'Insufficient parent-material evidence.', 'Unspecified stone'),
    ('limestone', 'Limestone', 2, 'Ls', '#69a987', 'Carbonate-platform parent material.', 'Building stone and lime'),
    ('reef_limestone', 'Reef limestone', 2, 'Rf', '#a4ceac', 'Carbonate platform close to saved reef habitat.', 'Lime and building stone'),
    ('dolostone', 'Dolostone', 2, 'Do', '#34886e', 'Carbonate-platform variant; dolomitization is inferred.', 'Building stone and aggregate'),
    ('chalk', 'Chalk', 2, 'Ch', '#d8dec0', 'Fine carbonate-platform variant.', 'Lime and chalk'),
    ('sandstone', 'Sandstone', 2, 'Ss', '#d7b35a', 'Clastic basin parent material.', 'Building stone'),
    ('siltstone', 'Siltstone', 2, 'Si', '#a18a4d', 'Fine clastic basin parent material.', 'Local building stone'),
    ('mudstone', 'Mudstone', 2, 'Mu', '#a67658', 'Fine-grained clastic basin parent material.', 'Clay-bearing stone'),
    ('shale', 'Shale', 2, 'Sh', '#796f45', 'Fine clastic basin variant; fissility is inferred.', 'Clay and brick feedstock'),
    ('claystone', 'Claystone', 2, 'Cl', '#b46f45', 'Fine clastic basin variant.', 'Clay and ceramic feedstock'),
    ('conglomerate', 'Conglomerate', 2, 'Cg', '#c58d2f', 'Coarse clastic basin near elevated source terrain.', 'Aggregate'),
    ('chert', 'Chert', 2, 'Ct', '#9dac60', 'Siliceous sedimentary candidate within basin or carbonate ground.', 'Toolstone'),
    ('rock_salt', 'Rock salt', 2, 'Sa', '#eee3c1', 'Saved evaporite evidence in sedimentary ground.', 'Salt'),
    ('granite', 'Granite', 1, 'Gr', '#bd6669', 'Felsic crystalline continental basement.', 'Building and dimension stone'),
    ('diorite', 'Diorite', 1, 'Di', '#937097', 'Intermediate intrusive candidate in arc or crystalline ground.', 'Building stone'),
    ('gabbro', 'Gabbro', 1, 'Gb', '#65496c', 'Mafic intrusive candidate in rift or crystalline ground.', 'Aggregate and dimension stone'),
    ('rhyolite', 'Rhyolite', 1, 'Rh', '#db9da1', 'Felsic volcanic candidate in continental volcanic ground.', 'Building stone'),
    ('andesite', 'Andesite', 1, 'An', '#a484b4', 'Intermediate volcanic candidate in arc ground.', 'Building stone'),
    ('basalt', 'Basalt', 1, 'Bs', '#574574', 'Oceanic crust, continental rifts or flood-basalt provinces.', 'Aggregate and building stone'),
    ('dacite', 'Dacite', 1, 'Da', '#cf7fbb', 'Silica-rich volcanic candidate in arc ground.', 'Building stone'),
    ('obsidian', 'Obsidian', 1, 'Ob', '#78759e', 'Small felsic volcanic-glass candidate patches.', 'Toolstone'),
    ('marble', 'Marble', 3, 'Ma', '#ede4dc', 'Carbonate parent material near a saved collision setting.', 'Dimension stone and sculpture'),
    ('quartzite', 'Quartzite', 3, 'Qt', '#6491ac', 'Silica-rich metamorphic candidate in mountain belts.', 'Building stone and aggregate'),
    ('slate', 'Slate', 3, 'Sl', '#466780', 'Fine-grained metamorphic candidate in lower mountain belts.', 'Roofing and paving stone'),
    ('gneiss', 'Gneiss', 3, 'Gn', '#35516d', 'Reworked crystalline shield or mountain-belt basement.', 'Dimension stone'),
    ('schist', 'Schist', 3, 'Sc', '#83b3cb', 'Foliated metamorphic candidate in mountain belts.', 'Local stone; cleavage limits uses'),
)
INDEX = {r[0]: i for i, r in enumerate(ROCKS)}
FAMILIES = ((0, 'Undifferentiated', 'Un', '#abb4bc'),
            (1, 'Igneous', 'Ig', '#d98c9a'),
            (2, 'Sedimentary', 'Se', '#bca55d'),
            (3, 'Metamorphic', 'Mt', '#5788a7'))
FAMILY_IDS = np.array([r[2] for r in ROCKS], dtype=np.int16)
COVERS = ('Exposed or unclassified cover', 'Alluvium', 'Glacial deposits',
          'Sand deposits', 'Lake sediment', 'Marine sediment')
READING_NOTE = ('Named rocks are modelled candidates, not surveyed formations. '
                'Broad provinces and a separate seeded field guide placement; '
                'burial, depositional ages and metamorphic grade are not solved. '
                'Hatched deposits and dotted present-day ice cover the bedrock '
                'without replacing it. Material uses indicate possibilities, '
                'not quarry yields or exploitable reserves.')


def _field(fields, name, shape, default=0, dtype=float):
    names = getattr(fields, 'files', fields)
    if name not in names:
        return np.full(shape, default, dtype=dtype)
    raw = np.asarray(fields[name])
    if name == 'reef_distance_km':
        raw = np.where(np.isposinf(raw), 1e9, raw)
    if raw.shape != shape or not np.isfinite(raw).all():
        raise ValueError(f'Invalid saved geology field: {name}')
    if name == 'present_ice_cover' and not np.isin(raw, (0, 1)).all():
        raise ValueError('Invalid saved present-ice mask')
    if name in ('lithology_id', 'rock_family_id', 'surface_cover_id') and not np.equal(raw, np.floor(raw)).all():
        raise ValueError(f'Non-integer saved geology field: {name}')
    category_sizes = {'lithology_id': len(ROCKS), 'rock_family_id': len(FAMILIES), 'surface_cover_id': len(COVERS)}
    if name in category_sizes and ((raw < 0) | (raw >= category_sizes[name])).any():
        raise ValueError(f'Unknown saved geology category: {name}')
    return raw.astype(dtype, copy=False)


def classify(fields, seed=0, radius_km=6371., frame=None, distances=None, grid=None):
    """Named rocks and surficial cover from the saved fields.

    ``frame`` is the grid the fields are on when it is not the world's
    (a continent map's equal-area frame, world/frames.py): the noise is read
    at its cells' positions on the sphere. ``distances`` then gives the
    distances, km, the world measures on its own grid: ``reef`` and
    ``collision`` (to reef water and to a collision boundary). ``grid`` is
    the world's own grid where it is not a globe's (a flat world's plane,
    world/planar_grid.py): its noise coordinates and distances are read.
    """
    land = np.asarray(fields['land'], bool)
    if land.ndim != 2:
        raise ValueError('Geology requires a two-dimensional world grid')
    shape = land.shape
    elevation = _field(fields, 'elevation', shape)
    province = _field(fields, 'bedrock_id', shape, -1, np.int16)
    continental = _field(fields, 'continental_crust', shape, False, bool)
    distances = distances or {}
    if grid is not None:
        xyz = grid.xyz
    elif frame is None:
        grid = Grid(shape[1], shape[0], radius_km)
        xyz = grid.xyz
    else:
        grid = None
        lat, lon = np.deg2rad(frame.lat_deg), np.deg2rad(frame.lon_deg)
        xyz = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)],
                       axis=-1)
    noise = Noise3D(int(seed) + 847319)
    patch = .5 + .5 * noise.fbm(xyz, octaves=3, freq=5., offset=13.)
    detail = .5 + .5 * noise.fbm(xyz, octaves=3, freq=17., offset=71.)
    rock = np.zeros(shape, np.int16)
    def assign(mask, key):
        rock[mask] = INDEX[key]
    def host(key):
        return land & (province == BEDROCK_INDEX[key])
    crystalline = host('continental') | host('ancient_shield')
    assign(crystalline, 'granite')
    assign(crystalline & (patch < .36), 'gneiss')
    assign(crystalline & (detail > .7), 'diorite')
    assign(crystalline & (detail < .27), 'gabbro')
    basin = host('sedimentary_basin')
    assign(basin, 'mudstone')
    assign(basin & (patch > .55), 'sandstone')
    assign(basin & (detail < .4), 'siltstone')
    assign(basin & (detail > .62), 'shale')
    assign(basin & (detail > .72), 'claystone')
    assign(basin & (elevation > 700) & (patch > .57), 'conglomerate')
    carbonate = host('carbonate_platform')
    assign(carbonate, 'limestone')
    assign(carbonate & (patch < .4), 'dolostone')
    assign(carbonate & (detail > .68), 'chalk')
    from .biomes import BIOME_INDEX
    reef_distance = _field(fields, 'reef_distance_km', shape, 1e9)
    if 'reef' in distances:
        reef_distance = np.asarray(distances['reef'], dtype=float)
    elif 'reef_distance_km' not in getattr(fields, 'files', fields) and 'biome_id' in getattr(fields, 'files', fields):
        from .sphere import jump_flood_distance
        reef_distance = jump_flood_distance(grid, np.asarray(fields['biome_id']) == BIOME_INDEX['reef'])[0]
    assign(carbonate & (reef_distance < 80), 'reef_limestone')
    assign((basin | carbonate) & (detail < .28), 'chert')
    salt = _field(fields, 'salt_pan', shape) > .5
    evaporite = _field(fields, 'resource_evaporites', shape) > .55
    assign(basin & (salt | evaporite), 'rock_salt')
    mountain = host('young_orogen')
    assign(mountain, 'schist')
    assign(mountain & (elevation < 1600), 'slate')
    assign(mountain & (elevation > 2800), 'gneiss')
    assign(mountain & (detail > .67), 'quartzite')
    assign(mountain & (patch > .65), 'granite')
    boundary = _field(fields, 'boundary_type', shape, 0, np.int16)
    from .tectonics import COLLIDE
    collision = boundary == COLLIDE
    if 'collision' in distances:
        nearby = np.asarray(distances['collision'], dtype=float) <= 120.
    else:
        from .sphere import jump_flood_distance
        nearby = jump_flood_distance(grid, collision)[0] <= 120.
    assign(carbonate & nearby, 'marble')
    volcanic = host('volcanic_arc')
    assign(volcanic, 'andesite')
    assign(volcanic & (patch < .4), 'basalt')
    assign(volcanic & (patch > .62), 'rhyolite')
    assign(volcanic & (detail > .64), 'dacite')
    assign(volcanic & (patch > .62) & (detail < .3), 'obsidian')
    assign(host('rift_basalt') | host('flood_basalt'), 'basalt')
    # Oceanic crust remains igneous beneath its surficial sediment. Submerged
    # continental ground is undifferentiated unless saved reef evidence exists.
    if 'continental_crust' in getattr(fields, 'files', fields):
        assign(~land & ~continental, 'basalt')
    from .biomes import BIOME_INDEX
    biome = _field(fields, 'biome_id', shape, -1, np.int16)
    assign(~land & continental & (biome == BIOME_INDEX['reef']), 'reef_limestone')
    cover = np.zeros(shape, np.int16)
    age = _field(fields, 'geologic_crust_age_myr', shape, 1e9)
    from .tectonics import RIDGE
    cover[~land & ((boundary != RIDGE) & (age > 5))] = 5
    cover[land & (_field(fields, 'glacial_deposition_m', shape) > 1)] = 2
    from .surface import SOIL_INDEX
    cover[land & (_field(fields, 'soil_id', shape, -1, np.int16) == SOIL_INDEX['alluvial'])] = 1
    dune = BIOME_INDEX.get('sand_dunes', BIOME_INDEX.get('dune_desert', -100))
    cover[land & (biome == dune)] = 3
    lake = _field(fields, 'lake', shape, False, bool)
    cover[lake] = 4
    ice = (land & (biome == BIOME_INDEX.get('ice_cap', -100))) | (~land & (_field(fields, 'ice_fraction', shape) > .5))
    return {'lithology_id': rock, 'rock_family_id': FAMILY_IDS[rock],
            'surface_cover_id': cover, 'present_ice_cover': ice}


def categories(families=False):
    if families:
        return [dict(key=f'family_{i}', label=f'{code} · {name}', value=i,
                     code=code, color=color, default=True)
                for i, name, code, color in FAMILIES]
    return [dict(key=key, label=f'{code} · {name}', value=i, code=code,
                 color=color, default=True, description=reason, family=FAMILIES[family][1])
            for i, (key, name, family, code, color, reason, use) in enumerate(ROCKS)]


def _config(world_dir):
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, 'world_config.json'), {})
    radius = float(config.get('radius_km') or 6371.)
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError('Invalid saved planet radius')
    return int(config.get('seed') or 0), radius


def read_overrides(world_dir):
    path = Path(world_dir) / OVERRIDE_FILE
    if not path.exists():
        return {'schema_version': 1, 'revision': 0, 'regions': []}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('schema_version') != 1 or not isinstance(value.get('regions'), list):
            raise ValueError('Invalid rock region file')
        if type(value.get('revision')) is not int or value['revision'] < 0:
            raise ValueError('Invalid saved rock revision')
        if len(value['regions']) > 256:
            raise ValueError('Too many saved rock regions')
        value['regions'] = [validate_region(row, existing=True) for row in value['regions']]
        if len({row['id'] for row in value['regions']}) != len(value['regions']):
            raise ValueError('Duplicate rock region identities')
        return value
    except (TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError('Cannot read saved rock regions; restore the file from a backup') from exc


def validate_region(row, existing=False):
    if not isinstance(row, dict) or row.get('rock') not in INDEX:
        raise ValueError('Choose a known rock type')
    def number(key, lo, hi):
        value = row.get(key)
        if isinstance(value, bool): raise ValueError(f'Invalid {key}')
        try: value = float(value)
        except (ValueError, TypeError): raise ValueError(f'Invalid {key}') from None
        if not math.isfinite(value) or not lo <= value <= hi: raise ValueError(f'{key} must be between {lo} and {hi}')
        return value
    name = str(row.get('name') or ROCKS[INDEX[row['rock']]][1]).strip()
    if not name:
        name = ROCKS[INDEX[row['rock']]][1]
    if len(name) > 100: raise ValueError('Region names are limited to 100 characters')
    identity = str(row.get('id') or '') if existing else uuid.uuid4().hex
    if existing and (not identity or len(identity) > 64): raise ValueError('Invalid rock region identity')
    return dict(id=identity, name=name, rock=row['rock'],
                lat=number('lat', -90, 90), lon=number('lon', -180, 180),
                radius_km=number('radius_km', 1, 2500))


def region_mask(grid, region):
    lat, lon = np.deg2rad([region['lat'], region['lon']])
    point = np.array([np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)])
    # Check the sphere's xyz axis ordering against Grid (x,y,z).
    return grid.xyz @ point >= np.cos(min(np.pi, region['radius_km'] / grid.radius_km))


def _base(world_dir, fields):
    seed, radius = _config(world_dir)
    archive_signature = tuple((item.filename, item.CRC, item.file_size) for item in fields.zip.infolist()) if isinstance(fields, np.lib.npyio.NpzFile) else None
    key = (str(Path(world_dir).resolve()), stat_stamp(Path(world_dir)/'world_data.npz'), archive_signature,
           stat_stamp(Path(world_dir)/'world_config.json'), MODEL_VERSION)
    # Only cache disk-backed datasets. Callers with synthetic dicts are never
    # confused with a saved archive, and the cache is bounded by bytes.
    cacheable = isinstance(fields, np.lib.npyio.NpzFile)
    with LOCK:
        if cacheable and key in _BASE_CACHE:
            _BASE_CACHE.move_to_end(key)
            return _BASE_CACHE[key]
        names = getattr(fields, 'files', fields)
        stored = all(name in names for name in FIELD_NAMES)
        shape = np.asarray(fields['land']).shape
        if len(shape) != 2:
            raise ValueError('Invalid saved geology grid')
        if stored:
            values = {name: _field(fields, name, shape, 0, bool if name == 'present_ice_cover' else np.int16).copy()
                      for name in FIELD_NAMES}
            if np.any((values['lithology_id'] < 0) | (values['lithology_id'] >= len(ROCKS))):
                raise ValueError('Unknown saved rock ID')
            if np.any((values['surface_cover_id'] < 0) | (values['surface_cover_id'] >= len(COVERS))):
                raise ValueError('Unknown saved cover ID')
            values['rock_family_id'] = FAMILY_IDS[values['lithology_id']]
        else:
            values = classify(fields, seed, radius)
        result = values, ('Saved model candidates' if stored else 'Inferred from older saved fields')
        if cacheable:
            size = sum(value.nbytes for value in values.values())
            while _BASE_CACHE and (len(_BASE_CACHE) >= 16 or sum(v.nbytes for item in _BASE_CACHE.values() for v in item[0].values()) + size > _CACHE_LIMIT):
                _BASE_CACHE.popitem(last=False)
            if size <= _CACHE_LIMIT:
                _BASE_CACHE[key] = result
        return result


def effective(world_dir, fields=None):
    if fields is None:
        with np.load(Path(world_dir)/'world_data.npz', allow_pickle=False) as saved:
            return effective(world_dir, saved)
    base, source = _base(world_dir, fields)
    calculated = {key: value.copy() for key, value in base.items()}
    overrides = read_overrides(world_dir)
    shape = calculated['lithology_id'].shape
    authored = np.zeros(shape, bool)
    if overrides['regions']:
        _, radius = _config(world_dir)
        grid = Grid(shape[1], shape[0], radius)
        for row in overrides['regions']:
            mask = region_mask(grid, row)
            calculated['lithology_id'][mask] = INDEX[row['rock']]
            authored |= mask
    calculated['rock_family_id'] = FAMILY_IDS[calculated['lithology_id']]
    calculated['lithology_authored'] = authored
    return calculated, source, overrides


def catalogue(world_dir):
    overrides = read_overrides(world_dir)
    with np.load(Path(world_dir)/'world_data.npz', allow_pickle=False) as fields:
        source = (Text('Saved model candidates') if all(name in fields.files for name in FIELD_NAMES)
                  else Text('Inferred from older saved fields'))
        shape = fields['land'].shape
        if len(shape) != 2 or min(shape) <= 0:
            raise ValueError('Invalid saved geology grid')
        height = shape[0]
    _, radius = _config(world_dir)
    return {**overrides, 'suggested_radius_km': round(min(2500., max(25., radius * np.pi / height * 1.25))), 'model_version': MODEL_VERSION, 'source': source,
            'reading_note': READING_NOTE,
            'rocks': [dict(key=row[0], name=row[1], family=FAMILIES[row[2]][1],
                          code=row[3], color=row[4], reason=row[5], material_uses=row[6]) for row in ROCKS]}


def change(world_dir, body):
    with LOCK:
        current = read_overrides(world_dir)
        if type(body.get('revision')) is not int or body['revision'] != current['revision']:
            raise RevisionConflict('Rock regions changed in another window. Reload before saving.')
        action = body.get('action')
        if action in ('preview', 'add'):
            if len(current['regions']) >= 256: raise ValueError('Remove an existing region before adding more')
            row = validate_region(body.get('region'))
            seed, radius = _config(world_dir)
            with np.load(Path(world_dir)/'world_data.npz', allow_pickle=False) as fields:
                shape = np.asarray(fields['land']).shape
            cells = int(region_mask(Grid(shape[1],shape[0],radius), row).sum())
            if not cells: raise ValueError('This region is smaller than the saved grid. Increase its radius.')
            if action == 'preview': return {'region': row, 'affected_cells': cells, 'revision': current['revision'], 'image': preview_image(world_dir, row)}
            current['regions'].append(row)
        elif action == 'restore':
            row = validate_region(body.get('region'), existing=True)
            position = body.get('position')
            if type(position) is not int or not 0 <= position <= len(current['regions']):
                raise ValueError('Invalid restored region position')
            if len(current['regions']) >= 256 or any(item['id'] == row['id'] for item in current['regions']):
                raise ValueError('That region cannot be restored')
            _, radius = _config(world_dir)
            with np.load(Path(world_dir)/'world_data.npz', allow_pickle=False) as fields:
                height, width = fields['land'].shape
            if not region_mask(Grid(width, height, radius), row).any():
                raise ValueError('The restored region is smaller than the saved grid. Increase its radius.')
            current['regions'].insert(position, row)
        elif action == 'delete':
            rows = [r for r in current['regions'] if r['id'] != body.get('id')]
            if len(rows) == len(current['regions']): raise ValueError('That rock region no longer exists')
            current['regions'] = rows
        else: raise ValueError('Choose preview, add, delete or restore')
        # Build the response before the atomic write. A broken archive must
        # not turn a completed author write into an ambiguous failed save.
        response = catalogue(world_dir)
        current['revision'] += 1
        atomic_write_json(str(Path(world_dir)/OVERRIDE_FILE), current)
        return {**response, **current}


def cell_reading(world_dir, row, col, fields):
    """A broken optional rock layer must not hide every other cell reading."""
    try:
        return _cell_reading(world_dir, row, col, fields)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return dict(rock_source='Unavailable', rock_error=str(exc),
                    rock_reason='Named geology could not be read: ' + str(exc))


def _cell_reading(world_dir, row, col, fields):
    names = getattr(fields, 'files', fields)
    if 'land' not in names:
        return {}
    if all(key in names for key in FIELD_NAMES):
        rock_value = fields['lithology_id'][row,col]
        cover_value = fields['surface_cover_id'][row,col]
        ice_value = fields['present_ice_cover'][row,col]
        if not np.isfinite([rock_value, cover_value, ice_value]).all():
            raise ValueError('Invalid saved rock or cover value')
        if rock_value != np.floor(rock_value) or cover_value != np.floor(cover_value) or ice_value not in (0, 1):
            raise ValueError('Invalid saved rock, cover or present-ice category')
        rock_id, cover_id, ice = int(rock_value), int(cover_value), bool(ice_value)
        source = 'Saved model candidates'
    else:
        # The saved-cell tile adapter exposes its pinned archive. Reuse the
        # bounded native classification, rather than converting tile handles
        # or reclassifying an entire older world for every inspected place.
        values, source = _base(world_dir, getattr(fields, 'saved', fields))
        rock_id, cover_id = int(values['lithology_id'][row,col]), int(values['surface_cover_id'][row,col])
        ice = bool(values['present_ice_cover'][row,col])
    if not 0 <= rock_id < len(ROCKS) or not 0 <= cover_id < len(COVERS):
        raise ValueError('Invalid saved rock or cover ID')
    overrides = read_overrides(world_dir)
    authored = False
    if overrides['regions']:
        _, radius = _config(world_dir)
        height, width = fields['land'].shape
        lat = np.deg2rad(90. - (row + .5) * 180. / height)
        lon = np.deg2rad(-180. + (col + .5) * 360. / width)
        point = np.array([np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)])
        for region in overrides['regions']:
            rlat, rlon = np.deg2rad([region['lat'], region['lon']])
            centre = [np.cos(rlat)*np.cos(rlon), np.cos(rlat)*np.sin(rlon), np.sin(rlat)]
            if point @ centre >= np.cos(min(np.pi, region['radius_km']/radius)):
                authored = True
                rock_id = INDEX[region['rock']]
    rock = ROCKS[rock_id]
    return dict(rock=rock[1], rock_key=rock[0], rock_code=rock[3],
                rock_family=FAMILIES[rock[2]][1],
                rock_source='Author region' if authored else source,
                rock_reason=('Chosen by the author; formation context is not inferred for this region.' if authored else rock[5]),
                material_uses=rock[6], surface_cover=COVERS[cover_id], present_ice_cover=ice)


def preview_image(world_dir, region):
    """A bounded world-grid thumbnail of the reviewed region, never saved."""
    import base64
    from io import BytesIO
    from PIL import Image
    values, _, _ = effective(world_dir)
    rocks = values['lithology_id'].copy()
    _, radius = _config(world_dir)
    height, width = rocks.shape
    mask = region_mask(Grid(width,height,radius), region)
    rocks[mask] = INDEX[region['rock']]
    palette = np.array([[int(row[4][i:i+2],16) for i in (1,3,5)] for row in ROCKS], dtype=float)
    rgb = palette[rocks]
    rgb[~mask] = .35 * rgb[~mask] + .65 * 225.
    from .geological_survey import contact_mask
    rgb[contact_mask(mask.astype(np.uint8), np.ones(mask.shape,bool))] = [25.,30.,35.]
    image = Image.fromarray(np.clip(rgb,0,255).astype(np.uint8))
    image.thumbnail((640,320), Image.Resampling.NEAREST)
    output = BytesIO(); image.save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def paint(shade, data, rows, selected, families=False, *, marine_sediments=True,
          land_deposits=True, ice_cover=True, scale=1, frame=None):
    """Categorical bedrock with sparse, independent deposit and ice patterns."""
    from .geological_survey import contact_mask
    values = np.asarray(data['rock_family_id' if families else 'lithology_id'])
    rgb = np.full((*values.shape, 3), 231., dtype=float)
    visible = np.zeros(values.shape, bool)
    for row in rows:
        mask = (values == row['value']) & (row['key'] in selected)
        color = [int(row['color'][i:i+2],16) for i in (1,3,5)]
        rgb[mask] = np.asarray(color) * (.96 + .06 * shade[mask, None])
        visible |= mask
    rgb[contact_mask(values, visible, frame)] *= .72
    yy, xx = np.indices(values.shape)
    # Pattern spacing follows drawing density, not a new classification.
    x, y = xx // scale, yy // scale
    cover = np.asarray(data['surface_cover_id'])
    if marine_sediments:
        mask = visible & (cover == 5) & ((x+y) % 12 == 0)
        rgb[mask] = rgb[mask] * .45 + np.array([72.,132.,152.]) * .55
    if land_deposits:
        mask = visible & (cover > 0) & (cover < 5) & ((x-y) % 10 == 0)
        rgb[mask] = rgb[mask] * .35 + np.array([126.,91.,40.]) * .65
    if ice_cover:
        icy = visible & np.asarray(data['present_ice_cover'], bool)
        ring = icy & (x % 7 < 3) & (y % 7 < 3)
        rgb[ring] = [65.,110.,145.]
        dot = icy & (x % 7 < 2) & (y % 7 < 2)
        rgb[dot] = [248.,252.,255.]
    return rgb
