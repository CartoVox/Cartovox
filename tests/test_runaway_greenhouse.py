"""Let the seas boil away (r/mapmaking): past the runaway-greenhouse edge a
world can be built as the runaway leaves it. The edge is Kopparapu et al.
(2014)'s; with the switch off, or short of the edge, nothing changes."""
from dataclasses import replace

import numpy as np
import pytest

from world import runaway_greenhouse as runaway
from world.climate import Climate
from world.config import CONFIG
from world.create_setup_checks import review
from world.sphere import Grid
from world.tectonics import Tectonics

#: An orbit giving 1.3 times Earth's sunlight round the Sun.
HOT = {"orbital_distance_au": 1.3 ** -0.5}


def _hot(**changes):
    return replace(CONFIG, **HOT, **changes)


def test_the_edge_is_kopparapus_and_moves_with_mass_and_star():
    assert runaway.runaway_edge(5780.0, 1.0) == pytest.approx(1.107)
    assert runaway.runaway_edge(5780.0, 0.1) == pytest.approx(0.99)
    assert runaway.runaway_edge(5780.0, 5.0) == pytest.approx(1.188)
    # Heavier planets and hotter stars push the edge out; a red dwarf's
    # redder light pulls it in.
    assert runaway.runaway_edge(5780.0, 0.5) < runaway.runaway_edge(5780.0, 2.0)
    assert runaway.runaway_edge(3300.0, 1.0) < runaway.runaway_edge(5780.0, 1.0)
    found = runaway.reading(CONFIG)
    assert 1.05 < found["edge"] < 1.15 and not found["past"]
    assert runaway.reading(_hot())["past"]


@pytest.mark.parametrize("cfg", [CONFIG, _hot(), replace(CONFIG, runaway_greenhouse=True),
                                 _hot(runaway_greenhouse=True, world_shape="disc")])
def test_off_or_short_of_the_edge_hands_everything_back(cfg):
    assert runaway.stage(cfg) is None
    assert runaway.climate_config(cfg) is cfg
    assert runaway.sea_area_share(cfg) == 1.0 and not runaway.drains(cfg)
    assert runaway.peoples_mode(cfg) == cfg.civilisation
    biome = np.arange(12, dtype=np.int16).reshape(3, 4)
    land = np.ones((3, 4), bool)
    assert runaway.barren_ground(cfg, biome, land, biome * 1.0, biome * 10.0,
                                 np.zeros((3, 4), bool)) is biome


def test_the_switch_off_never_reads_the_orbit(monkeypatch):
    """The guard that keeps every other world byte-identical: with the switch
    off no stage is ever worked out."""
    monkeypatch.setattr(runaway, "reading", lambda cfg: pytest.fail("read the orbit"))
    assert runaway.climate_config(_hot()) is not None and runaway.stage(_hot()) is None
    assert runaway.describe(_hot()) is None


@pytest.mark.parametrize("stage", runaway.STAGE_IDS)
def test_each_stage_brings_its_own_air(stage):
    cfg = _hot(runaway_greenhouse=True, runaway_greenhouse_stage=stage)
    air = runaway.climate_config(cfg)
    assert runaway.stage(cfg) == stage and air is not cfg
    assert air.surface_pressure_bar > cfg.surface_pressure_bar
    assert air.equator_sst_c - air.polar_sst_c < cfg.equator_sst_c - cfg.polar_sst_c
    assert runaway.peoples_mode(cfg) == "none"
    assert runaway.peoples_mode(replace(cfg, civilisation="authored")) == "authored"
    told = runaway.describe(cfg)
    assert told["applied"] and told["note"].key and told["outcome"].key
    moist, steam, venus = (runaway.estimated_mean_c(replace(cfg, runaway_greenhouse_stage=s))
                           for s in ("moist", "steam", "venus"))
    assert 60 < moist < steam < venus < 500


def _crust(**changes):
    cfg = replace(CONFIG, seed=60613, width=240, height=120, **HOT, **changes)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tec.run()
    return grid, tec


def _sea(grid, tec):
    return float(grid.cell_area_km2[~tec.land].sum() / grid.cell_area_km2.sum())


def test_the_seas_boil_away_and_a_moist_greenhouse_halves_them():
    grid, kept = _crust()
    _, boiled = _crust(runaway_greenhouse=True, runaway_greenhouse_stage="venus")
    _, moist = _crust(runaway_greenhouse=True, runaway_greenhouse_stage="moist")
    sea = _sea(grid, kept)
    assert sea > 0.5
    assert _sea(grid, boiled) == 0.0 and float(boiled.elevation.min()) > 0.0
    assert _sea(grid, moist) == pytest.approx(0.5 * sea, abs=0.03)
    # The same continents: the old sea floor is the dry world's lowest ground.
    low = boiled.elevation < np.quantile(boiled.elevation, 0.4)
    assert float((low & kept.land).sum()) < 0.05 * float(low.sum())


def test_a_boiled_world_is_hot_almost_even_and_rainless():
    w, h = 72, 36
    rng = np.random.default_rng(5)
    lat = np.linspace(90, -90, h)[:, None]
    lon = np.linspace(-180, 180, w)[None, :]
    elevation = (np.sin(np.radians(lon) * 2 + 0.5) * np.cos(np.radians(lat) * 1.3) * 1500
                 + 1600 + rng.normal(0, 200, (h, w)))
    cfg = _hot(width=w, height=h, seed=7, moisture_iterations=40, current_iterations=20,
               runaway_greenhouse=True, runaway_greenhouse_stage="venus")
    clim = Climate(Grid(w, h, cfg.radius_km), cfg, elevation, np.ones((h, w), bool)).run()
    assert clim.cfg.surface_pressure_bar == 92.0
    assert float(np.mean(clim.temp_annual)) > 350.0
    assert float(np.ptp(clim.temp_annual[:, :].mean(axis=1))) < 25.0
    assert float(np.max(clim.precip_annual)) < 1.0
    biome = runaway.barren_ground(cfg, np.zeros((h, w), np.int16), np.ones((h, w), bool),
                                  elevation, clim.temp_warmest, np.zeros((h, w), bool))
    from world.biomes import BIOME_INDEX
    assert set(np.unique(biome)) <= {BIOME_INDEX["hot_desert"], BIOME_INDEX["salt_pan"]}
    assert (biome == BIOME_INDEX["salt_pan"]).any()


def test_setup_checks_offer_the_switch_and_explain_it():
    codes = {row["code"]: row for row in review(_hot())}
    assert codes["runaway_edge"]["fields"][0] == "runaway_greenhouse"
    on = {row["code"]: row for row in review(_hot(runaway_greenhouse=True))}
    assert "runaway_greenhouse" in on and "runaway_edge" not in on
    short = {row["code"] for row in review(replace(CONFIG, runaway_greenhouse=True))}
    assert "runaway_short" in short
    assert not {"runaway_edge", "runaway_short", "runaway_greenhouse"} & {
        row["code"] for row in review(CONFIG)}
    boiling = replace(CONFIG, orbital_distance_au=0.5)
    assert "seas_boil" in {row["code"] for row in review(boiling)}
    assert "seas_boil" not in {row["code"] for row in review(
        replace(boiling, runaway_greenhouse=True))}
