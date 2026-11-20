"""Weathering and pigment guards for the published atlas ground."""
from io import BytesIO
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world import atlas
from world.atlas_stages import (PlateGeometry, PlateWindow, Resampler,
                                stage_base_paint, stage_terrain_wash)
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
