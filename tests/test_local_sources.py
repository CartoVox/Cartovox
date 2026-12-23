"""The runoff sources a local rebuild draws ahead (world/local_sources.py):
laid on an edited world they are the solver's own numbers, to the rounding of
one operation."""

from __future__ import annotations

import copy
import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

from world.config import CONFIG
from world.hydrology import Hydrology
from world.local_sources import SavedSources
from world.sphere import Grid

SHAPE = (48, 96)
GRID = Grid(SHAPE[1], SHAPE[0], 6371.0)
CFG = dataclasses.replace(CONFIG, seed=3, width=SHAPE[1], height=SHAPE[0])


def _world():
    rng = np.random.default_rng(5)
    warmth = 28.0 - 45.0 * np.abs(np.sin(GRID.lat2d))
    elevation = 900.0 * np.abs(rng.normal(size=SHAPE)) + 5.0
    land = rng.random(SHAPE) < 0.7
    elevation[~land] = -200.0
    seasons = {}
    for index, name in enumerate(("winter", "spring", "summer", "autumn")):
        swing = -np.cos(index * np.pi / 2.0) * 14.0 * np.sin(GRID.lat2d)
        seasons[name] = {
            "precip_mm": rng.gamma(1.2, 600.0, SHAPE), "temperature": warmth + swing,
            "declination_deg": 23.4 * -np.cos(index * np.pi / 2.0),
            "stellar_flux_wm2": 1361.0 * (1.0 + 0.1 * np.cos(index * np.pi / 2.0))}
    climate = SimpleNamespace(
        seasons=seasons, season_weights=np.full(4, 0.25), temp_annual=warmth,
        precip_annual=np.mean([row["precip_mm"] for row in seasons.values()], axis=0))
    ice = SimpleNamespace(intensity=np.clip(-warmth / 20.0, 0.0, 1.0),
                          erosion_m=np.clip(-warmth, 0.0, None),
                          deposition_m=np.clip(5.0 - np.abs(warmth), 0.0, None))
    plates = SimpleNamespace(craton_field=rng.random(SHAPE), continental_mask=land.copy(),
                             btype=rng.integers(0, 6, SHAPE))
    return SimpleNamespace(elevation=elevation, land=land, climate=climate, ice=ice,
                           plates=plates, sealed=None)


def _water(world):
    return Hydrology(GRID, CFG, world.elevation, world.land, world.climate.precip_annual,
                     world.climate.temp_annual, climate=world.climate, glaciation=world.ice,
                     tectonics=world.plates, sealed=world.sealed)


def _edited(world, case):
    out = copy.copy(world)
    out.climate = copy.copy(world.climate)
    out.climate.seasons = {name: dict(row) for name, row in world.climate.seasons.items()}
    out.ice = copy.copy(world.ice)
    if case in ("window", "seam"):
        rows, cols = slice(18, 24), (np.arange(40, 49) if case == "window"
                                     else np.arange(-4, 5) % SHAPE[1])
        for row in out.climate.seasons.values():
            for key, step in (("precip_mm", 0.4), ("temperature", 0.9)):
                row[key] = row[key].copy()
                row[key][rows, cols] *= step
        out.climate.precip_annual = np.mean(
            [row["precip_mm"] for row in out.climate.seasons.values()], axis=0)
        out.ice.intensity = out.ice.intensity.copy()
        out.ice.intensity[20, cols[2]] = 0.5
        out.elevation = world.elevation.copy()
        out.elevation[21, cols[4]] += 700.0
    elif case == "coast":
        out.land, out.elevation = world.land.copy(), world.elevation.copy()
        sea = np.argwhere(~world.land[20:28, 30:40])[:3] + (20, 30)
        dry = np.argwhere(world.land[20:28, 30:40])[:3] + (20, 30)
        out.land[tuple(sea.T)], out.elevation[tuple(sea.T)] = True, 30.0
        out.land[tuple(dry.T)], out.elevation[tuple(dry.T)] = False, -30.0
    elif case == "built":
        out.elevation = world.elevation.copy()
        out.elevation[30, 30] += 50.0
    return out


