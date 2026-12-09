"""A natural-colour illustration of saved terrain, never a new simulation.

Vegetation colours interpret saved biomes and canopy. Seasonal dormancy and
thermal sea ice are presentation proxies; saved snow reflection is a proxy,
not measured albedo. Missing seasonal evidence never becomes a fabricated
season. The native PNG is also suitable for the Terrain kit export.
"""
from __future__ import annotations

from io import BytesIO
from functools import lru_cache
import os
import zipfile

import numpy as np
from . import planet_palette
from PIL import Image

from .biomes import BIOME_COLORS, BIOME_INDEX
from .seasonal_temperature import SEASONS, season_temperature_grid

REQUIRED_FIELDS = ("elevation", "land", "biome_id")
OPTIONAL_FIELDS = (
    "canopy", "temp_annual", "ice_fraction", "lake", "is_river",
    "snowpack_mm", "snow_reflection_model_version",
    "snow_reflection_annual_fraction",
    *(f"snow_reflection_{season}_fraction" for season in SEASONS),
    *(f"season_{season}_temperature" for season in SEASONS),
)
READING_NOTE = (
    "An illustrative natural-colour view of saved terrain and vegetation, "
    "not satellite observations. Seasonal dormancy and freezing-water colours "
    "are temperature proxies; snow reflection is not measured albedo. "
    "Midwinter and midsummer name the northern orbital seasons. "
    "Finer drawings add no simulated terrain or climate detail."
)
COLOUR_KEY = (
    {"label": "Dense vegetation", "colour": "#1e4627"},
    {"label": "Dormant vegetation", "colour": "#837753"},
    {"label": "Exposed rock", "colour": "#8d877b"},
    {"label": "Snow and ice", "colour": "#d5e1e5"},
    {"label": "Open water", "colour": "#0c2340"},
)


def _files(data):
    return set(data.files if hasattr(data, "files") else data)


def _grid(data, name, shape=None):
    value = np.asarray(data[name])
    if (value.ndim != 2 or not value.size or value.dtype.kind not in "biuf"
            or not np.isfinite(value).all()
            or (shape is not None and value.shape != shape)):
        raise ValueError(f"Saved {name} must be a finite real grid matching the terrain")
    return value


def source_spec(data):
    """Validated evidence and available seasons, with honest legacy fallbacks."""
    names = _files(data)
    elevation = _grid(data, "elevation")
    shape = elevation.shape
    land = _grid(data, "land", shape)
    biomes = _grid(data, "biome_id", shape)
    invalid = (biomes < 0) | (biomes >= len(BIOME_COLORS))
    if "flat_inside" in names and invalid.any():
        void = ~np.asarray(_grid(data, "flat_inside", shape), dtype=bool) & ~land.astype(bool)
        invalid &= ~(void & (biomes == -1))
    if biomes.dtype.kind not in "iu" or invalid.any():
        raise ValueError("Saved biome_id contains unsupported biome classes")
    usable = set(REQUIRED_FIELDS)
    notes = []
    for name in ("canopy", "temp_annual", "ice_fraction", "lake", "is_river", "snowpack_mm"):
        if name not in names:
            continue
        try:
            value = _grid(data, name, shape)
            if name in {"canopy", "ice_fraction"} and ((value < 0).any() or (value > 1).any()):
                raise ValueError("fraction outside 0 to 1")
            if name == "snowpack_mm" and (value < 0).any():
                raise ValueError("negative snow storage")
            usable.add(name)
        except ValueError:
            notes.append(f"Invalid {name} is omitted.")
    if "canopy" not in usable:
        notes.append("Canopy is unavailable; vegetation uses saved biome colours only.")
    seasons = []
    if "temp_annual" in usable:
        for season in SEASONS:
            name = f"season_{season}_temperature"
            if name not in names:
                continue
            try:
                _grid(data, name)
                seasons.append(season)
                usable.add(name)
            except (ValueError, IndexError):
                notes.append(f"Invalid {season} temperature is omitted.")
    if not seasons:
        notes.append("Seasonal temperatures are unavailable; only the annual view is offered.")
    if "ice_fraction" not in usable:
        notes.append("Annual sea-ice evidence is unavailable; annual ocean colours show open water.")
    from .snow_reflection import saved_reflection, FIELDS, ANNUAL_FIELD, VERSION_FIELD
    try:
        snow = saved_reflection(data, shape)
        if snow is not None:
            usable.update(names & {*FIELDS, ANNUAL_FIELD, VERSION_FIELD})
            usable.discard("snowpack_mm")
            snow_basis = ("saved annual snow reflection proxy, held fixed across seasons" if ANNUAL_FIELD in names
                          else "saved season-mean snow reflection proxy (annual view averages four samples)")
        else:
            snow_basis = ("legacy year-end snow storage, held fixed across seasons"
                          if "snowpack_mm" in usable else "permanent ice biomes only")
    except ValueError:
        snow_basis = ("legacy year-end snow storage, held fixed across seasons"
                      if "snowpack_mm" in usable else "permanent ice biomes only")
        notes.append("Invalid saved snow reflection is omitted.")
    notes.append("Snow: " + snow_basis + ".")
    return {"seasons": seasons, "optional_source_fields": sorted(usable - set(REQUIRED_FIELDS)),
            "reading_note": READING_NOTE + " " + " ".join(notes),
            "recipe": {"reading_version": 1, "snow_reflection": snow_basis,
                       "vegetation": "saved biomes and canopy; temperature dormancy proxy",
                       "sea_ice": "annual saved ice fraction; seasonal freezing-temperature proxy"}}


