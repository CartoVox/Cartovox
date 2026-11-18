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
    {"label": "Snow and ice", "colour": "#edf2ef"},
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


def native_rgb(data, season="annual", *, radius_km, spec=None):
    """Unshaded native-grid RGB; source arrays are never changed."""
    spec = spec or source_spec(data)
    if season != "annual" and season not in spec["seasons"]:
        raise ValueError("Season is unavailable; choose annual or a saved temperature season")
    usable = set(REQUIRED_FIELDS) | set(spec["optional_source_fields"])
    elevation = np.asarray(data["elevation"], dtype=float)
    land = np.asarray(data["land"], dtype=bool)
    biomes = np.asarray(data["biome_id"], dtype=int)
    rgb = BIOME_COLORS[np.maximum(biomes, 0)].astype(float)
    canopy = np.asarray(data["canopy"], dtype=float) if "canopy" in usable else np.zeros(land.shape)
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
    depth = np.clip(-elevation / 1800., 0., 1.)[..., None]
    water = np.array((32., 100., 118.)) * (1. - depth) + np.array((12., 35., 64.)) * depth
    rgb[~land] = water[~land]
    lake = np.asarray(data["lake"], bool) if "lake" in usable else np.zeros(land.shape, bool)
    river = np.asarray(data["is_river"], bool) & land if "is_river" in usable else np.zeros(land.shape, bool)
    rgb[lake | river] = (35., 88., 101.)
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
    sea_ice = np.zeros(land.shape)
    if temperature is not None:
        # Saline sea and fresh lakes freeze at different temperatures. This
        # is explicitly a thermal appearance proxy, not solved seasonal ice.
        sea_ice[~land] = np.clip((-1.8 - temperature[~land]) / 5., 0., 1.)
        sea_ice[lake] = np.clip(-temperature[lake] / 5., 0., 1.)
    elif "ice_fraction" in usable:
        sea_ice[~land] = np.asarray(data["ice_fraction"])[~land]
    rgb = rgb * (1. - sea_ice[..., None]) + np.array((220., 236., 238.)) * sea_ice[..., None]
    from .snow_reflection import saved_reflection, reflection_fraction, VERSION_FIELD
    if VERSION_FIELD in usable:
        snow = saved_reflection(data, land.shape)
        cover = snow.mean(axis=0) if season == "annual" else snow[SEASONS.index(season)]
    elif "snowpack_mm" in usable:
        cover = reflection_fraction(data["snowpack_mm"])
    else:
        cover = np.zeros(land.shape)
    cover = np.maximum(cover, biomes == BIOME_INDEX["ice_cap"]) * land * ~lake
    rgb = rgb * (1. - cover[..., None]) + np.array((237., 242., 239.)) * cover[..., None]
    return np.clip(rgb, 0., 255.)


def paint(rgb, elevation, land, *, radius_km, grid=None):
    """Subtle terrain light without cartographic coast lines or labels."""
    from .render import hillshade
    from .sphere import Grid
    if grid is None:
        grid = Grid(land.shape[1], land.shape[0], radius_km)
    shade = .78 + .30 * hillshade(grid, elevation, vert_exag=3.)
    return np.clip(rgb * np.where(land, shade, 1.)[..., None], 0., 255.).astype(np.uint8)


def png_from_fields(fields, *, radius_km):
    output = BytesIO()
    rgb = paint(fields["natural_colour_rgb"], fields["elevation"], fields["land"], radius_km=radius_km)
    Image.fromarray(rgb, "RGB").save(output, format="PNG", compress_level=4)
    return output.getvalue()


def render_native_png(world_dir, season="annual"):
    """Unframed, equirectangular RGB PNG at the saved terrain dimensions."""
    from .species_ranges import saved_radius_km
    radius_km = saved_radius_km(world_dir)
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        return png_from_fields({"natural_colour_rgb": native_rgb(data, season, radius_km=radius_km),
                                "elevation": np.asarray(data["elevation"], float),
                                "land": np.asarray(data["land"], bool)}, radius_km=radius_km)
