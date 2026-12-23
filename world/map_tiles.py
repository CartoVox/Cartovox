"""Bounded, revision-keyed drawings for the interactive relief/biome map.

Only a 512-pixel window is sampled, with a halo for lighting and shorelines.
The picture (WebP) contains the saved terrain; JSON carries its coast and river ink for
native SVG drawing in the browser. No simulation or authored files are changed.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
from functools import lru_cache
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image, __version__ as PIL_VERSION

from . import coastline as _coastline
from . import map_tile_views as _tile_views
from . import planet_palette, tile_kernel
from .machine import cpu_count, group_memory
from .map_appearance import SHELF_BREAK_M
from .windows_safe import replace_file

TILE_SIZE = 512
TILE_HALO = 8
#: Deep enough that a tile pixel is no larger than a Retina screen pixel at
#: the map's deepest zoom (web/map-town-plans.js: two metres a pixel on an
#: Earth-sized world is level 16 at a pixel ratio of 2). Past level 6 the
#: tiles were magnified up to 3,000 times, every edge a smear.
MAX_LEVEL = 17
#: Pixels drawn past each edge of a tile, under its neighbour's. Butted
#: exactly, two tiles' anti-aliased edges let the sea show through between
#: them: a hairline grid over the whole map.
BLEED = 2
#: 4: biome class boundaries are drawn smooth between cell centres once a
#: cell is SMOOTH_CLASSES_FROM tile pixels wide.
#: 5: their edges wander by a seeded warp, so a lone cell is no disc.
#: 6: crisp coasts (a smoothed land sign, the author's drawn edges), each
#: side's heights apart, a bleed.
#: 7: rivers drawn by zoom level, ended at the drawn coast.
#: 8: rivers chosen by their system's whole basin as well, at the screen's
#: scale (``TILE_PX_PER_SCREEN_PX``).
#: 9: never fewer than the six largest river systems.
#: 10: meanders as long as the river is wide (world/river_course.py).
#: 11: a river through a hidden lake runs on to the lake drawn below it.
#: 12: the sea's colour read from its floor softened by SEA_SOFTENING_CELLS.
#: 13: ripple lines along the coast (Shallows: Ripple lines).
#: 14: ripple lines follow an author's drawn edge where the coast does.
#: 15: the political, culture, ice, storm and planet-flow views as tiles
#: (world/map_tile_views.py).
#: 16: the ground's class maps as tiles (map_tile_views.CLASS_MAPS).
#: 17: a fractal coast and lake edge (world/coastline.py), the shared light
#: (world/relief_light.py), crisp ice sheets, the shelf as one tone.
#: 18: relief finer than a cell (world/relief_detail.py), and the relief's
#: land cover drawn with the biome map's smooth class edges.
#: 19: the sea floor finer than a cell (world/seafloor_detail.py): shelf
#: breaks, canyons, ridge fabric, abyssal hills and seamounts.
#: 20: class edges smoothed at every zoom (SMOOTH_CLASSES_FROM); the shelf
#: one tone with a crisp edge (``_sea_tone``), quiet under the data maps;
#: the rainfall, natural colour and measures as tiles
#: (map_tile_views.FIELD_MAPS, MEASURE_MAPS).
#: 21: thinner glacier margins and muted shelves following the drawn coast.
#: 22: thematic coast ink and antialiased curved projection limbs.
#: 23: Natural colour shore ink and traced language-family boundaries.
#: 24: subpixel coverage of shelf and reef class edges.
#: 25: local signed contours and circular tile sampling for marine biome classes.
#: 27: signed elevation shore contours and saved dry hollows tinted in native relief.
#: 29: zoomed rivers find the finer ground, their saved course the guide (world/river_zoom.py).
#: 30: Real Earth draws its measured coast finer than the grid (world/earth_coast.py).
#: 31: the measured coast a curve through its samples, and heights held within
#: bounds that do not jump at a cell's centre (``_within_cells``).
#: 32: class edges curved as the coast is up close (``_curved_class_sampler``),
#: land over sea cells included.
VERSION = 34
#: Tile pixels per device pixel the map shows a level at. The map takes the
#: first level with at least the screen's device pixels (web/map-tiles.js),
#: so a level is shown at one to two of its pixels a device pixel, about 1.5
#: for a whole-world view on a laptop. Rivers are chosen at the screen's
#: scale, not the tile sheet's: a level drew those of a sheet up to twice
#: as wide as the one on screen.
TILE_PX_PER_SCREEN_PX = 1.5
#: The ground views (their tiles are the ground the HD region and the
#: sharpened ground re-simulate) and the views painted from saved cells
#: (world/map_tile_views.py).
TERRAIN_VIEWS = frozenset(("relief", "biomes"))
VIEWS = TERRAIN_VIEWS | _tile_views.VIEWS | {"flat_relief"}
#: The tile cache's budget per world: at least CACHE_BYTES, as much as the
#: world's own fields (a finer world has more tiles worth keeping), at most
#: CACHE_CEILING, and never more than CACHE_FREE_SHARE of the free disk. At
#: 128 MB one session of five zoom steps filled it and the opening view, the
#: first tiles drawn, was the first evicted (perf review, Dec 2026).
CACHE_BYTES = 256 * 1024 * 1024
CACHE_CEILING = 1024 * 1024 * 1024
CACHE_FREE_SHARE = 0.05
#: Tiles are kept and served as lossy WebP: a tenth of a PNG's bytes (20 KB
#: against 205 KB on 62 real tiles, encoded as fast) and decoded in half
#: the time, in every shell's webview (WKWebView, WebView2, Qt WebEngine).
#: Coast, river and name ink is vector, drawn over it. Exports read these
#: pixels and write their own PNG or JPEG.
TILE_SUFFIX = ".webp"
TILE_CONTENT_TYPE = "image/webp"
#: None keeps every pixel exactly (lossless WebP).
WEBP_QUALITY = 90
#: A tile served is touched at most this often, so the cache evicts the
#: tiles least recently used, not the first drawn.
TOUCH_EVERY_S = 60.0
#: Tile pixels per simulation cell from which class edges are smoothed. At
#: the whole world's fit a cell is two or three tile pixels and its
#: staircase showed on every coast and class edge; below one pixel a cell
#: is no step at all.
SMOOTH_CLASSES_FROM = 1
#: How far, in cells, a class edge may wander from its interpolated line,
#: and how many seeded waves make the wandering (map_tiles._class_sampler).
WARP_CELLS = 0.35
WARP_WAVES = 4
#: Tile pixels per simulation cell from which class edges are drawn as the
#: coast is: a smoothed sign of each class read bicubic along the coast's
#: seeded fractal edge (``_curved_class_sampler``). Up close, the bilinear
#: reading above draws a row of cells as a ruler-straight edge, a diagonal
#: pair as an X, and a lone cell as a diamond (ZM1, Real Earth at 49.5 N
#: 125.5 W, 2026-12-12).
CURVED_CLASSES_FROM = 6.0
#: The fractal's salt for class edges, apart from the coast's and lakes'.
CLASS_EDGE_SALT = 2
#: Class edges wander this many times as far as the coast's (its
#: FRACTAL_REACH_CELLS): a checkerboard of two classes smooths to zero lines
#: along the cells' own sides, and the coast's reach left half a cell of
#: them straight. Still nothing at a cell's centre.
CLASS_EDGE_REACH = 1.6
DEPENDENCIES = ("world_data.npz", "world_config.json", "world_summary.json",
                "hydrology_graph.json", "world_slope_detail.json")
#: The coast's sign field (world/coastline.py ``sign_field``).
SIGN_SMOOTHING_CELLS = _coastline.SIGN_SMOOTHING_CELLS
SIGN_MARGIN = _coastline.SIGN_MARGIN
#: How far either side's heights are carried across the coast (cells): as
#: far as the bicubic sampler reaches.
SIDE_REACH_CELLS = 3
#: How far the sea floor the relief colours its water by is softened, in
#: cells. A shelf break is often one cell from 60 m to 1,500 m; drawn from
#: the cells as they are, a shallow sea's edge was a staircase of pale
#: squares at the whole world's fit. The saved bathymetry is unchanged.
SEA_SOFTENING_CELLS = 0.8
#: Ripple lines (Shallows: Ripple lines): tile pixels between one line and
#: the next out from the coast, the first line's opacity, and how much each
#: further line keeps of the one before. A tile is drawn at one to two of
#: its pixels a screen pixel, so the spacing holds on screen at every zoom.
RIPPLE_SPACING_PX = 4.5
RIPPLE_OPACITY = 0.55
RIPPLE_FADE = 0.62
#: The shelf under Shelf glow (world/map_appearance.py ``shelf_step``) is
#: the sea floor above SHELF_EDGE_M, drawn as one tone to a crisp edge
#: (``_sea_tone``): coloured by the softened floor, its edge was a haze a
#: cell or two wide, pale clouds round every coast at the whole world's fit.
SHELF_EDGE_M = -0.5 * (SHELF_BREAK_M[0] + SHELF_BREAK_M[1])
#: Under a data map the shelf is drawn at this depth's tone and the open sea
#: no shallower than QUIET_SEA_M: the sea is quiet beside the land's
#: classes and measures, its shelf a calm step, not the ramp's palest tones.
QUIET_SHELF_M = -1200.0
QUIET_SEA_M = -2600.0
#: The relief looks coloured by the land's biomes (world/render.py
#: ``_graphical_landcover``): their classes are smoothed as the biome
#: map's are. The others read a biome only for built ground.
BIOME_LOOKS = frozenset(("graphical",))
#: An author's drawn edge is the coast within this many cells of it.
DRAWN_EDGE_BAND_CELLS = 1.5
#: Drawn shapes considered per world; more fall back to the smoothed sign.
MAX_DRAWN_SHAPES = 64
_LOCK = threading.RLock()
_SOURCES: OrderedDict = OrderedDict()


def _render_workers() -> int:
    """Tiles drawn at once: half the cores, at most four, and one per 4 GB
    of memory, to the nearest (an 8 GB laptop reports 7.6; a tile peaks near 75 MB, but the machine may be building a
    world beside it). Drawn one at a time, a cold deep view of 50 tiles
    took 8 to 12 s."""
    cores = max(1, cpu_count() // 2)
    try:
        memory_gb = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except (AttributeError, OSError, ValueError):
        # Windows has no sysconf. Use the same physical RAM reading as plates.
        from .plate_memory import machine_memory
        _, installed = machine_memory()
        memory_gb = installed / 2 ** 30 if installed else 8.0
    capped = group_memory()
    if capped:
        memory_gb = min(memory_gb, capped[1] / 2 ** 30)
    return max(1, min(4, cores, round(memory_gb / 4)))


RENDER_WORKERS = _render_workers()
_WORKERS = threading.BoundedSemaphore(RENDER_WORKERS)
_DRAWING: dict = {}


class StaleTileRevision(OSError):
    """A tile asked for at a revision the view has since left (an edit in
    this window or another: a nation's colour, a canon rename, a look).
    ``current`` is the revision its tiles are drawn at now."""

    def __init__(self, current: str) -> None:
        super().__init__("The world changed; reload its map catalogue.")
        self.current = current


class TileChangedWhileDrawing(OSError):
    """The source revision changed before the finished tile could be saved."""


def revision(world_dir: str, view: str | None = None) -> str:
    """What a view's tiles are drawn from. A painted view reads its own
    files as well (provinces, lore, the author's realm colours): its
    dynamic map's records (world/render_cache.py ``view_records``)."""
    from .freshness import SUMMARY_WRITTEN_LATE, input_stamp
    from .presentation import load_presentation
    from .render_cache import app_revision
    if view == "flat_relief":
        records = input_stamp(world_dir, ("world_data.npz", "world_config.json", "flat_world.json",
                                          "atlas_source.json", "dams.json", "world_slope_detail.json"))
        from .presentation import appearance_revision, load_presentation
        inputs = (VERSION, app_revision(), records, appearance_revision(world_dir))
        if os.path.isfile(os.path.join(world_dir, "world_slope_detail.json")):
            inputs += (("slope_relief", 2),)
        if load_presentation(world_dir)["map_style"] == "shaded_atlas":
            inputs += (("shaded_atlas", _atlas_version()),)
        return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()[:24]
    records = input_stamp(world_dir, DEPENDENCIES, without=SUMMARY_WRITTEN_LATE)
    look = load_presentation(world_dir)
    inputs = (VERSION, app_revision(), records, _drawn_edits_stamp(world_dir),
              look["map_style"], look["shallows"], look["rivers"])
    if "planet_palette" in look:
        inputs += (look["planet_palette"],)
    if look["map_style"] == "shaded_atlas":
        # What the look draws on the World map has its own version: a tile
        # drawn before a change to it is never served after.
        inputs += (("shaded_atlas", _atlas_version()),)
    from .home_fate import stamp as fate_stamp
    fate = fate_stamp(world_dir)
    if fate is not None:
        inputs += (("home_fate", fate),)
    heights = _earth_heights_identity(world_dir)
    if heights is not None:
        # A Real Earth world draws its close zooms from the finest height
        # pack installed (world/earth_heights.py): installing or removing
        # one redraws its tiles. Without a pack the key is as it was.
        inputs += (("earth_heights", heights),)
    base = hashlib.sha256(json.dumps(inputs).encode()).hexdigest()[:24]
    if view == "civilization":
        from .sheet_style import SUITABILITY_STOPS
        from .transport_facts import FEATURE_INPUTS
        from .walls import SAVED_FILE
        routes = input_stamp(world_dir, (*FEATURE_INPUTS, SAVED_FILE))
        return hashlib.sha256(json.dumps((base, view, routes, SUITABILITY_STOPS)).encode()).hexdigest()[:24]
    if view in _tile_views.FLOW_VIEWS:
        # Projected streamlines now carry an identity shared by adjacent tiles.
        return hashlib.sha256(f"{base}/flow-ink-1".encode()).hexdigest()[:24]
    if view not in _tile_views.PAINTED_VIEWS:
        return base
    from .render_cache import view_records
    return hashlib.sha256(json.dumps((base, view, view_records(world_dir, view)),
                                     default=str).encode()).hexdigest()[:24]


def window_revision(world_dir: str) -> str:
    """What a window simulated or sharpened again is drawn from: the map's
    ground and the whole summary, its city plans included."""
    from .freshness import source_record
    inputs = (revision(world_dir), source_record(world_dir, "world_summary.json"))
    return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()[:24]


def _atlas_version() -> int:
    """The Shaded atlas's World map version (world/shaded_atlas.py)."""
    from .shaded_atlas import WORLD_VERSION
    return WORLD_VERSION


def _earth_heights_identity(world_dir: str):
    """The installed height pack a Real Earth world's tiles read, or None."""
    from .earth_heights import identity
    pack = identity()
    if pack is None:
        return None
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return pack if config.get("real_earth") else None


def _drawn_edits_stamp(world_dir: str) -> str:
    """The part of overrides.json a tile reads: its terrain edits, whose
    drawn coasts the tiles follow (``_drawn_shapes``).

    The whole file used to be stamped, so saving a story pin, a region brief
    or any other edit there moved every tile's revision while the open map
    still asked for the old one, and its tiles came back 409.
    """
    from .freshness import stat_stamp
    stamp = stat_stamp(os.path.join(world_dir, "overrides.json"))
    return _drawn_edits_digest(os.path.realpath(world_dir), stamp)


@lru_cache(maxsize=64)
def _drawn_edits_digest(world_dir: str, stamp: tuple) -> str:
    from .edit_schema import enabled_operations
    from .freshness import digest
    # Not world.override's reader: importing it brought the rebuild and
    # render stack into every tile revision and title picture.
    from .saved_overrides import get_world_overrides
    if stamp == ("unreadable",):
        return "unreadable"
    try:
        # No file reads as no edits, as an empty one does.
        operations = [] if stamp == ("missing",) else enabled_operations(
            get_world_overrides(world_dir).get("elevation_nudges") or [])
    except (OSError, ValueError):
        return "unreadable"
    return digest(operations, default=str)


def capability(world_id: str, world_dir: str, view: str) -> dict | None:
    """How the World map asks for a view's tiles; None for a view not
    drawn as tiles, or one the saved world cannot draw that way.
    ``terrain`` says the tiles are the ground the HD region refines."""
    if view not in VIEWS:
        return None
    flat = view == "flat_relief"
    sheet_grid = {}
    if flat:
        from .flat_relief_tiles import drawable, level_offsets
        if not drawable(world_dir):
            return None
        sheet_grid["level_offsets"] = level_offsets(world_dir)
    if view in _tile_views.VIEWS and not _tile_views.drawable(world_dir, view):
        return None
    from urllib.parse import quote
    from .presentation import PROJECTIONS
    from . import map_field_themes
    return {"endpoint": f"/api/worlds/{quote(world_id, safe='')}/map-tile",
            "revision": revision(world_dir, view), "tile_size": TILE_SIZE,
            "base_width": 1024, "max_level": MAX_LEVEL, "bleed": BLEED,
            **sheet_grid,
            "projections": ["equirectangular"] if flat else list(PROJECTIONS),
            "fields": view in map_field_themes.VIEWS,
            "vector_geography": True, "terrain": view in TERRAIN_VIEWS,
            "bundle": flat or view == "relief"}


def tile_counts(level, offsets=(1, 0)):
    return tuple(1 << max(0, level + shift) for shift in offsets)


def tile_bounds(level: int, x: int, y: int, offsets=(1, 0)) -> dict:
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= MAX_LEVEL:
        raise ValueError(f"tile level must be an integer from 0 to {MAX_LEVEL}")
    columns, rows = tile_counts(level, offsets)
    if not (isinstance(x, int) and isinstance(y, int)
            and 0 <= x < columns and 0 <= y < rows):
        raise ValueError("tile is outside the world")
    return {"width": columns * TILE_SIZE, "height": rows * TILE_SIZE,
            "x": x * TILE_SIZE, "y": y * TILE_SIZE,
            "north": 90 - y * 180 / rows, "south": 90 - (y + 1) * 180 / rows,
            "west": -180 + x * 360 / columns, "east": -180 + (x + 1) * 360 / columns}


def _sheet_source(world_dir, stamp):
    from .flat_relief_tiles import source
    key = (os.path.realpath(world_dir), stamp)
    if key not in _SOURCES:
        drawing = source(world_dir)
        _SOURCES.clear()
        _SOURCES[key] = drawing
    return _SOURCES[key]


def _picture_terms(source, coast_cells):
    # These envelopes only feed the picture renderer. A hardware field
    # upload needs neither of them. Complete a shared source under _LOCK
    # if the next request switches to pictures.
    from . import relief_detail, seafloor_detail
    from .tectonics import RIDGE
    sea_floor = source.elevation if source.walls is None else source.walls.sea_floor
    source.shelf_reach = _shelf_reach(coast_cells)
    source.land_envelope = relief_detail.envelope(source.land_side)
    source.sea_detail = seafloor_detail.Floor(
        _extend(sea_floor, ~coast_cells), ~coast_cells, drainage=source.drainage,
        ridge=np.asarray(source.boundary_type) == RIDGE, igneous=source.igneous)


def _source(world_dir: str, stamp: str, need_river_courses: bool = True, *, picture=True):
    key = (os.path.realpath(world_dir), stamp)
    if key in _SOURCES:
        _SOURCES.move_to_end(key)
        source = _SOURCES[key]
        if picture and not hasattr(source, "sea_detail"):
            from .sea_basins import land_heights
            _picture_terms(source, land_heights(source) > 0)
        if need_river_courses and not source.river_courses_ready:
            parts = _kept_parts(world_dir, source)
            for name in ("course_blocked", "courses", "extra_runs", "runs"):
                setattr(source, name, parts[name])
            source.river_courses_ready = True
        return source
    from .render_studio import Source
    from .dynamic_map_controls import dynamic_map_spec
    from .upsample import scaled_ice_thickness

    source = Source(world_dir)
    source.biome_spec = dynamic_map_spec(world_dir, "biomes")
    # The saved config, read as load_scaled_world reads it.
    source.cfg = replace(source.cfg, draw_graticule=False,
                         draw_titles=False, data_map_detail_scale=1,
                         data_map_coast_detail=0.0)
    source.ice_thickness = scaled_ice_thickness(world_dir, 1)
    # The saved-ground terms and river ink are pure derived answers. A
    # relief view with hidden rivers needs only ground, including its lake
    # selections and delta washes. Load the courses if a later view wants
    # them, without replacing the ground an in-flight tile is using.
    for name, value in _kept_parts(world_dir, source, need_river_courses).items():
        setattr(source, name, value)
    source.river_courses_ready = need_river_courses
    source.tile_ground = OrderedDict()
    source.level_runs = {}
    source.level_run_extents = {}
    source.level_run_lock = threading.Lock()
    # Crisp coasts and lakes (VERSION 6): a smoothed sign for each edge,
    # each side's own heights, the author's drawn edges.
    from .sea_basins import land_heights
    shore_heights = land_heights(source)
    coast_cells = shore_heights > 0
    source.coast_sign = _coastline.elevation_sign_field(shore_heights)
    # Real Earth's coast finer than the grid where the world still has it
    # (VERSION 30, world/earth_coast.py).
    from .earth_coast import trusted_cells
    source.earth_coast = trusted_cells(world_dir, source.cfg, coast_cells)
    # Measured heights finer than the grid, where an author installed a
    # pack, in the same trusted cells (world/earth_heights.py, RD51).
    source.earth_heights = None
    if source.earth_coast is not None:
        from .earth_heights import finest
        source.earth_heights = finest()
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        source.observed_lake_bits = data.get("observed_lake_subcells")
        source.observed_visible_lakes = None
        if source.observed_lake_bits is not None and source.cfg.lake_display_profile != "scientific":
            shore_ids = data["observed_shore_id"]
            visible = np.unique(shore_ids[source.displayed.lake])
            source.observed_visible_lakes = np.isin(shore_ids, visible[visible > 0])
        source.below_datum = ((source.elevation < 0) & data["land"].astype(bool)
                              if "land" in data.files else np.zeros_like(coast_cells))
    source.lake_sign = _sign_field(source.displayed.lake)
    source.below_datum_sign = _sign_field(source.below_datum) if source.below_datum.any() else None
    source.saved_lake_sign = _sign_field(source.lake)
    sea_floor = source.elevation if source.walls is None else source.walls.sea_floor
    sea_cells, ground_cells, ground = ~coast_cells, coast_cells, source.elevation
    from .earth_coast import measured_sides
    sides = measured_sides(coast_cells, source.earth_coast)
    if sides is not None:
        water, depths, dry, heights = sides
        sea_cells, sea_floor = sea_cells | water, np.where(water, depths, sea_floor)
        ground_cells, ground = ground_cells | dry, np.where(dry, heights, ground)
    source.land_side = _extend(ground, ground_cells)
    source.sea_side = _smooth(_extend(sea_floor, sea_cells), SEA_SOFTENING_CELLS)
    source.drawn_shapes = _drawn_shapes(world_dir, coast_cells)
    if picture or sides is not None:
        _picture_terms(source, coast_cells)
    source.class_edges = {}
    # The shared light's ambient and valley terms (world/relief_light.py),
    # on the ground each side draws: the land's heights, the sea's floor.
    from . import relief_light
    rows = source.rows
    dlat_km = math.pi * source.radius_km / rows
    latitude = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
    lit_ground = np.where(coast_cells, source.land_side, source.sea_side)
    if source.ice_thickness is not None:
        lit_ground = lit_ground + np.where(coast_cells, np.maximum(source.ice_thickness, 0.0), 0.0)
    # Only the previous revision of this same grid can supply the light.
    # Keep its inputs beside the existing one-world cache, never on disk.
    previous = None
    lit_ground = np.asarray(lit_ground, dtype=np.float32)
    if lit_ground.size <= 1024 * 1024:
        for (root, _), old in _SOURCES.items():
            if (root == key[0] and getattr(old, "radius_km", None) == source.radius_km
                    and hasattr(old, "light_inputs")):
                previous = (*old.light_inputs, old.light)
        source.light_inputs = (lit_ground, coast_cells)
    km_x = np.maximum(2 * math.pi * source.radius_km / source.columns * np.cos(latitude), 1e-3)
    source.light = relief_light.map_terms(lit_ground, coast_cells, km_x, dlat_km, previous)
    # The concurrent whole-map preview populates this same read-only
    # cache. Ask last so both renderers need only one solve of drifting ice.
    from .sea_ice import frozen_sea_saved
    source.frozen_sea = frozen_sea_saved(world_dir)
    # Keep one world only: native fields can be large on ordinary laptops.
    _SOURCES.clear()
    _SOURCES[key] = source
    return source


#: Bump when what ``_drawn_parts`` makes, or how it is packed, changes.
SOURCE_PARTS_VERSION = 3
#: Their name among the world's kept answers.
SOURCE_PARTS = "map-tile-source"
GROUND_PARTS = "map-tile-ground"


def _kept_parts(world_dir: str, source, need_river_courses: bool = True) -> dict:
    from .kept_answers import kept_arrays
    name = SOURCE_PARTS if need_river_courses else GROUND_PARTS
    return _unpack_drawn_parts(kept_arrays(
        world_dir, name, lambda: _pack_drawn_parts(_drawn_parts(world_dir, source, need_river_courses)),
        **_parts_inputs(world_dir)))


def _parts_inputs(world_dir: str) -> dict:
    """What the drawn parts are kept by: the saved files they are read from,
    by content, the author's drawn edits, and the summary without what a
    build writes there late. Kept by every file of the world, the ones a
    build made were stale as soon as its library was written, and the
    world's second open made them again."""
    from .freshness import SUMMARY_WRITTEN_LATE, source_record
    return dict(parts=SOURCE_PARTS_VERSION,
                inputs=tuple(name for name in DEPENDENCIES if name != "world_summary.json"),
                also=lambda: (source_record(world_dir, "world_summary.json", SUMMARY_WRITTEN_LATE),
                              _drawn_edits_stamp(world_dir)))


def source_parts_held(world_dir: str, rivers: bool = True) -> bool:
    """Whether the tile source's drawn parts are kept (:func:`keep_source`)."""
    from .kept_answers import arrays_held
    return arrays_held(world_dir, SOURCE_PARTS if rivers else GROUND_PARTS,
                       **_parts_inputs(world_dir))


def keep_source(world_dir: str) -> bool:
    """Keep the tile source's drawn parts ahead of the first tile (a
    finished build's warm-up, world/kept_answers.py); whether they are
    kept now. The source itself is not held: no view may be opened."""
    from .flat_library import is_flat_world
    if is_flat_world(world_dir):
        return False  # Sheet fields and reaches are already saved.
    from .render_studio import Source
    from .upsample import scaled_ice_thickness
    source = Source(world_dir)
    source.ice_thickness = scaled_ice_thickness(world_dir, 1)
    _kept_parts(world_dir, source)
    return source_parts_held(world_dir)


def _drawn_parts(world_dir: str, source, need_river_courses: bool = True) -> dict:
    """The source's parts read from the world drawn at one pixel a cell:
    its slopes, the lakes shown, the delta fans and the rivers' courses."""
    from .upsample import load_scaled_world
    from .lake_display import select_lakes_for_display
    from .sea_basins import land_heights
    from .deltas import fan_coverage, plain_mask, drawing_sites, distributaries
    from .render import _split_wrapped_geometry
    from .river_display import (display_share, ends_in_sea, heights_sea, mask_sea, meet_the_sea,
                                point_drainage, reach_basin, through_hidden_lakes)
    from .ice_sheets import ice_surface

    grid, cfg, z, land, hydro, _biomes, _canopy = load_scaled_world(
        world_dir, 1, need_river_courses=need_river_courses)
    parts = {}
    shown = ice_surface(z, land, source.ice_thickness)
    from .relief_light import drawing_gradient
    east, south = drawing_gradient(shown, sphere=True)
    parts["slopes"] = ((east / (grid.dlon_km * 1000)).astype(np.float32),
                       (south / (grid.dlat_km * 1000)).astype(np.float32))
    displayed = select_lakes_for_display(
        grid, hydro, names=hydro.names, profile=cfg.lake_display_profile)
    parts["displayed"] = displayed
    ground = land & ~displayed.lake & ~displayed.salt_pan
    parts["fan"] = fan_coverage(grid, hydro, ground,
                                plain=plain_mask(grid, hydro, land, z) & ground,
                                blocked=~ground)
    blocked = hydro.lake | hydro.salt_pan
    shown_water = displayed.lake | displayed.salt_pan
    parts.update(blocked=blocked, course_blocked=shown_water, courses=[], extra_runs=[], runs=[])
    if not need_river_courses:
        return parts
    # Runs are in sheet cell units, cell i across [i, i + 1) as the fills
    # sample it. A reach's course and a delta's arms are drawn that way
    # already (world/river_course.py, world/deltas.py); only a traced channel
    # sits on cell centres at whole numbers and moves half a cell.
    # Each course ends at the coast the tiles draw, where the land-signed
    # heights cross the datum (world/river_display.py), and carries the
    # drainage at each of its points and its system's whole basin, so a tile
    # draws the rivers its scale calls for (``_runs_at``).
    courses = []
    is_sea = heights_sea(land_heights(source))
    ended = []
    for reach in hydro.river_reaches:
        geometry = np.asarray(reach["geometry_xy"], dtype=float)
        ended.append(dict(reach, point_drainage=point_drainage(reach, len(geometry)),
                          geometry_xy=meet_the_sea(geometry, is_sea, 1.0,
                                                   mouth=ends_in_sea(reach, None), width=grid.w)))
    # A river runs on across a lake the tiles do not paint, so only the
    # painted water cuts its line (world/river_display.through_hidden_lakes).
    # The join is drawn with the reach it leaves, at that reach's drainage.
    for reach in through_hidden_lakes(ended, cell=1.0, shown_water=mask_sea(~shown_water),
                                      is_sea=is_sea, width=grid.w):
        q = max(float(reach.get("mean_discharge_m3s", 0)), 0.01)
        order = max(int(reach.get("stream_order", 1)), 1)
        weight = float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(q + 1), 0.62, 2.8))
        points = reach["geometry_xy"]
        drainage = reach["point_drainage"]
        if drainage is not None:
            drainage = drainage[np.minimum(np.arange(len(points)), len(drainage) - 1)]
        # The author's own rivers are chosen sooner (river_display.display_share).
        share, basin = display_share(reach), reach_basin(reach, None)
        courses.append((points, None if drainage is None else drainage * share, weight,
                        None if basin is None else basin * share))
    parts["courses"] = courses
    runs = []
    for points, _drainage, weight, _basin in courses:
        for part in _split_wrapped_geometry(points, grid.w, excluded=shown_water):
            runs.append((np.asarray(part, dtype=float), weight))
    extra_runs = []
    if not runs and np.any(source.is_river):
        # Older archives without a reach graph still carry a routed channel
        # mask. Render Studio traces that saved network without inventing it.
        from .render_studio import trace_channels
        for chain in trace_channels(source):
            for points in _split_wrapped_geometry(chain["points"], grid.w, excluded=blocked):
                extra_runs.append((np.asarray(points) + 0.5, 0.8))
    for site in drawing_sites(grid, hydro):
        for points in distributaries(grid, land, site, blocked=blocked):
            extra_runs.append((np.asarray(points, dtype=float), 0.8))
    for reach in hydro.river_reaches:
        order = max(int(reach.get("stream_order", 1)), 1)
        q = max(float(reach.get("mean_discharge_m3s", 0)), 0.01)
        base_w = float(np.clip(0.48 + 0.18 * order + 0.16 * np.log10(q + 1), 0.62, 2.8))
        for thread in reach.get("braid_xy") or ():
            for part in _split_wrapped_geometry(np.asarray(thread, dtype=float), grid.w,
                                                excluded=shown_water):
                extra_runs.append((np.asarray(part, dtype=float), max(0.45, base_w * 0.58)))
        for oxbow in reach.get("oxbow_xy") or ():
            for part in _split_wrapped_geometry(np.asarray(oxbow, dtype=float), grid.w,
                                                excluded=shown_water):
                extra_runs.append((np.asarray(part, dtype=float), max(0.5, base_w * 0.62)))
    parts["extra_runs"] = extra_runs
    parts["runs"] = runs + extra_runs
    return parts