def saved_source_issue(world_dir):
    """Small cached validation result for catalogue availability and API errors."""
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    return _saved_source_issue(path, stat_stamp(path))


@lru_cache(maxsize=16)
def _saved_source_issue(path, stamp):
    del stamp
    try:
        with np.load(path, allow_pickle=False) as data:
            source_spec(data)
    except (OSError, EOFError, KeyError, ValueError, TypeError, zipfile.BadZipFile) as error:
        return "Natural-colour source unavailable: " + str(error)
    return None


#: The open sea, shallow and at DEEP_WATER_M and below; lakes and rivers;
#: sea ice (``native_rgb``, and the World map's tiles and sharpened windows,
#: which colour the open water over the floor they draw).
SHALLOW_WATER_RGB = (32.0, 100.0, 118.0)
DEEP_WATER_RGB = (12.0, 35.0, 64.0)
DEEP_WATER_M = 1800.0
WATER_RGB = (35.0, 88.0, 101.0)
COAST_INK = "#799a89"
COAST_WIDTH = 1.25
ICE_RGB = (220.0, 236.0, 238.0)


def open_water(elevation):
    """The open sea's colour over a floor at ``elevation`` (RGB, float)."""
    depth = np.clip(-np.asarray(elevation, dtype=float) / DEEP_WATER_M, 0.0, 1.0)[..., None]
    return np.asarray(SHALLOW_WATER_RGB) * (1.0 - depth) + np.asarray(DEEP_WATER_RGB) * depth


