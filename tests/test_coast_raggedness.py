"""How ragged coasts are: a scale on the shore warp, and margin typing as a switch."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from world.config import CONFIG, CONFIG_SCHEMA_VERSION, LIMITS
from world.sphere import Grid
from world.tectonics import Tectonics


def crust(**overrides):
    cfg = dataclasses.replace(CONFIG, seed=60613, width=240, height=120, **overrides)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tectonics.run()
    return tectonics


@pytest.fixture(scope="module")
def default():
    return crust()


def test_the_defaults_are_the_coasts_worlds_were_already_built_with(default):
    assert (CONFIG.coast_raggedness, CONFIG.coast_margin_typing) == (1.0, True)
    assert LIMITS["coast_raggedness"] == (0.0, 2.0)
    assert CONFIG_SCHEMA_VERSION >= 17
    explicit = crust(coast_raggedness=1.0, coast_margin_typing=True)
    assert np.array_equal(explicit.craton_distance, default.craton_distance)


def test_raggedness_scales_the_warp_and_zero_leaves_the_smooth_crust_edge(default):
    base = crust(coast_raggedness=0.0).craton_distance
    rough = crust(coast_raggedness=2.0)
    # The warp is what the setting scales: twice the setting, twice the
    # departure from the unwarped edge.
    warp = default.craton_distance - base
    assert np.abs(warp).max() > 50.0
    assert np.allclose(rough.craton_distance - base, 2.0 * warp, atol=1e-6)


def test_without_margin_typing_every_shore_is_warped_alike(default):
    uniform = crust(coast_margin_typing=False)
    assert not np.array_equal(uniform.craton_distance, default.craton_distance)
    base = crust(coast_raggedness=0.0).craton_distance
    near_trench = np.exp(-((default.active_margin_km / 520.0) ** 2)) > 0.9
    far = default.active_margin_km > 2500.0
    assert near_trench.any() and far.any()
    typed = np.abs(default.craton_distance - base)
    alike = np.abs(uniform.craton_distance - base)
    # Typed coasts are straighter at a trench and more ragged far from one.
    assert typed[near_trench].mean() < alike[near_trench].mean()
    assert typed[far].mean() > alike[far].mean()