def _pack_lines(prefix: str, lines: list, out: dict) -> None:
    """Polylines as one array of their points and one of where each ends."""
    points = [np.asarray(line, dtype=np.float64).reshape(-1, 2) for line in lines]
    out[f"{prefix}_points"] = (np.concatenate(points) if points
                               else np.zeros((0, 2), dtype=np.float64))
    out[f"{prefix}_ends"] = np.cumsum([len(line) for line in points], dtype=np.int64)


def _unpack_lines(prefix: str, arrays: dict) -> list:
    points, ends = arrays[f"{prefix}_points"], arrays[f"{prefix}_ends"]
    starts = np.concatenate(([0], ends[:-1])) if len(ends) else ends
    # Copies, each its own writable array, as the source made them.
    return [points[start:end].copy() for start, end in zip(starts.tolist(), ends.tolist())]


def _pack_drawn_parts(parts: dict) -> dict:
    from .manifest import json_safe
    out = {"slope_x": parts["slopes"][0], "slope_y": parts["slopes"][1],
           "shown_lake": parts["displayed"].lake, "shown_salt_pan": parts["displayed"].salt_pan,
           "shown_provenance": np.asarray(json.dumps(json_safe(parts["displayed"].provenance))),
           "fan": parts["fan"], "blocked": parts["blocked"],
           "course_blocked": parts["course_blocked"]}
    courses = parts["courses"]
    _pack_lines("course", [row[0] for row in courses], out)
    drained = [row[1] for row in courses if row[1] is not None]
    out["course_has_drainage"] = np.asarray([row[1] is not None for row in courses], dtype=bool)
    out["course_drainage"] = (np.concatenate([np.asarray(row, dtype=np.float64) for row in drained])
                              if drained else np.zeros(0, dtype=np.float64))
    out["course_weight"] = np.asarray([row[2] for row in courses], dtype=np.float64)
    out["course_has_basin"] = np.asarray([row[3] is not None for row in courses], dtype=bool)
    out["course_basin"] = np.asarray([0.0 if row[3] is None else row[3] for row in courses],
                                     dtype=np.float64)
    extra = parts["extra_runs"]
    _pack_lines("extra", [row[0] for row in extra], out)
    out["extra_weight"] = np.asarray([row[1] for row in extra], dtype=np.float64)
    reach_runs = parts["runs"][:len(parts["runs"]) - len(extra)]
    _pack_lines("run", [row[0] for row in reach_runs], out)
    out["run_weight"] = np.asarray([row[1] for row in reach_runs], dtype=np.float64)
    return out


def _unpack_drawn_parts(arrays: dict) -> dict:
    from .lake_display import LakeDisplaySelection
    points = _unpack_lines("course", arrays)
    has_drainage = arrays["course_has_drainage"].tolist()
    drainage_ends = np.cumsum([len(line) if has else 0
                               for line, has in zip(points, has_drainage)], dtype=np.int64)
    drainage, start = [], 0
    for has, end in zip(has_drainage, drainage_ends.tolist()):
        drainage.append(arrays["course_drainage"][start:end].copy() if has else None)
        start = end
    basins = [value if has else None for value, has in
              zip(arrays["course_basin"].tolist(), arrays["course_has_basin"].tolist())]
    courses = list(zip(points, drainage, arrays["course_weight"].tolist(), basins))
    extra = list(zip(_unpack_lines("extra", arrays), arrays["extra_weight"].tolist()))
    runs = list(zip(_unpack_lines("run", arrays), arrays["run_weight"].tolist()))
    return {"slopes": (arrays["slope_x"], arrays["slope_y"]),
            "displayed": LakeDisplaySelection(
                lake=arrays["shown_lake"], salt_pan=arrays["shown_salt_pan"],
                provenance=json.loads(str(arrays["shown_provenance"]))),
            "fan": arrays["fan"], "blocked": arrays["blocked"],
            "course_blocked": arrays["course_blocked"],
            "courses": courses, "extra_runs": extra, "runs": runs + extra}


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


