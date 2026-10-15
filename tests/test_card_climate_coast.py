"""A card's small climate solve reads how far the sea is on the card's grid.

The card climate is solved on blocks of the card (world/card_climate.py).
Measured between block centres, a coastal block sat a whole block, about
330 km, from the sea, so the card's coasts were continental: its winters ran
2-3 °C colder than the built world's in the same place, and a placed cold
country promised more frost than the build kept.
"""
from __future__ import annotations

import dataclasses
from unittest.mock import patch

import numpy as np

from world import climate as climate_module
from world.card_climate import downsample, solve
from world.config import CONFIG
from world.sphere import Grid, jump_flood_distance


def _land(height, width):
    land = np.zeros((height, width), dtype=bool)
    land[height // 6:5 * height // 6, : width // 2] = True
    return land


def test_a_climate_takes_its_sea_distance_when_given_one():
    grid = Grid(48, 24, CONFIG.radius_km)
    land = _land(24, 48)
    elevation = np.where(land, 300.0, -3000.0)
    own = climate_module.Climate(grid, CONFIG, elevation, land)
    measured, _ = jump_flood_distance(grid, ~land)
    assert np.array_equal(own.dist_to_sea, measured)
    given = climate_module.Climate(grid, CONFIG, elevation, land,
                                   sea_distance_km=np.full(land.shape, 50.0))
    assert np.all(given.dist_to_sea[land] == 50.0) and np.all(given.dist_to_sea[~land] == 0.0)
    assert given.continentality.max() < own.continentality.max()


def test_the_card_solve_measures_the_sea_on_the_card_not_its_blocks():
    cfg = dataclasses.replace(CONFIG, width=240, height=120)
    grid = Grid(240, 120, cfg.radius_km)
    land = _land(120, 240)
    elevation = np.where(land, 300.0, -3000.0)
    seen = []
    real = climate_module.Climate

    class Recording(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            seen.append(self)

    with patch.object(climate_module, "Climate", Recording):
        solve(cfg, grid, elevation, land)
    (model,) = seen
    assert model.g.w == 120
    card_km, _ = jump_flood_distance(grid, ~land)
    assert np.allclose(model.dist_to_sea[model.land],
                       downsample(card_km, 60, 120)[model.land])
    blocks, _ = jump_flood_distance(model.g, model.ocean)
    coast = model.land & (blocks > 0) & (blocks < 400.0)
    assert coast.any()
    # A coastal block holds the card's coastal column and the one behind it,
    # 1 and 2 card cells from the sea, not a whole block's 2.
    assert float(np.median(model.dist_to_sea[coast])) < 0.8 * float(np.median(blocks[coast]))
    # Inland, both agree to within a block.
    inland = model.land & (blocks > 1500.0)
    assert np.all(np.abs(model.dist_to_sea[inland] - blocks[inland]) < 340.0)
