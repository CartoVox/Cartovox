"""Viewport relief on a sheet's own grid. All coordinates are in saved cells."""
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from . import flat_appearance, flat_world, map_appearance, map_tiles, planet_palette, relief_detail, relief_light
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


def _reaches(world_dir, land, lake, *, elevation=None, sheet=None):
    hydrology = read_json(str(Path(world_dir) / 'atlas_source.json'), {}).get('hydrology', {})
    if 'river_reaches' in hydrology:
        return hydrology['river_reaches']
    from .flat_atlas import river_reaches
    fields = _fields(world_dir, ('is_river', 'channel_receiver', 'drainage_km2',
                                 'discharge_mean_m3s', 'discharge_min_m3s', 'discharge_peak_m3s'))
    if 'channel_receiver' not in fields or 'is_river' not in fields:
        return []
    zero = np.zeros(land.shape, dtype=np.float32)
    rows, cols = land.shape
    cell_km = (float(sheet.width_km) / max(cols, 1)) if sheet is not None else 10.0
    wraps = (bool(sheet.wraps), bool(sheet.wraps_y)) if sheet is not None else (False, False)
    return river_reaches(
        fields['is_river'] & land & ~lake, fields['channel_receiver'],
        fields.get('drainage_km2', zero), fields.get('discharge_mean_m3s', zero),
        elevation=elevation, land=land,
        discharge_min_m3s=fields.get('discharge_min_m3s'),
        discharge_peak_m3s=fields.get('discharge_peak_m3s'),
        cell_km=cell_km, wraps=wraps)


