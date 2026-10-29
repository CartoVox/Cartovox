"""Bounded, revision-keyed drawings for the interactive relief/biome map.

Only a 512-pixel window is sampled, with a halo for lighting and shorelines.
The PNG contains the saved terrain; JSON carries its coast and river ink for
native SVG drawing in the browser. No simulation or authored files are changed.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
import hashlib
import io
import json
import math
import os
from pathlib import Path
import threading
import time
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image

from .windows_safe import replace_file

TILE_SIZE = 512
MAX_LEVEL = 6
#: 4: biome class boundaries are drawn smooth between cell centres once a
#: cell is SMOOTH_CLASSES_FROM tile pixels wide.
#: 5: their edges wander by a seeded warp, so a lone cell is no disc.
VERSION = 5
VIEWS = frozenset(("relief", "biomes"))
CACHE_BYTES = 128 * 1024 * 1024
#: Tile pixels per simulation cell from which class edges are smoothed. Below
#: it a cell is a few pixels and its square edge is already invisible.
SMOOTH_CLASSES_FROM = 4
#: How far, in cells, a class edge may wander from its interpolated line,
#: and how many seeded waves make the wandering (map_tiles._class_sampler).
WARP_CELLS = 0.35
WARP_WAVES = 4
DEPENDENCIES = ("world_data.npz", "world_config.json", "world_summary.json",
                "hydrology_graph.json")
_LOCK = threading.RLock()
_SOURCES: OrderedDict = OrderedDict()


def _render_workers() -> int:
    """Tiles drawn at once: half the cores, at most four, and one per 4 GB
    of memory (a tile peaks near 75 MB, but the machine may be building a
    world beside it). Drawn one at a time, a cold deep view of 50 tiles
    took 8 to 12 s."""
    cores = max(1, (os.cpu_count() or 2) // 2)
    try:
        memory_gb = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except (AttributeError, OSError, ValueError):
        memory_gb = 8.0
    return max(1, min(4, cores, int(memory_gb // 4)))


RENDER_WORKERS = _render_workers()
_WORKERS = threading.BoundedSemaphore(RENDER_WORKERS)
_DRAWING: dict = {}


def revision(world_dir: str) -> str:
    from .freshness import input_stamp
    from .presentation import load_presentation
    from .render_cache import app_revision
    records = input_stamp(world_dir, DEPENDENCIES)
    look = load_presentation(world_dir)
    return hashlib.sha256(json.dumps((VERSION, app_revision(), records,
                                     look["map_style"], look["shallows"],
                                     look["rivers"])).encode()).hexdigest()[:24]


def capability(world_id: str, world_dir: str, view: str) -> dict | None:
    if view not in VIEWS:
        return None
    from urllib.parse import quote
    from .presentation import PROJECTIONS
    return {"endpoint": f"/api/worlds/{quote(world_id, safe='')}/map-tile",
            "revision": revision(world_dir), "tile_size": TILE_SIZE,
            "base_width": 1024, "max_level": MAX_LEVEL,
            "projections": list(PROJECTIONS),
            "vector_geography": True}


def tile_bounds(level: int, x: int, y: int) -> dict:
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_LEVEL:
        raise ValueError(f"tile level must be an integer from 0 to {MAX_LEVEL}")
    columns, rows = 2 ** (level + 1), 2 ** level
    if not (isinstance(x, int) and isinstance(y, int)
            and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the world")
    return {"width": columns * TILE_SIZE, "height": rows * TILE_SIZE,
            "x": x * TILE_SIZE, "y": y * TILE_SIZE,
            "north": 90 - y * 180 / rows, "south": 90 - (y + 1) * 180 / rows,
            "west": -180 + x * 360 / columns, "east": -180 + (x + 1) * 360 / columns}


def _source(world_dir: str, stamp: str):
    key = (os.path.realpath(world_dir), stamp)
    if key in _SOURCES:
        _SOURCES.move_to_end(key)
        return _SOURCES[key]
    from .upsample import load_scaled_world
    from .render_studio import Source
    from .lake_display import select_lakes_for_display
    from .deltas import fan_coverage, plain_mask, drawing_sites, distributaries
    from .render import _split_wrapped_geometry, _visible_river_reaches
    from .dynamic_map_controls import dynamic_map_spec

    grid, cfg, z, land, hydro, _biomes, _canopy = load_scaled_world(world_dir, 1)
    source = Source(world_dir)
    source.biome_spec = dynamic_map_spec(world_dir, "biomes")
    source.cfg = replace(cfg, draw_graticule=False, draw_titles=False,
                         data_map_detail_scale=1, data_map_coast_detail=0.0)
    from .upsample import scaled_ice_thickness
    from .ice_sheets import ice_surface
    source.ice_thickness = scaled_ice_thickness(world_dir, 1)
    shown = ice_surface(z, land, source.ice_thickness)
    source.slopes = (
        ((np.roll(shown, -1, 1) - np.roll(shown, 1, 1)) / (2 * grid.dlon_km * 1000)).astype(np.float32),
        ((grid.roll_y(shown, -1) - grid.roll_y(shown, 1)) / (2 * grid.dlat_km * 1000)).astype(np.float32))
    source.displayed = select_lakes_for_display(
        grid, hydro, names=hydro.names, profile=cfg.lake_display_profile)
    ground = land & ~source.displayed.lake & ~source.displayed.salt_pan
    source.fan = fan_coverage(grid, hydro, ground,
                             plain=plain_mask(grid, hydro, land, z) & ground,
                             blocked=~ground)
    blocked = hydro.lake | hydro.salt_pan
    # Runs are in sheet cell units, cell i across [i, i + 1) as the fills
    # sample it. A reach's course and a delta's arms are drawn that way
    # already (world/river_course.py, world/deltas.py); only a traced channel
    # sits on cell centres at whole numbers and moves half a cell.
    source.runs = []
    for reach in _visible_river_reaches(hydro.river_reaches, grid.w):
        q = max(float(reach.get("mean_discharge_m3s", 0)), 0.01)
        order = max(int(reach.get("stream_order", 1)), 1)
        weight = float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(q + 1), 0.62, 2.8))
        for points in _split_wrapped_geometry(reach["geometry_xy"], grid.w, excluded=blocked):
            source.runs.append((np.asarray(points, dtype=float), weight))
    if not source.runs and np.any(source.is_river):
        # Older archives without a reach graph still carry a routed channel
        # mask. Render Studio traces that saved network without inventing it.
        from .render_studio import trace_channels
        for chain in trace_channels(source):
            for points in _split_wrapped_geometry(chain["points"], grid.w, excluded=blocked):
                source.runs.append((np.asarray(points) + 0.5, 0.8))
    for site in drawing_sites(grid, hydro):
        for points in distributaries(grid, land, site, blocked=blocked):
            source.runs.append((np.asarray(points, dtype=float), 0.8))
    # Keep one world only: native fields can be large on ordinary laptops.
    _SOURCES.clear()
    _SOURCES[key] = source
    return source


def _contours(field: np.ndarray, level: float):
    # contourpy is Matplotlib's marching-squares engine, without pyplot's
    # shared figure state. Pixel centres are offset by half a pixel.
    import contourpy
    return contourpy.contour_generator(z=np.ma.asarray(field, dtype=float)).lines(level)


def _sample_points(field, sx, sy, *, nearest=False):
    """Bounded bilinear sampling with longitude wrap and polar edge clamp."""
    height, width = field.shape
    if nearest:
        return field[np.clip(np.floor(sy + .5).astype(int), 0, height - 1),
                     np.floor(sx + .5).astype(int) % width]
    x, y = np.floor(sx).astype(int), np.floor(sy).astype(int)
    fx, fy = sx - x, sy - y
    a = field[np.clip(y, 0, height - 1), x % width]
    b = field[np.clip(y, 0, height - 1), (x + 1) % width]
    c = field[np.clip(y + 1, 0, height - 1), x % width]
    d = field[np.clip(y + 1, 0, height - 1), (x + 1) % width]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def _project_run(points, projection, bounds, source):
    """Densify saved courses before projection; split cuts in the sheet."""
    from .presentation import forward_fraction
    pieces = []
    for a, b in zip(points[:-1], points[1:]):
        count = max(1, int(np.ceil(np.max(np.abs(b - a)) * 4)))
        pieces.append(a + (b - a) * np.arange(count)[:, None] / count)
    if not pieces:
        return []
    p = np.concatenate([*pieces, points[-1:]])
    fx, fy = forward_fraction(projection, p[:, 0] / source.columns * 360 - 180,
                             90 - p[:, 1] / source.rows * 180)
    cuts = np.flatnonzero((np.abs(np.diff(fx)) > .1) | (np.abs(np.diff(fy)) > .1)) + 1
    result = []
    for segment in np.split(np.column_stack((fx, fy)), cuts):
        segment = segment * (bounds['width'], bounds['height']) - (bounds['x'], bounds['y'])
        if len(segment) > 1 and not (segment[:, 0].max() < -8 or segment[:, 0].min() > bounds.get('clip_width', TILE_SIZE) + 8
                                    or segment[:, 1].max() < -8 or segment[:, 1].min() > bounds.get('clip_height', TILE_SIZE) + 8):
            result.append(segment)
    return result


def _projected_runs(source, projection):
    """Keep one set of projected courses while neighbouring tiles load."""
    with _LOCK:
        return _project_courses(source, projection)


def _project_courses(source, projection):
    if getattr(source, 'course_projection', None) != projection:
        whole = {'width':1024, 'height':512, 'x':0, 'y':0, 'clip_width':1024, 'clip_height':512}
        courses = []
        for points, weight in source.runs:
            for segment in _project_run(points, projection, whole, source):
                points = segment / (1024, 512)
                courses.append((points, weight, points.min(axis=0), points.max(axis=0)))
        source.projected_courses = courses
        source.course_projection = projection
    return source.projected_courses


def _smoothed_classes(field, cell_land, nearest, land, continuous):
    """Class boundaries drawn as curves between cell centres, for appearance.

    Each class present in the tile is interpolated as a 0/1 indicator and a
    pixel takes the class with the largest weight, choosing among land
    classes on the drawn land and sea classes on the drawn sea, so the fill
    meets the coast's ink. `continuous` is _class_sampler's: it passes
    through the samples, so a cell's centre keeps its saved class, and
    every pixel's class is one saved in the cells around it. Where neither
    side has weight the nearest cell's class stays, as it was drawn before.
    """
    result = nearest.copy()
    for side, cells in ((land, cell_land), (~land, ~cell_land)):
        best = np.zeros(nearest.shape, dtype=np.float64)
        for value in np.unique(nearest):
            indicator = (field == value) & cells
            if not indicator.any():
                continue
            weight = continuous(indicator.astype(np.float32))
            wins = side & (weight > best)
            result[wins] = value
            best = np.where(wins, weight, best)
    return result


def _class_sampler(sx, sy, seed: int, columns: int):
    """Bilinear sampling at a seeded, gently warped position, for class edges.

    Interpolated as they are, a lone cell's class becomes a disc and a
    patch's edge a run of identical arcs. Each pixel instead samples up to
    WARP_CELLS from where it is, in a direction that wanders smoothly over
    the world, so a lone cell is an irregular patch. The warp is nothing at
    a cell's centre (it grows with the distance from it), so the centre
    still reads its own class; it is a function of the cell coordinates
    alone, with whole waves round the world, so tiles and the antimeridian
    meet. `sx`, `sy` are cell indices, a centre at a whole number.
    """
    rng = np.random.default_rng((int(seed) * 2654435761 + 0x9E3779B9) % (2 ** 63))
    dx = np.zeros(np.shape(sx))
    dy = np.zeros(np.shape(sx))
    for _ in range(WARP_WAVES):
        # Waves of one to three per cell, whole numbers of them round the
        # world, in random directions and phases.
        per_cell = rng.uniform(0.3, 0.7)
        kx = np.round(per_cell * columns * np.cos(rng.uniform(0, np.pi))) / columns
        ky = per_cell * np.sin(rng.uniform(0, np.pi))
        for out in (dx, dy):
            out += np.sin(2 * np.pi * (kx * sx + ky * sy) + rng.uniform(0, 2 * np.pi))
    off_x, off_y = sx - np.round(sx), sy - np.round(sy)
    # 0 at a centre, 1 at a cell's edge.
    away = 1.0 - (np.cos(np.pi * off_x) * np.cos(np.pi * off_y)) ** 2
    reach = away / np.sqrt(WARP_WAVES)
    wx = sx + np.clip(dx * reach, -1.0, 1.0) * WARP_CELLS
    wy = sy + np.clip(dy * reach, -1.0, 1.0) * WARP_CELLS
    return lambda field: _sample_points(field, wx, wy)


def _path(points: np.ndarray) -> str:
    return " ".join(f'{"M" if i == 0 else "L"}{x:.2f},{y:.2f}'
                    for i, (x, y) in enumerate(points))


def _draw(source, view: str, bounds: dict, options: dict):
    from .render_studio import sample_continuous, sample_categorical, sample_mask
    from .render import render_relief
    from .sphere import Grid
    from .presentation import load_presentation
    from .map_appearance import ramp, ramp_stops, tint_steps, band_fill, band_ramp_stops

    halo = 8
    size = (TILE_SIZE + halo * 2,) * 2
    scale = bounds["width"] / source.columns
    box = ((bounds["x"] - halo) / scale, (bounds["y"] - halo) / scale,
           (bounds["x"] + TILE_SIZE + halo) / scale,
           (bounds["y"] + TILE_SIZE + halo) / scale)
    continuous = lambda a: sample_continuous(a, box, size)
    categorical = lambda a: sample_categorical(a, box, size)
    mask = lambda a: sample_mask(a, box, size)
    projection = options.get('projection', 'equirectangular')
    valid = np.ones(size, dtype=bool)
    latitude = None
    if projection != 'equirectangular':
        from .presentation import inverse_fraction
        fx = (bounds['x'] - halo + np.arange(size[0]) + .5) / bounds['width']
        fy = (bounds['y'] - halo + np.arange(size[1]) + .5) / bounds['height']
        longitude, latitude, valid = inverse_fraction(projection, fx[None, :], fy[:, None])
        valid = valid & (fx[None, :] >= 0) & (fx[None, :] <= 1) & (fy[:, None] >= 0) & (fy[:, None] <= 1)
        sx = (longitude + 180) / 360 * source.columns - .5
        sy = (90 - latitude) / 180 * source.rows - .5
        continuous = lambda a: _sample_points(a, sx, sy)
        categorical = lambda a: _sample_points(a, sx, sy, nearest=True)
        mask = lambda a: continuous(a.astype(np.float32)) >= .5
    walls = getattr(source, "walls", None)
    z = continuous(source.elevation if walls is None else walls.sea_floor)
    from .sea_basins import land_heights
    coast = land_heights(source)
    # Signed by the saved land, so a dry hollow below the datum is land and
    # no coastline is inked round it.
    shore = z if coast is source.elevation else continuous(coast)
    land = shore > 0
    # The Satellite look draws water as water: no coast or lake ink, and
    # rivers without a bank line (world/satellite.py). Drawn finer than the
    # grid, its ground colour and its coast are read through the same seeded
    # warp as the biome map's class edges, so neither is a staircase of
    # cells; every cell's centre keeps its saved land, sea and colour.
    satellite_look = (view == "relief"
                      and load_presentation(source.world_dir)["map_style"] == "satellite")
    warped = None
    if satellite_look:
        if latitude is None:
            # Pixel centres as cell indices, as the biome tiles take them.
            sx = box[0] - .5 + (np.arange(size[0]) + .5) * (box[2] - box[0]) / size[0]
            sy = box[1] - .5 + (np.arange(size[1]) + .5) * (box[3] - box[1]) / size[1]
            sx, sy = np.meshgrid(sx, sy)
        if scale >= SMOOTH_CLASSES_FROM:
            warped = _class_sampler(sx, sy, int(getattr(source.cfg, "seed", 0) or 0),
                                    source.columns)
            land = (warped(coast) > 0) & valid
    # A built island's paving at its height, the sea beside it the sea's
    # (world/built_islands.py).
    built = None
    if walls is not None:
        z, built = walls.stand(z, land, categorical)

    def classes_of(values):
        return values if built is None else walls.classes(values, land, built, categorical)
    # A small Grid with the tile's actual latitude and physical pixel size.
    # Its artificial wrap edges are entirely outside the overdraw halo.
    grid = Grid(size[0], size[1], source.radius_km)
    grid.lat_deg = 90 - (bounds["y"] - halo + np.arange(size[1]) + 0.5) * 180 / bounds["height"]
    grid.lat2d = np.broadcast_to(np.deg2rad(grid.lat_deg)[:, None], z.shape)
    grid.dlat_km = math.pi * source.radius_km / bounds["height"]
    grid.dlon_km = np.maximum(2 * grid.dlat_km * np.cos(grid.lat2d), 1e-6)
    grid.cell_area_km2 = grid.dlat_km * grid.dlon_km
    if latitude is not None:
        grid.lat2d = np.deg2rad(latitude)
        grid.terrain_slopes = tuple(continuous(a) for a in source.slopes)
    displayed = SimpleNamespace(lake=mask(source.displayed.lake),
                                salt_pan=mask(source.displayed.salt_pan))
    hydro = SimpleNamespace(lake=mask(source.lake), salt_pan=mask(source.salt_pan),
                            land=land, rivers=[], river_reaches=[],
                            displayed_lakes=displayed,
                            displayed_delta_fan=np.clip(continuous(source.fan), 0, 1))
    look = load_presentation(source.world_dir)
    style, shallows = look["map_style"], look["shallows"]
    ground = categorical(source.ground_surface) if source.ground_surface is not None else None
    if view == "relief":
        satellite = None
        if satellite_look:
            from .satellite import grain, native_inputs, sampled_inputs
            satellite = sampled_inputs(
                native_inputs(source.world_dir), continuous, colour=warped,
                grain_field=grain(sx, sy, scale, seed=int(getattr(source.cfg, "seed", 0) or 0),
                                  columns=source.columns))
        image = render_relief(grid, source.cfg, z, land, hydro, None,
                              map_style=style, shallows=shallows,
                              biome_id=classes_of(categorical(source.biome_id)),
                              canopy=continuous(source.canopy), ground_surface=ground,
                              draw_geography=False,
                              ice_thickness=(None if source.ice_thickness is None
                                             else continuous(source.ice_thickness)),
                              satellite=satellite)
        water = ramp(np.array(-600 if style == "graphical" else -200), ramp_stops(style)[1])
        if tint_steps(style):
            water = band_fill(np.array([-1500.0]), band_ramp_stops(style)[1])[0]
        river_colour = "#468fcc" if style == "classic" else "#{:02x}{:02x}{:02x}".format(*np.clip(water, 0, 255).astype(int))
        if satellite_look:
            from .satellite import RIVER
            river_colour = "#{:02x}{:02x}{:02x}".format(*RIVER[:3])
    else:
        from .dynamic_map_paint import _neutral_geography, _paint_categories, _paint_lakes
        from .dynamic_map_types import _FieldBundle
        rgb, shade = _neutral_geography(grid, z, land, style, shallows)
        categories = source.biome_spec["categories"]
        selected = set(options["include"] if options["include"] is not None
                       else (row["key"] for row in categories))
        classes = categorical(source.biome_id)
        if scale >= SMOOTH_CLASSES_FROM:
            if latitude is None:
                # Pixel centres as cell indices, as the projected path has.
                sx = box[0] - .5 + (np.arange(size[0]) + .5) * (box[2] - box[0]) / size[0]
                sy = box[1] - .5 + (np.arange(size[1]) + .5) * (box[3] - box[1]) / size[1]
                sx, sy = np.meshgrid(sx, sy)
            sampler = _class_sampler(sx, sy, int(getattr(source.cfg, "seed", 0) or 0),
                                     source.columns)
            classes = _smoothed_classes(source.biome_id, coast > 0, classes,
                                        land, sampler)
        classes = classes_of(classes)
        rgb = _paint_categories(rgb, shade, classes,
                                categories, selected, land, view)
        rgb = _paint_lakes(rgb, _FieldBundle({"lake": hydro.lake,
                           "salt_pan": hydro.salt_pan}), options["lakes"])
        image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
        river_colour = "#468fcc"
    paths = []
    # Trace from these same interpolated samples so the ink matches the fill.
    for field, level, colour, weight, kind in () if satellite_look else (
            (shore, 0, "#364a39", 0.7, "coastline"),
            (continuous(source.displayed.lake if view == "relief" else
                        source.lake if options["lakes"] else np.zeros_like(source.lake)),
             0.5, "#477a88", 0.65, "lakes")):
        field = np.ma.array(field, mask=~valid)
        if field.count() and field.min() < level < field.max():
            for points in _contours(field, level):
                points = points + 0.5 - halo
                paths.append({"d": _path(points), "colour": colour,
                              "width": weight, "kind": kind})
    if projection != 'equirectangular' and options['rivers']:
        low = np.array((bounds['x'] - 8, bounds['y'] - 8)) / (bounds['width'], bounds['height'])
        high = np.array((bounds['x'] + TILE_SIZE + 8, bounds['y'] + TILE_SIZE + 8)) / (bounds['width'], bounds['height'])
        for points, weight, minimum, maximum in _projected_runs(source, projection):
            if np.any(maximum < low) or np.any(minimum > high):
                continue
            p = points * (bounds['width'], bounds['height']) - (bounds['x'], bounds['y'])
            paths.append({'d': _path(p), 'colour': river_colour,
                          'width': weight, 'kind': 'rivers'})
    for points, weight in source.runs if options["rivers"] and projection == 'equirectangular' else []:
        # A seam-cut course may be needed at the other edge of the world.
        for turn in (-1, 0, 1):
            p = points * scale - (bounds["x"], bounds["y"])
            p[:, 0] += turn * bounds["width"]
            if (p[:, 0].max() < -8 or p[:, 0].min() > TILE_SIZE + 8
                    or p[:, 1].max() < -8 or p[:, 1].min() > TILE_SIZE + 8):
                continue
            paths.append({"d": _path(p), "colour": river_colour,
                          "width": weight, "kind": "rivers"})
    if options["graticule"] and projection == 'equirectangular':
        for lon in range(-180, 181, 30):
            x = (lon + 180) / 360 * bounds["width"] - bounds["x"]
            if 0 <= x <= TILE_SIZE:
                paths.append({"d": f"M{x},0 L{x},{TILE_SIZE}", "colour": "#526675",
                              "width": 0.45, "kind": "graticule"})
        for lat in range(-90, 91, 30):
            y = (90 - lat) / 180 * bounds["height"] - bounds["y"]
            if 0 <= y <= TILE_SIZE:
                paths.append({"d": f"M0,{y} L{TILE_SIZE},{y}", "colour": "#526675",
                              "width": 0.45, "kind": "graticule"})
    if options['graticule'] and projection != 'equirectangular':
        for lon in range(-180, 181, 30):
            points = np.column_stack((np.full(361, (lon + 180) / 360 * source.columns),
                                      np.linspace(0, source.rows, 361)))
            for p in _project_run(points, projection, bounds, source):
                paths.append({'d': _path(p), 'colour': '#526675', 'width': .45, 'kind': 'graticule'})
        for lat in range(-90, 91, 30):
            points = np.column_stack((np.linspace(0, source.columns, 721),
                                      np.full(721, (90 - lat) / 180 * source.rows)))
            for p in _project_run(points, projection, bounds, source):
                paths.append({'d': _path(p), 'colour': '#526675', 'width': .45, 'kind': 'graticule'})
    if projection != 'equirectangular':
        image = image.convert('RGBA')
        image.putalpha(Image.fromarray(valid.astype(np.uint8) * 255))
    image = image.crop((halo, halo, halo + TILE_SIZE, halo + TILE_SIZE))
    png = io.BytesIO()
    from .render_studio import honesty, honesty_png_metadata
    if satellite_look:
        # The browser draws a dark bank line under every path of kind
        # "rivers" (web/map-tiles.js); a river seen from orbit has none.
        for path in paths:
            if path["kind"] == "rivers":
                path["kind"] = "water"
    drawn = {"simulation_resolution_unchanged": True}
    if view == "biomes" and scale >= SMOOTH_CLASSES_FROM:
        drawn["class_edges"] = ("Smoothed between cell centres for appearance; "
                                "every cell keeps its saved class.")
    metadata = honesty_png_metadata(
        honesty(source.columns, source.rows, source.radius_km, bounds["width"]),
        "Interactive map tile", extra={"bounds": bounds, **drawn})
    image.save(png, format="PNG", pnginfo=metadata, compress_level=3)
    return png.getvalue(), {"size": TILE_SIZE, "paths": paths, **drawn}


def _trim(cache_dir: Path):
    # Tiles are written side by side: a file another drawing is still
    # writing (its .tmp) or has just replaced may be gone by the time it is
    # measured, which is not an error in this drawing.
    files = []
    for path in cache_dir.glob("*.*"):
        if path.suffix == ".tmp":
            continue
        try:
            files.append((path.stat(), path))
        except FileNotFoundError:
            continue
    files.sort(key=lambda row: row[0].st_mtime_ns)
    total = sum(stat.st_size for stat, _path in files)
    for stat, path in files:
        if total <= CACHE_BYTES:
            break
        # Never evict a tile still being handed to another request.
        if stat.st_mtime < time.time() - 60:
            total -= stat.st_size
            path.unlink(missing_ok=True)


def render_tile(world_dir: str, view: str, level: int, x: int, y: int,
                *, expected_revision: str | None = None, geography=False,
                include=None, rivers=True, lakes=True, graticule=False,
                projection='equirectangular') -> Path:
    if view not in VIEWS:
        raise ValueError("interactive tiles support relief and biomes")
    bounds = tile_bounds(level, x, y)
    from .presentation import PROJECTIONS
    if projection not in PROJECTIONS:
        raise ValueError('unknown map projection')
    from .biomes import BIOME_INDEX
    if include is not None and (not isinstance(include, (tuple, list))
                               or set(include) - BIOME_INDEX.keys()):
        raise ValueError("unknown biome classes")
    options = {"include": sorted(set(include)) if include is not None else None,
               "rivers": bool(rivers), "lakes": bool(lakes), "graticule": bool(graticule)}
    if view == "relief":
        # The relief has no class filters; its rivers follow the world's
        # presentation, as its whole-sheet drawing does.
        from .presentation import load_presentation
        options = {"include": None, "rivers": load_presentation(world_dir)["rivers"],
                   "lakes": True, "graticule": False}
    options['projection'] = projection
    with _LOCK:
        stamp = revision(world_dir)
        if expected_revision and expected_revision != stamp:
            raise OSError("The world changed; reload its map catalogue.")
        cache_dir = Path(world_dir) / ".map-tiles"
        if cache_dir.is_symlink():
            raise OSError("The tile cache must be inside the saved world.")
        cache_dir.mkdir(exist_ok=True)
        choice = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()[:12]
        name = f"{stamp}-{view}-{level}-{x}-{y}-{choice}"
        png_path, json_path = cache_dir / f"{name}.png", cache_dir / f"{name}.json"
        if png_path.is_symlink() or json_path.is_symlink():
            raise OSError('The tile cache must be inside the saved world.')
        # One drawing per tile: its picture and its ink are asked for at
        # once, and the second request waits for the first's files.
        drawing = _DRAWING.setdefault(str(png_path), threading.Lock())
    try:
        with drawing:
            if not (png_path.exists() and json_path.exists()):
                _draw_into(world_dir, stamp, view, bounds, options, cache_dir,
                           png_path, json_path)
    finally:
        with _LOCK:
            if _DRAWING.get(str(png_path)) is drawing and not drawing.locked():
                del _DRAWING[str(png_path)]
    return json_path if geography else png_path


def _draw_into(world_dir, stamp, view, bounds, options, cache_dir, png_path, json_path):
    # Tiles are drawn side by side, as many as RENDER_WORKERS; loading the
    # world's fields stays one at a time.
    with _WORKERS:
        with _LOCK:
            source = _source(world_dir, stamp)
        png, vectors = _draw(source, view, bounds, options)
    if revision(world_dir) != stamp:
        raise OSError("The world changed while the tile was drawing.")
    for path, body in ((png_path, png), (json_path, json.dumps(vectors).encode())):
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            output.write(body)
        try:
            replace_file(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    with _LOCK:
        _trim(cache_dir)