def native_rgb(data, season="annual", *, radius_km, spec=None, sea_ice=True,
               palette=planet_palette.EARTH, world_dir=None, origin=(0, 0)):
    """Unshaded native-grid RGB; source arrays are never changed. ``sea_ice``
    False leaves the sea open water (the Library card: a world read at a
    glance, where a frozen ocean drawn white read as a broken picture)."""
    sea_ice_wanted = bool(sea_ice)
    spec = spec or source_spec(data)
    if season != "annual" and season not in spec["seasons"]:
        raise ValueError("Season is unavailable; choose annual or a saved temperature season")
    usable = set(REQUIRED_FIELDS) | set(spec["optional_source_fields"])
    elevation = np.asarray(data["elevation"], dtype=float)
    land = np.asarray(data["land"], dtype=bool)
    biomes = np.asarray(data["biome_id"], dtype=int)
    canopy = np.asarray(data["canopy"], dtype=float) if "canopy" in usable else np.zeros(land.shape)
    stage = None
    dead_water = False
    if world_dir:
        # A ruined or recovering home remaps the picture. No sidecar, or a
        # recovered epoch, hands back these same arrays.
        from .home_fate import load, shown
        if load(world_dir):
            biomes, canopy, stage, dead_water = shown(
                world_dir, biomes, canopy, land, elevation, origin=origin,
                temp=data["temp_warmest"] if "temp_warmest" in data else None,
                precip=data["precip_annual"] if "precip_annual" in data else None)
    rgb = BIOME_COLORS[np.maximum(biomes, 0)].astype(float)
    # A consistent brown/green continuum retains each biome's dry character.
    forest = (0.40 * canopy * land)[..., None]
    rgb = rgb * (1.0 - forest) + np.array((30., 70., 39.)) * forest
    if season != "annual":
        temperature = season_temperature_grid(data, season)
        dormancy = np.clip((10.0 - temperature) / 22.0, 0.0, 1.0)
        vegetated = ~np.isin(biomes, [BIOME_INDEX[key] for key in (
            "ice_cap", "polar_desert", "alpine", "cold_desert", "hot_desert", "sand_dunes", "salt_pan",
            "built_ground")])
        dormant = (dormancy * vegetated * land * .58)[..., None]
        rgb = rgb * (1.0 - dormant) + np.array((131., 119., 83.)) * dormant
    else:
        temperature = None
    # Exposed rock is confined to elevated, sparsely vegetated saved land.
    rock = (np.clip((elevation - 1800.) / 3200., 0., 1.) * (1. - canopy) * land * .65)[..., None]
    rgb = rgb * (1. - rock) + np.array((141., 135., 123.)) * rock
    if stage is not None:
        from .home_fate import paint_stage
        paint_stage(rgb, stage)
    water = open_water(elevation)
    rgb[~land] = water[~land]
    lake = np.asarray(data["lake"], bool) if "lake" in usable else np.zeros(land.shape, bool)
    river = np.asarray(data["is_river"], bool) & land if "is_river" in usable else np.zeros(land.shape, bool)
    rgb[lake | river] = WATER_RGB
    # The actual saved river cells receive a restrained green bank tint;
    # neither river paths nor unseen drainage geometry are invented.
    if river.any():
        from .sphere import Grid
        from .planar_grid import current_sheet, sheet_grid
        sheet = current_sheet()
        grid = sheet_grid(sheet, *land.shape) if sheet else Grid(land.shape[1], land.shape[0], radius_km)
        banks = grid.roll_x(river, 1) | grid.roll_x(river, -1)
        banks |= grid.roll_y(river, 1) | grid.roll_y(river, -1)
        banks &= land & ~lake & ~river
        rgb[banks] = rgb[banks] * .88 + np.array((54., 111., 61.)) * .12
    planet_palette.paint_ground(rgb, palette, elevation, land, biome_id=biomes, water=lake | river)
    if dead_water:
        from .home_fate import paint_dead_water
        paint_dead_water(rgb, land, lake, river)
    sea_ice = np.zeros(land.shape)
    if not sea_ice_wanted:
        pass
    elif temperature is not None:
        # Saline sea and fresh lakes freeze at different temperatures. This
        # is explicitly a thermal appearance proxy, not solved seasonal ice.
        sea_ice[~land] = np.clip((-1.8 - temperature[~land]) / 5., 0., 1.)
        sea_ice[lake] = np.clip(-temperature[lake] / 5., 0., 1.)
    elif "ice_fraction" in usable:
        sea_ice[~land] = np.asarray(data["ice_fraction"])[~land]
    sea_ice = pack_ice(sea_ice)
    rgb = rgb * (1. - sea_ice[..., None]) + np.array(ICE_RGB) * sea_ice[..., None]
    from .snow_reflection import saved_reflection, reflection_fraction, VERSION_FIELD
    if VERSION_FIELD in usable:
        snow = saved_reflection(data, land.shape)
        cover = snow.mean(axis=0) if season == "annual" else snow[SEASONS.index(season)]
    elif "snowpack_mm" in usable:
        cover = reflection_fraction(data["snowpack_mm"])
    else:
        cover = np.zeros(land.shape)
    # The biome supplies a perennial snow floor. Saved fractional cover
    # still distinguishes a thawing edge from the interior of the ice cap.
    cap = biomes == BIOME_INDEX["ice_cap"]
    cover = np.where(cap, .62 + .38 * cover, cover) * land * ~lake
    rgb = rgb * (1. - cover[..., None]) + np.array((213., 225., 229.)) * cover[..., None]
    return np.clip(rgb, 0., 255.)


