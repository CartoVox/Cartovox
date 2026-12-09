"""Viewport relief on a sheet's own grid. All coordinates are in saved cells."""
import io
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from . import flat_world, map_tiles, relief_detail, relief_light
from .dams import saved_reservoir_mask
from .flat_library import _config, _fields, summary
from .manifest import read_json
from .planar_grid import sheet_of


def level_offsets(world_dir):
    """Quadtree levels of the two sheet axes; a narrow belt needs fewer rows."""
    grid = summary(world_dir).get('grid') or {}
    return grid_level_offsets(grid)


def grid_level_offsets(grid):
    aspect = (grid.get('width') or 2) / (grid.get('height') or 1)
    steps = round(math.log2(aspect))
    return 1 + min(0, steps), 1 - max(0, steps)


def drawable(world_dir):
    """Earlier saves may carry the receiver grid without an atlas reach list."""
    folder = Path(world_dir)
    if not (folder / 'flat_world.json').is_file() or not (folder / 'world_data.npz').is_file():
        return False
    if (folder / 'atlas_source.json').is_file():
        return True
    with np.load(folder / 'world_data.npz', allow_pickle=False) as data:
        return {'elevation', 'land', 'lake', 'flat_inside', 'is_river', 'channel_receiver'} <= set(data.files)


def _reaches(world_dir, land, lake):
    hydrology = read_json(str(Path(world_dir) / 'atlas_source.json'), {}).get('hydrology', {})
    if 'river_reaches' in hydrology:
        return hydrology['river_reaches']
    from .flat_atlas import river_reaches
    fields = _fields(world_dir, ('is_river', 'channel_receiver', 'drainage_km2', 'discharge_mean_m3s'))
    if 'channel_receiver' not in fields or 'is_river' not in fields:
        return []
    zero = np.zeros(land.shape, dtype=np.float32)
    return river_reaches(fields['is_river'] & land & ~lake, fields['channel_receiver'],
                         fields.get('drainage_km2', zero), fields.get('discharge_mean_m3s', zero))


def source(world_dir):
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
    sea = map_tiles._extend(elevation, ~ground, wrap=sheet.wraps)
    low, high = relief_detail.envelope(bed, wrap=sheet.wraps)
    sea_low, sea_high = relief_detail.envelope(sea, wrap=sheet.wraps)
    courses = []
    for reach in _reaches(world_dir, land, lake):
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
                           sea=kept(sea), sea_low=kept(sea_low), sea_high=kept(sea_high),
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
                path = [f'M{p[0, 0]:.2f},{p[0, 1]:.2f}']
                for bend, following in zip(p[1:-1], p[2:]):
                    x, y = (bend + following) * .5
                    path.append(f'Q{bend[0]:.2f},{bend[1]:.2f} {x:.2f},{y:.2f}')
                path.append(f'L{p[-1, 0]:.2f},{p[-1, 1]:.2f}')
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

    shore = read(src.coast)
    land = shore > 0
    px = np.arange(count) + .5 - halo
    x = (origin[0] + px[None, :]) / scale[0] - .5
    y = (origin[1] + px[:, None]) / scale[1] - .5
    fine = map_tiles._fine_relief(x, y, src.cols, min(scale),
                                  wrap_rows=src.rows if src.sheet.wraps_y else None)

    # A pixel spans fewer kilometres along the inner equator of a torus.
    latitude = 90 - (y + .5) * 180 / src.rows
    pixel_km_x, _ = src.sheet.offsets(latitude, 0, latitude, 360 / bounds['width'])

    def shade(field, lower, upper, ramp, water=False):
        low, high = read(lower), read(upper)
        bed = read(field, Image.Resampling.BICUBIC).clip(low, high)
        z = relief_detail.add(bed, fine, low, high, relief_detail.LAND_SHARE)
        # The sheet's northwest light at the ground distance of a tile pixel.
        east, south = relief_light.drawing_gradient(z)
        east *= .04 / pixel_km_x
        south *= .04 * bounds['height'] / src.sheet.height_km
        light = np.clip((1.4 + east + south) / np.sqrt(3.96 * (1 + east**2 + south**2)), 0, 1)
        if water:
            # Keep the sheet's underwater tint and use a gentler light.
            light = .36 + .25 * (light - 1.4 / math.sqrt(3.96))
        return flat_world._ramp(z, ramp) * (.55 + .75 * light[..., None])

    rgb = np.empty((*land.shape, 3), dtype=np.float32)
    if land.any():
        rgb[land] = shade(src.bed, src.low, src.high, flat_world.LAND_RAMP)[land]
    if not land.all():
        rgb[~land] = shade(src.sea, src.sea_low, src.sea_high, flat_world.SEA_RAMP, water=True)[~land]
    rgb[read(src.lake) > 0] = flat_world.RIVER_RGB
    inside = read(src.inside, Image.Resampling.NEAREST) >= .5
    rgb[~inside] = flat_world.VOID_RGB
    if src.edge == 'walled':
        wall = np.minimum(np.minimum(x + .5, src.cols - .5 - x),
                          np.minimum(y + .5, src.rows - .5 - y)) < 2
        rgb[wall] = flat_world.WALL_RGB
    trim = halo - bleed
    picture = Image.fromarray(rgb[trim:-trim, trim:-trim].clip(0, 255).astype('uint8'))
    buffer = io.BytesIO()
    picture.save(buffer, format='PNG', compress_level=1)
    paths = _rivers(src, scale, origin)
    if land.any() and not land.all():
        for line in map_tiles._contours(np.ma.array(shore, mask=~inside), 0):
            paths.append(dict(kind='coastline', colour='#364a39', width=.7,
                              d=map_tiles._path(line + .5 - halo)))
    return buffer.getvalue(), dict(size=side, bleed=bleed, paths=paths,
                                   simulation_resolution_unchanged=True)