class _PointReader:
    """``_sample_points`` at one tile's pixels, read for field after field:
    the cells and weights each pixel reads are worked out once a field
    shape, not once a field (a projected tile reads some fifteen). The
    same sums in the same order, so the same values."""

    def __init__(self, sx, sy):
        self.sx, self.sy = sx, sy
        self.made = {}
        self.points = None

    def _compiled(self, field, bounded):
        """The read in the compiled kernel, the sums below cell for cell
        (world/tile_kernel.py), or None."""
        if self.points is None:
            sx, sy = np.broadcast_arrays(np.asarray(self.sx, dtype=np.float64),
                                         np.asarray(self.sy, dtype=np.float64))
            self.points = np.ascontiguousarray(sx), np.ascontiguousarray(sy)
        return tile_kernel.points(field, *self.points, bounded)

    def _plan(self, shape, nearest):
        key = (shape, nearest)
        if key not in self.made:
            height, width = shape
            if nearest:
                self.made[key] = (np.clip(np.floor(self.sy + .5).astype(int), 0, height - 1) * width
                                  + np.floor(self.sx + .5).astype(int) % width,)
            else:
                x, y = np.floor(self.sx).astype(int), np.floor(self.sy).astype(int)
                fx, fy = self.sx - x, self.sy - y
                top, bottom = np.clip(y, 0, height - 1) * width, np.clip(y + 1, 0, height - 1) * width
                left, right = x % width, (x + 1) % width
                self.made[key] = (top + left, top + right, bottom + left, bottom + right,
                                  fx, fy, 1 - fx, 1 - fy)
        return self.made[key]

    def __call__(self, field, nearest=False, *, bounded=False):
        field = np.asarray(field)
        if field.ndim != 2:
            return _sample_points(field, self.sx, self.sy, nearest=nearest)
        if not nearest:
            values = self._compiled(field, bounded)
            if values is not None:
                return values
        plan = self._plan(field.shape, nearest)
        flat = field.ravel()
        if nearest:
            return flat[plan[0]]
        ia, ib, ic, id_, fx, fy, gx, gy = plan
        a, b, c, d = flat[ia], flat[ib], flat[ic], flat[id_]
        values = (a * gx + b * fx) * gy + (c * gx + d * fx) * fy
        if bounded:
            # Keep the exact height bound, including on constant cells where
            # floating point arithmetic can overshoot by an ulp.
            low = np.minimum(np.minimum(a, b), np.minimum(c, d))
            high = np.maximum(np.maximum(a, b), np.maximum(c, d))
            np.clip(values, low, high, out=values)
        return values


def _shift_x(field, k: int, wrap: bool):
    """``field`` moved ``k`` columns east; round the world, or with its
    edge column repeated for a window that does not wrap."""
    if wrap:
        return np.roll(field, k, axis=1)
    width = field.shape[1]
    return field[:, np.clip(np.arange(width) - k, 0, width - 1)]


def _smooth(field: np.ndarray, sigma: float, wrap: bool = True) -> np.ndarray:
    """A small Gaussian blur in cells: longitude wraps (unless ``wrap`` is
    off, for a window), the poles repeat."""
    reach = max(1, int(math.ceil(sigma * 3)))
    offsets = np.arange(-reach, reach + 1)
    weights = np.exp(-0.5 * (offsets / sigma) ** 2)
    weights /= weights.sum()
    rows = field.shape[0]
    across = sum(w * _shift_x(field, int(k), wrap) for k, w in zip(offsets, weights))
    return sum(w * across[np.clip(np.arange(rows) - k, 0, rows - 1)]
               for k, w in zip(offsets, weights)).astype(np.float32)


def _sign_field(cells: np.ndarray, wrap: bool = True) -> np.ndarray:
    """The drawn coast's sign field (world/coastline.py ``sign_field``)."""
    return _coastline.sign_field(cells, wrap)


def _extend(field: np.ndarray, known: np.ndarray, steps: int = SIDE_REACH_CELLS,
            wrap: bool = True) -> np.ndarray:
    """``field`` on ``known`` cells, carried `steps` cells beyond them as the
    mean of their known neighbours, so a sampler near the coast reads one
    side's heights only. Longitude wraps, the poles repeat."""
    out = np.where(known, field, 0.0).astype(np.float32)
    known = np.asarray(known, dtype=bool).copy()
    rows = field.shape[0]
    for _ in range(steps):
        total = np.zeros_like(out)
        count = np.zeros(out.shape, dtype=np.float32)
        for dy in (-1, 0, 1):
            index = np.clip(np.arange(rows) + dy, 0, rows - 1)
            for dx in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                total += _shift_x(out[index], -dx, wrap) * _shift_x(known[index], -dx, wrap)
                count += _shift_x(known[index], -dx, wrap)
        reached = ~known & (count > 0)
        if not reached.any():
            break
        out[reached] = total[reached] / count[reached]
        known |= reached
    return out


def _drawn_shapes(world_dir: str, cells: np.ndarray) -> list:
    """The author's hard-edged shapes that make land or sea, as drawn.

    A filled polygon (Land, Sea or Flatten at full strength with a hard edge)
    and a built island set every cell whose centre is inside, so the line the
    author drew runs between the cells it made land and the cells it left
    sea: the truest coast there is, sharp at any zoom. Each comes with the
    cells where the saved world still agrees with it (inside on its side,
    outside on the other); only there is its line the coast. A later edit,
    the sea filling a hollow or the waves cutting the shore leave the coast
    to the cells.
    """
    from .override import get_world_overrides
    from .edit_schema import enabled_operations
    from .built_islands import is_built_island, validate
    from .sculpt_stroke import validate_stroke
    from .terrain_protection import polygon_mask
    try:
        operations = enabled_operations(get_world_overrides(world_dir).get("elevation_nudges") or [])
    except (OSError, ValueError):
        return []
    rows, columns = cells.shape
    grid = SimpleNamespace(h=rows, w=columns,
                           lat_deg=90.0 - (np.arange(rows) + 0.5) * 180.0 / rows,
                           lon_deg=-180.0 + (np.arange(columns) + 0.5) * 360.0 / columns)
    shapes = []
    # A crisp island's outline, and a ring's lagoon (world/crisp_coasts.py).
    from .crisp_coasts import crisp_islands, world_edges
    for edge in (world_edges(world_dir)[0] if crisp_islands(operations) else ()):
        if edge.get("plane") or edge.get("height_m") is not None:
            # Drawn on a disc: straight on the disc's plane, not on this
            # map of its hidden globe, which leaves the coast to the cells.
            # A built island's edge is drawn below, with or without
            # Straight edges.
            continue
        inside = polygon_mask(grid, [tuple(point) for point in edge["corners"]])
        if inside.any():
            land = edge["land"]
            agree = np.where(inside, cells == land, cells != land)
            shapes.append({"corners": edge["corners"], "land": land,
                           "agree": agree.astype(np.float32)})
    for operation in operations:
        try:
            if is_built_island(operation):
                params = validate(operation)
                if params["plane"] is not None:
                    # Straight on a disc's plane, as above.
                    continue
                corners, land = params["corners"], True
            elif str(operation.get("mode") or "") == "stroke":
                params = validate_stroke(operation)
                if (params["fill"] != "polygon" or params["polygon_falloff"] != "hard"
                        or params["strength"] < 1.0 or params["affect"] != "all"):
                    continue
                target = params["target_m"]
                if params["tool"] == "land" and target > 0:
                    land = True
                elif params["tool"] == "sea" and target < 0:
                    land = False
                elif params["tool"] == "flatten" and target != 0:
                    land = target > 0
                else:
                    continue
                corners = params["polygon"]
            else:
                continue
        except (TypeError, ValueError):
            continue
        inside = polygon_mask(grid, corners)
        if not inside.any():
            # Smaller than a cell: the world holds no ground of it to draw.
            continue
        agree = np.where(inside, cells == land, cells != land)
        corners = np.asarray(corners, dtype=float)
        shapes.append({"corners": corners, "land": land, "agree": agree.astype(np.float32)})
    return shapes[-MAX_DRAWN_SHAPES:]


def _drawn_edges(shore, source, bounds, halo, scale, sx, sy):
    """``shore`` (the sign field at a tile's pixels) with each drawn shape's
    own edge as the coast where the saved cells agree with it. ``sx``, ``sy``
    are the pixels' cell indices, centres at whole numbers."""
    band = DRAWN_EDGE_BAND_CELLS * scale
    height, width = shore.shape
    for shape in getattr(source, "drawn_shapes", ()):
        lat, lon = shape["corners"][:, 0], shape["corners"][:, 1]
        # The shape's corners in this field's pixels, a pixel's centre at
        # its index: edges straight in latitude and longitude are straight
        # here, as the cells' inside rule draws them.
        px = (lon + 180.0) / 360.0 * bounds["width"] - (bounds["x"] - halo) - 0.5
        py = (90.0 - lat) / 180.0 * bounds["height"] - (bounds["y"] - halo) - 0.5
        for turn in (-1, 0, 1):
            x = px + turn * bounds["width"]
            left, right = int(math.floor(x.min() - band)), int(math.ceil(x.max() + band))
            top, bottom = int(math.floor(py.min() - band)), int(math.ceil(py.max() + band))
            left, right = max(left, 0), min(right + 1, width)
            top, bottom = max(top, 0), min(bottom + 1, height)
            if right <= left or bottom <= top:
                continue
            rows_y = np.arange(top, bottom, dtype=float)
            cols_x = np.arange(left, right, dtype=float)
            # Parity of the edges wholly right of the window, row by row:
            # a pixel counts the crossings to its east.
            parity = np.zeros(len(rows_y), dtype=bool)
            inside = np.zeros((len(rows_y), len(cols_x)), dtype=bool)
            distance = np.full(inside.shape, np.inf)
            for i in range(len(x)):
                x0, y0, x1, y1 = x[i - 1], py[i - 1], x[i], py[i]
                # Even-odd, as terrain_protection.polygon_mask decides; only
                # the rows the edge spans can cross it.
                low, high = min(y0, y1), max(y0, y1)
                r0 = max(0, int(math.ceil(low - top)) - 1)
                r1 = min(len(rows_y), int(math.floor(high - top)) + 2)
                if r1 > r0 and min(x0, x1) > right + 1:
                    gy = rows_y[r0:r1]
                    parity[r0:r1] ^= (y1 > gy) != (y0 > gy)
                elif r1 > r0 and max(x0, x1) >= left - 1:
                    gy = rows_y[r0:r1, None]
                    crosses = (y1 > gy) != (y0 > gy)
                    with np.errstate(divide="ignore", invalid="ignore"):
                        at = (x0 - x1) * (gy - y1) / (y0 - y1) + x1
                    inside[r0:r1] ^= crosses & (cols_x[None, :] < at)
                # Distance, only near the edge.
                c0 = max(0, int(math.floor(min(x0, x1) - band - left)))
                c1 = min(len(cols_x), int(math.ceil(max(x0, x1) + band - left)) + 1)
                d0 = max(0, int(math.floor(low - band - top)))
                d1 = min(len(rows_y), int(math.ceil(high + band - top)) + 1)
                if c1 <= c0 or d1 <= d0:
                    continue
                gx, gy = cols_x[None, c0:c1], rows_y[d0:d1, None]
                dx, dy = x1 - x0, y1 - y0
                length = dx * dx + dy * dy
                t = np.clip(((gx - x0) * dx + (gy - y0) * dy) / length, 0, 1) if length else 0.0
                distance[d0:d1, c0:c1] = np.minimum(distance[d0:d1, c0:c1],
                                                    np.hypot(gx - x0 - t * dx, gy - y0 - t * dy))
            inside ^= parity[:, None]
            near = distance < band
            if not near.any():
                continue
            window = (slice(top, bottom), slice(left, right))
            agree = _sample_points(shape["agree"], sx[window], sy[window]) > 0.999
            use = near & agree
            signed = np.where(inside, distance, -distance) / scale
            if not shape["land"]:
                signed = -signed
            shore[window] = np.where(use, np.clip(signed, -1.0, 1.0), shore[window])
    return shore


def _hollow_coverage(sign, read):
    """How much of the "Land below sea level" tint each pixel takes: the
    hollow's sign field (``_sign_field`` of the dry below-datum cells) read
    by ``read``, the tile's fractal edge reader, so the tint's edge is the
    seeded curve the lakes and coasts have. It was cut where each cell met a
    dry neighbour, and drew the hollows as ruler-straight green rectangles
    at mid zoom (ZM1b). Full from half way to a cell's centre, none past the
    curve, so each saved cell keeps its centre's tint."""
    if sign is None:
        return None
    coverage = np.clip(np.asarray(read(sign), dtype=np.float32) * 2.0, 0.0, 1.0)
    if not coverage.any():
        return None
    return coverage * coverage * (3.0 - 2.0 * coverage)


def _tint_hollow_coverage(image, coverage, style):
    from .map_appearance import band_ramp_stops, below_sea_land_colour, ramp_stops, tint_steps

    stops = band_ramp_stops(style)[0] if tint_steps(style) else ramp_stops(style)[0]
    delta = below_sea_land_colour(stops) - np.asarray(stops[0][1], dtype=np.float32)[:3]
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    # Keep the relief beneath the tint: the legend's same ochre cast at
    # one third strength instead of a separate opaque band.
    rgb += (coverage * (1.0 / 3.0))[..., None] * delta
    return Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8), "RGB")


def _within_cells(values, field, sx, sy):
    """``values`` held between the least and the most of the four cells
    round each pixel. A bicubic sample rings past a step: a rim 1 m high
    under a 57 m ridge dipped below the datum between them and was drawn
    as land below sea level.

    Once the cells round the pixels are fewer than the pixels, the bounds
    are each cell's 3 x 3 least and most (relief_detail.envelope) read
    bilinearly: still within the cells about the pixel, and continuous. The
    four cells' own bounds change as a pixel crosses a cell's centre, and a
    bicubic overshoot clipped on one side only drew a 1 px line along every
    cell-centre row and column of a zoomed map (CZ3)."""
    height, width = field.shape
    x, y = np.floor(sx).astype(int), np.floor(sy).astype(int)
    left, top = (int(x.min()) - 1, int(y.min()) - 1) if x.size else (0, 0)
    span = (int(x.max()) + 3 - left, int(y.max()) + 3 - top) if x.size else (0, 0)
    if x.size and span[0] * span[1] <= np.size(values):
        from .relief_detail import envelope
        rows = np.clip(np.arange(top, top + span[1]), 0, height - 1)
        window = np.asarray(field)[rows][:, np.arange(left, left + span[0]) % width]
        low, high = envelope(window, wrap=False)
        fx, fy = sx - x, sy - y
        i, j = x - left, y - top

        def read(bound):
            if fx.ndim == fy.ndim == 2 and fx.shape[0] == fy.shape[1] == 1:
                # Rectangular tile: every pixel row reads the same columns.
                # Interpolate those once for each source row of the window.
                across = bound[:, i[0]] * (1 - fx) + bound[:, i[0] + 1] * fx
                return across[j[:, 0]] * (1 - fy) + across[j[:, 0] + 1] * fy
            return ((bound[j, i] * (1 - fx) + bound[j, i + 1] * fx) * (1 - fy)
                    + (bound[j + 1, i] * (1 - fx) + bound[j + 1, i + 1] * fx) * fy)
        return np.clip(values, read(low), read(high))
    x0, x1 = x % width, (x + 1) % width
    y0, y1 = np.clip(y, 0, height - 1), np.clip(y + 1, 0, height - 1)
    corners = (field[y0, x0], field[y0, x1], field[y1, x0], field[y1, x1])
    return np.clip(values, np.minimum.reduce(corners), np.maximum.reduce(corners))


def _side_slopes(z_land, z_sea, land, grid):
    """East and south slopes (m/m) of each side's own heights, joined at the
    coast, so the shading has no bevel where a 4 km drop was smoothed over
    one cell."""
    from .relief_light import drawing_gradient
    lx, ly = drawing_gradient(z_land)
    sx, sy = drawing_gradient(z_sea)
    return (np.where(land, lx, sx) / (grid.dlon_km * 1000.0),
            np.where(land, ly, sy) / (grid.dlat_km * 1000.0))


def _project_run(points, projection, bounds, source):
    """Densify saved courses before projection; split cuts in the sheet:
    a jump across it, or a step between faces the sheet has parted (a
    butterfly's or the icosahedron's cut, however narrow the gap)."""
    from .presentation import forward_fraction, seam_breaks
    pieces = []
    for a, b in zip(points[:-1], points[1:]):
        count = max(1, int(np.ceil(np.max(np.abs(b - a)) * 4)))
        pieces.append(a + (b - a) * np.arange(count)[:, None] / count)
    if not pieces:
        return []
    p = np.concatenate([*pieces, points[-1:]])
    lon = p[:, 0] / source.columns * 360 - 180
    lat = 90 - p[:, 1] / source.rows * 180
    from .presentation import projection_base
    if projection_base(projection) in ("orthographic", "goode-homolosine"):
        from .vector_map import Lens
        lens = Lens(projection, 0, (-bounds["x"], -bounds["y"], bounds["width"], bounds["height"]), 0)
        return [part for part in lens.sheet_lines(np.column_stack((lon, lat)))
                if not (part[:, 0].max() < -8 or part[:, 0].min() > bounds.get("clip_width", TILE_SIZE) + 8
                        or part[:, 1].max() < -8 or part[:, 1].min() > bounds.get("clip_height", TILE_SIZE) + 8)]
    fx, fy = forward_fraction(projection, lon, lat)
    cuts = np.flatnonzero((np.abs(np.diff(fx)) > .1) | (np.abs(np.diff(fy)) > .1)
                          | seam_breaks(projection, lon, lat)) + 1
    result = []
    for segment in np.split(np.column_stack((fx, fy)), cuts):
        segment = segment * (bounds['width'], bounds['height']) - (bounds['x'], bounds['y'])
        if len(segment) > 1 and not (segment[:, 0].max() < -8 or segment[:, 0].min() > bounds.get('clip_width', TILE_SIZE) + 8
                                    or segment[:, 1].max() < -8 or segment[:, 1].min() > bounds.get('clip_height', TILE_SIZE) + 8):
            result.append(segment)
    return result


