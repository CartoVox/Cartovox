"""The Satellite map look: the saved world as it would photograph from orbit.

A presentation of saved fields, like every other map look; nothing here is
simulated and no saved field changes. The ground takes photographic tones
from the saved biomes, canopy, snow, ice and sea ice (the same evidence the
Natural colour view reads), lit softly from the northwest. The sea takes its
colour from the saved bathymetry and sea warmth: deep ocean blue, turquoise
over warm shallows, a teal shelf. Lakes and rivers are water colour with no
outline, and the coast is wherever the drawn ground crosses the datum, so it
follows the land at every zoom.

What is a photograph and what is a choice:

* The colours are a hand-picked photographic palette per biome, not a
  radiative-transfer model of leaves and soil.
* Rocky desert is told from a dune sea by how rough the saved ground is
  (hamada against erg); where the ground is described, its sand colours it.
* Snow is the saved snow reflection proxy averaged over the year, so the
  Satellite look is an annual composite, as orbital mosaics are.
* Sea ice is the saved annual ice fraction; turquoise shallows need warm
  water, from the saved annual temperature.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np
from PIL import Image

#: Bump when the native inputs below are derived differently.
INPUTS_VERSION = 1

#: Photographic tones per biome id (world/biomes.py BIOMES order), sRGB.
#: Water classes are never drawn from this table: the sea, lakes and salt
#: pans take their own colours.
BIOME_TONES = np.array([
    (12, 34, 70),      # ocean
    (24, 70, 104),     # shelf
    (40, 120, 132),    # reef
    (30, 60, 74),      # lake
    (204, 178, 134),   # salt pan cells: dry playa; the displayed salt pans are white
    (238, 242, 245),   # ice cap
    (196, 198, 196),   # polar desert
    (108, 104, 84),    # tundra
    (122, 114, 104),   # alpine
    (40, 54, 38),      # boreal forest
    (138, 128, 96),    # cold steppe
    (168, 150, 120),   # cold desert
    (56, 74, 40),      # temperate broadleaf forest
    (40, 60, 38),      # temperate rainforest
    (124, 122, 76),    # temperate grassland
    (106, 104, 68),    # mediterranean woodland
    (204, 170, 120),   # subtropical desert
    (168, 146, 102),   # semi-arid scrub
    (136, 124, 76),    # tropical savanna
    (66, 82, 42),      # monsoon forest
    (36, 58, 28),      # tropical rainforest
    (76, 88, 58),      # marsh
    (44, 66, 42),      # mangrove
    (46, 62, 40),      # swamp forest
    (92, 84, 66),      # bog and fen
    (96, 104, 82),     # salt marsh
    (216, 182, 128),   # sand dune desert
    (108, 112, 66),    # tall-grass prairie
    (150, 136, 92),    # short-grass prairie
    (86, 100, 62),     # flooded grassland
    (116, 116, 80),    # montane grassland
    (150, 146, 140),   # built ground
], dtype=np.float32)

FOREST = np.array((30, 46, 28), dtype=np.float32)
ROCK = np.array((120, 112, 102), dtype=np.float32)
SNOW = np.array((236, 240, 243), dtype=np.float32)
ICE_SHEET = np.array((226, 234, 240), dtype=np.float32)
#: A rough desert (hamada, reg) is darker and redder than a dune sea (erg).
ROCKY_DESERT = np.array((158, 116, 78), dtype=np.float32)
SEA_ICE = np.array((222, 230, 235), dtype=np.float32)
LAKE = np.array((28, 58, 72), dtype=np.float32)
SALT_PAN = np.array((228, 224, 214), dtype=np.float32)
WETLAND = np.array((60, 78, 56), dtype=np.float32)
RIVER = (34, 66, 82, 225)
#: Sea colour by depth (m below the datum): deep ocean to the shelf, and the
#: shallows split by warmth -- turquoise over warm sand, teal-grey when cold.
DEEP_SEA = ((-11000.0, (5, 16, 40)), (-5000.0, (8, 26, 60)),
            (-3000.0, (10, 34, 74)), (-1200.0, (13, 44, 86)),
            (-400.0, (16, 56, 96)), (-160.0, (20, 70, 104)),
            (-60.0, (24, 82, 110)), (0.0, (30, 94, 116)))
#: How deep turquoise reaches: sunlight must reach a pale floor and return.
SHALLOW_DEPTH_M = 80.0
WARM_SHALLOWS = ((-80.0, (22, 96, 124)), (-40.0, (30, 128, 146)),
                 (-15.0, (56, 160, 164)), (0.0, (86, 178, 174)))

#: Light from the northwest, as on every printed relief, at a mid altitude.
LIGHT_AZIMUTH_DEG = 315.0
LIGHT_ALTITUDE_DEG = 45.0
#: How strongly the slope light changes land and sea colour (1 is flat).
LAND_RELIEF = 0.62
SEA_RELIEF = 0.30
#: The share of a faint blue haze laid over the whole picture: the air
#: between an orbit and the ground.
HAZE = 0.035
HAZE_COLOUR = np.array((168, 186, 210), dtype=np.float32)
#: How far one biome's colour runs into the next before sampling (one pass
#: of neighbour weight): an ecotone, not a stamped cell edge.
ECOTONE_WEIGHT = 0.6
#: Brightness grain on land drawn finer than the grid: per octave, and the
#: coarsest wavelength in cells. A texture of the picture, keyed to the
#: ground's own coordinates so neighbouring tiles and zooms agree.
GRAIN_AMPLITUDE = 0.028
GRAIN_COARSEST_CELLS = 1.0
#: The Gaussian width, in cells, of the sea floor the water colour reads.
SEA_FLOOR_SMOOTHING = 1.0


def _neighbour_mean(values, mask):
    """The mean of the masked neighbours of each cell (longitude wraps)."""
    total = np.zeros(values.shape, dtype=np.float32)
    count = np.zeros(mask.shape, dtype=np.float32)
    weight = mask.astype(np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if not (dx or dy):
                continue
            shifted_w = np.roll(weight, dx, axis=1)
            shifted_v = np.roll(values, dx, axis=1)
            if dy:
                shifted_w = np.roll(shifted_w, dy, axis=0)
                shifted_v = np.roll(shifted_v, dy, axis=0)
                edge = 0 if dy > 0 else -1
                shifted_w[edge] = 0.0
            total += shifted_v * (shifted_w[..., None] if values.ndim == 3 else shifted_w)
            count += shifted_w
    return total, count


def blur(values, sigma=1.0):
    """A separable Gaussian blur; longitude wraps, the poles repeat."""
    radius = max(1, int(np.ceil(3 * sigma)))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-0.5 * (offsets / float(sigma)) ** 2)
    kernel /= kernel.sum()
    values = np.asarray(values, dtype=np.float32)
    across = np.zeros_like(values)
    for offset, weight in zip(offsets, kernel):
        across += weight * np.roll(values, int(offset), axis=1)
    padded = np.concatenate([across[:1].repeat(radius, 0), across,
                             across[-1:].repeat(radius, 0)], axis=0)
    out = np.zeros_like(values)
    for offset, weight in zip(offsets, kernel):
        out += weight * padded[radius + offset:radius + offset + values.shape[0]]
    return out


def extend_into_sea(colour, land, passes=4):
    """Carry land colours a few cells out to sea.

    The land colour is sampled smoothly when a sheet or tile is drawn finer
    than the grid, and the coast is drawn where the sampled ground crosses
    the datum. Without this, ground beside the coast would blend toward the
    placeholder colour of the sea cells next to it.
    """
    out = np.array(colour, dtype=np.float32, copy=True)
    known = np.asarray(land, dtype=bool).copy()
    for _ in range(passes):
        total, count = _neighbour_mean(out * known[..., None], known)
        grow = (~known) & (count > 0)
        if not grow.any():
            break
        out[grow] = total[grow] / count[grow][:, None]
        known |= grow
    return out


def land_albedo(biome_id, canopy, elevation, land, *, snow=None,
                ice_thickness=None):
    """Photographic ground colour per cell, before light and water.

    ``snow`` is a 0-1 cover fraction (the saved reflection proxy); the ice
    cap biome is always snow. ``ice_thickness`` lifts an ice sheet to ice.
    """
    from .biomes import BIOME_INDEX
    ids = np.clip(np.asarray(biome_id, dtype=np.int64), 0, len(BIOME_TONES) - 1)
    land = np.asarray(land, dtype=bool)
    elevation = np.asarray(elevation, dtype=np.float32)
    rgb = BIOME_TONES[ids].copy()
    canopy = (np.zeros(land.shape, np.float32) if canopy is None
              else np.clip(np.asarray(canopy, dtype=np.float32), 0.0, 1.0))
    # A closed canopy reads as the darkest green from orbit, whatever its biome.
    forest = (0.55 * canopy * land)[..., None]
    rgb = rgb * (1.0 - forest) + FOREST * forest
    # Deserts: rough ground is rock-strewn and darker, smooth ground is sand.
    desert_ids = [BIOME_INDEX[key] for key in ("hot_desert", "semi_arid", "cold_desert")]
    desert = np.isin(ids, desert_ids) & land
    if desert.any():
        around = (np.roll(elevation, 1, 1) + np.roll(elevation, -1, 1)
                  + np.roll(elevation, 1, 0) + np.roll(elevation, -1, 0)) * 0.25
        rough = np.clip(np.abs(elevation - around) / 260.0
                        + np.clip(elevation - 600.0, 0.0, None) / 2400.0, 0.0, 1.0)
        mix = (0.75 * rough * desert)[..., None]
        rgb = rgb * (1.0 - mix) + ROCKY_DESERT * mix
    # Bare rock above the trees, where the canopy thins out.
    rock = (np.clip((elevation - 1800.0) / 3200.0, 0.0, 1.0)
            * (1.0 - canopy) * land * 0.7)[..., None]
    rgb = rgb * (1.0 - rock) + ROCK * rock
    cover = np.zeros(land.shape, np.float32) if snow is None else np.clip(
        np.asarray(snow, dtype=np.float32), 0.0, 1.0)
    cover = np.maximum(cover, ids == BIOME_INDEX["ice_cap"]) * land
    rgb = rgb * (1.0 - cover[..., None]) + SNOW * cover[..., None]
    if ice_thickness is not None:
        sheet = (np.clip(np.asarray(ice_thickness, dtype=np.float32) / 120.0, 0.0, 1.0)
                 * land)[..., None]
        rgb = rgb * (1.0 - sheet) + ICE_SHEET * sheet
    return rgb


def _annual_snow(data, shape):
    """The year's mean snow cover fraction, from whichever evidence is saved."""
    from .snow_reflection import reflection_fraction, saved_reflection
    try:
        reflection = saved_reflection(data, shape)
    except ValueError:
        reflection = None
    if reflection is not None:
        return reflection.mean(axis=0).astype(np.float32)
    if "snowpack_mm" in data.files:
        return reflection_fraction(data["snowpack_mm"]).astype(np.float32)
    return None


