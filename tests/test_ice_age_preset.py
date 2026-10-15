"""The Ice age reads as a glacial maximum, and nothing else moves.

Earth's last glacial maximum is the yardstick (packet
docs/scientific-evidence/ice-age-preset-2026-10-15): seas about 120 m lower,
a world about 6 °C colder with the poles cooling at least twice the tropics,
and ice over most of the high-latitude land.
"""
import dataclasses

import numpy as np
import pytest

from world import planet_classes as pc
from world.climate import Climate
from world.config import CONFIG, LIMITS
from world.presets import PRESETS, get_preset_config
from world.sphere import Grid
from world.tectonics import Tectonics

NEW_LEVERS = ("glacial_sea_level_drop_m", "ice_sheet_hold_c")
SEEDS = (101, 104)


def _small(cfg, seed):
    return dataclasses.replace(cfg, seed=seed, width=180, height=90,
                               moisture_iterations=40, current_iterations=150)


def _terrain(cfg):
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    return grid, tectonics.run(), tectonics.land


def _measure(preset, seed):
    cfg = _small(get_preset_config(preset), seed)
    grid, elevation, land = _terrain(cfg)
    climate = Climate(grid, cfg, elevation, land).run()
    area = grid.cell_area_km2
    lat = np.abs(grid.lat2d_deg)

    def mean(field, where):
        return float(np.average(field[where], weights=area[where]))

    land_area = area[land].sum()
    # The biome classifier's ice cap: land whose warmest season stays below -2 °C.
    ice = land & (climate.temp_warmest < -2.0)
    return {
        "land": area[land].sum() / area.sum(),
        "ice": area[ice].sum() / land_area,
        "ice_of_high_land": area[ice].sum() / max(area[land & (lat >= 45)].sum(), 1.0),
        "global": mean(climate.temp_annual, np.ones_like(land)),
        "tropics": mean(climate.temp_annual, lat < 30),
        "polar": mean(climate.temp_annual, lat >= 60),
    }


@pytest.fixture(scope="module", params=SEEDS)
def pair(request):
    return _measure("balanced", request.param), _measure("ice_age", request.param)


def test_the_ice_age_is_a_glacial_maximum(pair):
    earth, ice = pair
    cooling = earth["global"] - ice["global"]
    assert 4.5 <= cooling <= 9.0, cooling
    # Polar amplification: the poles cool at least twice what the tropics do,
    # and the tropics stay tropical (about 2-4 °C cooler at the glacial maximum).
    tropics, poles = earth["tropics"] - ice["tropics"], earth["polar"] - ice["polar"]
    assert 1.5 <= tropics <= 4.5, tropics
    assert poles >= 2.0 * cooling, (poles, cooling)
    # The water in the ice sheets dries the shelves: a few points more land.
    assert 0.03 <= ice["land"] - earth["land"] <= 0.09, (earth["land"], ice["land"])
    # Ice sheets over most of the high-latitude land, far beyond today's.
    assert ice["ice_of_high_land"] >= 0.4, ice
    assert ice["ice"] >= 3.0 * max(earth["ice"], 0.02), (earth["ice"], ice["ice"])


def test_the_lowstand_lowers_the_sea_over_the_shelves_it_already_graded():
    cfg = _small(CONFIG, 101)
    grid, before, land_before = _terrain(cfg)
    _, after, land_after = _terrain(dataclasses.replace(cfg, glacial_sea_level_drop_m=120.0))
    # The same ground, read against a sea 120 m lower: nothing drowns,
    # and the shelves within 120 m of the surface come up as land.
    np.testing.assert_allclose(after, before + 120.0, atol=1e-6)
    assert not (land_before & ~land_after).any()
    area = grid.cell_area_km2
    gained = area[land_after & ~land_before].sum() / area.sum()
    assert gained > 0.02


def test_a_built_sheet_holds_against_warmer_summers_than_bare_ground():
    cfg = _small(CONFIG, 104)
    grid, elevation, land = _terrain(cfg)
    bare = Climate(grid, cfg, elevation, land)
    held = Climate(grid, dataclasses.replace(cfg, ice_sheet_hold_c=10.0), elevation, land)
    bare._precompute_annual()
    held._precompute_annual()
    assert (held.ice_fraction[land] >= bare.ice_fraction[land]).all()
    assert held.ice_fraction[land].sum() > bare.ice_fraction[land].sum()
    # Sea ice is the ocean's, and the hold is the ice sheets' alone.
    np.testing.assert_array_equal(held.ice_fraction[~land], bare.ice_fraction[~land])


def test_only_the_ice_age_moves_the_new_levers():
    for name in NEW_LEVERS:
        assert getattr(CONFIG, name) == 0.0
        low, high = LIMITS[name]
        assert low <= PRESETS["ice_age"]["config"][name] <= high
    for key, entry in PRESETS.items():
        if key != "ice_age":
            assert not set(NEW_LEVERS) & set(entry["config"]), key


def test_the_lowstand_belongs_to_the_planet_and_lowers_every_geography():
    for geography in pc.GEOGRAPHY_PRESETS:
        resolved = pc.resolve("glaciated", geography)
        assert resolved["planet_config"]["glacial_sea_level_drop_m"] == 120.0, geography
        assert resolved["config"]["glacial_sea_level_drop_m"] == 120.0, geography
    # The geography still decides how much land it asks for.
    pangaea = pc.resolve("glaciated", "pangaea")
    assert pangaea["config"]["target_land_fraction"] == (
        PRESETS["pangaea"]["config"]["target_land_fraction"])
