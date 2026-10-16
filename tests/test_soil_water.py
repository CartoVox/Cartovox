"""Soil water carried from season to season (world/soil_water.py).

The climate solves its seasons in parallel, each on its own; this balance
runs after it through the seasons in order. These tests hold the bucket's
water accounting, its settling, the Thornthwaite demand, the archive
contract, and the biome reading: the same annual rain reads differently in
a Mediterranean year, a monsoon year and an even one.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world import biomes, soil_water
from world.biomes import BIOME_INDEX
from world.config import CONFIG, apply_dict_overrides
from world.field_schema import SOIL_WATER_SEASONAL_FIELDS, storage_contract
from world.scientific_validation import validate_archive_fields
from world.sphere import Grid

SEASONS = ("midwinter", "spring", "midsummer", "autumn")
W, H = 24, 12


def _climate(rain_by_season, temps=(8.0, 15.0, 25.0, 17.0), shape=(H, W)):
    """One seasonal climate everywhere: rates in mm/year, °C, under equinox days."""
    seasons = {
        name: {"precip_mm": np.full(shape, float(rain)), "temperature": np.full(shape, float(t)),
               "declination_deg": 0.0}
        for index, (name, rain, t) in enumerate(zip(SEASONS, rain_by_season, temps))}
    rates = np.array(rain_by_season, dtype=float)
    annual = float(rates.mean())
    order = np.argsort(temps)
    full = lambda value: np.full(shape, float(value))
    return SimpleNamespace(
        seasons=seasons, season_weights=np.full(4, 0.25),
        temp_annual=full(np.mean(temps)), temp_warmest=full(max(temps)),
        temp_coldest=full(min(temps)), precip_annual=full(annual),
        precip_wettest=full(rates.max()), precip_driest=full(rates.min()),
        precip_warm_season=full(rates[order[-1]]), precip_cold_season=full(rates[order[0]]),
        precip_warm_half_share=full(rates[order[2:]].sum() / rates.sum()))


def _solve(climate, shape=(H, W)):
    grid = Grid(shape[1], shape[0], 6371.0)
    return grid, soil_water.solve(grid, CONFIG, climate, np.ones(shape, bool))


def test_the_settled_year_closes_its_water_balance():
    for rain in ((900, 600, 200, 500), (2400, 2400, 2400, 2400), (100, 50, 0, 80)):
        _grid, water = _solve(_climate(rain))
        names, liquid, pet, _t = soil_water.season_inputs(
            _grid, CONFIG, _climate(rain), np.ones((H, W), bool))
        # A repeating year: what came in left as evaporation or overflow.
        balance = liquid.sum(axis=0) - water.aet_mm.sum(axis=0) - water.surplus_mm.sum(axis=0)
        assert np.max(np.abs(balance)) < 1.0, rain
        assert np.all(water.aet_mm <= water.pet_mm + 1e-3)
        np.testing.assert_allclose(water.pet_mm - water.aet_mm, water.deficit_mm, atol=1e-3)
        assert np.all((water.storage_fraction >= 0) & (water.storage_fraction <= 1))


def test_a_near_balanced_dry_year_settles_in_a_few_cycles():
    # Rain a little under demand every season drains a full bucket by a few
    # millimetres a year: from capacity it took a century; from the
    # periodic start it settles at once.
    names, liquid, pet, _t = soil_water.season_inputs(
        Grid(W, H, 6371.0), CONFIG, _climate((15, 15, 15, 15), temps=(20, 20, 20, 20)),
        np.ones((H, W), bool))
    near = pet * 0.97
    *_rest, years = soil_water.bucket(near, pet)
    assert years <= 3


def test_thornthwaite_demand_follows_warmth_and_daylight():
    weights = np.full(4, 0.25)
    days = np.full(4, 365.25 / 4)
    cold = soil_water.thornthwaite_pet(np.full((4, 1), -5.0), weights, np.ones((4, 1)), days)
    assert np.all(cold == 0.0)
    warm = soil_water.thornthwaite_pet(np.array([[5.0], [15.0], [25.0], [30.0]]),
                                       weights, np.ones((4, 1)), days)
    assert np.all(np.diff(warm[:, 0]) > 0)
    # About 900 mm a year at a steady 20 °C under twelve-hour days.
    steady = soil_water.thornthwaite_pet(np.full((4, 1), 20.0), weights, np.ones((4, 1)), days)
    assert 800.0 < steady.sum() < 1000.0
    assert soil_water.daylight_factor(0.0, 23.4) == pytest.approx(1.0)
    assert soil_water.daylight_factor(80.0, -23.4) == 0.0
    assert soil_water.daylight_factor(80.0, 23.4) == 2.0


def test_snow_stored_in_winter_waters_the_spring():
    # A cold midwinter: its snow does not reach the soil until it melts.
    climate = _climate((600, 300, 300, 300), temps=(-4.0, 6.0, 16.0, 6.0))
    _grid, water = _solve(climate)
    winter, spring = water.storage_fraction[0, 0], water.storage_fraction[1, 0]
    assert water.surplus_mm[0, 0] == 0.0
    assert spring > winter


def test_snowmelt_on_frozen_ground_is_the_spring_flood():
    # A hard winter: the ground is still frozen when its snow melts, so most
    # of the melt runs off at once instead of soaking in.
    climate = _climate((600, 300, 300, 300), temps=(-12.0, 6.0, 16.0, 6.0))
    _grid, water = _solve(climate)
    snow = 600 * 0.25
    assert water.surplus_mm[0, 0] == 0.0
    assert water.quick_mm[1, 0] > 0.6 * snow
    assert water.surplus_mm[1, 0] == water.surplus_mm[:, 0].max()
    # The summer's own rain soaks into thawed ground.
    assert water.quick_mm[2, 0] == 0.0


def test_saturated_ground_runs_off_before_the_bucket_is_full():
    # Rain just over demand all year: the plain bucket evaporates all of it
    # until it is full; saturated ground passes part on while it fills.
    names, liquid, pet, _t = soil_water.season_inputs(
        Grid(W, H, 6371.0), CONFIG, _climate((900, 900, 900, 900), temps=(12, 18, 24, 18)),
        np.ones((H, W), bool))
    plain = soil_water.bucket(liquid, pet, saturated=False)
    wet = soil_water.bucket(liquid, pet)
    assert wet[2].sum() > plain[2].sum()
    assert wet[3].max() < 1.0
    for aet, _deficit, surplus, _store, _years in (plain, wet):
        np.testing.assert_allclose((aet + surplus).sum(axis=0), liquid.sum(axis=0), atol=1.0)


def test_the_ground_decides_what_soaks_in():
    climate = _climate((1600, 1200, 900, 1200))
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    loose = soil_water.solve(grid, CONFIG, climate, land, infiltrability=np.full((H, W), 0.5))
    tight = soil_water.solve(grid, CONFIG, climate, land, infiltrability=np.full((H, W), 0.02))
    sealed = np.zeros((H, W), bool)
    sealed[0, 0] = True
    built = soil_water.solve(grid, CONFIG, climate, land, sealed=sealed)
    assert np.all(loose.quick_mm == 0.0)
    assert tight.annual_surplus_mm.mean() > loose.annual_surplus_mm.mean()
    assert tight.annual_aet_mm.mean() < loose.annual_aet_mm.mean()
    # Built-over ground passes every drop on; nothing reaches its soil.
    assert built.annual_aet_mm[0, 0] == 0.0 and built.annual_aet_mm[0, 1] > 0.0
    # The canopy's share of the rain evaporates first, inside the demand.
    caught = soil_water.solve(grid, CONFIG, climate, land,
                              interception=np.full((H, W), 0.12))
    assert caught.annual_surplus_mm.mean() < loose.annual_surplus_mm.mean()
    assert np.all(caught.aet_mm <= caught.pet_mm + 1e-3)


def test_the_same_rain_reads_differently_by_when_it_falls():
    total = 700.0 * 4
    winter_wet = _climate((total * 0.4, total * 0.25, total * 0.05, total * 0.3))
    summer_wet = _climate((total * 0.05, total * 0.25, total * 0.4, total * 0.3))
    even = _climate((700.0, 700.0, 700.0, 700.0))
    readings = {}
    for name, climate in (("winter", winter_wet), ("summer", summer_wet), ("even", even)):
        grid, water = _solve(climate)
        cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
        hydro = SimpleNamespace(
            max_slope=np.full((H, W), 0.02), drainage_km2=np.zeros((H, W)),
            lake=np.zeros((H, W), bool), salt_pan=np.zeros((H, W), bool), tides=None,
            is_river=np.zeros((H, W), bool), floodplain_width_km=np.zeros((H, W)))
        biome, canopy, _aridity = biomes.classify(
            grid, cfg, np.full((H, W), 200.0), np.ones((H, W), bool), climate, hydro,
            soil_water=water)
        readings[name] = (water, biome, canopy)
    winter, summer, flat = (readings[key] for key in ("winter", "summer", "even"))
    # A Mediterranean year: a summer the soil cannot carry, after a winter that filled it.
    assert winter[0].summer_deficit_share.mean() >= biomes.MEDITERRANEAN_SUMMER_DEFICIT
    assert winter[0].winter_storage.mean() >= biomes.MEDITERRANEAN_WINTER_STORAGE
    assert np.all(winter[1] == BIOME_INDEX["mediterranean"])
    # A monsoon year carries its summer; neither it nor even rain is Mediterranean.
    assert (summer[0].summer_deficit_share.mean()
            < min(biomes.MEDITERRANEAN_SUMMER_DEFICIT, winter[0].summer_deficit_share.mean()))
    for reading in (summer, flat):
        assert not np.any(reading[1] == BIOME_INDEX["mediterranean"])
    # The winter's rain the full soil could not hold ran off: the open canopy
    # of a summer drought, under the same annual total.
    assert winter[0].annual_surplus_mm.mean() > flat[0].annual_surplus_mm.mean()
    assert winter[0].evaporative_fraction.mean() < flat[0].evaporative_fraction.mean()
    assert winter[2].mean() < flat[2].mean()


def test_a_dry_summer_keeps_peat_from_a_wet_year():
    climate = SimpleNamespace(precip_annual=np.full((1, 2), 1400.0),
                              temp_annual=np.full((1, 2), 8.0), temp_coldest=np.full((1, 2), 0.0),
                              temp_warmest=np.full((1, 2), 16.0))
    wet = biomes.moisture_index(climate)
    held = biomes.moisture_index(climate, np.array([[0.1, 0.7]]))
    assert np.all(wet >= biomes.BOG_MOISTURE_INDEX)
    assert held[0, 0] == wet[0, 0] and held[0, 1] == 1.0


def test_the_archive_fields_are_compact_and_valid():
    grid, water = _solve(_climate((900, 600, 200, 500)))
    fields = soil_water.export_fields(water)
    assert fields["soil_water_pet_mm"].dtype == np.uint16
    assert fields["soil_water_midsummer_storage"].dtype == np.uint8
    for name in SOIL_WATER_SEASONAL_FIELDS:
        contract = storage_contract(name, (H, W))
        assert fields[name].shape == contract["shape"], name
    fields["elevation"] = np.zeros((H, W), np.float32)
    report = validate_archive_fields(fields)
    check = next(row for row in report["checks"] if row["id"] == "soil_water.balance")
    assert check["status"] == "pass"
    fields["soil_water_aet_mm"] = fields["soil_water_pet_mm"] + np.uint16(5)
    report = validate_archive_fields(fields)
    check = next(row for row in report["checks"] if row["id"] == "soil_water.balance")
    assert check["status"] == "error"


def test_the_saved_runoff_must_be_the_soils_surplus():
    grid, water = _solve(_climate((900, 600, 200, 500)))
    fields = soil_water.export_fields(water)
    land = np.ones((H, W), bool)
    sealed = np.zeros((H, W), bool)
    sealed[0, 0] = True
    fields.update(elevation=np.zeros((H, W), np.float32), land=land,
                  runoff_annual_mm=water.annual_surplus_mm.astype(np.float32),
                  sealed_runoff_mask=sealed)

    def check():
        report = validate_archive_fields(fields)
        return next(row for row in report["checks"] if row["id"] == "soil_water.feeds_rivers")

    assert check()["status"] == "pass"
    # Built ground's drains keep their own loss; elsewhere a gap is an error.
    fields["runoff_annual_mm"] = fields["runoff_annual_mm"].copy()
    fields["runoff_annual_mm"][0, 0] *= 0.9
    assert check()["status"] == "pass"
    fields["runoff_annual_mm"][3, 4] += 5.0
    assert check()["status"] == "error"
    # Reading the archive never changes it.
    assert land.all()