def native_inputs(world_dir):
    """The Satellite look's saved-field inputs on the simulation grid.

    ``albedo`` (H, W, 3) is the ground colour, carried a few cells out to
    sea; ``sea_ice`` and ``warmth`` (0-1) colour the water. Cached per
    archive revision; the arrays are read-only.
    """
    from .freshness import stat_stamp
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    return _native_inputs(path, stat_stamp(path))


@lru_cache(maxsize=2)
def _native_inputs(path, stamp):
    del stamp
    with np.load(path, allow_pickle=False) as data:
        elevation = np.asarray(data["elevation"], dtype=np.float32)
        land = np.asarray(data["land"], dtype=bool)
        shape = land.shape

        def optional(name):
            if name not in data.files:
                return None
            value = np.asarray(data[name])
            return value if value.shape == shape else None

        biome_id = optional("biome_id")
        if biome_id is None:
            from .biomes import BIOME_INDEX
            biome_id = np.where(land, BIOME_INDEX["temperate_grass"], BIOME_INDEX["ocean"])
        albedo = land_albedo(biome_id, optional("canopy"), elevation, land,
                             snow=_annual_snow(data, shape),
                             ice_thickness=optional("ice_thickness_m"))
        ice = optional("ice_fraction")
        sea_ice = (np.zeros(shape, np.float32) if ice is None
                   else np.clip(np.asarray(ice, np.float32), 0.0, 1.0) * ~land)
        temperature = optional("temp_annual")
        warmth = (np.full(shape, 0.5, np.float32) if temperature is None
                  else np.clip((np.asarray(temperature, np.float32) - 12.0) / 14.0, 0.0, 1.0))
    # Soften the steps between biomes over a cell, within the land only.
    total, count = _neighbour_mean(albedo * land[..., None], land)
    albedo = np.where(land[..., None],
                      (albedo + ECOTONE_WEIGHT / 8.0 * total)
                      / (1.0 + ECOTONE_WEIGHT / 8.0 * count)[..., None], albedo)
    # The water's colour reads a gently smoothed sea floor: a cell's depth is
    # a step against its neighbour's, and drawn finer than the grid those
    # steps showed as blocks of colour. The coast itself stays the saved one.
    sea_floor = blur(np.where(land, 0.0, np.minimum(elevation, 0.0)), SEA_FLOOR_SMOOTHING)
    inputs = {"albedo": extend_into_sea(albedo, land), "sea_ice": sea_ice.astype(np.float32),
              "warmth": warmth.astype(np.float32), "sea_floor": sea_floor}
    for value in inputs.values():
        value.setflags(write=False)
    return inputs