#: Sea ice drawn as pack ice from this share of a cell frozen; below it
#: the open water keeps a faint tint of the ice that drifts there.
PACK_ICE_SHARE = 0.5
MARGINAL_ICE_TINT = 0.3
#: How far the share the pack starts at wanders either side of it.
PACK_EDGE_WANDER = 0.3
PACK_EDGE_CELLS = 6.0


def pack_ice(share):
    """How white the sea ice is drawn, from its frozen ``share`` (0 to 1).

    Blended by the share as it was, the ice faded out over the many cells
    where it thins, and the poles were a white haze with no edge. A chart
    draws the pack's edge: solid ice where half a cell or more is frozen,
    and only a faint tint of the drifting ice beyond it. The saved ice is
    unchanged."""
    share = np.clip(np.asarray(share, dtype=float), 0.0, 1.0)
    if share.ndim != 2 or not share.any():
        return share
    # The pack's edge wanders as a real one does: the share it starts at
    # is moved by a few cells' worth of seeded noise laid on the grid.
    from .coastline import _fractal_noise
    rows, columns = share.shape
    gx, gy = np.meshgrid(np.arange(columns, dtype=float), np.arange(rows, dtype=float))
    # Read on a lattice PACK_EDGE_CELLS cells a step, so the edge wanders in
    # bays and tongues, not cell by cell.
    edge = PACK_ICE_SHARE + PACK_EDGE_WANDER * _fractal_noise(
        gx / PACK_EDGE_CELLS, gy / PACK_EDGE_CELLS, columns / PACK_EDGE_CELLS, 6.0, 0x1CE)
    return np.where(share >= edge, 1.0, MARGINAL_ICE_TINT * np.clip(share / edge, 0.0, 1.0))


def paint(rgb, elevation, land, *, radius_km, grid=None):
    """The map's one light (world/relief_light.py) on the land, without
    cartographic coast lines or labels."""
    from . import relief_light
    from .sphere import Grid
    if grid is None:
        grid = Grid(land.shape[1], land.shape[0], radius_km)
    land = np.asarray(land, dtype=bool)
    ground = np.maximum(np.asarray(elevation, dtype=np.float32), 0.0)
    slopes = getattr(grid, "terrain_slopes", None)
    wrap = not hasattr(grid, "cell_km")
    if slopes is None:
        east, south = relief_light.slopes(ground, grid.dlon_km, grid.dlat_km, wrap=wrap)
    else:
        east, south = slopes
    terms = relief_light.cell_terms(ground, land, grid.dlon_km, grid.dlat_km, wrap=wrap)
    value = relief_light.relief(relief_light.hillshade(east, south),
                                terms["ambient"], terms["valley"])
    lit = relief_light.apply(np.array(rgb, dtype=np.float32), value, land, sea=0.0)
    return np.clip(lit, 0., 255.).astype(np.uint8)


def png_from_fields(fields, *, radius_km):
    output = BytesIO()
    rgb = paint(fields["natural_colour_rgb"], fields["elevation"], fields["land"], radius_km=radius_km)
    Image.fromarray(rgb, "RGB").save(output, format="PNG", compress_level=4)
    return output.getvalue()


def render_native_png(world_dir, season="annual"):
    """Unframed, equirectangular RGB PNG at the saved terrain dimensions."""
    from .species_ranges import saved_radius_km
    from .presentation import load_presentation
    palette = load_presentation(world_dir).get("planet_palette", planet_palette.EARTH)
    radius_km = saved_radius_km(world_dir)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        return png_from_fields({"natural_colour_rgb": native_rgb(data, season, radius_km=radius_km,
                                                                 palette=palette, world_dir=world_dir),
                                "elevation": np.asarray(data["elevation"], float),
                                "land": np.asarray(data["land"], bool)}, radius_km=radius_km)
