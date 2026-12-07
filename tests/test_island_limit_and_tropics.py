"""Few islands and a Temperate world each have a setting that lays them down.

Measured 2026-12-07 on Create's search (36 seeds, 240x120): on a
supercontinent three islands in four were its own continental crust cut off
where the sea floods a neck, and fewer hotspots, microcontinents or smoother
coasts did not move the count; a Temperate world met "little tropical land"
on one seed in thirty-six because nothing kept land out of the tropics.
``island_limit`` and ``craton_min_latitude_deg`` are those levers, and the
brief's own lines set them.
"""

from __future__ import annotations

import copy
import dataclasses

import numpy as np
import pytest

from world import brief as B
from world.analysis import CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2, label_components
from world.composition import compose
from world.config import CONFIG, CONFIG_SCHEMA_VERSION, LIMITS
from world.sphere import Grid
from world.tectonics import Tectonics, away_from_equator


def _tectonics(**overrides):
    cfg = dataclasses.replace(CONFIG, seed=60613, width=240, height=120, **overrides)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tec.run()
    return grid, tec


def _islands(grid, land):
    _, parts = label_components(grid, land, min_area_km2=ISLAND_MIN_AREA_KM2, describe=False)
    return sum(part["area_km2"] < CONTINENT_MIN_AREA_KM2 for part in parts)


def _brief(archetype="balanced", **lists):
    brief = copy.deepcopy(B.DEFAULT_BRIEF)
    brief["topology"]["archetype"] = archetype
    brief.update(lists)
    return brief


@pytest.fixture(scope="module")
def default():
    return _tectonics()


def test_the_defaults_leave_every_world_as_it_was(default):
    assert (CONFIG.island_limit, CONFIG.craton_min_latitude_deg) == (-1, 0.0)
    assert LIMITS["island_limit"] == (-1, 200)
    assert LIMITS["craton_min_latitude_deg"] == (0.0, 60.0)
    assert CONFIG_SCHEMA_VERSION >= 57
    _grid, explicit = _tectonics(island_limit=-1, craton_min_latitude_deg=0.0)
    assert np.array_equal(explicit.elevation, default[1].elevation)
    lat = np.linspace(-1.5, 1.5, 31)
    assert np.array_equal(away_from_equator(lat, 0.0, 1.2), lat)


def test_an_island_limit_keeps_the_largest_islands_and_the_land_share(default):
    grid, _ = default
    before = _islands(grid, default[1].land)
    assert before > 2
    _, held = _tectonics(island_limit=2)
    assert _islands(grid, held.land) <= 2
    area = grid.cell_area_km2
    share = float(area[held.land].sum() / grid.total_area_km2)
    was = float(area[default[1].land].sum() / grid.total_area_km2)
    assert share == pytest.approx(was, abs=0.01)


def test_a_minimum_latitude_spreads_nuclei_away_from_the_equator():
    low, lim = np.deg2rad(40.0), np.deg2rad(58.0)
    lat = np.deg2rad(np.array([-58.0, -30.0, -1e-6, 0.0, 10.0, 45.0, 58.0]))
    moved = np.rad2deg(away_from_equator(lat, low, lim))
    assert np.all(np.abs(moved) >= 40.0 - 1e-9) and np.all(np.abs(moved) <= 58.0 + 1e-9)
    # Each keeps its hemisphere and its order.
    assert np.all(np.sign(moved[lat != 0]) == np.sign(lat[lat != 0]))
    assert np.all(np.diff(moved[3:]) > 0)
    assert moved[0] == pytest.approx(-58.0) and moved[-1] == pytest.approx(58.0)


def test_a_temperate_world_keeps_land_out_of_the_tropics(default):
    grid, tec = default
    _, temperate = _tectonics(craton_min_latitude_deg=40.0)
    tropics = np.abs(grid.lat2d_deg) < 23.5
    area = grid.cell_area_km2

    def share(land):
        return float(area[land & tropics].sum() / area[land].sum())
    assert share(temperate.land) < share(tec.land) - 0.1


def test_the_brief_lines_set_the_levers():
    def levers(brief):
        overrides = compose(brief, None, {})["overrides"]
        return {key: overrides[key] for key in ("island_limit", "craton_min_latitude_deg")
                if key in overrides}
    assert levers(_brief()) == {}
    assert levers(_brief(must_have=["temperate world"])) == {"craton_min_latitude_deg": 40.0}
    assert levers(_brief("pangaea", prefer=["few islands"])) == {"island_limit": 2}
    assert levers(_brief("pangaea", avoid=["many islands"])) == {"island_limit": 7}
    # A band of islands, or asking for many, is left to the seed.
    assert levers(_brief(prefer=["some islands"])) == {}
    assert levers(_brief(must_have=["many islands"])) == {}
    assert levers(_brief(prefer=["tropical"])) == {}