def _hash_unit(i, j, octave, seed):
    """A repeatable value in [-1, 1] per lattice point."""
    h = (np.asarray(i, np.int64) * 73856093) ^ (np.asarray(j, np.int64) * 19349663)
    h = h ^ (int(octave) * 83492791) ^ (int(seed) & 0x7FFFFFFF)
    h = (h ^ (h >> 13)) * 1274126177
    h = h ^ (h >> 16)
    return (h & 0xFFFF).astype(np.float32) / 32767.5 - 1.0


def grain(sx, sy, pixels_per_cell, *, seed=0, columns=1):
    """Value-noise grain at the ground's own coordinates, in cell units.

    ``sx``, ``sy`` are each pixel's cell coordinates (centres on whole
    numbers). Only octaves at least two pixels long are drawn, so a sheet
    at the grid's own size gets none, and the lattice repeats round the
    world so the antimeridian meets.
    """
    sx = np.asarray(sx, dtype=np.float64)
    sy = np.asarray(sy, dtype=np.float64)
    out = np.zeros(np.broadcast(sx, sy).shape, dtype=np.float32)
    # Off the cell grid on purpose: a lattice that met the cells' centres
    # read as the cells themselves, magnified.
    target = 1.31 / GRAIN_COARSEST_CELLS
    octave = 0
    while target * 2.0 <= float(pixels_per_cell) and octave < 6:
        # A whole number of lattice steps round the world, so it wraps.
        period = max(1, int(round(columns * target)))
        frequency = period / max(int(columns), 1)
        x, y = sx * frequency, sy * frequency + 0.37 * octave
        x0, y0 = np.floor(x), np.floor(y)
        fx, fy = x - x0, y - y0
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        i0 = np.mod(x0.astype(np.int64), period)
        i1 = np.mod(i0 + 1, period)
        j0 = y0.astype(np.int64)
        a = _hash_unit(i0, j0, octave, seed)
        b = _hash_unit(i1, j0, octave, seed)
        c = _hash_unit(i0, j0 + 1, octave, seed)
        d = _hash_unit(i1, j0 + 1, octave, seed)
        out += ((a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy).astype(np.float32)
        target *= 2.13
        octave += 1
    return out * GRAIN_AMPLITUDE


def scaled_inputs(world_dir, scale, *, seed=0):
    """``native_inputs`` drawn ``scale`` times finer, as the scaled sheets are."""
    from .upsample import upsample_continuous
    native = native_inputs(world_dir)
    height, width = native["sea_ice"].shape
    sx = (np.arange(width * scale) + 0.5) / scale - 0.5
    sy = (np.arange(height * scale) + 0.5) / scale - 0.5
    return {"albedo": np.stack([upsample_continuous(native["albedo"][..., c], scale)
                                for c in range(3)], axis=-1),
            "sea_ice": np.clip(upsample_continuous(native["sea_ice"], scale, bounded=True), 0, 1),
            "warmth": np.clip(upsample_continuous(native["warmth"], scale, bounded=True), 0, 1),
            "sea_floor": np.minimum(upsample_continuous(native["sea_floor"], scale), 0.0),
            "grain": grain(sx[None, :], sy[:, None], scale, seed=seed, columns=width)}


def sampled_inputs(native, continuous, *, colour=None, grain_field=None):
    """``native_inputs`` through a tile's own samplers (world/map_tiles.py).

    ``colour`` samples the ground colour (a warped sampler at deep zoom, so
    a biome's edge wanders as the biome map's does); ``continuous`` the rest.
    """
    colour = colour or continuous
    out = {"albedo": np.stack([colour(native["albedo"][..., c]) for c in range(3)], axis=-1),
           "sea_ice": np.clip(continuous(native["sea_ice"]), 0.0, 1.0),
           "warmth": np.clip(continuous(native["warmth"]), 0.0, 1.0),
           "sea_floor": np.minimum(continuous(native["sea_floor"]), 0.0)}
    if grain_field is not None:
        out["grain"] = grain_field
    return out


def _ramp(values, stops):
    positions = [value for value, _colour in stops]
    colours = np.asarray([colour for _value, colour in stops], dtype=np.float32)
    return np.stack([np.interp(values, positions, colours[:, c]) for c in range(3)], axis=-1)


def sea_colour(elevation, warmth):
    """Water colour from depth: deep blue, a teal shelf, turquoise when warm."""
    depth = np.minimum(np.asarray(elevation, dtype=np.float32), 0.0)
    deep = _ramp(depth, DEEP_SEA)
    warm = _ramp(np.maximum(depth, -SHALLOW_DEPTH_M), WARM_SHALLOWS)
    # Turquoise needs both warm water and a shallow, sunlit floor.
    shallow = (np.clip(1.0 + depth / SHALLOW_DEPTH_M, 0.0, 1.0)
               * np.asarray(warmth, dtype=np.float32))
    return deep * (1.0 - shallow[..., None]) + warm * shallow[..., None]


def render_satellite_relief(grid, cfg, elev, bed, land, hydro, out_path, title, names, *,
                            pnginfo=None, inputs=None, biome_id=None, canopy=None,
                            ground_surface=None, ice_thickness=None,
                            draw_geography=True, draw_rivers=True):
    """The relief sheet in the Satellite look (world/render.py render_relief).

    ``elev`` is the drawn surface (ice sheets on top), ``bed`` the ground
    under them. ``inputs`` are this grid's ``native_inputs``; without them
    the ground colour is taken from the biomes and canopy given here.
    """
    from .render import (hillshade, _sand_tint, _composite_rivers, _graticule,
                         _caption, _save_captioned)
    land = np.asarray(land, dtype=bool)
    if inputs is None:
        if biome_id is None:
            from .biomes import BIOME_INDEX
            biome_id = np.where(land, BIOME_INDEX["temperate_grass"], BIOME_INDEX["ocean"])
        inputs = {"albedo": land_albedo(biome_id, canopy, elev, land, ice_thickness=ice_thickness),
                  "sea_ice": np.zeros(land.shape, np.float32),
                  "warmth": np.full(land.shape, 0.5, np.float32)}
    rgb = np.asarray(inputs["albedo"], dtype=np.float64).copy()
    if inputs.get("grain") is not None:
        rgb *= (1.0 + np.asarray(inputs["grain"], dtype=np.float64) * land)[..., None]
    rgb = _sand_tint(rgb, grid, land, ground_surface, 0.72)
    if biome_id is not None and np.shape(biome_id) == land.shape:
        from .biomes import BIOME_INDEX
        built = (np.asarray(biome_id) == BIOME_INDEX["built_ground"]) & land
        rgb[built] = BIOME_TONES[BIOME_INDEX["built_ground"]]
    sea = sea_colour(inputs.get("sea_floor", elev), inputs["warmth"])
    ice = np.asarray(inputs["sea_ice"], dtype=np.float64)[..., None]
    sea = sea * (1.0 - ice) + SEA_ICE * ice
    rgb = np.where(land[..., None], rgb, sea)

    # Soft light from the northwest with a broad fill, so slopes facing away
    # darken without going black: a photograph's shadows, not a hillshade's.
    key = hillshade(grid, elev, cfg.hillshade_exaggeration * 0.8,
                    LIGHT_AZIMUTH_DEG, LIGHT_ALTITUDE_DEG)
    fill = hillshade(grid, elev, cfg.hillshade_exaggeration * 0.5,
                     LIGHT_AZIMUTH_DEG + 90.0, 60.0)
    lighting = 0.8 * key + 0.2 * fill
    flat = 0.8 * np.sin(np.deg2rad(LIGHT_ALTITUDE_DEG)) + 0.2 * np.sin(np.deg2rad(60.0))
    contrast = np.clip(lighting - flat, -0.7, 0.4)
    # Ice and the sea's ice keep their relief faintly: they are bright.
    relief = np.where(land, LAND_RELIEF, SEA_RELIEF * (1.0 - ice[..., 0] * 0.6))
    rgb *= (1.0 + relief * contrast)[..., None]

    from .lake_display import select_lakes_for_display
    displayed = getattr(hydro, "displayed_lakes", None) or select_lakes_for_display(
        grid, hydro, names=names, profile=getattr(cfg, "lake_display_profile", "balanced"))
    lake_light = (0.92 + 0.12 * key)[..., None]
    rgb = np.where(displayed.lake[..., None], LAKE * lake_light, rgb)
    rgb = np.where(displayed.salt_pan[..., None], SALT_PAN * (0.82 + 0.25 * key)[..., None], rgb)

    # Delta plains read as dark wet ground, softly edged.
    fan = getattr(hydro, "displayed_delta_fan", None)
    if fan is None:
        from .deltas import fan_coverage, plain_mask
        ground = land & ~displayed.lake & ~displayed.salt_pan
        fan = fan_coverage(grid, hydro, ground,
                           plain=plain_mask(grid, hydro, land, bed) & ground,
                           blocked=displayed.lake | displayed.salt_pan)
    fan = np.asarray(fan, dtype=np.float64)
    if fan.any():
        soft = (np.clip(fan, 0.0, 1.0) * land * 0.45)[..., None]
        rgb = rgb * (1.0 - soft) + WETLAND * soft

    rgb = rgb * (1.0 - HAZE) + HAZE_COLOUR * HAZE
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    if draw_geography and draw_rivers:
        img = _composite_rivers(img, grid, hydro, cfg, color=RIVER, land=land, casing=False)
    if cfg.draw_graticule:
        _graticule(img, grid, cfg.graticule_step_deg)
    captioned = img.copy()
    if title and cfg.draw_titles:
        _caption(captioned, title)
    _save_captioned(captioned, out_path, title if cfg.draw_titles else None, pnginfo, clean=img)
    return img