def drawn_courses(reaches, cols, rows, *, land=None, lake=None, elevation=None,
                  receiver=None, wraps=(False, False), cell_km=(1.0, 1.0),
                  meander_scale=1.0, seed=0):
    """Each reach as the course the globe's rivers take (world/river_course.py),
    eased and splined through its routed cells, with its drawn width.

    Drawn through the cell centres instead, a flat sheet's rivers were D8
    wiring at zoom: straight legs with 45 and 90 degree corners (world
    sweep, 2026-12-11). ``cell_km`` (east, south), ``meander_scale`` and
    ``seed`` are the world's, as hydrology.py gives the globe's: without
    them a course has no ground to swing over and stays on its D8 legs."""
    from .river_course import courses_for_reaches
    reaches = [dict(reach) for reach in reaches
               if len(np.asarray(reach.get('path', ()), dtype=np.int64)) >= 2]
    if reaches:
        courses_for_reaches(reaches, cols, rows, land=land, lake=lake, elevation=elevation,
                            receiver=receiver, dlon_km=np.full((rows, cols), float(cell_km[0])),
                            dlat_km=float(cell_km[1]), meander_scale=float(meander_scale),
                            seed=int(seed), planar=(bool(wraps[0]), bool(wraps[1])))
    courses = []
    for reach in reaches:
        cells = np.asarray(reach['path'], dtype=np.int64)
        drawn = reach.get('geometry_xy')
        points = (np.asarray(drawn, dtype=float) if drawn is not None and len(drawn) >= 2
                  else np.column_stack((cells % cols, cells // cols)).astype(float) + .5)
        for axis, period, wrapped in ((0, cols, wraps[0]), (1, rows, wraps[1])):
            if wrapped:
                points[:, axis] = np.unwrap(points[:, axis], period=period)
        base_width = 0.7 + 0.25 * min(5, reach.get('stream_order', 1))
        courses.append((points, base_width))
        # Braided secondary threads and abandoned oxbow bends share the same
        # polyline list with finer stroke widths so tile renderers draw them.
        for thread in reach.get('braid_xy') or ():
            tpts = np.asarray(thread, dtype=float).copy()
            for axis, period, wrapped in ((0, cols, wraps[0]), (1, rows, wraps[1])):
                if wrapped:
                    tpts[:, axis] = np.unwrap(tpts[:, axis], period=period)
            courses.append((tpts, max(0.45, base_width * 0.58)))
        for oxbow in reach.get('oxbow_xy') or ():
            opts = np.asarray(oxbow, dtype=float).copy()
            for axis, period, wrapped in ((0, cols, wraps[0]), (1, rows, wraps[1])):
                if wrapped:
                    opts[:, axis] = np.unwrap(opts[:, axis], period=period)
            courses.append((opts, max(0.50, base_width * 0.62)))
    return courses


def source(world_dir):
    """One immutable reading per worker. A rebuild changes the cache key."""
    from .presentation import load_presentation
    from .ringworld import saved_airless
    look = load_presentation(world_dir)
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
    receiver = _fields(world_dir, ('channel_receiver',)).get('channel_receiver')
    courses = drawn_courses(_reaches(world_dir, land, lake, elevation=fields['elevation'], sheet=sheet),
                            cols, rows, land=land, lake=lake,
                            elevation=fields['elevation'], receiver=receiver,
                            wraps=(sheet.wraps, sheet.wraps_y),
                            cell_km=(sheet.width_km / cols, sheet.height_km / rows),
                            meander_scale=float(config.get('channel_meander_scale') or 1.0),
                            seed=int(config.get('seed') or 0))
    boxes = np.array([(p.min(axis=0), p.max(axis=0)) for p, _ in courses])
    from . import world_slope_detail as wsd
    drawing = SimpleNamespace(sheet=sheet, rows=rows, cols=cols, edge=config.get('flat_edge'), look=look,
                              world_dir=world_dir,
                              base_elev=kept(fields['elevation']),
                              base_land=kept(land),
                              base_lake=kept(lake),
                              world_slope=wsd.state(world_dir),
                              space=saved_airless(world_dir, SimpleNamespace(**config)),
                              bed=kept(bed), low=kept(low), high=kept(high),
                              sea=kept(sea), sea_low=kept(sea_low), sea_high=kept(sea_high),
                              coast=kept(map_tiles._sign_field(ground, wrap=sheet.wraps)),
                              lake=kept(map_tiles._sign_field(periodic(lake), wrap=sheet.wraps)),
                              inside=fields['flat_inside'], courses=courses, boxes=boxes, atlas=None)
    if look["map_style"] == "shaded_atlas":
        drawing.atlas = _atlas_sheet(drawing, land)
    return drawing


def _atlas_sheet(src, land):
    """The Shaded atlas's fields on a flat sheet's cells (world/shaded_atlas.py
    ``world_pack``), carved on the whole sheet, round it where it wraps: its
    carved land's exact B-spline, its valleys and its deep floor's light."""
    from .shaded_atlas import bspline_coefficients, world_exaggeration, world_pack
    sheet, rows, cols = src.sheet, src.rows, src.cols
    latitude = 90.0 - (np.arange(rows) + .5) * 180.0 / rows
    km_x = np.maximum(np.abs(sheet.offsets(latitude, 0.0, latitude, 360.0 / cols)[0]), 1e-3)
    km_y = float(np.mean(np.abs(sheet.offsets(latitude, 0.0, latitude - 180.0 / rows, 0.0)[1])))
    ground = np.where(land, src.bed, src.sea).astype(np.float32)
    fields = world_pack(ground, km_x, max(km_y, 1e-3), wrap=bool(sheet.wraps),
                        wrap_rows=bool(sheet.wraps_y))
    carved = np.where(land, fields["height"], src.bed).astype(np.float32)
    return SimpleNamespace(
        coefficients=bspline_coefficients(carved, wrap_columns=bool(sheet.wraps),
                                          wrap_rows=bool(sheet.wraps_y), dtype=np.float32),
        colour=bspline_coefficients(src.bed, wrap_columns=bool(sheet.wraps),
                                    wrap_rows=bool(sheet.wraps_y), dtype=np.float32),
        curv=fields["curv"], deep=fields["deep"], exaggeration=world_exaggeration(km_y))


def _rivers(src, scale, origin):
    """Quadratic joins through the saved bends, endpoints fixed at confluences."""
    if not src.courses:
        return []
    lower = (origin - 4) / scale
    upper = (origin + map_tiles.TILE_SIZE + 4) / scale
    paths = []
    ink = "#%02x%02x%02x" % flat_appearance.water_ink(src.look)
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
                paths.append(dict(kind='rivers', colour=ink,
                                  width=width, d=' '.join(path)))
    return paths


def _paint_atlas(rgb, src, atlas, land, x, y, scale, fine, read, pixel_km_x, bounds,
                 ground, sea, shallows, elevation):
    """A flat sheet's tile in the Shaded atlas (world/shaded_atlas.py
    ``paint_world``), as the World map's are drawn: the saved heights
    benched for colour, the carved surface through its exact B-spline lit
    by the look's own sun, the valleys and deep floor read from the
    sheet's cells."""
    from . import render
    from .shaded_atlas import WORLD_FINE_SHARE, bspline_read, paint_world, soft_benches, tile_exaggeration
    wraps = dict(wrap_columns=bool(src.sheet.wraps), wrap_rows=bool(src.sheet.wraps_y))
    rows, cols = np.broadcast_arrays(y, x)
    low, high = read(src.low), read(src.high)
    bed = np.clip(bspline_read(atlas.colour, rows, cols, **wraps), low, high).astype(np.float32)
    z_land = relief_detail.add(bed, fine, low, high, WORLD_FINE_SHARE)
    relief = (bspline_read(atlas.coefficients, rows, cols, **wraps) + (z_land - bed)).astype(np.float32)
    sea_low, sea_high = read(src.sea_low), read(src.sea_high)
    z_sea = read(src.sea, Image.Resampling.BICUBIC).clip(sea_low, sea_high)
    if elevation is not None:
        elevation[land] = z_land[land]
    rgb[land] = flat_world._ramp(soft_benches(z_land), ground)[land]
    rgb[~land] = flat_world._ramp(flat_appearance.sea_depth(z_sea, shallows), sea)[~land]
    east, south = relief_light.drawing_gradient(np.where(land, relief, z_sea))
    km_y = src.sheet.height_km / bounds['height']
    grid = SimpleNamespace(terrain_slopes=(east / (pixel_km_x * 1000.0), south / (km_y * 1000.0)),
                           roll_y=lambda field, steps: np.roll(field, steps, axis=0))
    per_cell = float(np.sqrt(scale[0] * scale[1]))
    fields = {"curv": read(atlas.curv), "deep": read(atlas.deep),
              "exaggeration": tile_exaggeration(atlas.exaggeration, per_cell)}
    paint_world(rgb, grid, None, np.where(land, z_land, z_sea), land,
                sea_relief=map_appearance.sea_relief_shading(shallows), shallows=shallows,
                sea_stops=sea, curvature=None, neighbour_sum=render._neighbour_sum,
                neighbour_any=render._neighbour_any, atlas=fields)


def draw(src, bounds):
    """Sample only this tile and its shading halo; crop to the shared bleed."""
    side, bleed = map_tiles.TILE_SIZE, map_tiles.BLEED
    look = src.look
    shallows = look["shallows"]
    lines = map_appearance.coast_ripples(shallows)
    halo = bleed + 8 + (map_tiles.ripple_reach(lines) if lines else 0)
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

    per_cell = float(np.sqrt(scale[0] * scale[1]))
    ws = getattr(src, "world_slope", None)
    if ws is not None and per_cell > 1.25:
        from . import world_slope_detail as wsd
        needed_per = int(2 ** math.ceil(math.log2(min(64.0, max(2.0, per_cell)))))
        if wsd.has_built_tiles_in_box(ws, needed_per, float(start[1]), float(end[1]), float(start[0]), float(end[0])):
            pad_base = max(1.5, min(6.0, 20.0 / max(needed_per, 1)))
            r0_b, r1_b = float(start[1]) - pad_base, float(end[1]) + pad_base
            c0_b, c1_b = float(start[0]) - pad_base, float(end[0]) + pad_base
            win = wsd.read_feathered_world_window(
                src.world_dir, needed_per, r0_b, r1_b, c0_b, c1_b,
                src.base_elev, src.base_land, src.base_lake,
            )
            if win is not None:
                from . import continent_views as cv
                from . import shaded_atlas as sa
                w_elev = win["elevation"]
                w_land = win["land"].astype(bool)
                w_lake = win["lake"].astype(bool)
                w_per = int(win["per"])
                w_cell_km = float(win["cell_km"])
                signed_w = cv.traced_coast_height(w_elev, w_land)
                rh_w = cv.signed_height(w_elev, w_land)
                px_r = (y[:, 0] + 0.5) * w_per - 0.5 - win["r0"]
                px_c = (x[0, :] + 0.5) * w_per - 0.5 - win["c0"]
                px_r = np.clip(px_r, 0.0, max(0.0, w_elev.shape[0] - 1.0))
                px_c = np.clip(px_c, 0.0, max(0.0, w_elev.shape[1] - 1.0))
                hr_scale = max(1.01, float(per_cell / max(w_per, 1)))
                land_px = cv.sample(w_land.astype(np.float32), px_r, px_c) >= 0.5
                elev_px = cv.sample(w_elev, px_r, px_c).astype(np.float32)
                lake_px = (cv.sample(w_lake.astype(np.float32), px_r, px_c) >= 0.5) & land_px
                ground, sea = flat_appearance.ramps(look["map_style"])
                if getattr(src, "atlas", None) is not None:
                    coef_w, packed_w = sa.window_pack(rh_w, signed_w, w_cell_km)
                    lit_w = sa.pixel_light(coef_w, packed_w, px_r, px_c, hr_scale, w_cell_km)
                    vals_w = {
                        "elevation": elev_px,
                        "_signed": cv.sample(signed_w, px_r, px_c),
                        "_atlas_aux": np.stack([cv.sample(packed_w[..., k], px_r, px_c) for k in range(packed_w.shape[-1])], axis=-1),
                        "_atlas_light": lit_w,
                    }
                    rgb = sa.colour_relief(vals_w, land_px, shallows=shallows, scale_px=hr_scale)
                else:
                    east_w, south_w = relief_light.drawing_gradient(elev_px)
                    east_w *= 0.04 / pixel_km_x
                    south_w *= 0.04 * bounds['height'] / src.sheet.height_km
                    lit_w = np.clip((1.4 + east_w + south_w) / np.sqrt(3.96 * (1.0 + east_w ** 2 + south_w ** 2)), 0.0, 1.0)
                    rgb = np.empty((*land_px.shape, 3), dtype=np.float32)
                    rgb[land_px] = (flat_world._ramp(elev_px, ground) * (0.55 + 0.75 * lit_w[..., None]))[land_px]
                    sea_lit = 0.36 + 0.25 * map_appearance.sea_relief_shading(shallows) * (lit_w - 1.4 / math.sqrt(3.96))
                    rgb[~land_px] = (flat_world._ramp(flat_appearance.sea_depth(elev_px, shallows), sea) * (0.55 + 0.75 * sea_lit[..., None]))[~land_px]
                palette = look.get("planet_palette")
                if palette:
                    planet_palette.paint_ground(rgb, palette, elev_px, land_px)
                if src.space is not None:
                    from .biomes import BIOME_COLORS, BIOME_INDEX
                    space_px = read(src.space, Image.Resampling.NEAREST) >= 0.5
                    rgb[space_px & land_px] = BIOME_COLORS[BIOME_INDEX["polar_desert"]]
                    rgb[space_px & ~land_px] = BIOME_COLORS[BIOME_INDEX["ice_cap"]]
                rgb[lake_px] = flat_appearance.water_ink(look)
                inside_px = read(src.inside, Image.Resampling.NEAREST) >= 0.5
                rgb[~inside_px] = flat_world.VOID_RGB
                if src.edge == 'walled':
                    wall = np.minimum(np.minimum(x + 0.5, src.cols - 0.5 - x),
                                      np.minimum(y + 0.5, src.rows - 0.5 - y)) < 2
                    rgb[wall] = flat_world.WALL_RGB
                trim = halo - bleed
                picture = Image.fromarray(rgb[trim:-trim, trim:-trim].clip(0, 255).astype('uint8'))
                buffer = io.BytesIO()
                picture.save(buffer, format='PNG', compress_level=1)
                paths = _rivers(src, scale, origin) if look["rivers"] else []
                shore_px = cv.sample(signed_w, px_r, px_c)
                if lines:
                    paths.extend(map_tiles.ripple_lines(shore_px, inside_px, halo, lines, map_tiles.ripple_ink(look["map_style"])))
                if land_px.any() and not land_px.all():
                    coast_ink = '#364a39'
                    if getattr(src, "atlas", None) is not None:
                        from .shaded_atlas import RIM_INK
                        coast_ink = '#%02x%02x%02x' % tuple(int(v) for v in RIM_INK)
                    for line in map_tiles._contours(np.ma.array(shore_px, mask=~inside_px), 0):
                        paths.append(dict(kind='coastline', colour=coast_ink, width=0.7,
                                          d=map_tiles._path(line + 0.5 - halo)))
                return buffer.getvalue(), dict(size=side, bleed=bleed, paths=paths,
                                               simulation_resolution_unchanged=False)

    palette = look.get("planet_palette")
    elevation = np.zeros(land.shape, dtype=np.float32) if palette else None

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
            light = .36 + .25 * map_appearance.sea_relief_shading(shallows) * (light - 1.4 / math.sqrt(3.96))
            z = flat_appearance.sea_depth(z, shallows)
        elif palette:
            elevation[land] = z[land]
        return flat_world._ramp(z, ramp) * (.55 + .75 * light[..., None])

    rgb = np.empty((*land.shape, 3), dtype=np.float32)
    ground, sea = flat_appearance.ramps(look["map_style"])
    atlas = getattr(src, "atlas", None)
    if atlas is not None:
        _paint_atlas(rgb, src, atlas, land, x, y, scale, fine, read, pixel_km_x, bounds,
                     ground, sea, shallows, elevation)
    else:
        if land.any():
            rgb[land] = shade(src.bed, src.low, src.high, ground)[land]
        if not land.all():
            rgb[~land] = shade(src.sea, src.sea_low, src.sea_high, sea, water=True)[~land]
    if palette:
        planet_palette.paint_ground(rgb, palette, elevation, land)
    if src.space is not None:
        from .biomes import BIOME_COLORS, BIOME_INDEX
        space = read(src.space, Image.Resampling.NEAREST) >= .5
        rgb[space & land] = BIOME_COLORS[BIOME_INDEX["polar_desert"]]
        rgb[space & ~land] = BIOME_COLORS[BIOME_INDEX["ice_cap"]]
    rgb[read(src.lake) > 0] = flat_appearance.water_ink(look)
    inside = read(src.inside, Image.Resampling.NEAREST) >= .5
    rgb[~inside] = flat_world.VOID_RGB
    if src.edge == 'walled':
        wall = np.minimum(np.minimum(x + .5, src.cols - .5 - x),
                          np.minimum(y + .5, src.rows - .5 - y)) < 2
        rgb[wall] = flat_world.WALL_RGB
    trim = halo - bleed
    picture = Image.fromarray(rgb[trim:-trim, trim:-trim].clip(0, 255).astype('uint8'))
    encoded = map_tiles.encode_tile(picture)
    paths = _rivers(src, scale, origin) if look["rivers"] else []
    if lines:
        paths.extend(map_tiles.ripple_lines(shore, inside, halo, lines, map_tiles.ripple_ink(look["map_style"])))
    if land.any() and not land.all():
        coast_ink = '#364a39'
        if atlas is not None:
            from .shaded_atlas import RIM_INK
            coast_ink = '#%02x%02x%02x' % tuple(int(v) for v in RIM_INK)
        for line in map_tiles._contours(np.ma.array(shore, mask=~inside), 0):
            paths.append(dict(kind='coastline', colour=coast_ink, width=.7,
                              d=map_tiles._path(line + .5 - halo)))
    return encoded, dict(size=side, bleed=bleed, paths=paths,
                                   simulation_resolution_unchanged=True)
