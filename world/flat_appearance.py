"""Draw saved sheet fields with the author's look, without changing the build."""
from __future__ import annotations

import os
from types import SimpleNamespace

import numpy as np

from . import flat_world, map_appearance, planet_palette


def ramps(style):
    # Keep the native sheet's colours when returning to the original look.
    if style == "natural":
        return flat_world.LAND_RAMP, flat_world.SEA_RAMP
    return map_appearance.ramp_stops(style)


def sea_depth(height, shallows):
    return height if shallows == "glow" else map_appearance.sea_colour_depth(height, shallows)


def water_ink(look):
    return planet_palette.water_ink(flat_world.RIVER_RGB, look.get("planet_palette", "earth"))


def realm_revision(world_dir, saved):
    """The selected ramp's contents can change without changing its name."""
    from .colour_ramps import realm_palette_colours
    from .render_cache import key
    palette = saved.get("realm_palette")
    if palette:
        colours = realm_palette_colours(world_dir, palette)
        if colours:
            return key(palette, colours)[:16]
    return ""


def changed(view, saved, realm_stamp):
    """Use the original PNG whenever it already shows the requested colours."""
    if view == "flat_realms":
        return bool(realm_stamp)
    if view not in ("flat_relief", "flat_biomes"):
        return False
    return (not saved["rivers"] or "planet_palette" in saved or
            (view == "flat_relief" and (saved["map_style"] != "natural" or saved["shallows"] != "glow")))


def _ripples(image, grid, land, count, style):
    """Draw the same pixel-spaced water lines on the fit picture as on its tiles."""
    from PIL import Image, ImageDraw
    from .map_tiles import ripple_contours, ripple_ink, ripple_reach
    halo = ripple_reach(count)

    def padded(mask):
        pixels = np.asarray(Image.fromarray(mask).resize(image.size, Image.Resampling.NEAREST))
        pixels = np.pad(pixels, ((halo, halo), (0, 0)), mode="wrap" if grid.wraps_y else "edge")
        return np.pad(pixels, ((0, 0), (halo, halo)), mode="wrap" if grid.wraps else "edge")

    ink = ripple_ink(style)
    draw = ImageDraw.Draw(image, "RGBA")
    for points, opacity in ripple_contours(padded(land), padded(grid.inside), halo, count, max(image.size)):
        draw.line(points.ravel().tolist(), fill=ink + f"{round(255 * opacity):02x}")


def _picture(world_dir, view, look):
    from .biomes import BIOME_COLORS, BIOME_INDEX
    from .dams import saved_reservoir_mask
    from .flat_library import _config, _fields
    from .manifest import load_json, read_json
    from .planar_grid import saved_planar_grid
    from .ringworld import airless

    config = _config(world_dir)
    extra = {"flat_relief": ("is_river",), "flat_biomes": ("is_river", "biome_id"), "flat_realms": ("realm",)}
    fields = _fields(world_dir, ("elevation", "land", "lake", "flat_inside", *extra[view]))
    land = fields["land"].astype(bool)
    grid = saved_planar_grid(config, land.shape[1], land.shape[0], inside=fields["flat_inside"])
    z = fields["elevation"]
    shade = flat_world.hillshade(grid, z)
    lake = fields["lake"].astype(bool)
    reservoir = saved_reservoir_mask(world_dir, land.shape)
    if reservoir is not None:
        lake |= reservoir
    if view == "flat_realms":
        from .colour_ramps import realm_palette_colours
        from .nations import author_colours
        source = load_json(os.path.join(world_dir, "atlas_source.json"))
        names = read_json(os.path.join(world_dir, "world_summary.json"), {}).get("names")
        settle = SimpleNamespace(**source["settlement"])
        settle.realm = fields["realm"]
        people = SimpleNamespace(settle=settle, civ=SimpleNamespace(**source["civilization"]), names=names)
        return flat_world._draw_realms(grid, land, shade, SimpleNamespace(lake=lake), people,
                                       palette=realm_palette_colours(world_dir, look.get("realm_palette")),
                                       author=author_colours(world_dir))

    space = airless(grid, SimpleNamespace(**config))
    colours = np.asarray(BIOME_COLORS, dtype=float)
    palette = look.get("planet_palette", "earth")
    if view == "flat_biomes":
        biome = fields["biome_id"]
        rgb = colours[np.where(biome >= 0, biome, BIOME_INDEX["ocean"])]
        rgb[space & ~land] = colours[BIOME_INDEX["ice_cap"]]
        planet_palette.paint_view(rgb, palette, "biomes", z, land, biome_id=biome, lake=lake)
        light = np.where(land | space, shade, 0.36)
    else:
        ground, sea = ramps(look["map_style"])
        rgb = np.where(land[..., None], flat_world._ramp(z, ground),
                       flat_world._ramp(sea_depth(z, look["shallows"]), sea))
        light = np.where(land, shade, 0.36)
    rgb *= 0.55 + 0.75 * light[..., None]
    if view == "flat_relief":
        planet_palette.paint_ground(rgb, palette, z, land)
        rgb[space & ~land] = colours[BIOME_INDEX["ice_cap"]]
        rgb[space & land] = colours[BIOME_INDEX["polar_desert"]]
    if look["rivers"]:
        rgb[fields["is_river"].astype(bool)] = water_ink(look)
    if view == "flat_relief":
        rgb[lake] = water_ink(look)
    image = flat_world._finish(grid, rgb, smooth=view == "flat_relief")
    count = map_appearance.coast_ripples(look["shallows"])
    if view == "flat_relief" and count:
        _ripples(image, grid, land, count, look["map_style"])
    return image


def picture(world_dir, view):
    from . import render_cache
    from .freshness import input_stamp
    from .presentation import load_presentation
    inputs = ("world_data.npz", "world_config.json", "atlas_source.json", "world_summary.json",
              "dams.json", "colour_ramps.json", "lore_overrides.json")
    stamp = input_stamp(world_dir, inputs)
    look = load_presentation(world_dir)
    appearance = (look.get("realm_palette") if view == "flat_realms" else
                  (look["map_style"], look["shallows"], look["rivers"], look.get("planet_palette")))
    cache_key = render_cache.key("sheet-appearance", 1, view, stamp, appearance)
    return render_cache.cached(world_dir, cache_key, lambda: flat_world.png_bytes(_picture(world_dir, view, look)),
                               keep=lambda: input_stamp(world_dir, inputs) == stamp)
