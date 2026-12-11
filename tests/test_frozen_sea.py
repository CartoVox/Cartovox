"""A sea that never thaws is drawn as ice on the general maps.

World sweep 2026-12-11: the snowball's -50 C oceans were open blue water on
the relief and biome sheets; only the sea-ice layer showed them frozen."""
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
