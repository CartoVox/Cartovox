"""Independent reader for Merak's terrain-bearing .warmap JSON interchange.

Format evidence and supported boundaries: docs/merak-interchange.md. No Merak
code, artwork, fonts or external base-map data are bundled or executed here.
"""
from __future__ import annotations

import base64
import binascii
import json
import math

import numpy as np

from .drawn_rivers import (normalise_cities, normalise_labels, normalise_realms,
                           normalise_rivers, normalise_roads)

MAX_BYTES = 64 * 1024 * 1024
MAX_CELLS = 16 * 1024 * 1024
MAX_FEATURES = 20_000
SEA = 56.0
CANVAS = (1600.0, 772.0)


def looks_like_merak(value):
    if not isinstance(value, dict):
        return False
    if value.get('app') == 'merak':
        return True
    if value.get('app'):
        return False
    doc = value.get('doc', value)
    return (isinstance(doc, dict) and isinstance(doc.get('meta'), dict)
            and isinstance(doc.get('terrain'), dict)
            and any(key in doc for key in ('cities', 'territories', 'paint')))


def document(data, *, parsed=None):
    if not data or len(data) > MAX_BYTES:
        raise ValueError('Merak documents must be nonempty and at most 64 MiB.')
    try:
        value = json.loads(data) if parsed is None else parsed
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError('That Merak document is not valid JSON.') from error
    if not looks_like_merak(value):
        raise ValueError('That file is not a supported Merak .warmap document.')
    if value.get('app') == 'merak' and value.get('version') not in (1, 2):
        raise ValueError('Unsupported Merak document version; use a version 1 or 2 export.')
    doc = value.get('doc', value)
    if not isinstance(doc, dict):
        raise ValueError('The Merak document has no map object.')
    meta = doc.get('meta') or {}
    if not isinstance(meta, dict) or meta.get('region') or meta.get('city') or doc.get('hdRegion'):
        raise ValueError('Merak region/HD/city-board coordinates are not supported. Export a heightmap for coastline review.')
    return doc, value.get('blobs') or {}, value.get('version')