def _published(water):
    fields = {name: value for name, value in vars(water).items()
              if name not in ("saved_sources", "soil_water")}
    fields.update((f"soil.{name}", value) for name, value in vars(water.soil_water).items())
    return fields


def _same_numbers(found, expected, name):
    """Equal, but for the last bits of a float: the matrix product that weighs
    the seasons (world/soil_water.py ``forest_share``) is the BLAS library's,
    and Apple's rounds a value by its place in the array, which a crop moves."""
    if expected.dtype.kind != "f":
        assert np.array_equal(found, expected), name
        return
    np.testing.assert_allclose(found, expected, rtol=4 * np.finfo(expected.dtype).eps,
                               atol=1e-12, err_msg=name)


@pytest.mark.parametrize("case", ["same", "window", "seam", "coast", "built"])
def test_the_saved_sources_laid_on_an_edit_are_the_solvers(case, monkeypatch):
    world = _world()
    if case == "built":
        world.sealed = np.zeros(SHAPE, dtype=bool)
        world.sealed[29:32, 29:32] = world.land[29:32, 29:32]
        world.sealed[5, np.flatnonzero(world.land[5])[0]] = True
    saved = SavedSources(_water(world))
    kept = {name: np.array(value, copy=True) for name, value in _published(saved.water).items()
            if isinstance(value, np.ndarray)}
    edited = _edited(world, case)
    whole, laid = _water(edited), _water(edited)
    laid.saved_sources = saved
    drawn = []
    solver = Hydrology._seasonal_runoff
    monkeypatch.setattr(Hydrology, "_seasonal_runoff",
                        lambda self: (drawn.append(self.land.size), solver(self))[1])
    for water in (whole, laid):
        water.flow_directions()
        water._prepare_sources()
    assert drawn[0] == world.land.size
    # The second drew a crop at most: twice where its soil's year must be told apart.
    assert all(cells < world.land.size / 4 for cells in drawn[1:]), drawn
    expected, found = _published(whole), _published(laid)
    assert set(expected) == set(found)
    for name, value in expected.items():
        if isinstance(value, np.ndarray):
            assert found[name].dtype == value.dtype and found[name].shape == value.shape, name
            _same_numbers(found[name], value, name)
        elif isinstance(value, (int, float, str, tuple)):
            assert found[name] == value, name
    # The edited world owns what it publishes: the saved one's stay.
    laid.runoff_seasonal_mm[:] = -1.0
    laid.soil_water.aet_mm[:] = -1.0
    for name, value in kept.items():
        assert np.array_equal(value, _published(saved.water)[name]), name


def test_sources_that_cannot_be_compared_are_drawn_whole():
    world = _world()
    saved = SavedSources(_water(world))

    def answer(change):
        edited = _edited(world, "same")
        change(edited)
        water = _water(edited)
        water.flow_directions()
        return saved.laid_on(water)

    def everywhere(edited):
        for row in edited.climate.seasons.values():
            row["temperature"] = row["temperature"] + 1.0

    def a_longer_winter(edited):
        edited.climate.season_weights = np.array([0.4, 0.2, 0.2, 0.2])

    def another_sun(edited):
        edited.climate.seasons["winter"]["stellar_flux_wm2"] = 1400.0

    def other_plates(edited):
        edited.plates = copy.copy(edited.plates)

    assert answer(lambda edited: None) is not None
    for change in (everywhere, a_longer_winter, another_sun, other_plates):
        assert answer(change) is None, change.__name__


def test_a_season_read_on_a_crop_keeps_its_own_sunlight():
    """A crop's seasons are read through a view, not a dict (world/local_crop.py):
    on an eccentric orbit each still has its own sun, not the year's mean."""
    from world.local_crop import Crop
    from world.soil_water import season_insolation
    world = _world()
    mask = np.zeros(SHAPE, dtype=bool)
    mask[20:24, 40:46] = True
    crop = Crop.around(GRID, mask, halo=4)
    declination = [row["declination_deg"] for row in world.climate.seasons.values()]
    every = np.ones(SHAPE, dtype=bool)
    there = season_insolation(GRID, CFG, world.climate, declination, every)
    here = season_insolation(crop.grid, CFG, crop.view(world.climate), declination, crop.cut(every))
    assert np.array_equal(here, there[:, crop.flat])
