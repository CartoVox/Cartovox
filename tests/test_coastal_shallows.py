"""The sea by a coast: shelf glow, soft shallows or one flat colour.

Delta V1 feedback: an imported map's first ocean cells sit a few metres deep,
and the sea ramp is palest at 0 m, so every coast drew a thin bright ring --
"the seam outside the ocean borders". The choice is presentation only.
"""
from __future__ import annotations

import numpy as np

from world.sphere import Grid
from world.map_appearance import (SHALLOWS, coast_ripples, normalise_shallows, ramp, shelf_step,
                                  ramp_stops, sea_colour_depth, shallows_options)


def _coast_world():
    """An imported-style shore: land, then sea deepening fast from 0 m.

    The slope is the one measured on a real imported world: about 110 m at the
    first ocean cell, 190 m deeper per cell, open sea near 4.5 km.
    """
    w, h = 96, 48
    x = np.arange(w)[None, :].repeat(h, 0).astype(float)
    elevation = np.where(x < 40, 300.0,
                         np.maximum(80.0 - 190.0 * np.clip(x - 39, 0, None), -4500.0))
    return Grid(w, h, 6371.0), elevation, elevation > 0


def _ring_contrast(rgb, land):
    """How much brighter the first ocean column is than open sea."""
    first = rgb[:, 40].mean()
    open_sea = rgb[:, 70].mean()
    return first - open_sea


def test_the_options_and_their_defaults():
    # Ripple lines (9ada866c2): soft shallows plus water lines along every coast.
    assert [row["id"] for row in shallows_options()] == list(SHALLOWS) == [
        "glow", "soft", "flat", "ripples"]
    assert normalise_shallows(None) == "glow"
    assert normalise_shallows("FLAT") == "flat"
    assert normalise_shallows("sparkly") == "glow"
    assert coast_ripples("ripples") > 0 and coast_ripples(None) == coast_ripples("soft") == 0


def test_only_the_colour_depth_moves_never_the_field():
    _grid, elevation, _land = _coast_world()
    before = elevation.copy()
    for key in SHALLOWS:
        sea_colour_depth(elevation, key)
    np.testing.assert_array_equal(elevation, before)
    np.testing.assert_array_equal(sea_colour_depth(elevation, "glow"),
                                  shelf_step(np.minimum(elevation, 0)))
    assert np.all(sea_colour_depth(elevation, "soft") <= -SHALLOWS["soft"]["floor_m"])
    assert np.unique(sea_colour_depth(elevation, "flat")).size == 1


def test_the_ring_is_gone_in_soft_and_flat_on_the_realm_view():
    from world.dynamic_map_paint import _neutral_geography

    grid, elevation, land = _coast_world()
    contrast = {}
    for key in SHALLOWS:
        rgb, _shade = _neutral_geography(grid, elevation, land, "natural", key)
        contrast[key] = _ring_contrast(rgb.mean(axis=-1), land)
    assert contrast["glow"] > 40, contrast
    assert contrast["soft"] < contrast["glow"] / 3, contrast
    assert abs(contrast["flat"]) < 1, contrast


def test_the_relief_map_follows_the_choice(tmp_path):
    from types import SimpleNamespace
    from world.config import PlanetConfig
    from world import render

    grid, elevation, land = _coast_world()
    cfg = PlanetConfig()
    cfg.draw_graticule = False
    cfg.draw_titles = False
    empty = np.zeros_like(land)
    hydro = SimpleNamespace(lake=empty, salt_pan=empty, names=None)
    render_calls = {}
    import world.lake_display as lake_display
    saved = lake_display.select_lakes_for_display
    lake_display.select_lakes_for_display = lambda *a, **k: hydro
    try:
        for key in SHALLOWS:
            captured = {}
            real = render._composite_rivers
            render._composite_rivers = lambda img, *a, **k: captured.setdefault("img", img)
            try:
                render.render_relief(grid, cfg, elevation, land, hydro,
                                     str(tmp_path / f"{key}.png"), shallows=key)
            finally:
                render._composite_rivers = real
            rgb = np.asarray(captured["img"], dtype=float).mean(axis=-1)
            render_calls[key] = _ring_contrast(rgb, land)
    finally:
        lake_display.select_lakes_for_display = saved
    assert render_calls["glow"] > render_calls["soft"] > render_calls["flat"] - 1, render_calls
    assert abs(render_calls["flat"]) < 3, render_calls


def test_shelf_glow_draws_the_shelf_as_one_tone_stepping_down_at_its_edge():
    """Polish 1A item 48: the shelf's floor wandering between 40 m and 150 m
    is one pale tone, not clouds; past the shelf break the colour steps to
    the slope's, and the open sea keeps its own depth."""
    depths = np.array([-5.0, -40.0, -100.0, -150.0, -300.0, -450.0, -3000.0])
    coloured = shelf_step(depths)
    shelf = coloured[:4]
    assert np.ptp(shelf) < 100.0 and np.all(shelf > -120.0)
    assert np.all(np.diff(coloured) <= 0.0)
    assert coloured[5] <= -700.0
    assert coloured[6] == -3000.0