def decode_height(encoded, cells):
    if not isinstance(encoded, str) or not encoded or len(encoded) > MAX_BYTES:
        raise ValueError('Merak terrain has no supported encoded height grid.')
    try:
        raw = base64.b64decode(encoded[1:], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError('Merak terrain has invalid base64 data.') from error
    mode = encoded[0]
    if mode in ('D', 'H', 'R'):
        stride = 2 if mode == 'R' else 3
        if len(raw) % stride:
            raise ValueError('Merak terrain has a truncated run.')
        runs = np.frombuffer(raw, dtype=np.uint8).reshape(-1, stride)
        lengths = runs[:, 0]
        if np.any(lengths == 0) or int(lengths.sum(dtype=np.int64)) != cells:
            raise ValueError('Merak terrain run lengths do not match its dimensions.')
        samples = runs[:, 1].astype(np.int32)
        if stride == 3:
            samples += runs[:, 2].astype(np.int32) * 256
        values = np.repeat(samples, lengths)
        if mode == 'D':
            values = np.cumsum(values - 32768, dtype=np.int64) & 65535
        if mode in ('D', 'H'):
            values = values.astype(np.float32) / 32
    elif mode == 'h':
        if len(raw) != cells * 2:
            raise ValueError('Merak terrain dimensions do not match its samples.')
        values = np.frombuffer(raw, dtype='<u2').astype(np.float32) / 32
    elif mode == 'W':
        if len(raw) != cells:
            raise ValueError('Merak terrain dimensions do not match its samples.')
        values = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
    else:
        raise ValueError('Unsupported Merak terrain encoding.')
    if np.any(values < 0) or np.any(values > 255):
        raise ValueError('Merak terrain samples are outside the documented height range.')
    return values.astype(np.float32, copy=False)


def metres(samples):
    """Documented terrain scale, with signed millimetres at the coast datum."""
    heights = np.asarray(samples, dtype=np.float32)
    land = heights >= SEA
    transition = 57 + 198 * math.sqrt(6000 / 8000)
    upland = 8000 * np.square((heights - 57) / 198)
    upland = np.where(heights > transition,
                      6000 + (heights - transition) / (255 - transition) * 2849,
                      upland)
    depth_points = np.array([.02, .035, .08, .185, .33, .47, .6, .78, .92, .99])
    depths = np.array([11000, 7000, 5500, 4500, 3500, 2500, 1500, 600, 150, 0])
    seabed = -np.interp(heights / SEA, depth_points, depths)
    return np.where(land, np.maximum(.001, upland), np.minimum(-.001, seabed)).astype(np.float32)


def _natural(phi):
    squared = phi * phi
    x_factor = .8707 + squared * (-.131979 + squared * (
        -.013791 + squared ** 3 * (.003971 - .001529 * squared)))
    y = phi * (1.007226 + squared * (.015085 + squared ** 2 * (
        -.044475 + .028874 * squared - .005916 * squared ** 2)))
    return x_factor, y


def _project(lon, lat, projection):
    lam, phi = np.radians(lon), np.radians(lat)
    if projection == 'natural1':
        factor, y = _natural(phi)
        _, ymax = _natural(math.pi / 2)
        scale = min(CANVAS[0] / (2 * math.pi * .8707), CANVAS[1] / (2 * ymax))
        x = lam * factor
    elif projection == 'equirect':
        scale = min(CANVAS[0] / (2 * math.pi), CANVAS[1] / math.pi)
        x, y = lam, phi
    elif projection == 'mercator':
        scale = min(CANVAS) / (2 * math.pi)
        x, y = lam, np.log(np.tan(math.pi / 4 + np.clip(phi, -1.48442223, 1.48442223) / 2))
    else:
        raise ValueError('Unsupported Merak terrain projection.')
    return CANVAS[0] / 2 + scale * x, CANVAS[1] / 2 - scale * y


def field(data):
    doc, blobs, version = document(data)
    terrain = doc.get('terrain')
    if not isinstance(terrain, dict):
        raise ValueError('This Merak file has no terrain grid; external political/base maps are not embedded. Export a heightmap first.')
    try:
        width, height = int(terrain['w']), int(terrain['h'])
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise ValueError('Merak terrain dimensions are invalid.') from error
    if width < 2 or height < 2 or width * height > MAX_CELLS:
        raise ValueError('Merak terrain must have at least two rows/columns and at most 16 million cells.')
    encoded = terrain.get('height')
    if isinstance(encoded, dict):
        key = encoded.get('$blob')
        if not isinstance(blobs, dict) or not isinstance(key, str) or key not in blobs:
            raise ValueError('Merak terrain references a missing blob.')
        encoded = blobs[key]
    values = decode_height(encoded, width * height).reshape(height, width)
    meta = doc.get('meta') or {}
    projection = doc.get('terrainProj') or ('equirect' if meta.get('custom') and not meta.get('earth') else 'natural1')
    # Merak grids cover the projection's 1600x772 canvas, including margins.
    # Reproject cell centres instead of stretching those margins into geography.
    out_width = min(1024, max(4, width))
    out_height = out_width // 2
    lon = (np.arange(out_width) + .5) / out_width * 360 - 180
    lat = 90 - (np.arange(out_height) + .5) / out_height * 180
    x, y = _project(lon[None, :], lat[:, None], projection)
    cols = np.clip(np.floor(x / CANVAS[0] * width).astype(int), 0, width - 1)
    rows = np.clip(np.floor(y / CANVAS[1] * height).astype(int), 0, height - 1)
    result = metres(values[rows, cols])
    if projection == 'mercator':
        # Its omitted polar caps cannot be inferred from the outer raster row.
        result[np.abs(lat) > 85.05113] = -11000
    skipped = {key: len(doc[key]) for key in (
        'units', 'arrows', 'formations', 'resources', 'lore', 'decorations',
        'ownership', 'provinces', 'years', 'customAssets', 'snapshots', 'markers',
        'alliances', 'flags', 'drawings') if isinstance(doc.get(key), (dict, list)) and doc[key]}
    paint = doc.get('paint') or {}
    paint_layers = paint.get('layers') if isinstance(paint, dict) else None
    skipped.update({key: 1 for key, present in (
        ('biome_paint', terrain.get('biome')), ('paint_layers', paint_layers),
        ('presentation', doc.get('look'))) if present})
    return result, {'version': 1, 'document_version': version,
                    'source_grid': [height, width], 'projection': projection,
                    'world_name': str(meta.get('name') or '')[:160],
                    'sea_sample': SEA, 'height_scale': 'Merak hypsometry; metres',
                    'polar_caps_missing': projection == 'mercator', 'not_carried': skipped}


def read_bytes(data):
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if not looks_like_merak(value):
        return None
    doc, _, _ = document(data, parsed=value)
    raw = {key: [] for key in ('cities', 'labels', 'realms', 'rivers', 'roads', 'sea_lanes')}
    skipped = {}
    def entries(key):
        values = doc.get(key) or {}
        if not isinstance(values, dict) or len(values) > MAX_FEATURES:
            raise ValueError('Merak feature collections must be objects with at most 20,000 records.')
        items = [item for item in values.values() if isinstance(item, dict)]
        if len(items) != len(values):
            skipped[key] = len(values) - len(items)
        return items
    def points(value):
        if not isinstance(value, list) or len(value) > 200_000:
            raise ValueError('Merak paths must contain at most 200,000 coordinate pairs.')
        return value
    for city in entries('cities'):
        raw['cities'].append({'name': city.get('name'), 'kind': 'capital' if city.get('capital') else 'town',
                              'lon': city.get('x'), 'lat': city.get('y')})
    for label in entries('labels'):
        raw['labels'].append({'text': label.get('text'), 'kind': 'place',
                             'lon': label.get('x'), 'lat': label.get('y')})
    factions = doc.get('factions') or {}
    if not isinstance(factions, dict):
        raise ValueError('Merak factions must be an object.')
    for border in entries('territories'):
        faction = factions.get(border.get('factionId')) or {}
        if not isinstance(faction, dict):
            raise ValueError('Merak faction records must be objects.')
        raw['realms'].append({'name': border.get('name') or faction.get('name'),
                             'colour': faction.get('color'), 'points': points(border.get('points'))})
    carved = doc.get('riverPaths') or []
    if not isinstance(carved, list):
        raise ValueError('Merak carved rivers must be an array.')
    waterways = entries('waterways') + carved
    if len(waterways) > MAX_FEATURES:
        raise ValueError('Too many Merak rivers.')
    for river in waterways:
        if not isinstance(river, dict):
            continue
        branches = river.get('branches') or []
        if not isinstance(branches, list) or len(branches) > MAX_FEATURES:
            raise ValueError('Merak river branches are invalid.')
        for branch in branches:
            if isinstance(branch, dict):
                raw['rivers'].append({'points': points(branch.get('pts') or branch.get('base'))})
                if len(raw['rivers']) > MAX_FEATURES:
                    raise ValueError('Too many Merak river branches.')
    for route in entries('routes'):
        kind = str(route.get('kind') or '')
        target = 'sea_lanes' if kind in ('sea', 'sea_lane', 'shipping') else 'roads'
        if target == 'roads' and kind not in ('road', 'trail'):
            skipped['unsupported_routes'] = skipped.get('unsupported_routes', 0) + 1
            continue
        raw[target].append({'points': points(route.get('pts')), 'name': route.get('name'),
                            'road_class': 'track' if kind == 'trail' else 'spur'})
    normalisers = {'cities': normalise_cities, 'labels': normalise_labels,
                  'realms': normalise_realms, 'rivers': normalise_rivers,
                  'roads': normalise_roads, 'sea_lanes': normalise_roads}
    result = {key: normalisers[key](rows) for key, rows in raw.items()}
    for key in raw:
        found = len(raw[key])
        if key == 'realms':
            # Two territories of one name are one realm in two pieces.
            names = [str(row['name'] or '').strip().lower() for row in raw[key]]
            found = len({name for name in names if name}) + names.count('')
        dropped = found - len(result[key])
        if dropped:
            skipped[key] = skipped.get(key, 0) + dropped
    return {**result, 'skipped': skipped, 'world_name': str((doc.get('meta') or {}).get('name') or '')[:160]}
