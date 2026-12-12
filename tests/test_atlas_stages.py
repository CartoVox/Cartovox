"""Weathering and pigment guards for the published atlas ground."""
from io import BytesIO
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world import atlas
from world.atlas_stages import (PlateGeometry, PlateWindow, Resampler,
                                sea_floor, stage_base_paint, stage_terrain_wash)
from world.biomes import BIOME_INDEX
from world.config import CONFIG


def test_continent_upland_ice_retains_relief_at_gallery_scale():
    atlas._use_palette("atlas")
    shape = (20, 30)
    yy, xx = np.indices(shape)
    land = yy < 15
    ice = land & (yy < 12)
    elevation = np.where(ice, 1700 + 1350 * np.sin(xx / 2.2 + yy / 8) ** 2,
                         np.where(land, 230, -1800))
    biome = np.where(ice, BIOME_INDEX["ice_cap"], BIOME_INDEX["temperate_grass"])
    width, height = 640, 400
    geometry = PlateGeometry(width, height, 1, width, height, width / shape[1],
                             8.0, 5.0, "continent")
    window = PlateWindow(0, shape[0], 0, shape[1], shape[1])
    resampler = Resampler(window, width, height)
    fields = SimpleNamespace(E=elevation, L=land, B=biome, FID=np.zeros(shape),
                             FIN=np.zeros(shape), Ep=resampler.up(elevation),
                             Lp=resampler.nearest_mask(land))
    canvas = stage_base_paint(fields, geometry, resampler, CONFIG)
    stage_terrain_wash(canvas, fields, geometry, np.random.default_rng(991))
    native = np.clip(np.rint(canvas.rgb), 0, 255).astype(np.uint8)
    # Keep feathered biome/coast boundaries outside the measurement.
    snow = native[36:188, 36:-36]
    assert np.mean(np.min(snow, axis=-1) >= 248) < 0.01
    preview = Image.fromarray(native).resize((360, 225), Image.Resampling.LANCZOS)
    with BytesIO() as buffer:
        preview.save(buffer, "JPEG", quality=82, optimize=True)
        buffer.seek(0)
        thumbnail = np.asarray(Image.open(buffer).resize((228, 142), Image.Resampling.LANCZOS))
    thumbnail = thumbnail[13:66, 13:-13]
    brightness = thumbnail @ np.array([0.2126, 0.7152, 0.0722])
    lower, upper = np.percentile(brightness, (10, 90))
    assert 210 < lower < upper < 252
    assert upper - lower > 7


def _bank_plate(fields_from):
    """A three-cell-square bank in open ocean, painted at 32 px a cell;
    returns the painted luminance and the bank's centre in pixels."""
    atlas._use_palette("atlas")
    shape, ppc = (24, 24), 32
    elevation = np.full(shape, -3000.0)
    elevation[10:13, 10:13] = -60.0
    land = np.zeros(shape, bool)
    width = height = shape[0] * ppc
    geometry = PlateGeometry(width, height, 1, width, height, ppc, 8.0, 5.0, "continent")
    resampler = Resampler(PlateWindow(0, shape[0], 0, shape[1], shape[1]), width, height)
    Lp = resampler.nearest_mask(land)
    fields = SimpleNamespace(E=elevation, L=land, B=np.zeros(shape, int),
                             FID=np.zeros(shape), FIN=np.zeros(shape),
                             Ep=fields_from(resampler.up(elevation), Lp, ppc), Lp=Lp)
    rgb = stage_base_paint(fields, geometry, resampler, CONFIG).rgb
    return rgb.mean(axis=-1), fields.Ep, 11 * ppc + ppc // 2


def _reach(plane, centre, level, dy, dx):
    """Distance from the centre, along (dy, dx), to where ``plane`` first
    crosses ``level``."""
    inside = plane[centre, centre] > level
    for step in range(1, centre):
        y, x = centre + dy * step, centre + dx * step
        if (plane[y, x] > level) != inside:
            return step * float(np.hypot(dy, dx))
    raise AssertionError("no crossing")


def _squareness(plane, centre):
    """Diagonal over axial reach of the half-level contour: about 1 for a
    round shape, toward 1.41 for a square one."""
    level = (plane[centre, centre] + plane[8, 8]) / 2
    axial = np.mean([_reach(plane, centre, level, dy, dx)
                     for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0))])
    diagonal = np.mean([_reach(plane, centre, level, dy, dx)
                        for dy, dx in ((1, 1), (1, -1), (-1, 1), (-1, -1))])
    return diagonal / axial


def test_a_bank_in_open_sea_is_round_not_the_square_of_its_cells():
    # Depth is per cell, so a bank three cells across was painted as a
    # rounded square, and the shelf line around it ran in stairs: the
    # simulation's grid, drawn. The sea floor is smoothed below a cell and
    # coloured per pixel, so the bank's tint and its depth contours are round.
    lum, floor, centre = _bank_plate(sea_floor)
    assert _squareness(lum, centre) < 1.12
    assert _squareness(floor, centre) < 1.12
