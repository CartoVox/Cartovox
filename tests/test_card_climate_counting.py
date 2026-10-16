"""A card's small climate solve counts its rain at the end of its steps.

The card's moisture solve stops at 80 steps, before the air has settled
(world/card_climate.py). Counted over the model's usual last 36 it counted
from step 44, before recycled moisture had crossed a continent, and the
card's interiors came out drier than its own model settles to.
"""
from __future__ import annotations

import dataclasses
from unittest.mock import patch

import numpy as np

from world import climate as climate_module
from world.card_climate import CARD_COUNTED_STEPS, solve
from world.config import CONFIG
from world.generation_quality import SKETCH_MINIMUMS
from world.sphere import Grid


def _continent(height, width):
    """A wide equatorial continent: its middle is far from any sea."""
    rows, cols = np.indices((height, width))
    return (((rows - height / 2 + 0.5) / (0.3 * height)) ** 2
            + ((cols - width / 2 + 0.5) / (0.3 * width)) ** 2) < 1.0


def _solves(model):
    return [season["moisture_solve"][0] for season in model.seasons.values()]


def test_the_card_counts_its_last_two_wander_cycles():
    cfg = dataclasses.replace(CONFIG, width=240, height=120)
    grid = Grid(240, 120, cfg.radius_km)
    land = _continent(120, 240)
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
    for record in _solves(model):
        assert record["steps"] == SKETCH_MINIMUMS["moisture_iterations"]
        assert record["counted_steps"] == CARD_COUNTED_STEPS


def test_counting_late_brings_an_unsettled_solve_near_its_settled_rain():
    grid = Grid(96, 48, CONFIG.radius_km)
    land = _continent(48, 96)
    elevation = np.where(land, 300.0, -3000.0)
    short = dataclasses.replace(CONFIG, width=96, height=48, moisture_iterations=80,
                                current_iterations=100)

    def interior_rain(cfg, **kwargs):
        model = climate_module.Climate(grid, cfg, elevation, land, **kwargs).run()
        middle = land & (model.dist_to_sea > 1500.0)
        assert middle.any()
        return float(model.precip_annual[middle].mean()), model

    usual, model = interior_rain(short)
    # Without a count of its own a solve counts as the build's do.
    assert {r["counted_steps"] for r in _solves(model)} == {
        climate_module.moisture_average_steps(80)}
    late, _ = interior_rain(short, counted_steps=CARD_COUNTED_STEPS)
    settled, model = interior_rain(dataclasses.replace(short, moisture_iterations=400))
    assert all(r["settled_at_step"] is not None for r in _solves(model))
    assert usual < late < settled * 1.01
    # The deep interior is the slowest to fill: a third of its shortfall goes.
    assert settled - late < 0.75 * (settled - usual)
