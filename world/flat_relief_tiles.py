"""Viewport relief on a sheet's own grid. All coordinates are in saved cells."""
from functools import lru_cache
import io
from types import SimpleNamespace

import numpy as np
from PIL import Image

from . import flat_world, map_tiles, relief_detail
from .dams import saved_reservoir_mask
from .flat_library import _config, _fields
from .manifest import read_json
from .planar_grid import sheet_of
from pathlib import Path


@lru_cache(maxsize=1)
def source(world_dir, revision):
    """One immutable reading per worker. A rebuild changes the cache key."""
    config = _config(world_dir)
    sheet = sheet_of(config)
    fields = _fields(world_dir, ('elevation', 'land', 'lake', 'flat_inside'))
    land = fields['land'].astype(bool)
    rows, cols = land.shape
    lake = fields['lake'].astype(bool)
    reservoir = saved_reservoir_mask(world_dir, land.shape)
    if reservoir is not None:
        lake |= reservoir

    # The shared coast and elevation filters hold their north/south edges.
    # Give them periodic neighbours when both edges of a torus meet.
    pad = 4 if sheet.wraps_y else 0
    def periodic(field):
        return np.pad(field, ((pad, pad), (0, 0)), mode='wrap') if pad else field

    def kept(field):
        return field[pad:-pad].copy() if pad else field

    ground = periodic(land)
    elevation = periodic(fields['elevation'])
    bed = map_tiles._extend(elevation, ground, wrap=sheet.wraps)
    low, high = relief_detail.envelope(bed, wrap=sheet.wraps)
    hydrology = read_json(str(Path(world_dir) / 'atlas_source.json'), {}).get('hydrology', {})
    courses = []
    for reach in hydrology.get('river_reaches', ()):
        cells = np.asarray(reach['path'], dtype=np.int64)
        if len(cells) < 2:
            continue
        points = np.column_stack((cells % cols, cells // cols)).astype(float) + .5
        for axis, period, wraps in ((0, cols, sheet.wraps), (1, rows, sheet.wraps_y)):
            if wraps:
                points[:, axis] = np.unwrap(points[:, axis], period=period)
        courses.append((points, 0.7 + 0.25 * min(5, reach.get('stream_order', 1))))
    boxes = np.array([(p.min(axis=0), p.max(axis=0)) for p, _ in courses])
    return SimpleNamespace(sheet=sheet, rows=rows, cols=cols, edge=config.get('flat_edge'),
                           bed=kept(bed), low=kept(low), high=kept(high),
                           sea=kept(map_tiles._extend(elevation, ~ground, wrap=sheet.wraps)),
                           coast=kept(map_tiles._sign_field(ground, wrap=sheet.wraps)),
                           lake=kept(map_tiles._sign_field(periodic(lake), wrap=sheet.wraps)),
                           inside=fields['flat_inside'], courses=courses, boxes=boxes)


def _rivers(src, scale, origin):
    """Quadratic joins through the saved bends, endpoints fixed at confluences."""
    if not src.courses:
        return []
    lower = (origin - 4) / scale
    upper = (origin + map_tiles.TILE_SIZE + 4) / scale
    paths = []
    for dx in ((-src.cols, 0, src.cols) if src.sheet.wraps else (0,)):
        for dy in ((-src.rows, 0, src.rows) if src.sheet.wraps_y else (0,)):
            shift = np.array((dx, dy))
            visible = ((src.boxes[:, 1] + shift >= lower) &
                       (src.boxes[:, 0] + shift <= upper)).all(axis=1)
            for index in np.flatnonzero(visible):
                points, width = src.courses[index]
                p = (points + shift) * scale - origin
                path = [f'M{p[0,0]:.2f},{p[0,1]:.2f}']
                for bend, following in zip(p[1:-1], p[2:]):
                    x, y = (bend + following) * .5
                    path.append(f'Q{bend[0]:.2f},{bend[1]:.2f} {x:.2f},{y:.2f}')
                path.append(f'L{p[-1,0]:.2f},{p[-1,1]:.2f}')
                paths.append(dict(kind='rivers', colour='#%02x%02x%02x' % flat_world.RIVER_RGB,
                                  width=width, d=' '.join(path)))
    return paths


def draw(src, bounds):
    """Sample only this tile and its shading halo; crop to the shared bleed."""
    side, bleed = map_tiles.TILE_SIZE, map_tiles.BLEED
    halo = bleed + 8
    count = side + 2 * halo
    size = (count, count)
    origin = np.array((bounds['x'], bounds['y']))
    scale = np.array((bounds['width'] / src.cols, bounds['height'] / src.rows))
    start, end = (origin - halo) / scale, (origin + side + halo) / scale
    # Pillow samples a local crop. This keeps coordinates precise even at
    # street zoom and avoids copying the whole world for every tile.
    margin = np.ceil(3 * np.maximum(1, 1 / scale)).astype(int)
    left, top = np.floor(start).astype(int) - margin
    right, bottom = np.ceil(end).astype(int) + margin
    cols, rows = np.arange(left, right), np.arange(top, bottom)
    cols = cols % src.cols if src.sheet.wraps else cols.clip(0, src.cols - 1)
    rows = rows % src.rows if src.sheet.wraps_y else rows.clip(0, src.rows - 1)
    box = tuple(np.concatenate((start - (left, top), end - (left, top))))
    def read(field, method=Image.Resampling.BILINEAR):
        part = field[np.ix_(rows, cols)].astype(np.float32)
        return np.asarray(Image.fromarray(part).resize(size, method, box=box))

    land = read(src.coast) > 0
    z = read(src.bed, Image.Resampling.BICUBIC).clip(read(src.low), read(src.high))
    px = np.arange(count) + .5 - halo
    x = (origin[0] + px[None, :]) / scale[0] - .5
    y = (origin[1] + px[:, None]) / scale[1] - .5
    if land.any():
        fine = map_tiles._fine_relief(x, y, src.cols, min(scale),
                                       wrap_rows=src.rows if src.sheet.wraps_y else None)
        z = relief_detail.add(z, fine, read(src.low), read(src.high), relief_detail.LAND_SHARE)
    # The flat sheet's northwest sun, applied after adding the fine relief.
    south, east = np.gradient(z)
    east *= 0.04 * bounds['width'] / src.sheet.width_km
    south *= 0.04 * bounds['height'] / src.sheet.height_km
    light = np.clip((1.4 + east + south) / np.sqrt(3.96 * (1 + east**2 + south**2)), 0, 1)
    rgb = np.where(land[..., None], flat_world._ramp(z, flat_world.LAND_RAMP),
                   flat_world._ramp(read(src.sea), flat_world.SEA_RAMP))
    rgb *= (0.55 + 0.75 * np.where(land, light, .36))[..., None]
    rgb[read(src.lake) > 0] = flat_world.RIVER_RGB
    rgb[read(src.inside, Image.Resampling.NEAREST) < .5] = flat_world.VOID_RGB
    if src.edge == 'walled':
        wall = np.minimum(np.minimum(x + .5, src.cols - .5 - x),
                          np.minimum(y + .5, src.rows - .5 - y)) < 2
        rgb[wall] = flat_world.WALL_RGB
    trim = halo - bleed
    picture = Image.fromarray(rgb[trim:-trim, trim:-trim].clip(0, 255).astype('uint8'))
    buffer = io.BytesIO()
    picture.save(buffer, format='PNG', compress_level=1)
    return buffer.getvalue(), dict(size=side, bleed=bleed, paths=_rivers(src, scale, origin))