def _settlement_vectors(source, projection, bounds):
    """Project the saved network once and cut its paths at tile scale."""
    from .line_geometry import split_longitude
    from .presentation import forward_fraction
    from .route_kinds import wall_symbol, wall_ticks

    made = _tile_views.native(source, "civilization")
    with _LOCK:
        layout = made["projections"].get(projection)
        if layout is None:
            frame = {"x": 0, "y": 0, "width": source.columns, "height": source.rows,
                     "clip_width": source.columns, "clip_height": source.rows}
            scale = np.array((source.columns, source.rows))
            routes, sites = made["ink"]
            projected = []
            for points, stroke in routes:
                # Replacing a route's cell centres with its towns can carry an
                # endpoint across the cut. Split before densifying for projection.
                for part in split_longitude(points):
                    lon, lat = np.asarray(part).T
                    lon = np.where(lon == 180.0, 180.0 - 1e-8, lon)
                    cells = np.column_stack(((lon + 180) / 360, (90 - lat) / 180)) * scale
                    for run in _project_run(cells, projection, frame, source):
                        fractions = run / scale
                        projected.append((fractions.min(axis=0), fractions.max(axis=0), fractions, stroke))
            places = []
            for site in sites:
                x, y = forward_fraction(projection, site["lon"], site["lat"])
                if not (np.isfinite(x) and np.isfinite(y)):
                    continue
                if np.isfinite(x) and np.isfinite(y):
                    places.append((float(x), float(y), site))
            layout = made["projections"][projection] = projected, places

    size = np.array((bounds["width"], bounds["height"]))
    origin = np.array((bounds["x"], bounds["y"]))
    low, high = (origin - 8) / size, (origin + TILE_SIZE + 8) / size
    paths = []
    for west_north, east_south, line, stroke in layout[0]:
        if (east_south < low).any() or (west_north > high).any():
            continue
        pixels = line * size - origin
        paths.append({**stroke, "d": _path(pixels)})
        if "wall" in stroke:
            kind = stroke["wall"]
            teeth = wall_ticks(pixels, kind, 1.5, window=(-8, -8, TILE_SIZE + 8, TILE_SIZE + 8))
            if teeth:
                paths.append({"kind": "walls", "colour": stroke["colour"], "width": 1.5 * wall_symbol(kind)[2],
                              "d": " ".join(_path(np.asarray(segment)) for segment in teeth)})
    places = []
    for fx, fy, site in layout[1]:
        x, y = size * (fx, fy) - origin
        if 0 <= x < TILE_SIZE and 0 <= y < TILE_SIZE:
            places.append({"x": round(x, 3), "y": round(y, 3), "name": site["name"], "mark": site["mark"]})
    return places, paths


def _runs_at(source, sheet_width: int):
    """The runs a tile draws on a world sheet ``sheet_width`` pixels wide.

    Rivers are drawn by the screen's scale (world/river_display.py): a
    river system whose basin would cover a square of screen pixels, from
    where the land it drains would cover a smaller one. A world view shows
    the great rivers, and each zoom step reveals basins and channels a
    quarter the size. Kept per zoom level while the source is.
    """
    courses = getattr(source, "courses", None)
    if courses is None:
        return source.runs
    # Several tiles can enter a new zoom level together. The course
    # selection and seam splitting runs once, independent of tile locks.
    with source.level_run_lock:
        runs = source.level_runs.get(sheet_width)
        if runs is None:
            runs = source.level_runs[sheet_width] = _build_level_runs(source, courses, sheet_width)
        return runs


def _build_level_runs(source, courses, sheet_width):
    from .render import _split_wrapped_geometry
    from .river_display import basin_floor, basin_threshold_km2, drawn_threshold_km2, km_per_px

    screen = km_per_px(source.radius_km, sheet_width / TILE_PX_PER_SCREEN_PX)
    threshold = drawn_threshold_km2(screen)
    basin_km2 = basin_floor((course[3] for course in courses), basin_threshold_km2(screen))
    runs = []
    for points, drainage, weight, basin in courses:
        if basin is not None and basin < basin_km2:
            continue
        if drainage is not None:
            reached = np.maximum.accumulate(drainage) >= threshold
            if not reached[-1]:
                continue
            points = points[int(np.argmax(reached)):]
        for part in _split_wrapped_geometry(points, source.columns,
                                            excluded=source.course_blocked):
            runs.append((np.asarray(part, dtype=float), weight))
    runs.extend(source.extra_runs)
    return runs


def _flat_tile_runs(source, sheet_width, reach, *, junctions=False):
    runs = _runs_at(source, sheet_width)
    if not runs:
        return
    if junctions:
        # Refined runs bend between their vertices: a tributary ending
        # partway along a leg gets a vertex there (world/river_zoom.py).
        from .river_zoom import with_junctions
        with source.level_run_lock:
            kept = source.level_runs.get(("junctions", sheet_width))
            if kept is None:
                kept = with_junctions(runs)
                source.level_runs[("junctions", sheet_width)] = kept
        runs = kept
    # Reuse course extents across tiles, and reject invisible courses in
    # NumPy instead of walking every vertex for every request.
    with source.level_run_lock:
        extents = source.level_run_extents.get(sheet_width)
        if extents is None:
            extents = np.array([(points.min(axis=0), points.max(axis=0))
                                for points, _ in runs])
            source.level_run_extents[sheet_width] = extents
    east = extents[:, 1, 0, None]
    west = extents[:, 0, 0, None]
    shifts = np.array((-source.columns, 0, source.columns))
    in_view = ((east + shifts >= reach[0]) & (west + shifts <= reach[2])
               & (extents[:, 1, 1, None] >= reach[1]) & (extents[:, 0, 1, None] <= reach[3]))
    for index, placement in np.argwhere(in_view):
        points, weight = runs[index]
        yield points, weight, int(placement) - 1


def _projected_runs(source, projection, sheet_width=None):
    """Keep one set of projected courses while neighbouring tiles load."""
    runs = source.runs if sheet_width is None else _runs_at(source, sheet_width)
    with _LOCK:
        return _project_courses(source, projection, runs, sheet_width)


def _project_courses(source, projection, runs, sheet_width=None):
    if getattr(source, 'course_projection', None) != (projection, sheet_width):
        whole = {'width':1024, 'height':512, 'x':0, 'y':0, 'clip_width':1024, 'clip_height':512}
        courses = []
        for points, weight in runs:
            for segment in _project_run(points, projection, whole, source):
                points = segment / (1024, 512)
                courses.append((points, weight, points.min(axis=0), points.max(axis=0)))
        source.projected_courses = courses
        source.course_projection = (projection, sheet_width)
    return source.projected_courses


def _smoothed_classes(field, cell_land, nearest, land, continuous, values=None,
                      cell_lake=None, lake=None):
    """Class boundaries drawn as curves between cell centres, for appearance.

    Each class present in the tile is interpolated as a 0/1 indicator and a
    pixel takes the class with the largest weight, choosing among land
    classes on the drawn land and sea classes on the drawn sea, so the fill
    meets the coast's ink. `continuous` is _class_sampler's: it passes
    through the samples, so a cell's centre keeps its saved class, and
    every pixel's class is one saved in the cells around it. Where neither
    side has weight the nearest cell's class stays, as it was drawn before.
    """
    window = getattr(continuous, "window", None)
    if window is not None:
        # The sampler reads only its own few cells: indicators for those.
        field, cell_land = window(field), window(cell_land)
        if cell_lake is not None:
            cell_lake = window(cell_lake)
    result = nearest.copy()
    # A curved sampler's weights are signs, below zero for every class
    # where three classes meet: the most is taken there, not the nearest
    # cell's class, whose straight side showed through.
    floor = getattr(continuous, "floor", 0.0)
    sides = ((land, cell_land), (~land, ~cell_land))
    if cell_lake is not None and lake is not None:
        # The drawn lakes are a side of their own, as the sea is: a lake's
        # class stays inside its drawn shore and dry land's outside it.
        sides = ((land & ~lake, cell_land & ~cell_lake), (land & lake, cell_land & cell_lake),
                 (~land, ~cell_land))
    for side, cells in sides:
        best = np.full(nearest.shape, floor, dtype=np.float64)
        for value in (np.unique(nearest) if values is None else values):
            indicator = (field == value) & cells
            if not indicator.any():
                continue
            weight = continuous(indicator.astype(np.float32))
            wins = side & (weight > best)
            result[wins] = value
            best = np.where(wins, weight, best)
    return result


