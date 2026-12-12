"""A sea that never thaws is drawn as ice on the general maps.

World sweep 2026-12-11: the snowball's -50 C oceans were open blue water on
the relief and biome sheets; only the sea-ice layer showed them frozen."""
import os
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.sea_ice import FROZEN_SEA_MARGIN_C, frozen_sea_cover


def _world():
    from world.sphere import Grid
    grid = Grid(64, 32, 6100)
    elevation = np.full((grid.h, grid.w), -3000.0)
    elevation[:, 24:40] = 800.0
    land = elevation > 0
    # The west sea never thaws, the east sea is temperate.
    warmest = np.where(np.arange(grid.w)[None, :] < 24, -50.0, 15.0) + np.zeros(land.shape)
    return grid, elevation, land, warmest


def test_cover_is_the_sea_that_never_thaws():
    land = np.array([[True, False, False, False, False]])
    warmest = np.array([[-60.0, -60.0, 15.0, -1.0, -FROZEN_SEA_MARGIN_C / 2]])
    cover = frozen_sea_cover(land, warmest, 0.0)
    assert cover[0, 0] == 0.0      # land is never sea ice
    assert cover[0, 1] == 1.0      # a -60 C summer sea is ice all through
    assert cover[0, 2] == 0.0      # a temperate sea is open water
    assert 0.0 < cover[0, 3] < cover[0, 4] < 1.0   # the edge eases in


def _sea_pixels(img, land, columns):
    rgb = np.asarray(img, dtype=float)[..., :3]
    sea = ~land.copy()
    sea[:, ~columns] = False
    return rgb[sea]


@pytest.mark.parametrize('sheet', ['relief', 'biomes'])
def test_frozen_sea_is_drawn_as_ice(tmp_path, monkeypatch, sheet):
    from world import lake_display, render
    from world.config import CONFIG
    grid, elevation, land, warmest = _world()
    cfg = replace(CONFIG, draw_graticule=False, draw_titles=False)
    empty = np.zeros_like(land)
    hydro = SimpleNamespace(lake=empty, salt_pan=empty, names=None)
    monkeypatch.setattr(lake_display, 'select_lakes_for_display', lambda *a, **k: hydro)
    monkeypatch.setattr(render, '_composite_rivers', lambda img, *a, **k: img)
    cover = frozen_sea_cover(land, warmest, 0.0)

    def draw(name, **extra):
        if sheet == 'relief':
            return render.render_relief(grid, cfg, elevation, land, hydro,
                                        str(tmp_path / name), draw_rivers=False, **extra)
        biome = np.where(land, 12, 0).astype(np.int16)
        return render.render_biomes(grid, cfg, elevation, land, hydro, biome,
                                    np.zeros(land.shape), str(tmp_path / name),
                                    draw_rivers=False, **extra)

    west = np.arange(grid.w) < 24
    east = np.arange(grid.w) >= 40
    frozen = draw('frozen.png', sea_ice=cover)
    open_water = draw('open.png')
    ice = _sea_pixels(frozen, land, west).mean(axis=0)
    water = _sea_pixels(open_water, land, west).mean(axis=0)
    # Ice is pale and near grey; open sea is dark and blue.
    assert ice.mean() > water.mean() + 60, (ice, water)
    assert ice[2] - ice[0] < 0.5 * (water[2] - water[0]), (ice, water)
    # The temperate sea is untouched.
    assert np.allclose(_sea_pixels(frozen, land, east), _sea_pixels(open_water, land, east))


def _frozen_saved_world(world_dir):
    # The dashboard maps' small saved world, its western sea (columns 0-3)
    # frozen through the summer.
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_dynamic_maps import _saved_world
    _saved_world(world_dir)
    path = os.path.join(world_dir, "world_data.npz")
    with np.load(path, allow_pickle=False) as data:
        fields = {key: data[key] for key in data.files}
    warmest = np.asarray(fields["temp_warmest"], dtype=np.float32).copy()
    warmest[:, :4] = -50.0
    fields["temp_warmest"] = warmest
    np.savez_compressed(path, **fields)
    return fields["land"]


def _west_and_east_sea(body, land, scale):
    from io import BytesIO
    from PIL import Image
    rgb = np.asarray(Image.open(BytesIO(body)).convert("RGB"), dtype=float)
    land = np.repeat(np.repeat(np.asarray(land, dtype=bool), scale, 0), scale, 1)
    columns = np.arange(land.shape[1])
    west = ~land & (columns[None, :] < 3 * scale)
    east = ~land & (columns[None, :] >= 21 * scale)
    return rgb[west].mean(axis=0), rgb[east].mean(axis=0)


@pytest.mark.parametrize('scale', [1, 2])
def test_the_biome_map_on_screen_draws_the_frozen_sea_as_ice(tmp_path, scale):
    # The World map's biome view is redrawn through the class filter
    # (dynamic-map), not read from the saved sheet; it drew the snowball's
    # frozen ocean as open navy water (QA116S round 6).
    from world.dynamic_maps import render_dynamic_map
    land = _frozen_saved_world(str(tmp_path))
    ice, water = _west_and_east_sea(render_dynamic_map(str(tmp_path), "biomes", scale=scale), land, scale)
    assert ice.mean() > water.mean() + 60, (ice, water)


def test_the_zoomed_relief_and_biome_maps_keep_the_frozen_sea(tmp_path):
    # Zooming in redraws the relief and biomes at 2x (upsample.render_scaled_source);
    # the frozen sea there was open water.
    from world.upsample import scaled_frozen_sea
    land = _frozen_saved_world(str(tmp_path))
    cover = scaled_frozen_sea(str(tmp_path), 2)
    assert cover.shape == (land.shape[0] * 2, land.shape[1] * 2)
    # (the edges wrap round to each other, so read inside them)
    assert cover[:, 2:6].min() > 0.99 and cover[:, 40:44].max() == 0.0
    big_land = np.repeat(np.repeat(land, 2, 0), 2, 1)
    assert not scaled_frozen_sea(str(tmp_path), 2, big_land)[big_land].any()


def test_zoomed_relief_and_biome_pictures_kept_before_the_fix_are_redrawn():
    # A zoomed picture is kept on disk under its recipe version, not the
    # renderer's code: without a new version, a world zoomed before this fix
    # keeps showing its frozen sea as open water.
    from world.upsample import SCALED_VIEW_REGISTRY
    assert SCALED_VIEW_REGISTRY["relief"].get("recipe_version", 0) >= 1
    assert SCALED_VIEW_REGISTRY["biomes"].get("recipe_version", 0) >= 2
