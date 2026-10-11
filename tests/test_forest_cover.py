"""Forests an author can ask for: in the brief, the thesis and drawn regions.

Delta V1 feedback asked for forest generation in the world brief. Forests
still come from the climate; ``forest_cover`` says how readily trees close in
where the climate allows them, and a drawn region can ask for forest or open
country on top. Measured on a 180 x 90 world (seed 24681357): forest biomes
cover 16.6% of the land at 1, 35.0% at 1.7 ("Heavily forested") and 4.3% at
0.55 ("Open country"); the desert share moves by under 1.3 points.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world.biomes import BIOME_INDEX, classify
from world.brief import FOREST_COVER, brief_overrides, read_thesis
from world.config import CONFIG, apply_dict_overrides
from world.region_briefs import WOODLAND_MULTIPLIER, read_description, woodland_field
from world.sphere import Grid

FOREST = [BIOME_INDEX[key] for key in ("taiga", "temperate_forest", "temperate_rain",
                                       "monsoon_forest", "tropical_rain")]


def _world(width=48, height=24):
    grid = Grid(width, height, 6371.0)
    shape = (height, width)
    land = np.ones(shape, dtype=bool)
    elev = np.full(shape, 200.0)
    # Every rainfall from desert to wet, left to right, in a temperate climate.
    precip = np.repeat(np.linspace(80.0, 1400.0, width)[None, :], height, axis=0)
    climate = SimpleNamespace(
        temp_annual=np.full(shape, 12.0), temp_warmest=np.full(shape, 22.0),
        temp_coldest=np.full(shape, 2.0), precip_annual=precip,
        precip_driest=precip / 20.0, precip_wettest=precip / 8.0,
        precip_warm_season=precip * 0.55, precip_cold_season=precip * 0.45)
    hydro = SimpleNamespace(max_slope=np.full(shape, 0.01), drainage_km2=np.zeros(shape),
                            lake=np.zeros(shape, dtype=bool),
                            salt_pan=np.zeros(shape, dtype=bool), tides=None)
    return grid, elev, land, climate, hydro


def _forest_share(cover=1.0, woodland=None):
    grid, elev, land, climate, hydro = _world()
    cfg = apply_dict_overrides(CONFIG, {"forest_cover": cover, "desert_min_area_km2": 0.0})
    biome, canopy, aridity = classify(grid, cfg, elev, land, climate, hydro, woodland=woodland)
    return float(np.isin(biome, FOREST).mean()), biome, canopy, aridity


def test_one_is_the_world_as_it_was():
    share, biome, canopy, _ = _forest_share(1.0)
    again, biome_ones, canopy_ones, _ = _forest_share(1.0, woodland=np.ones((24, 48)))
    assert np.array_equal(biome, biome_ones) and np.array_equal(canopy, canopy_ones)
    assert CONFIG.forest_cover == 1.0


def test_more_cover_more_forest_and_the_deserts_stay():
    open_share, open_biome, open_canopy, _ = _forest_share(0.55)
    share, biome, canopy, aridity = _forest_share(1.0)
    dense_share, dense_biome, dense_canopy, _ = _forest_share(1.7)
    assert open_share < share < dense_share
    assert open_canopy.mean() < canopy.mean() < dense_canopy.mean()
    deserts = [BIOME_INDEX["cold_desert"], BIOME_INDEX["hot_desert"]]
    for other in (open_biome, dense_biome):
        assert np.array_equal(np.isin(other, deserts), np.isin(biome, deserts))


def test_a_drawn_region_can_ask_for_forest_or_open_country():
    reading = read_description("an old-growth forest the loggers never reached")
    assert reading["vegetation"] == "forest" and reading["kind"] == "Forest"
    assert read_description("cleared grassland")["vegetation"] == "open"
    # Rainforest stays a climate word, not a second forest.
    assert read_description("rainforest")["vegetation"] == ""
    grid = Grid(48, 24, 6371.0)
    briefs = [{"shape": "circle", "lat": 0.0, "lon": 0.0,
               "radius_km": 1500.0, "text": "deep forest"}]
    field = woodland_field(grid, briefs)
    assert field is not None
    assert set(np.unique(field)) == {1.0, WOODLAND_MULTIPLIER["forest"]}
    assert woodland_field(grid, [{**briefs[0], "text": "volcanic country"}]) is None
    share, *_ = _forest_share(1.0)
    painted, *_ = _forest_share(1.0, woodland=np.full((24, 48), WOODLAND_MULTIPLIER["forest"]))
    assert painted > share


def test_the_brief_and_the_thesis_ask_for_forests():
    _archetype, overrides = brief_overrides({"climate": {"forests": "abundant"}})
    assert overrides["forest_cover"] == FOREST_COVER["abundant"]
    _archetype, overrides = brief_overrides({"climate": {"forests": "natural"}})
    assert "forest_cover" not in overrides
    for thesis, value in (("A heavily forested world of river kingdoms.", "abundant"),
                          ("Endless forests roll north into the taiga.", "abundant"),
                          ("A grassland world with few forests.", "open")):
        cues = [cue for cue in read_thesis(thesis).get("cues", [])
                if cue.get("field") == "climate.forests"]
        assert cues and cues[0]["value"] == value, (thesis, read_thesis(thesis).get("cues"))