def _class_edge_cells(source, name: str, field, cell_land) -> np.ndarray:
    """The cells of ``field`` beside another class or across the coast,
    kept on the source: only pixels of these can change class when edges
    are smoothed (a pixel's warped bilinear reads stay in the 3 x 3 cells
    round its nearest one)."""
    edges = getattr(source, "class_edges", None)
    if edges is not None and name in edges:
        return edges[name]
    field = np.asarray(field)
    differs = np.zeros(field.shape, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            index = np.clip(np.arange(field.shape[0]) + dy, 0, field.shape[0] - 1)
            differs |= np.roll(field[index], dx, axis=1) != field
            differs |= np.roll(cell_land[index], dx, axis=1) != cell_land
    if edges is not None:
        edges[name] = differs
    return differs


def _edge_smoothed(source, name: str, field, cell_land, nearest, land, sx, sy, categorical,
                   scale: float = 0.0, lake=None):
    """``nearest`` (a class field read nearest at a tile's pixels) with its
    class edges smoothed between cell centres (``_smoothed_classes``),
    worked only on the pixels of cells beside another class: the same
    classes as smoothing every pixel, at a fraction of the cost."""
    values = np.unique(nearest)
    if values.size < 2:
        return nearest
    pixels = categorical(_class_edge_cells(source, name, field, cell_land)).astype(bool)
    if not pixels.any():
        return nearest
    shape = nearest.shape
    sampler = _edge_class_sampler(np.broadcast_to(sx, shape)[pixels],
                                  np.broadcast_to(sy, shape)[pixels], source, scale)
    out = np.array(nearest, copy=True)
    lake_cells = None
    if lake is not None and scale >= CURVED_CLASSES_FROM:
        lake_cells = np.asarray(source.lake, dtype=bool)
        lake = lake[pixels]
    else:
        lake = None
    out[pixels] = _smoothed_classes(field, cell_land, nearest[pixels], land[pixels], sampler,
                                    values=values, cell_lake=lake_cells, lake=lake)
    return out


def _coastal_biomes(source, classes, land, cell_land, sx, sy, scale, categorical, *, coverage=False, lake=None):
    """Paint the shore from each side's own biomes, with curved shelf and reef edges."""
    edges = categorical(_class_edge_cells(source, "biome_id", source.biome_id, cell_land)).astype(bool)
    cells_on_land = categorical(cell_land).astype(bool)
    # Sea drawn over cells saved as land (Real Earth's measured straits, an
    # author's drawn shore) takes the sea's classes even far from a class
    # edge: left alone it kept the land's colour, a rectangle of land
    # tint over the water.
    sea_edge = ~land & (edges | cells_on_land)
    land_edge = land & ~cells_on_land
    # Where drawn land crosses saved sea, every land edge is painted from
    # ashore below, and every sea edge from offshore. In that case the
    # preliminary class pass would be overwritten in its entirety.
    if scale >= SMOOTH_CLASSES_FROM and not land_edge.any():
        classes = _edge_smoothed(source, "biome_id", source.biome_id, cell_land, classes,
                                 land, sx, sy, categorical, scale=scale, lake=lake)
    if not (sea_edge.any() or land_edge.any()):
        return (classes, None) if coverage else classes
    with _LOCK:
        coast = getattr(source, "biome_coast", None)
        if coast is None:
            field = source.biome_id
            offshore = _tile_views.carry_coastal_classes(field, ~cell_land)
            coast = (_tile_views.carry_coastal_classes(field, cell_land),
                     [(value, _marine_biome_sign(offshore == value))
                      for value in np.unique(field[~cell_land])])
            source.biome_coast = coast
    ashore, marine = coast
    if land_edge.any():
        nearest_ashore = categorical(ashore)
        if scale >= SMOOTH_CLASSES_FROM:
            # The land's class edges near the shore are read from the one
            # field on both sides of the saved coast, so they run on across
            # it instead of stopping at a cell's side.
            land_edge = land & (land_edge | edges)
        filled = nearest_ashore[land_edge]
        values = np.unique(filled)
        if scale >= SMOOTH_CLASSES_FROM and values.size > 1:
            # Land drawn over cells saved as sea (Real Earth's measured coast,
            # an author's drawn shore) takes the land's classes carried
            # there with their edges curved as everywhere else: read nearest,
            # they were blocks of colour with ruler-straight sides.
            shape = land.shape
            sampler = _edge_class_sampler(np.broadcast_to(sx, shape)[land_edge],
                                          np.broadcast_to(sy, shape)[land_edge], source, scale)
            filled = _smoothed_classes(ashore, np.ones(ashore.shape, dtype=bool), filled,
                                       np.ones(filled.shape, dtype=bool), sampler,
                                       values=values)
        classes[land_edge] = filled
    samples = None
    if len(marine) == 1:
        classes[sea_edge] = marine[0][0]
    elif sea_edge.any() and marine:
        x = np.broadcast_to(sx, land.shape)[sea_edge]
        y = np.broadcast_to(sy, land.shape)[sea_edge]
        warp = _marine_biome_warp(source.columns, scale)
        if warp is not None:
            x, y = warp(x, y)
        classes[sea_edge] = _marine_biome_edges(classes[sea_edge], marine, x, y, radial=True)
        if coverage:
            samples = _marine_coverage(classes, marine, sx, sy, sea_edge & ~cells_on_land,
                                       warp=warp, radial=True)
    return (classes, samples) if coverage else classes


def _marine_biome_warp(columns, scale, origin=(0, 0)):
    """A bounded subcell offset on the source grid shared by adjacent crops."""
    if not _coastline.fractal_shows(scale):
        return None

    def warp(x, y):
        gx, gy = _coastline.fractal_warp(x + origin[0], y + origin[1], columns, scale,
                                         salt=_coastline.FRACTAL_SALT)
        return gx - origin[0], gy - origin[1]

    return warp


def _marine_biome_sign(cells, *, wrap=True):
    # Hold the class at each cell centre without flattening the scores
    # near narrow shelves and reef rims. Their shared contour can then
    # follow the changing neighbourhood on both sides of the boundary.
    signed = np.where(cells, 1.0, -1.0).astype(np.float32)
    delta = signed * _smooth(signed, 0.95, wrap) - SIGN_MARGIN
    return signed * (SIGN_MARGIN + (delta + np.hypot(delta, 0.3)) * 0.5)


def _marine_radial_sampler(x, y, shape, *, wrap):
    """Circular reconstruction of marine class scores within 1.45 cells."""
    rows, columns = shape
    ix, iy = np.rint(x).astype(np.int64), np.rint(y).astype(np.int64)
    dx, dy = x - ix, y - iy
    # The reconstruction is cardinal at a saved centre. Once a sample lies
    # 0.4 cell away, all neighbours participate with the same radial basis.
    # The blend is fully open before the identity of the nearest cell changes.
    blend = np.minimum((dx * dx + dy * dy) / 0.16, 1).astype(np.float32)
    blend *= blend * (3 - 2 * blend)
    taps = []
    for j in (-1, 0, 1):
        row = np.clip(iy + j, 0, rows - 1)
        dy2 = (dy - j) ** 2
        for i in (-1, 0, 1):
            col = (ix + i) % columns if wrap else np.clip(ix + i, 0, columns - 1)
            radius2 = (dx - i) ** 2 + dy2
            weight = np.square(np.maximum(1 - radius2 / 2.1, 0).astype(np.float32))
            if i or j:
                weight *= blend
            taps.append((row, col, weight))
    return lambda sign: sum(sign[row, col] * weight for row, col, weight in taps)


def _marine_biome_edges(nearest, signs, x, y, *, wrap=True, radial=False):
    """Round class edges without blending the colours or moving cell centres."""
    if radial:
        sample = _marine_radial_sampler(x, y, signs[0][1].shape, wrap=wrap)
    else:
        sample = lambda sign: _coastline.sample_cubic(sign, x, y, wrap=wrap)
    best = np.full(x.shape, -np.inf, dtype=np.float32)
    picked = nearest.copy()
    for value, sign in signs:
        weight = sample(sign)
        picked[weight > best] = value
        np.maximum(best, weight, out=best)
    return picked


def _marine_coverage(classes, signs, sx, sy, pixels, *, wrap=True, warp=None, radial=False):
    """Four subpixel votes from the saved marine masks at a pixel's footprint."""
    if len(signs) < 2 or not pixels.any():
        return None
    rows, columns = np.nonzero(pixels)
    sx, sy = np.broadcast_to(sx, classes.shape), np.broadcast_to(sy, classes.shape)
    x, y = sx[pixels], sy[pixels]
    left, right = np.maximum(columns - 1, 0), np.minimum(columns + 1, classes.shape[1] - 1)
    top, bottom = np.maximum(rows - 1, 0), np.minimum(rows + 1, classes.shape[0] - 1)
    width = signs[0][1].shape[1]

    def quarter(delta, span, periodic=False):
        if periodic:
            delta = (delta + width / 2) % width - width / 2
        return delta * .25 / np.maximum(span, 1)

    xx = quarter(sx[rows, right] - sx[rows, left], right - left, wrap)
    xy = quarter(sx[bottom, columns] - sx[top, columns], bottom - top, wrap)
    yx = quarter(sy[rows, right] - sy[rows, left], right - left)
    yy = quarter(sy[bottom, columns] - sy[top, columns], bottom - top)
    nearest = classes[pixels]
    votes = []
    for u, v in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        sample_x, sample_y = x + u * xx + v * xy, y + u * yx + v * yy
        if warp is not None:
            sample_x, sample_y = warp(sample_x, sample_y)
        votes.append(_marine_biome_edges(nearest, signs, sample_x, sample_y, wrap=wrap, radial=radial))
    changed = np.any(np.asarray(votes) != nearest, axis=0)
    if changed.any():
        return (rows[changed], columns[changed]), [vote[changed] for vote in votes]
    return None


def _class_sampler(sx, sy, seed: int, columns: int, origin=(0.0, 0.0)):
    """Bilinear sampling at a seeded, gently warped position, for class edges.

    Interpolated as they are, a lone cell's class becomes a disc and a
    patch's edge a run of identical arcs. Each pixel instead samples up to
    WARP_CELLS from where it is, in a direction that wanders smoothly over
    the world, so a lone cell is an irregular patch. The warp is nothing at
    a cell's centre (it grows with the distance from it), so the centre
    still reads its own class; it is a function of the cell coordinates
    alone, with whole waves round the world, so tiles and the antimeridian
    meet. `sx`, `sy` are cell indices, a centre at a whole number; `origin`
    is where index 0 lies on the grid the waves are laid on (a part of a
    plate's place in the whole), so a part warps as the whole does.
    """
    rng = np.random.default_rng((int(seed) * 2654435761 + 0x9E3779B9) % (2 ** 63))
    gx, gy = sx + origin[0], sy + origin[1]
    dx = np.zeros(np.shape(sx))
    dy = np.zeros(np.shape(sx))
    for _ in range(WARP_WAVES):
        # Waves of one to three per cell, whole numbers of them round the
        # world, in random directions and phases.
        per_cell = rng.uniform(0.3, 0.7)
        kx = np.round(per_cell * columns * np.cos(rng.uniform(0, np.pi))) / columns
        ky = per_cell * np.sin(rng.uniform(0, np.pi))
        for out in (dx, dy):
            out += np.sin(2 * np.pi * (kx * gx + ky * gy) + rng.uniform(0, 2 * np.pi))
    off_x, off_y = sx - np.round(sx), sy - np.round(sy)
    # 0 at a centre, 1 at a cell's edge.
    away = 1.0 - (np.cos(np.pi * off_x) * np.cos(np.pi * off_y)) ** 2
    reach = away / np.sqrt(WARP_WAVES)
    wx = sx + np.clip(dx * reach, -1.0, 1.0) * WARP_CELLS
    wy = sy + np.clip(dy * reach, -1.0, 1.0) * WARP_CELLS
    return lambda field: _sample_points(field, wx, wy)


def _curved_class_sampler(sx, sy, columns: int, scale: float, salt: int = CLASS_EDGE_SALT):
    """A class sampler for ``_smoothed_classes`` that draws class edges as
    the coast is drawn: each class's cells as a smoothed sign
    (world/coastline.py ``sign_field``), read bicubic along the coast's
    seeded fractal edge. A cell's centre keeps its saved class (the sign
    holds SIGN_MARGIN there, the fractal does not move a centre and the
    bicubic passes through its samples); between centres the edge is a
    curve with the coast's own wandering, finer as the map is zoomed, the
    same on every tile and zoom. None when the cells are drawn too small.

    It reads a window of the cells round the points only, and says which
    (``window``), so the classes are worked on those cells alone."""
    warp = _coastline.fractal_warp(sx, sy, columns, scale, salt=_coastline.FRACTAL_SALT + salt)
    if warp is None:
        return None
    sx, sy = np.asarray(sx, dtype=np.float64), np.asarray(sy, dtype=np.float64)
    wx = sx + (warp[0] - sx) * CLASS_EDGE_REACH
    wy = sy + (warp[1] - sy) * CLASS_EDGE_REACH
    if wx.size == 0:
        return None
    # The bicubic's reach and the sign's smoothing: what a point reads is
    # the same in the window as on the whole grid, so tiles meet.
    margin = 6
    x0 = int(np.floor(np.min(wx))) - margin
    x1 = int(np.ceil(np.max(wx))) + margin + 1
    y0 = int(np.floor(np.min(wy))) - margin
    y1 = int(np.ceil(np.max(wy))) + margin + 1
    whole = x1 - x0 >= columns

    def window(field):
        field = np.asarray(field)
        rows = np.clip(np.arange(y0, y1), 0, field.shape[0] - 1)
        if whole:
            return field[rows]
        return field[rows][:, np.arange(x0, x1) % field.shape[1]]

    cubic = None

    def read(indicator):
        nonlocal cubic
        # ``indicator`` is already windowed (``_smoothed_classes``).
        sign = _coastline.sign_field(np.asarray(indicator) >= 0.5, wrap=whole)
        if cubic is None:
            cubic = _coastline.cubic_sampler(sign.shape, wx - (0 if whole else x0), wy - y0, wrap=whole)
        return cubic(sign)

    read.window = window
    read.floor = -np.inf
    return read


def _edge_class_sampler(sx, sy, source, scale: float):
    """The class sampler for a tile's pixels: curved like the coast once a
    cell is CURVED_CLASSES_FROM pixels wide, gently warped bilinear below."""
    if scale >= CURVED_CLASSES_FROM:
        curved = _curved_class_sampler(sx, sy, source.columns, scale)
        if curved is not None:
            return curved
    return _class_sampler(sx, sy, int(getattr(source.cfg, "seed", 0) or 0), source.columns)


def _path(points: np.ndarray) -> str:
    return " ".join(f'{"M" if i == 0 else "L"}{x:.2f},{y:.2f}'
                    for i, (x, y) in enumerate(points))


def _padded_shore(source, bounds: dict, pad: int, projection: str) -> tuple:
    """The coast's sign over the tile and ``pad`` pixels round it, and where
    the projection holds the sphere: the same sampling the tile's own coast
    is drawn from, carried far enough out for lines a few pixels offshore to
    meet their neighbours' at the seams. Along a shape the author drew, the
    coast is the line they drew (``_drawn_edges``), as the tile's own coast
    is, so the lines run beside it at deep zoom."""
    from .render_studio import sample_continuous
    size = TILE_SIZE + 2 * pad
    if projection == 'equirectangular':
        scale = bounds["width"] / source.columns
        box = ((bounds["x"] - pad) / scale, (bounds["y"] - pad) / scale,
               (bounds["x"] + TILE_SIZE + pad) / scale, (bounds["y"] + TILE_SIZE + pad) / scale)
        # Pixel centres as cell indices, a centre at a whole number.
        sx = box[0] - .5 + (np.arange(size) + .5) * (box[2] - box[0]) / size
        sy = box[1] - .5 + (np.arange(size) + .5) * (box[3] - box[1]) / size
        sx, sy = np.meshgrid(sx, sy)
        shore = _edge_reader(sx, sy, source.columns, scale,
                             lambda field: sample_continuous(field, box, (size, size)))(
                                 source.coast_sign)
        shore = _earth_shore(source, shore, sx, sy, scale)
        if scale >= 1:
            shore = _drawn_edges(shore, source, bounds, pad, scale, sx, sy)
        return shore, np.ones((size, size), dtype=bool)
    from .presentation import inverse_fraction
    fx = (bounds['x'] - pad + np.arange(size) + .5) / bounds['width']
    fy = (bounds['y'] - pad + np.arange(size) + .5) / bounds['height']
    longitude, latitude, valid = inverse_fraction(projection, fx[None, :], fy[:, None])
    valid = valid & (fx[None, :] >= 0) & (fx[None, :] <= 1) & (fy[:, None] >= 0) & (fy[:, None] <= 1)
    sx = (longitude + 180) / 360 * source.columns - .5
    sy = (90 - latitude) / 180 * source.rows - .5
    shore = _edge_reader(sx, sy, source.columns, bounds["width"] / source.columns,
                         lambda field: _sample_points(field, sx, sy))(source.coast_sign)
    shore = _earth_shore(source, shore, sx, sy, bounds["width"] / source.columns)
    return np.where(valid, shore, -1.0), valid


#: Degrees over which a height pack's sea floor eases into the map's own
#: toward an open-sea block the pack leaves out (ZM1c).
PACK_SEA_FADE_DEG = 0.5


def _measured_heights(source, sx, sy, scale: float, valid):
    """Real Earth's measured heights at a tile's pixels from the finest
    installed pack (world/earth_heights.py), once a cell is more than a
    pixel: ``(use, heights)``, ``use`` where the cell is trusted
    (world/earth_coast.py ``trusted_cells``, as the measured coast) and the
    pack has the ground; None without a pack or past none of them."""
    pack = getattr(source, "earth_heights", None)
    trusted = getattr(source, "earth_coast", None)
    if pack is None or trusted is None or scale <= 1:
        return None
    sx, sy = np.broadcast_arrays(sx, sy)
    row = np.clip(np.rint(sy).astype(np.int64), 0, source.rows - 1)
    use = trusted[row, np.rint(sx).astype(np.int64) % source.columns] & valid
    if not use.any():
        return None
    longitude = (sx + .5) * 360.0 / source.columns - 180.0
    latitude = 90.0 - (sy + .5) * 180.0 / source.rows
    heights = np.zeros(sx.shape, dtype=np.float32)
    read, covered = pack.sample(longitude[use], latitude[use])
    heights[use] = read
    use[use] = covered
    return (use, heights) if use.any() else None


def _earth_shore(source, shore, sx, sy, scale):
    """Real Earth's measured coast in the cells that still have it, drawn
    ``scale`` pixels a cell."""
    trusted = getattr(source, "earth_coast", None)
    if trusted is None:
        return shore() if callable(shore) else shore
    from .earth_coast import observed_shore
    return observed_shore(shore, trusted, sx, sy, source.columns, source.rows, scale)


def ripple_reach(lines: int) -> int:
    """Pixels round a tile its ripple lines need of the coast: as far out as
    the last line, and a little more."""
    return int(math.ceil(RIPPLE_SPACING_PX * (lines + 1))) + 4


def ripple_ink(style: str) -> str:
    """The ink of a look's ripple lines: its deep sea, darkened."""
    from .map_appearance import ramp, ramp_stops
    ink = ramp(np.array(-6000.0), ramp_stops(style)[1])
    return "#{:02x}{:02x}{:02x}".format(*np.clip(ink * 0.6, 0, 255).astype(int))


def ripple_lines(shore: np.ndarray, valid: np.ndarray, pad: int, lines: int, colour: str,
                 size: int = TILE_SIZE) -> list:
    return [{"d": _path(points), "colour": colour, "width": 0.7, "opacity": opacity, "kind": "ripples"}
            for points, opacity in ripple_contours(shore, valid, pad, lines, size)]


def ripple_contours(shore: np.ndarray, valid: np.ndarray, pad: int, lines: int, size: int):
    """Water lines along every coast of a tile, out to sea: each the same
    distance in pixels from the last, each fainter. ``shore`` is the coast's
    sign over the tile and ``pad`` pixels round it (land above zero), so
    the lines meet their neighbours' at the seams; paths are in the tile's
    own pixels. The continent and region viewers draw theirs with these."""
    import cv2
    land = shore > 0
    if not land.any() or land.all():
        return
    # Pixels from the coast, read off the sign's crossing to a fraction of a
    # pixel near it and smoothed, so the lines are curves, not staircases.
    distance = cv2.distanceTransform((~land).astype(np.uint8), cv2.DIST_L2,
                                     cv2.DIST_MASK_PRECISE).astype(np.float32)
    distance = cv2.GaussianBlur(distance, (0, 0), 1.0)
    distance = np.where(land, -1.0, distance)
    field = np.ma.array(distance, mask=~valid)
    for k in range(1, lines + 1):
        level = RIPPLE_SPACING_PX * k
        if not (field.min() < level < field.max()):
            continue
        opacity = round(RIPPLE_OPACITY * RIPPLE_FADE ** (k - 1), 3)
        for points in _contours(field, level):
            points = points + 0.5 - pad
            if (points[:, 0].max() < -8 or points[:, 0].min() > size + 8
                    or points[:, 1].max() < -8 or points[:, 1].min() > size + 8):
                continue
            yield points, opacity


def _ripples(source, bounds: dict, halo: int, projection: str, lines: int, colour: str) -> list:
    """The World map tile's ripple lines. Distances are measured on the
    tile's own drawn coast, so the lines run with it at every zoom."""
    pad = halo + ripple_reach(lines)
    shore, valid = _padded_shore(source, bounds, pad, projection)
    return ripple_lines(shore, valid, pad, lines, colour)


#: Where a tile's plain reading of a sign field is this far from zero, the
#: fractal edge cannot move the line there (its reach is under a cell, and
#: a sign this whole lies over two cells from the other side): the plain
#: reading stands, and only the band along the line is read again.
EDGE_BAND_SIGN = 0.98


def _edge_reader(sx, sy, columns: int, scale: float, fallback, salt: int = 0):
    """A reader of sign fields at a tile's pixels (``sx``, ``sy``, drawn
    ``scale`` pixels a cell) along a seeded fractal edge (world/coastline.py
    ``fractal_warp``): ``fallback`` where the tile is drawn too small for
    the edge to show."""
    if not _coastline.fractal_shows(scale):
        return fallback

    warped_band = None
    warp = None

    def read(field):
        nonlocal warped_band, warp
        plain = np.array(fallback(field), dtype=np.float32)
        near = np.abs(plain) < EDGE_BAND_SIGN
        if near.any():
            # The saved and displayed lake fields can differ elsewhere but
            # use the same fractal coordinates for identical pixel bands.
            if warped_band is None or not np.array_equal(near, warped_band):
                x, y = np.broadcast_to(sx, plain.shape), np.broadcast_to(sy, plain.shape)
                warp = _coastline.fractal_warp(x[near], y[near], columns, scale,
                                               salt=_coastline.FRACTAL_SALT + salt)
                warped_band = near
            plain[near] = _coastline.sample_cubic(field, *warp)
        return plain
    return read


#: Pixels a measured lake's sixteenth of a cell must span before its
#: shoreline is drawn as a curve rather than read nearest (ZM1b).
OBSERVED_SHORE_CURVES_FROM = 2.0


def _observed_lake_sign(bits, sx, sy, scale: float, keep=None):
    """Observed Earth's measured lakes (sixteen by sixteen bits a cell,
    world/observed_earth.py) as a sign at a tile's pixels, drawn ``scale``
    pixels a cell: the bits round the tile as a smoothed sign at their own
    resolution (world/coastline.py ``sign_field``), read bicubic along the
    lakes' seeded fractal edge once that shows. Read nearest, each bit was a
    square: a lake a few bits wide was a staircase of rectangles with
    ruler-straight sides at mid zoom (ZM1b). ``keep`` (cells) leaves out the
    lakes of the others. None while a bit is under OBSERVED_SHORE_CURVES_FROM
    pixels, where nearest is finer than a pixel.

    Only a window of bits round the points is read; its margin covers the
    smoothing's and the bicubic's reach, so tiles meet exactly."""
    if bits is None or scale / 16.0 < OBSERVED_SHORE_CURVES_FROM:
        return None
    _, height, width = bits.shape
    rows_all, columns_all = 16 * height, 16 * width
    sx, sy = np.broadcast_arrays(np.asarray(sx, dtype=np.float64), np.asarray(sy, dtype=np.float64))
    if sx.size == 0:
        return None
    # Bit centres at whole numbers.
    ux, uy = (sx + 0.5) * 16.0 - 0.5, (sy + 0.5) * 16.0 - 0.5
    # A window of bits round the points, wide enough for the fractal's
    # reach (under half a bit) as well as the smoothing's and the bicubic's.
    margin = 7
    x0 = int(np.floor(np.min(ux))) - margin
    x1 = int(np.ceil(np.max(ux))) + margin + 1
    y0 = int(np.floor(np.min(uy))) - margin
    y1 = int(np.ceil(np.max(uy))) + margin + 1
    rows = np.clip(np.arange(y0, y1), 0, rows_all - 1)[:, None]
    cols = (np.arange(x0, x1) % columns_all)[None, :]
    offset = (rows % 16) * 16 + cols % 16
    word = bits[offset // 64, rows // 16, cols // 16]
    water = ((word >> (offset % 64).astype(np.uint64)) & np.uint64(1)).astype(bool)
    if keep is not None:
        # Each cell's bits are its own lake's (observed_earth.subcell_grid):
        # a lake the profile hides is left out bit by bit, and the shown
        # lakes keep their own curved shores beside it.
        water &= np.asarray(keep, dtype=bool)[rows // 16, cols // 16]
    if not water.any():
        return np.full(sx.shape, -1.0, dtype=np.float32)
    if water.all():
        return np.ones(sx.shape, dtype=np.float32)
    import cv2
    # Bits whose neighbours are all on their side as far as the smoothing
    # and the bicubic reach read as that side; only the shore's are curved.
    kernel = np.ones((13, 13), np.uint8)
    lake = water.astype(np.uint8)
    shore = cv2.dilate(lake, kernel) != cv2.erode(lake, kernel)
    ix = np.clip(np.rint(ux).astype(np.int64) - x0, 0, water.shape[1] - 1)
    iy = np.clip(np.rint(uy).astype(np.int64) - y0, 0, water.shape[0] - 1)
    plain = np.where(water[iy, ix], 1.0, -1.0).astype(np.float32)
    near = shore[iy, ix]
    if not near.any():
        return plain
    sign = _coastline.sign_field(water, wrap=False)
    # The seeded edge, as _edge_reader draws it.
    gx, gy = ux[near], uy[near]
    warp = _coastline.fractal_warp(gx, gy, columns_all, scale / 16.0,
                                   salt=_coastline.FRACTAL_SALT + 1)
    if warp is not None:
        gx, gy = warp[0], np.clip(warp[1], -0.5, rows_all - 0.5)
    plain[near] = _coastline.sample_cubic(sign, gx - x0, gy - y0, wrap=False)
    return plain


def _surface_ice(source, continuous):
    """Snow and ice thin at the glacier margin as the saved thickness does."""
    if source.ice_thickness is None:
        return None
    return np.maximum(continuous(source.ice_thickness), 0.0)


def _shelf_reach(land):
    """Distance to shore in source cells, bounded to the drawn shelf.

    Wrap the longitude seam before measuring, so adjacent tiles sample one
    distance field. Half a cell puts zero at the shore between cell centres.
    """
    import cv2
    reach = max(1.0, land.shape[1] / 240.0)
    if not land.any():
        return np.full(land.shape, reach + 1, dtype=np.float32)
    pad = int(np.ceil(reach)) + 2
    sea = np.pad(~land, ((0, 0), (pad, pad)), mode="wrap")
    distance = cv2.distanceTransform(sea.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    distance = distance[:, pad:-pad] - .5
    return np.clip(distance, -.5, reach + 1).astype(np.float32)


def _sea_tone(z_sea, z_floor, shallows: str, *, quiet: bool = False, shore_weight=None):
    """The depth a tile's sea is coloured as, or None where its look draws
    no shelf (only Shelf glow does). ``z_sea`` is the floor the tile draws,
    with its finer relief (world/seafloor_detail.py); ``z_floor`` the same
    softened floor without it.

    The shelf's edge is the SHELF_EDGE_M isobath of ``z_floor``,
    anti-aliased over a pixel by the floor's own slope: inside it the
    floor is held above the shelf's break, outside below it, so
    ``shelf_step`` draws one tone to a crisp edge instead of the softened
    floor's haze across the break. ``quiet`` (a data map): the shelf one
    calm tone and the open sea no paler than QUIET_SEA_M. Only the colour
    moves. The optional coastal weight fades shallow shoals into open water
    with distance from the shore. Lighting still reads the original floor.
    """
    if shallows != "glow":
        return None
    z_sea = np.asarray(z_sea, dtype=np.float32)
    z_floor = np.asarray(z_floor, dtype=np.float32)
    gy, gx = np.gradient(z_floor)
    # Pixels from the isobath, positive on the shelf.
    across = (z_floor - SHELF_EDGE_M) / np.maximum(np.hypot(gx, gy), 1e-3)
    inside = np.clip(np.nan_to_num(0.5 + across, nan=0.0), 0.0, 1.0)
    if shore_weight is not None:
        inside *= shore_weight
    if quiet:
        shelf = np.full(z_sea.shape, QUIET_SHELF_M, dtype=np.float32)
        open_sea = np.minimum(z_sea, QUIET_SEA_M)
    else:
        shelf = np.clip(z_sea, -SHELF_BREAK_M[0], 0.0)
        open_sea = np.minimum(z_sea, -SHELF_BREAK_M[1])
    return (shelf * inside + open_sea * (1.0 - inside)).astype(np.float32)


def _lit(image, source, grid, continuous, land, water, shallows, *, ice=None,
         directional=False, light=None):
    """A terrain view lit by the map's one light (world/relief_light.py):
    its ambient and valley terms on every view, and with ``directional``
    (the relief, whose own sun is left out) the four suns' hillshade too.
    ``water`` (lakes) takes the sea's light."""
    from . import relief_light
    from .map_appearance import sea_relief_shading
    ambient, valley = (light if light is not None else
                       (continuous(source.light["ambient"]), continuous(source.light["valley"])))
    if directional:
        east, south = grid.terrain_slopes
        if ice is not None and np.any(ice > 0):
            # Lit on the ice's surface, as the relief colours it.
            ice_east, ice_south = relief_light.slopes(
                ice, grid.dlon_km[:, :1] if np.ndim(grid.dlon_km) == 2 else grid.dlon_km,
                grid.dlat_km, wrap=False)
            east, south = east + ice_east, south + ice_south
        lit = relief_light.hillshade(east, south)
    else:
        lit = np.full(np.shape(land), relief_light.flat_light(), dtype=np.float32)
    ground = np.asarray(land, dtype=bool) & ~np.asarray(water, dtype=bool)
    value = relief_light.relief(lit, ambient, np.where(ground, valley, 0.0))
    sea_strength = sea_relief_shading(shallows)
    if directional and shallows == "soft":
        from .seafloor_detail import soft_shallows_light
        sea_strength = soft_shallows_light(sea_strength, getattr(grid, "sea_detail_px", 0.0))
    sea = np.where(np.asarray(water, dtype=bool), 0.0, sea_strength)
    rgb = relief_light.apply(np.asarray(image.convert("RGB"), dtype=np.float32), value, ground,
                             sea=sea)
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")


#: Pixels a cell from which a tile's finer relief is laid every other pixel
#: (``_fine_relief``): its coarsest two octaves then still span several.
FINE_HALF_FROM = 24.0


def _fine_relief(sx, sy, columns: int, scale: float, *, wrap_rows=None):
    """Relief finer than a cell at a tile's pixels (world/relief_detail.py
    ``detail``), or None when a cell is too few pixels for it. Laid every
    other pixel and read up between once a cell is FINE_HALF_FROM pixels:
    its finest octave is a few pixels, and a quarter of the points cost a
    quarter of the time."""
    from . import relief_detail
    if not relief_detail.shows(scale):
        return None
    shape = np.broadcast_shapes(np.shape(sx), np.shape(sy))
    x, y = np.broadcast_to(sx, shape), np.broadcast_to(sy, shape)
    if scale < FINE_HALF_FROM:
        return relief_detail.detail(x, y, columns, scale, wrap_rows=wrap_rows)
    half = relief_detail.detail(x[::2, ::2], y[::2, ::2], columns, scale / 2.0, wrap_rows=wrap_rows)
    # Read up so each half-resolution point stays on the pixel it was laid
    # at: point (i, j) is pixel (2i, 2j).
    rows, cols = half.shape
    grown = Image.fromarray(np.pad(half, 2, mode="edge"), mode="F").resize(
        (cols * 2, rows * 2), Image.Resampling.BICUBIC,
        box=(2.25, 2.25, cols + 2.25, rows + 2.25))
    return np.asarray(grown, dtype=np.float32)[:shape[0], :shape[1]]


def sample_linear(field, box, size) -> np.ndarray:
    """``field`` read bilinearly over ``box`` (cell units) at ``size``
    pixels, as render_studio.sample_continuous reads it bicubic: longitude
    wraps, the poles repeat."""
    source = np.asarray(field, dtype=np.float32)
    height, width = source.shape
    x0, y0, x1, y1 = (float(v) for v in box)
    overhang = max(0.0, -x0, x1 - width, -y0, y1 - height)
    pad = min(max(2, int(math.ceil(overhang)) + 2), width, height)
    padded = np.concatenate([source[:, -pad:], source, source[:, :pad]], axis=1)
    padded = np.concatenate([padded[:1].repeat(pad, axis=0), padded,
                             padded[-1:].repeat(pad, axis=0)], axis=0)
    grown = Image.fromarray(padded, mode="F").resize(
        (int(size[0]), int(size[1])), Image.Resampling.BILINEAR,
        box=(x0 + pad, y0 + pad, x1 + pad, y1 + pad))
    return np.asarray(grown, dtype=np.float32)


def _limb_clip(projection, bounds):
    """A tile-local vector clip for ink where the sheet meets its curved edge."""
    from .presentation import projection_base
    from .projection import CURVED_MERIDIANS, left_meridian
    if projection_base(projection) not in CURVED_MERIDIANS:
        return None
    # Extra samples at the ends resolve the arc of Mollweide's polar tip.
    dy = np.unique(np.r_[[0, .25, 1, 2], np.arange(4, TILE_SIZE, 4),
                         [TILE_SIZE - 2, TILE_SIZE - 1, TILE_SIZE - .25, TILE_SIZE]])
    left = left_meridian(projection, (bounds["y"] + dy) / bounds["height"]) * bounds["width"]
    right = bounds["width"] - left
    x = bounds["x"]
    if np.max(left) <= x and np.min(right) >= x + TILE_SIZE:
        return None
    def points(edge, ys):
        return [f"{100 * np.clip((p - x) / TILE_SIZE, 0., 1.):.3f}% {100 * y / TILE_SIZE:.3f}%"
                for p, y in zip(edge, ys)]
    return "polygon(" + ",".join(points(left, dy) + points(right[::-1], dy[::-1])) + ")"


def _atlas_land(source, sx, sy, *, carved=False):
    """The land's heights through the exact cubic B-spline of its cells
    (world/shaded_atlas.py), longitude wrapping; the coefficients worked out
    once a source. ``carved``: the carved surface the look's light reads
    (:func:`_atlas_world`), not the saved heights its colours read."""
    from .shaded_atlas import bspline_coefficients, bspline_read
    if carved:
        coefficients = _atlas_world(source).coefficients
    else:
        with _LOCK:
            coefficients = getattr(source, "atlas_land_coefficients", None)
        if coefficients is None:
            coefficients = bspline_coefficients(source.land_side, wrap_columns=True, dtype=np.float32)
            with _LOCK:
                source.atlas_land_coefficients = coefficients
    return bspline_read(coefficients, sy, sx, wrap_columns=True)


def _atlas_world(source):
    """The Shaded atlas's fields on the World's cells, once a source
    (world/shaded_atlas.py ``world_pack``): the land carved (ice sheets
    left smooth), its B-spline coefficients, its slopes for a projected
    tile, the valleys and the deep floor's light. Carved on the whole
    World, so every tile reads the same surface: no seam between tiles
    or at the date line."""
    with _LOCK:
        pack = getattr(source, "atlas_world", None)
    if pack is not None:
        return pack
    from .relief_light import drawing_gradient
    from .sea_basins import land_heights
    from .shaded_atlas import bspline_coefficients, world_exaggeration, world_pack
    coast_cells = land_heights(source) > 0
    rows, columns = source.rows, source.columns
    dlat_km = math.pi * source.radius_km / rows
    latitude = np.deg2rad(90.0 - (np.arange(rows) + 0.5) * 180.0 / rows)
    km_x = np.maximum(2 * math.pi * source.radius_km / columns * np.cos(latitude), 1e-3)
    ice = source.ice_thickness
    keep = None if ice is None else np.asarray(ice) > 0
    ground = np.where(coast_cells, source.land_side, source.sea_side).astype(np.float32)
    fields = world_pack(ground, km_x, dlat_km, keep=keep)
    land_side = np.where(coast_cells, fields["height"], source.land_side).astype(np.float32)
    shown = np.where(coast_cells, land_side, source.sea_side)
    if ice is not None:
        shown = shown + np.where(coast_cells, np.maximum(ice, 0.0), 0.0)
    east, south = drawing_gradient(shown, sphere=True)
    pack = SimpleNamespace(
        land_side=land_side,
        ice_surface=(None if ice is None else
                     (land_side + np.maximum(np.asarray(ice), 0.0)).astype(np.float32)),
        coefficients=bspline_coefficients(land_side, wrap_columns=True, dtype=np.float32),
        slopes=((east / (km_x[:, None] * 1000)).astype(np.float32),
                (south / (dlat_km * 1000)).astype(np.float32)),
        curv=fields["curv"], deep=fields["deep"], exaggeration=world_exaggeration(dlat_km))
    with _LOCK:
        source.atlas_world = pack
    return pack


def _ground_at(source, key, sample):
    """Reuse a few tiles' sampled ground across views in this worker."""
    cache = source.tile_ground
    with _LOCK:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    ground = sample()
    with _LOCK:
        cache[key] = ground
        cache.move_to_end(key)
        # At most two 528-square sets of heights, shore and land per worker.
        while len(cache) > 2:
            cache.popitem(last=False)
    return ground


def graticule_paths(paths, source, bounds, projection):
    """The same geographic grid for field and picture tiles."""
    if projection == 'equirectangular':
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
    if projection != 'equirectangular':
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


def river_paths(paths, source, bounds, projection, river_colour):
    """The same saved courses over picture and GPU terrain."""
    scale = bounds["width"] / source.columns
    if projection != 'equirectangular':
        low = np.array((bounds['x'] - 8, bounds['y'] - 8)) / (bounds['width'], bounds['height'])
        high = np.array((bounds['x'] + TILE_SIZE + 8, bounds['y'] + TILE_SIZE + 8)) / (bounds['width'], bounds['height'])
        for points, weight, minimum, maximum in _projected_runs(source, projection, bounds["width"]):
            if np.any(maximum < low) or np.any(minimum > high):
                continue
            p = points * (bounds['width'], bounds['height']) - (bounds['x'], bounds['y'])
            paths.append({'d': _path(p), 'colour': river_colour,
                          'width': weight, 'kind': 'rivers'})
    reach = np.array((bounds["x"] - 8, bounds["y"] - 8,
                      bounds["x"] + TILE_SIZE + 8, bounds["y"] + TILE_SIZE + 8)) / scale
    if projection == 'equirectangular':
        # Zoomed in past the saved cells, each river finds the finer ground
        # the tile shades, its saved course the guide (world/river_zoom.py).
        from . import river_zoom
        heights = river_zoom.ground_sampler(source, scale)
        for points, weight, turn in _flat_tile_runs(source, bounds["width"], reach,
                                                    junctions=heights is not None):
            if heights is not None:
                shift = turn * source.columns
                points = river_zoom.refine_run(
                    points, heights, scale,
                    (reach[0] - shift, reach[1], reach[2] - shift, reach[3]))
            p = points * scale - (bounds["x"], bounds["y"])
            p[:, 0] += turn * bounds["width"]
            if (p[:, 0].max() < -8 or p[:, 0].min() > TILE_SIZE + 8
                    or p[:, 1].max() < -8 or p[:, 1].min() > TILE_SIZE + 8):
                continue
            paths.append({"d": _path(p), "colour": river_colour,
                          "width": weight, "kind": "rivers"})


def _relief_river_colour(look):
    from .map_appearance import ramp, ramp_stops, tint_steps, band_fill, band_ramp_stops
    style = look["map_style"]
    palette = look.get("planet_palette", planet_palette.EARTH)
    water = ramp(np.array(-600 if style == "graphical" else -200), ramp_stops(style)[1])
    if tint_steps(style):
        water = band_fill(np.array([-1500.0]), band_ramp_stops(style)[1])[0]
    river_colour = "#468fcc" if style == "classic" else "#{:02x}{:02x}{:02x}".format(*np.clip(water, 0, 255).astype(int))
    if style == "satellite":
        from .satellite import RIVER
        river_colour = "#{:02x}{:02x}{:02x}".format(*RIVER[:3])
    if palette != planet_palette.EARTH:
        from PIL import ImageColor
        river_colour = "#{:02x}{:02x}{:02x}".format(
            *planet_palette.water_ink(ImageColor.getrgb(river_colour), palette))
    return river_colour


def _draw(source, view: str, bounds: dict, options: dict, *, reuse_raster=None):
    from .render_studio import sample_continuous, sample_categorical, sample_mask
    from .render import render_relief
    from .sphere import Grid
    from .presentation import load_presentation

    kept_png = None
    halo = TILE_HALO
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
        points = _PointReader(sx, sy)
        continuous = points
        categorical = lambda a: points(a, nearest=True)
        mask = lambda a: continuous(a.astype(np.float32)) >= .5
    if latitude is None:
        # Pixel centres as cell indices, a centre at a whole number.
        sx = box[0] - .5 + (np.arange(size[0]) + .5) * (box[2] - box[0]) / size[0]
        sy = box[1] - .5 + (np.arange(size[1]) + .5) * (box[3] - box[1]) / size[1]
        sx, sy = np.meshgrid(sx, sy)
    walls = getattr(source, "walls", None)
    from .sea_basins import land_heights
    coast = land_heights(source)
    # The Satellite look draws water as water: no coast or lake ink, and
    # rivers without a bank line (world/satellite.py). Drawn finer than the
    # grid, its ground colour and its coast are read through the same seeded
    # warp as the biome map's class edges, so neither is a staircase of
    # cells; every cell's centre keeps its saved land, sea and colour.
    satellite_look = (view == "relief"
                      and load_presentation(source.world_dir)["map_style"] == "satellite")
    atlas_look = (view == "relief" and not satellite_look
                  and load_presentation(source.world_dir)["map_style"] == "shaded_atlas")
    warped = None
    if satellite_look and scale >= SMOOTH_CLASSES_FROM:
        warped = _class_sampler(sx, sy, int(getattr(source.cfg, "seed", 0) or 0),
                                source.columns)

    def sample_ground():
        # The coast is where the saved land's smoothed sign crosses zero
        # (_sign_field), signed by the saved land, so a dry hollow below the
        # datum is land and no coastline is inked round it; and along a shape
        # the author drew, the line they drew.
        # Read along a seeded fractal edge, finer as the map is zoomed, never
        # past a saved cell's centre (world/coastline.py ``fractal_warp``).
        edge = _edge_reader(sx, sy, source.columns, scale, continuous)
        shore = _earth_shore(source, lambda: edge(source.coast_sign), sx, sy, scale)
        if latitude is None and scale >= 1:
            shore = _drawn_edges(shore, source, bounds, halo, scale, sx, sy)
        land = shore > 0 if warped is None else (warped(coast) > 0) & valid
        # Each side drawn from its own heights: sampled across the coast, a rim
        # 1 m high beside a sea 4 km deep made a cell-wide pale ramp, a glow
        # round every island, and the land's edge a slope into the sea.
        if latitude is None:
            # The Shaded atlas lights its land from the exact cubic B-spline
            # through the cells (world/shaded_atlas.py): slope and curvature
            # continuous, so no cell lattice shows in its strong light.
            through = _atlas_land(source, sx, sy) if atlas_look else continuous(source.land_side)
            z_land = _within_cells(through, source.land_side, sx[:1], sy[:, :1])
            z_sea = _within_cells(continuous(source.sea_side), source.sea_side, sx[:1], sy[:, :1])
        else:
            z_land = points(source.land_side, bounded=True)
            z_sea = points(source.sea_side, bounded=True)
        # The Shaded atlas lights its land from its carved surface (the
        # World's own valleys, world/shaded_atlas.py), through the same
        # exact B-spline; its colours read the saved heights.
        # Unclipped: it is lit, never coloured, and held to its cells'
        # bounds a pit's floor was cut flat, an ellipse of light round it.
        z_relief = None
        if atlas_look:
            if latitude is None:
                z_relief = _atlas_land(source, sx, sy, carved=True)
            else:
                z_relief = points(_atlas_world(source).land_side, bounded=True)
        # Relief finer than a cell, once the tile draws a cell over a few
        # pixels (world/relief_detail.py): a share of the local relief, held
        # within the saved heights round each point. Shading and colour only.
        # The sea's are its own (below). The Shaded atlas takes a smaller
        # share, laid on its carved surface as well: in its strong light the
        # whole share read as speckle, and none left a cell a plastic blob.
        fine = _fine_relief(sx, sy, source.columns, scale) if land.any() else None
        if fine is not None:
            from . import relief_detail
            if latitude is None:
                linear = lambda a: sample_linear(a, box, size)
            else:
                linear = points
            share = relief_detail.LAND_SHARE
            if atlas_look:
                from .shaded_atlas import WORLD_FINE_SHARE as share
            saved = z_land
            z_land = relief_detail.add(z_land, fine, *map(linear, source.land_envelope), share)
            if z_relief is not None:
                z_relief = z_relief + (z_land - saved)
        # The sea floor's shelf breaks, canyons, ridge fabric, abyssal hills
        # and seamounts, held within its saved cells round each point
        # (world/seafloor_detail.py), lit below by the map's one light.
        from . import seafloor_detail
        # The shelf's edge is drawn on the floor without that finer relief
        # (``_sea_tone``): through it the isobath was a hairy fringe at 4x.
        z_floor = z_sea
        if view in _tile_views.FLOW_VIEWS:
            # A flow view washes its sea with the field it shows, as its sheet
            # does: the floor's fabric under the wash showed only as noise, and
            # was a quarter of the tile's drawing.
            lit_sea = z_sea
        else:
            z_sea, lit_sea = seafloor_detail.draw(z_sea, sx, sy, scale, source.sea_detail, ~land)
        measured = _measured_heights(source, sx, sy, scale, valid)
        if measured is not None:
            use, heights = measured
            z_land = np.where(use & land, np.maximum(heights, 1.0), z_land)
            if z_relief is not None:
                z_relief = np.where(use & land, np.maximum(heights, 1.0), z_relief)
            sea = use & ~land
            if sea.any():
                # The pack has no block of open sea: its floor eases into the
                # map's own toward one instead of stepping on the degree line.
                reach = np.zeros(heights.shape, dtype=np.float32)
                sx_, sy_ = np.broadcast_arrays(sx, sy)
                reach[sea] = source.earth_heights.reach(
                    (sx_[sea] + .5) * 360.0 / source.columns - 180.0,
                    90.0 - (sy_[sea] + .5) * 180.0 / source.rows, PACK_SEA_FADE_DEG)
                sea_heights = np.minimum(heights, -1.0)
                z_sea = np.where(sea, reach * sea_heights + (1 - reach) * z_sea, z_sea)
                lit_sea = np.where(sea, reach * sea_heights + (1 - reach) * lit_sea, lit_sea)
        return shore, land, z_land, z_sea, z_floor, lit_sea, z_relief

    # A layer switch or a changed Biomes legend repaints the same ground.
    # The source owns the revision (including Earth packs and drawn coasts).
    key = (bounds["width"], bounds["height"], bounds["x"], bounds["y"], projection,
           satellite_look, view in _tile_views.FLOW_VIEWS, atlas_look)
    shore, land, z_land, z_sea, z_floor, lit_sea, z_relief = _ground_at(source, key, sample_ground)
    z = np.where(land, z_land, z_sea)
    # A built island's paving at its height, the sea beside it the sea's
    # (world/built_islands.py).
    built = None
    if walls is not None:
        z, built = walls.stand(z, land, categorical)

    def classes_of(values):
        return values if built is None else walls.classes(values, land, built, categorical)
    # A small Grid with the tile's actual latitude and physical pixel size.
    # Its artificial wrap edges are entirely outside the overdraw halo.
    grid = Grid(size[0], size[1], source.radius_km, drawing=True)
    if view == "relief" and not satellite_look:
        grid.sea_detail_px = scale
    grid.lat_deg = 90 - (bounds["y"] - halo + np.arange(size[1]) + 0.5) * 180 / bounds["height"]
    grid.lat2d = np.broadcast_to(np.deg2rad(grid.lat_deg)[:, None], z.shape)
    grid.dlat_km = math.pi * source.radius_km / bounds["height"]
    widths = np.maximum(2 * math.pi * source.radius_km / bounds["width"] * np.cos(grid.lat2d[:, :1]), 1e-6)
    grid.dlon_km = np.broadcast_to(widths, z.shape)
    grid.cell_area_km2 = np.broadcast_to(grid.dlat_km * widths, z.shape)
    if latitude is not None:
        grid.lat2d = np.deg2rad(latitude)
        grid.terrain_slopes = tuple(continuous(a) for a in
                                    (_atlas_world(source).slopes if atlas_look else source.slopes))
    else:
        if built is not None:
            z_land = np.where(built, z, z_land)
            if z_relief is not None:
                z_relief = np.where(built, z, z_relief)
        grid.terrain_slopes = _side_slopes(z_land if z_relief is None else z_relief,
                                           lit_sea, land, grid)
    # Lakes as the coast is: a smoothed sign with its own fractal edge.
    lake_edge = _edge_reader(sx, sy, source.columns, scale, continuous, salt=1)
    observed_bits = getattr(source, "observed_lake_bits", None)
    if observed_bits is None:
        saved_lakes = lake_edge(source.saved_lake_sign)
    else:
        from .observed_earth import sample_shoreline
        saved_lakes = _observed_lake_sign(observed_bits, sx, sy, scale)
        if saved_lakes is None:
            saved_lakes = np.where(sample_shoreline(observed_bits, sx, sy), 1., -1.)
    lake = saved_lakes > 0
    look = load_presentation(source.world_dir)
    style, shallows = look["map_style"], look["shallows"]
    palette = look.get("planet_palette", planet_palette.EARTH)
    # Only Shelf glow draws a coastal shelf. Natural colour and the flow
    # views use their own water.
    sea_tone = None
    if (shallows == "glow" and not satellite_look and view != "natural_colour"
            and view not in _tile_views.FLOW_VIEWS):
        # Anchor the inner margin to the same shaped coast as the vector
        # ink. Farther out, shoals fade with distance as well as depth.
        width_cells = max(1.0, source.columns / 240.0)
        distance = np.maximum(continuous(source.shelf_reach), -shore / 1.4)
        fade = np.clip(distance / width_cells, 0.0, 1.0)
        weight = 1.0 - fade * fade * (3.0 - 2.0 * fade)
        sea_tone = _sea_tone(z_sea, z_floor, shallows, quiet=view != "relief",
                             shore_weight=weight)
    shown = land if built is None else (land | built)
    if view == "relief":
        if observed_bits is None:
            shown_lakes = lake_edge(source.lake_sign)
        elif source.observed_visible_lakes is None:
            shown_lakes = saved_lakes
        else:
            shown_lakes = _observed_lake_sign(observed_bits, sx, sy, scale,
                                              keep=source.observed_visible_lakes)
            if shown_lakes is None:
                shown_lakes = np.where(categorical(source.observed_visible_lakes), saved_lakes, -1.)
        displayed = SimpleNamespace(lake=shown_lakes > 0, salt_pan=mask(source.displayed.salt_pan))
        hydro = SimpleNamespace(lake=lake, salt_pan=mask(source.salt_pan), land=land,
                                rivers=[], river_reaches=[], displayed_lakes=displayed,
                                displayed_delta_fan=np.clip(continuous(source.fan), 0, 1))
        ground = categorical(source.ground_surface) if source.ground_surface is not None else None
        satellite = None
        if satellite_look:
            from .satellite import grain, native_inputs, sampled_inputs
            satellite = sampled_inputs(
                native_inputs(source.world_dir), continuous, colour=warped,
                grain_field=grain(sx, sy, scale, seed=int(getattr(source.cfg, "seed", 0) or 0),
                                  columns=source.columns))
        ice = _surface_ice(source, continuous)
        frozen_sea = getattr(source, "frozen_sea", None)
        if frozen_sea is not None:
            frozen_sea = np.where(land, 0.0, np.clip(continuous(frozen_sea), 0.0, 1.0))
        # The land cover (Graphical relief's biomes, the sand tint) with the
        # biome map's smooth class edges once a cell is a few pixels wide:
        # read nearest, every cell was a square of colour at 4x.
        biome_px = categorical(source.biome_id)
        if scale >= SMOOTH_CLASSES_FROM:
            if style in BIOME_LOOKS or palette != planet_palette.EARTH:
                biome_px = _edge_smoothed(source, "biome_id", source.biome_id, coast > 0, biome_px,
                                          land, sx, sy, categorical, scale=scale, lake=lake)
            if ground is not None:
                ground = _edge_smoothed(source, "ground_surface", source.ground_surface, coast > 0,
                                        ground, land, sx, sy, categorical, scale=scale)
        # The relief's own sun is left out: the shared light below is the
        # map's (world/relief_light.py), on every terrain view alike.
        cfg = source.cfg if satellite_look else replace(source.cfg, hillshade_exaggeration=0.0)
        terrain = z if sea_tone is None else np.where(shown, z, sea_tone)
        colour_terrain = terrain
        hollow = None
        if not satellite_look:
            colour_terrain = np.where(land, np.maximum(terrain, 0.0), terrain)
            hollow = _hollow_coverage(source.below_datum_sign,
                                      _edge_reader(sx, sy, source.columns, scale, continuous, salt=2))
            if hollow is not None:
                dry = land & ~displayed.lake & ~lake & ~displayed.salt_pan & ~hydro.salt_pan
                if built is not None:
                    dry &= ~built
                if ice is not None:
                    dry &= ice <= 0
                hollow = np.where(dry, hollow, 0.0)
        classes = classes_of(biome_px)
        canopy = continuous(source.canopy)
        atlas = None
        if atlas_look:
            # The look's own sun on its carved surface, its valleys and deep
            # floor read from the World's cells (world/shaded_atlas.py), in
            # place of the map's shared light.
            pack = _atlas_world(source)
            if latitude is None and ice is not None and np.any(ice > 0):
                # An ice sheet lit on its own surface read from its cells: the
                # bed's finer slopes and the thickness's do not cancel, and
                # their sum drew a field of lumps over a smooth dome.
                on_ice = ice > 0
                surface = np.where(on_ice, continuous(pack.ice_surface), z_relief)
                grid.terrain_slopes = _side_slopes(surface, lit_sea, land, grid)
            from .shaded_atlas import tile_exaggeration
            atlas = {"curv": continuous(pack.curv), "deep": continuous(pack.deep),
                     "exaggeration": tile_exaggeration(pack.exaggeration, scale)}
        light = None
        if reuse_raster is not None and not satellite_look:
            from .publication_reuse import fingerprint
            from .render_cache import app_revision
            # Use exactly what the painter will read after source stencils,
            # polar/seam sampling, the halo, and authored coastline changes.
            # A different river or other vector can still reuse this PNG.
            light = (continuous(source.light["ambient"]), continuous(source.light["valley"]))
            footprint = fingerprint((VERSION, app_revision(), PIL_VERSION, np.__version__, bounds,
                                     options, source.columns, source.rows,
                                     source.radius_km, replace(cfg, out_dir=''), style, shallows, palette,
                                     colour_terrain, hollow, land, lake, hydro.salt_pan, hydro.displayed_delta_fan,
                                     vars(displayed), classes, canopy,
                                     ground, ice, frozen_sea, grid.terrain_slopes, light)
                                    + ((() if atlas is None else
                                        (_atlas_version(), atlas["curv"], atlas["deep"],
                                         atlas["exaggeration"])),))
            kept_png = reuse_raster(footprint)
        if kept_png is None:
            image = render_relief(grid, cfg, colour_terrain, land, hydro, None,
                                  map_style=style, shallows=shallows,
                                  biome_id=classes, canopy=canopy, ground_surface=ground,
                                  draw_geography=False, ice_thickness=ice,
                                  satellite=satellite, palette=palette, sea_ice=frozen_sea,
                                  atlas=atlas)
            if hollow is not None:
                image = _tint_hollow_coverage(image, hollow, style)
            # The Satellite look keeps its own sun and takes the shared light's
            # valleys and basins; the Shaded atlas is lit by its own alone.
            if not atlas_look:
                image = _lit(image, source, grid, continuous, land, shown_lakes > 0, shallows,
                             ice=ice, directional=not satellite_look, light=light)
        river_colour = _relief_river_colour(look)
    elif view in _tile_views.VIEWS:
        rgb = _tile_views.paint(source, view, options, {
            "z": z, "land": land, "grid": grid, "sx": sx, "sy": sy, "scale": scale,
            "continuous": continuous, "categorical": categorical,
            "lake": lake, "style": style, "shallows": shallows,
            "bounds": bounds, "halo": halo, "projection": projection,
            "columns": source.columns, "source": source, "sea_tone": sea_tone,
            "floor": z_floor})
        # The natural colour is the ground seen from above: lit by the map's
        # sun too, as the relief is.
        image = _lit(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB"),
                     source, grid, continuous, land, lake, shallows,
                     directional=view in ("natural_colour", "civilization"))
        # The natural colour's rivers in its own water, as its lakes are.
        from .natural_colour import WATER_RGB
        river_colour = ("#{:02x}{:02x}{:02x}".format(*map(int, WATER_RGB))
                        if view == "natural_colour" else "#468fcc")
    else:
        from .dynamic_map_paint import _neutral_geography, _paint_categories, _paint_lakes
        from .dynamic_map_types import _FieldBundle
        colour_elevation = np.where(shown, z, sea_tone) if sea_tone is not None else z
        rgb, shade = _neutral_geography(grid, z, land, style, shallows, colour_elevation=colour_elevation)
        if palette != planet_palette.EARTH:
            rgb[~land] = planet_palette.tint(rgb[~land], palette, "ocean")
        categories = source.biome_spec["categories"]
        selected = set(options["include"] if options["include"] is not None
                       else (row["key"] for row in categories))
        classes = categorical(source.biome_id)
        coverage = None
        if scale >= SMOOTH_CLASSES_FROM:
            classes, coverage = _coastal_biomes(
                source, classes, land, coast > 0, sx, sy, scale, categorical, coverage=True, lake=lake)
        classes = classes_of(classes)
        neutral = rgb
        rgb = _paint_categories(neutral, shade, classes, categories, selected, land, view)
        if coverage is not None:
            at, votes = coverage
            rgb[at] = sum(_paint_categories(neutral[at], shade[at], vote,
                                            categories, selected, land[at], view)
                          for vote in votes) / len(votes)
        rgb = _paint_lakes(rgb, _FieldBundle({"lake": lake,
                           "salt_pan": mask(source.salt_pan)}), options["lakes"], palette=palette)
        image = _lit(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB"),
                     source, grid, continuous, land, lake, shallows)
        river_colour = "#468fcc"
    if palette != planet_palette.EARTH and view in {"biomes", "natural_colour"}:
        from PIL import ImageColor
        river_colour = "#{:02x}{:02x}{:02x}".format(
            *planet_palette.water_ink(ImageColor.getrgb(river_colour), palette))
    paths = []
    # Trace from these same interpolated samples so the ink matches the fill.
    lakes = (shown_lakes if view == "relief" else
             saved_lakes if options["lakes"] else np.full(size, -1.0))
    # Draw Natural Colour's shore on the same contour as the other views.
    # Its shallow water and vegetation can have almost the same luminance.
    coast_ink = "#b3bdb2" if view == "biomes" else "#344d51"
    coast_width = 1.15 if view != "relief" else .7
    if view == "natural_colour":
        from .natural_colour import COAST_INK, COAST_WIDTH
        coast_ink, coast_width = COAST_INK, COAST_WIDTH
    elif view == "relief":
        coast_ink = "#364a39"
        if atlas_look:
            # The Shaded atlas's shore ink, as its sheets draw it.
            from .shaded_atlas import RIM_INK
            coast_ink = "#%02x%02x%02x" % tuple(int(v) for v in RIM_INK)
    for field, level, colour, weight, kind in () if satellite_look else (
            (shore, 0, coast_ink, coast_width, "coastline"),
            (lakes, 0, "#477a88", 0.65, "lakes")):
        field = np.ma.array(field, mask=~valid)
        if field.count() and field.min() < level < field.max():
            for points in _contours(field, level):
                points = points + 0.5 - halo
                paths.append({"d": _path(points), "colour": colour,
                              "width": weight, "kind": kind})
    if view == "relief" and not satellite_look:
        from .map_appearance import coast_ripples
        lines = coast_ripples(shallows)
        if lines:
            paths.extend(_ripples(source, bounds, halo, projection, lines, ripple_ink(style)))
    if options["rivers"]:
        river_paths(paths, source, bounds, projection, river_colour)
    if view in _tile_views.FLOW_VIEWS and projection == 'equirectangular':
        # The winds' or currents' arrows, traced at the tile's own pixels.
        paths.extend(_tile_views.flow_paths(source, view, bounds, TILE_SIZE))
    elif view in _tile_views.FLOW_VIEWS:
        # Projected: the published sheet's streamlines, projected.
        paths.extend(_tile_views.projected_flow_paths(source, view, projection, bounds, TILE_SIZE))
    if options["graticule"]:
        graticule_paths(paths, source, bounds, projection)
    drawn = {"simulation_resolution_unchanged": True}
    if (view == "biomes" or view in _tile_views.CLASS_EDGE_VIEWS) and scale >= SMOOTH_CLASSES_FROM:
        drawn["class_edges"] = ("Smoothed between cell centres for appearance; "
                                "every cell keeps its saved class.")
    if kept_png is None:
        if projection != 'equirectangular':
            from .projection import soften_limb
            rgba = np.array(image.convert("RGBA"))
            rgba[..., 3] = valid.astype(np.uint8) * 255
            soften_limb(rgba, projection, (bounds["width"], bounds["height"]),
                        origin=(bounds["x"] - halo, bounds["y"] - halo))
            image = Image.fromarray(rgba)
        image = image.crop((halo - BLEED, halo - BLEED,
                            halo + TILE_SIZE + BLEED, halo + TILE_SIZE + BLEED))
        # The honesty notes travel in the tile's ink (``drawn``) and in
        # every export's own file; the WebP picture carries none.
        kept_png = encode_tile(image)
    if satellite_look:
        # The browser draws a dark bank line under every path of kind
        # "rivers" (web/map-tiles.js); a river seen from orbit has none.
        for path in paths:
            if path["kind"] == "rivers":
                path["kind"] = "water"
    geography = {"size": TILE_SIZE, "bleed": BLEED, "paths": paths, **drawn}
    if view == "civilization":
        places, routes = _settlement_vectors(source, projection, bounds)
        paths.extend(routes)
        geography["places"] = places
    if paths:
        clip = _limb_clip(projection, bounds)
        if clip:
            geography["limb_clip"] = clip
    return kept_png, geography


def encode_tile(image: Image.Image) -> bytes:
    """A tile picture's bytes as kept and served (TILE_SUFFIX). An opaque
    picture drops its alpha plane."""
    if image.mode == "RGBA" and image.getextrema()[3] == (255, 255):
        image = image.convert("RGB")
    elif image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    output = io.BytesIO()
    if WEBP_QUALITY is None:
        # Lossless, every pixel as drawn (the drawing tests compare pixels).
        image.save(output, format="WEBP", lossless=True, exact=True, quality=20, method=1)
    else:
        image.save(output, format="WEBP", quality=WEBP_QUALITY, method=2)
    return output.getvalue()


def cache_budget(cache_dir: Path) -> int:
    """How many bytes a world's tile cache may hold (CACHE_BYTES)."""
    wanted = CACHE_BYTES
    try:
        wanted = max(wanted, (cache_dir.parent / "world_data.npz").stat().st_size)
    except OSError:
        pass
    wanted = min(wanted, CACHE_CEILING)
    try:
        import shutil
        free = shutil.disk_usage(cache_dir).free
    except OSError:
        return wanted
    # A nearly full disk keeps a small cache rather than none.
    return int(max(min(wanted, free * CACHE_FREE_SHARE), min(CACHE_BYTES, 32 * 1024 * 1024)))


def touch_tile(*paths: Path) -> None:
    """Mark a served tile as used now, for ``_trim``'s least-recently-used
    order. Its modified time is the clock (access times are often not kept);
    a tile used within TOUCH_EVERY_S is left alone."""
    now = time.time()
    for path in paths:
        try:
            if path.stat().st_mtime < now - TOUCH_EVERY_S:
                os.utime(path, (now, now))
        except OSError:
            pass


_LEGACY_TILE = re.compile(r"[0-9a-f]{24}-[a-z0-9_]+-\d+-\d+-\d+-[0-9a-f]{12}\.png$")


def _evict(path: Path) -> None:
    """Delete a kept tile. Windows refuses while another request or a virus
    scanner reads it: it goes at a later trim, and the tile being drawn now
    is not lost for it."""
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        pass


def _trim(cache_dir: Path):
    # Tiles are written side by side: a file another drawing is still
    # writing (its .tmp) or has just replaced may be gone by the time it is
    # measured, which is not an error in this drawing.
    tiles: dict = {}
    for path in cache_dir.glob("*.*"):
        if path.suffix == ".tmp":
            continue
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        if path.suffix == ".png" and _LEGACY_TILE.match(path.name) and stat.st_mtime < time.time() - 60:
            # A tile picture kept as PNG before tiles were WebP: never
            # served again (HD regions, also PNG, are named "hd-...").
            _evict(path)
            continue
        # A tile's picture and ink go together: one without the other is
        # drawn again whole.
        key = path.stem if path.suffix in (TILE_SUFFIX, ".json") else path.name
        row = tiles.setdefault(key, [0, 0, []])
        row[0] = max(row[0], stat.st_mtime)
        row[1] += stat.st_size
        row[2].append(path)
    # Least recently used first: a served tile is touched (``touch_tile``).
    order = sorted(tiles.values(), key=lambda row: row[0])
    total = sum(row[1] for row in order)
    budget = cache_budget(cache_dir)
    recent = time.time() - 60
    for used, size, paths in order:
        if total <= budget:
            break
        # Never evict a tile still being handed to another request.
        if used < recent:
            total -= size
            for path in paths:
                _evict(path)


#: When each cache folder was last trimmed, and the one trim allowed at a time.
_TRIMMED: dict = {}
_TRIMMING = threading.Lock()
TRIM_EVERY_S = 5.0


def _trim_now_and_then(cache_dir: Path):
    """Trim a world's tile cache at most every few seconds, outside ``_LOCK``.

    Listing the folder after every tile, under the lock every request takes,
    made a zoom's twenty tiles queue behind twenty listings (and, on Windows,
    behind the virus scanner's look at each file). The cache may overrun its
    budget by a few seconds' tiles; ``_trim`` already tolerates files that
    vanish or appear while it reads."""
    key = str(cache_dir)
    now = time.monotonic()
    if now - _TRIMMED.get(key, -TRIM_EVERY_S) < TRIM_EVERY_S:
        return
    if not _TRIMMING.acquire(blocking=False):
        return
    try:
        _TRIMMED[key] = now
        _trim(cache_dir)
    finally:
        _TRIMMING.release()


def render_tile(world_dir: str, view: str, level: int, x: int, y: int,
                *, expected_revision: str | None = None, geography=False,
                include=None, rivers=None, lakes=None, graticule=None,
                projection='equirectangular', variant=None, palette=None,
                season=None) -> Path:
    """One tile's picture (or, with ``geography``, its ink) of ``view``.
    ``rivers``, ``lakes`` and ``graticule`` left None take the view's own
    defaults; ``variant`` and ``palette`` are a painted measure's property
    and colour gradient, ``season`` a seasonal view's season.

    In the server a tile is drawn by a worker process that keeps the world
    warm (world/map_tile_pool.py), and here when there is none: the same
    drawing, to the same bytes."""
    asked = dict(include=include, rivers=rivers, lakes=lakes, graticule=graticule,
                 projection=projection, variant=variant, palette=palette, season=season)
    plan = tile_plan(world_dir, view, level, x, y, expected_revision=expected_revision, **asked)
    from . import map_tile_pool
    pool = map_tile_pool.active()
    if pool is not None:
        # Where the author is looking: what is drawn ahead of them.
        pool.observe(plan, asked)
    drawing = hold_tile(plan)
    try:
        with drawing:
            if not plan.drawn():
                if pool is None or not pool.draw(plan):
                    draw_planned(plan)
    finally:
        let_go_tile(plan, drawing)
    if not geography:
        touch_tile(plan.png_path, plan.json_path)
    return plan.json_path if geography else plan.png_path


def render_place(world_dir: str, layers, level: int, x: int, y: int, *, before=None) -> list:
    """The pictures of one tile place in each of ``layers`` (view: the
    revision it must have), as :func:`render_tile` draws them, for an export
    that wants every view of every place. One worker draws them together, so
    the ground is sampled once for all of them, not once a view: about half
    the work of a whole pyramid. ``before`` is
    called when there is something to draw."""
    plans = [tile_plan(world_dir, view, level, x, y, expected_revision=revision)
             for view, revision in layers.items()]
    missing = [plan for plan in plans if not plan.drawn()]
    if missing:
        if before is not None:
            before()
        from . import map_tile_pool
        held = [(plan, hold_tile(plan)) for plan in missing]
        taken = []
        try:
            # Always in the order of ``layers``, so two exports cannot each
            # hold what the other waits for.
            for plan, drawing in held:
                drawing.acquire()
                taken.append((plan, drawing))
            missing = [plan for plan in missing if not plan.drawn()]
            pool = map_tile_pool.active()
            if missing and (pool is None or not pool.draw(*missing)):
                for plan in missing:
                    draw_planned(plan)
        finally:
            for _plan, drawing in taken:
                drawing.release()
            for plan, drawing in held:
                let_go_tile(plan, drawing)
    for plan in plans:
        touch_tile(plan.png_path, plan.json_path)
    return [plan.png_path for plan in plans]


class TilePlan(SimpleNamespace):
    """Where a tile of a view is kept and what it is drawn from: all that
    ``_draw_into`` reads, so a worker process can draw it as well."""

    def drawn(self) -> bool:
        return self.png_path.exists() and self.json_path.exists()


def tile_plan(world_dir: str, view: str, level: int, x: int, y: int,
              *, expected_revision: str | None = None, include=None, rivers=None,
              lakes=None, graticule=None, projection='equirectangular',
              variant=None, palette=None, season=None) -> TilePlan:
    """The tile ``render_tile`` is asked for, checked, at the view's revision
    now (:class:`StaleTileRevision` when that is not ``expected_revision``)."""
    if view not in VIEWS:
        raise ValueError(f"interactive tiles support {', '.join(sorted(VIEWS))}")
    sheet_stamp = None
    offsets = (1, 0)
    if view == "flat_relief":
        from .flat_library import is_flat_world
        from .flat_relief_tiles import level_offsets
        from .ui_text import Text
        if not is_flat_world(world_dir):
            raise ValueError(Text("This world is not a flat world"))
        if projection != "equirectangular":
            raise ValueError(Text("Flat sheet (no projection)"))
        sheet_stamp = revision(world_dir, view)
        offsets = level_offsets(world_dir)
    bounds = tile_bounds(level, x, y, offsets)
    from .presentation import PROJECTIONS, normalise_projection
    if projection not in PROJECTIONS and normalise_projection(projection) != projection:
        # A turned icosahedron names its turn in its id (world/icosahedral.py).
        raise ValueError('unknown map projection')
    if include is not None and not isinstance(include, (tuple, list)):
        raise ValueError("unknown map classes")
    if view in _tile_views.VIEWS:
        # The spec its choices are checked against is kept by the view's
        # revision (map_tile_views.tile_spec).
        options = _tile_views.options(world_dir, view, include=include, rivers=rivers,
                                      lakes=lakes, graticule=graticule, variant=variant,
                                      palette=palette, season=season,
                                      stamp=(revision(world_dir, view)
                                             if view in _tile_views.PAINTED_VIEWS else None))
    else:
        from .biomes import BIOME_INDEX
        if include is not None and set(include) - BIOME_INDEX.keys():
            raise ValueError("unknown biome classes")
        options = {"include": sorted(set(include)) if include is not None else None,
                   "rivers": rivers is not False, "lakes": lakes is not False,
                   "graticule": bool(graticule)}
    if view == "relief":
        # The relief has no class filters; its rivers follow the world's
        # presentation, as its whole-sheet drawing does.
        from .presentation import load_presentation
        options = {"include": None, "rivers": load_presentation(world_dir)["rivers"],
                   "lakes": True, "graticule": False}
    options['projection'] = projection
    with _LOCK:
        stamp = revision(world_dir, view)
        if sheet_stamp is not None and sheet_stamp != stamp:
            raise TileChangedWhileDrawing("The world changed while the tile was drawing.")
        if expected_revision and expected_revision != stamp:
            raise StaleTileRevision(stamp)
        cache_dir = Path(world_dir) / ".map-tiles"
        if cache_dir.is_symlink():
            raise OSError("The tile cache must be inside the saved world.")
        cache_dir.mkdir(exist_ok=True)
        choice = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()[:12]
        name = f"{stamp}-{view}-{level}-{x}-{y}-{choice}"
        # ``png_path`` is the tile's picture, kept as TILE_SUFFIX (WebP).
        png_path, json_path = cache_dir / f"{name}{TILE_SUFFIX}", cache_dir / f"{name}.json"
        if png_path.is_symlink() or json_path.is_symlink():
            raise OSError('The tile cache must be inside the saved world.')
    return TilePlan(world_dir=world_dir, view=view, level=level, x=x, y=y, stamp=stamp,
                    bounds=bounds, offsets=offsets, options=options, cache_dir=cache_dir,
                    png_path=png_path, json_path=json_path)


def hold_tile(plan: TilePlan) -> threading.Lock:
    """The lock one drawing of ``plan``'s tile holds. Its picture and its ink
    are asked for at once, and the second request waits for the first's
    files; so does a request for a tile being drawn ahead of the author."""
    with _LOCK:
        return _DRAWING.setdefault(str(plan.png_path), threading.Lock())


def let_go_tile(plan: TilePlan, drawing: threading.Lock) -> None:
    with _LOCK:
        if _DRAWING.get(str(plan.png_path)) is drawing and not drawing.locked():
            del _DRAWING[str(plan.png_path)]


def draw_planned(plan: TilePlan) -> None:
    """Draw ``plan``'s tile into its files, in this process."""
    _draw_into(plan.world_dir, plan.stamp, plan.view, plan.bounds, plan.options,
               plan.cache_dir, plan.png_path, plan.json_path)


def warm_source(world_dir: str, levels=()) -> None:
    """Load ``world_dir``'s tile source now, as the first tile would, so the
    first tile finds it (an open or a finished build; world/map_tile_pool.py
    in each worker, here when tiles are drawn in this process); and its
    rivers chosen for each of ``levels``, which the first tile of a level
    chose (0.1 to 0.2 s each on a Full world)."""
    from .flat_library import is_flat_world
    if is_flat_world(world_dir):
        with _LOCK:
            _sheet_source(world_dir, revision(world_dir, "flat_relief"))
        return
    with _LOCK:
        source = _source(world_dir, revision(world_dir), True)
    for level in levels:
        _runs_at(source, TILE_SIZE * 2 ** (int(level) + 1))


def _relief_window(source, bounds, options):
    """Fingerprint the cells reaching a tile *before* resampling any pixels.

    Compare the finished fields, not the brush bounds. A river can change
    sea-floor canyons, for instance, and a changed summit can shade its
    neighbours. Other projections, measured and authored coasts and looks
    with separate samplers use the later, sampled-pixel check in _draw.
    """
    from .map_appearance import coast_ripples
    from .presentation import load_presentation
    from .publication_reuse import fingerprint
    from .render_cache import app_revision

    if (options['projection'] != 'equirectangular' or source.walls is not None
            or source.earth_coast is not None or source.observed_lake_bits is not None
            or source.drawn_shapes):
        return None
    look = load_presentation(source.world_dir)
    if look['map_style'] in ('satellite', 'shaded_atlas'):
        return None
    scale = bounds['width'] / source.columns
    lines = coast_ripples(look['shallows'])
    # Include the ripple overdraw, the bicubic downsampling support (two
    # output pixels) and eight cells for warped class, sign and floor reads.
    pad = TILE_HALO + (ripple_reach(lines) if lines else 0) + 2
    def extent(axis):
        start = bounds[axis]
        return (math.floor((start - pad) / scale) - 8,
                math.ceil((start + TILE_SIZE + pad) / scale) + 8)

    left, right = extent('x')
    top, bottom = extent('y')
    # At distant zooms hashing many native cells costs more than sampling.
    if (right - left) * (bottom - top) > TILE_SIZE ** 2:
        return None
    rows = slice(max(0, top), min(bottom, source.rows))
    columns = np.arange(left, right) % source.columns

    def window(field):
        return None if field is None else np.take(field[rows], columns, axis=1)

    floor = source.sea_detail
    canyons = []
    for canyon in floor.canyons:
        x0, y0, x1, y1 = canyon['box']
        if y1 >= top and y0 <= bottom and any(
                x1 + shift >= left and x0 + shift <= right
                for shift in (-source.columns, 0, source.columns)):
            canyons.append((canyon['points'], canyon['width'], canyon['box']))
    fields = (source.land_side, source.sea_side, source.coast_sign, source.shelf_reach,
              source.saved_lake_sign, source.lake_sign, source.lake, source.below_datum_sign,
              source.salt_pan, source.displayed.salt_pan, source.fan, source.ground_surface,
              source.ice_thickness, source.frozen_sea, source.biome_id, source.canopy,
              source.light['ambient'], source.light['valley'], *source.land_envelope,
              floor.low, floor.high, floor.fall_x, floor.fall_y, floor.ridge, floor.igneous)
    return fingerprint(('native-v1', VERSION, app_revision(), PIL_VERSION, np.__version__,
                        bounds, options, source.columns, source.rows, source.radius_km,
                        replace(source.cfg, out_dir=''), look['map_style'], look['shallows'],
                        look.get('planet_palette'), canyons, [window(f) for f in fields]))


def _kept_relief(receipt, png_path, key, source, bounds, options):
    """Keep the land and coast together. Rivers cross windows, so always
    read the new courses, even over entirely unchanged ground."""
    try:
        if receipt.is_symlink() or receipt.stat().st_size > 1024:
            return None
        saved = json.loads(receipt.read_bytes())
        # A forced redraw of this same revision (for example to repair
        # missing ink) still visits the bounded, cross-layer ground cache.
        if saved.get('revision') == png_path.name.partition('-')[0]:
            return None
        if saved.get('window') != key or not saved.get('footprint'):
            return None
        body = _verified_raster(saved, png_path, saved['footprint'])
        if body is None:
            return None
        name = png_path.name.split('-', 1)[1]
        ink = png_path.with_name(saved['revision'] + '-' + name).with_suffix('.json')
        if ink.is_symlink() or ink.stat().st_size > 4 * 1024**2:
            return None
        data = ink.read_bytes()
        if hashlib.sha256(data).hexdigest() != saved.get('geography'):
            return None
        geography = json.loads(data)
        paths = [p for p in geography['paths'] if p['kind'] != 'rivers']
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None
    if options['rivers']:
        from .presentation import load_presentation
        look = load_presentation(source.world_dir)
        river_paths(paths, source, bounds, options['projection'], _relief_river_colour(look))
    geography['paths'] = paths
    return body, geography, saved['footprint']


def _read_relief_raster(receipt, png_path, key):
    """Read the previous revision's picture only after verifying its bytes."""
    try:
        if receipt.is_symlink() or receipt.stat().st_size > 1024:
            return None
        saved = json.loads(receipt.read_bytes())
        return _verified_raster(saved, png_path, key)
    except (OSError, ValueError, AttributeError):
        return None


def _verified_raster(saved, png_path, key):
    try:
        stamp = saved.get("revision")
        if (saved.get("footprint") != key or not isinstance(stamp, str)
                or len(stamp) != 24 or any(char not in "0123456789abcdef" for char in stamp)):
            return None
        old = png_path.with_name(stamp + "-" + png_path.name.split("-", 1)[1])
        if old.is_symlink() or old.stat().st_size > 2 * 1024**2:
            return None
        body = old.read_bytes()
        if hashlib.sha256(body).hexdigest() == saved.get("sha256"):
            return body
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _publish_tile_file(cache_dir, path, body):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            output.write(body)
        replace_file(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _draw_into(world_dir, stamp, view, bounds, options, cache_dir, png_path, json_path):
    receipt = cache_dir / (png_path.name.split("-", 1)[1] + ".footprint")
    footprint = window = None

    def reuse_raster(key):
        nonlocal footprint
        footprint = key
        return _read_relief_raster(receipt, png_path, key)

    # Tiles are drawn side by side, as many as RENDER_WORKERS; loading the
    # world's fields stays one at a time.
    with _WORKERS:
        flat = view == "flat_relief"
        with _LOCK:
            # Painted globe views share a source. The sheet has its own fields.
            source_stamp = revision(world_dir, "flat_relief" if flat else None)
            if view in {"flat_relief", "relief"} and source_stamp != stamp:
                raise TileChangedWhileDrawing("The world changed while the tile was drawing.")
            source = (_sheet_source(world_dir, stamp) if flat
                      else _source(world_dir, source_stamp, options["rivers"]))
            if view in _tile_views.VIEWS:
                _tile_views.native(source, view, options["variant"], stamp=stamp,
                                   season=options.get("season", ""))
        # Reuse working planes on Windows, where faulting them in can take
        # a third of a tile's draw time. Other platforms install no cache.
        from .allocator import allocation_scope
        with allocation_scope():
            if flat:
                from .flat_relief_tiles import draw
                png, vectors = draw(source, bounds)
            elif view == "relief":
                window = _relief_window(source, bounds, options)
                kept = window and _kept_relief(receipt, png_path, window, source, bounds, options)
                if kept is None:
                    png, vectors = _draw(source, view, bounds, options, reuse_raster=reuse_raster)
                else:
                    png, vectors, footprint = kept
            else:
                png, vectors = _draw(source, view, bounds, options)
    if revision(world_dir, view) != stamp:
        # A same-revision retry must re-read a source assembled during the
        # change. Leave a newer cached source alone if another draw made it.
        with _LOCK:
            key = (os.path.realpath(world_dir), source_stamp)
            if _SOURCES.get(key) is source:
                del _SOURCES[key]
        raise TileChangedWhileDrawing("The world changed while the tile was drawing.")
    _publish_tile_file(cache_dir, png_path, png)
    ink = json.dumps(vectors).encode()
    _publish_tile_file(cache_dir, json_path, ink)
    if footprint is not None:
        row = {"revision": stamp, "footprint": footprint, "sha256": hashlib.sha256(png).hexdigest(),
               "window": window, "geography": hashlib.sha256(ink).hexdigest()}
        try:
            _publish_tile_file(cache_dir, receipt, json.dumps(row).encode())
        except OSError:
            pass
    _trim_now_and_then(cache_dir)
