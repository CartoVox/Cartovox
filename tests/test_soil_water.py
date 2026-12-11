"""Soil water carried from season to season (world/soil_water.py).

The climate solves its seasons in parallel, each on its own; this balance
runs after it through the seasons in order. These tests hold the bucket's
water accounting, its settling, the Priestley-Taylor demand, the archive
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
#: The synthetic climates below hold one climate everywhere, so every cell
#: is given the sun of one place: 40° north through the year.
LATITUDE = 40.0
_REAL_INSOLATION = soil_water.season_insolation


@pytest.fixture(autouse=True)
def _one_sun_everywhere(monkeypatch):
    from world.orbit import daily_mean_insolation

    def insolation(grid, cfg, climate, declination, land):
        lat = np.full(int(np.count_nonzero(land)), np.deg2rad(LATITUDE))
        return np.stack([daily_mean_insolation(lat, np.deg2rad(float(d)), 1361.0)
                         for d in declination])

    monkeypatch.setattr(soil_water, "season_insolation", insolation)


def _climate(rain_by_season, temps=(8.0, 15.0, 25.0, 17.0), shape=(H, W)):
    """One seasonal climate everywhere: rates in mm/year, °C, under 40° north's sun."""
    seasons = {
        name: {"precip_mm": np.full(shape, float(rain)), "temperature": np.full(shape, float(t)),
               "declination_deg": decl}
        for name, rain, t, decl in zip(SEASONS, rain_by_season, temps, (-23.44, 0.0, 23.44, 0.0))}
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


def test_a_cells_soil_water_does_not_wait_for_the_slowest_cell():
    """The year ran on until the slowest cell anywhere settled, so a cell's
    water depended on every other: a local rebuild that slowed one valley's
    soil moved the rivers and canopy of every continent in the fifth figure,
    and no atlas plate far from the edit was kept. Each cell keeps the year
    it settled in now."""
    rng = np.random.default_rng(11)
    liquid = rng.uniform(0, 200, (4, 30))
    pet = rng.uniform(0, 200, (4, 30))
    capacity = rng.uniform(60, 300, 30)
    # A deep, near-balanced soil that takes seven years to settle.
    slow_liquid, slow_pet = [7.0, 18.3, 11.5, 13.6], [8.3, 12.7, 13.7, 15.2]
    alone = soil_water.bucket(liquid, pet, capacity)
    together = soil_water.bucket(np.c_[liquid, slow_liquid], np.c_[pet, slow_pet],
                                 np.r_[capacity, 409.6])
    assert together[4] > alone[4]
    for own, shared in zip(alone[:4], together[:4]):
        assert np.array_equal(own, shared[:, :30])


def test_priestley_taylor_demand_follows_sunlight_warmth_and_cloud():
    year = 365.25 * 86400.0
    sun = np.array([400.0])
    # Frozen ground and ground losing heat take nothing.
    assert soil_water.priestley_taylor_pet(np.array([-5.0]), np.array([150.0]), year)[0] == 0.0
    assert soil_water.priestley_taylor_pet(np.array([20.0]), np.array([-20.0]), year)[0] == 0.0
    # Warmer air takes a larger share of the same net radiation.
    warmth = [soil_water.priestley_taylor_pet(np.array([t]), np.array([150.0]), year)[0]
              for t in (6.0, 15.0, 25.0, 32.0)]
    assert np.all(np.diff(warmth) > 0)
    # A cloudy, rainy season has less net radiation under the same sun.
    clear = soil_water.net_radiation(sun, np.array([26.0]), np.array([300.0]))
    cloudy = soil_water.net_radiation(sun, np.array([26.0]), np.array([2600.0]))
    assert cloudy[0] < clear[0]
    # A wet equatorial forest's year (26 °C, 2,400 mm, the equator's sun):
    # about the 3.6 mm a day measured over the Amazon (Shuttleworth 1988),
    # under Thornthwaite's 4.4.
    radiation = soil_water.net_radiation(np.array([420.0]), np.array([26.0]), np.array([2400.0]))
    per_day = soil_water.priestley_taylor_pet(np.array([26.0]), radiation, year)[0] / 365.25
    assert 3.2 < per_day < 4.2
    # A thinner atmosphere evaporates faster.
    assert (soil_water.priestley_taylor_pet(np.array([20.0]), np.array([150.0]), year, 0.5)[0]
            > soil_water.priestley_taylor_pet(np.array([20.0]), np.array([150.0]), year, 1.0)[0])


def test_the_soils_demand_is_the_climates_own():
    from world.climate import Climate, RECYCLE_REFERENCE_C
    grid = Grid(W, H, 6371.0)
    land = np.ones((H, W), bool)
    climate = Climate(grid, CONFIG, np.full((H, W), 100.0), land)
    sunlight = climate.insolation(climate.declination(0.25), 0.25)
    temperature = np.linspace(-10.0, 35.0, H * W).reshape(H, W)
    demand = climate._evaporative_demand(temperature, sunlight)
    share = soil_water.equilibrium_share(np.clip(temperature, -30, 45), CONFIG.surface_pressure_bar)
    expected = (soil_water.thaw(np.clip(temperature, -30, 45)) * share
                / soil_water.equilibrium_share(RECYCLE_REFERENCE_C, CONFIG.surface_pressure_bar)
                * sunlight / float(np.max(sunlight)))
    np.testing.assert_array_equal(demand, expected)


def test_a_season_under_the_sun_demands_more_than_one_in_polar_night(monkeypatch):
    monkeypatch.setattr(soil_water, "season_insolation", _REAL_INSOLATION)
    grid = Grid(W, H, 6371.0)
    climate = _climate((900, 900, 900, 900), temps=(15.0, 15.0, 15.0, 15.0))
    for name, decl in zip(SEASONS, (-23.4, 0.0, 23.4, 0.0)):
        climate.seasons[name]["declination_deg"] = decl
        climate.seasons[name]["stellar_flux_wm2"] = 1361.0
    _names, _water, pet, _t = soil_water.season_inputs(grid, CONFIG, climate, np.ones((H, W), bool))
    north = pet[:, W]  # the second row, 67.5° north
    assert north[2] > north[1] > north[0]
    assert north[0] == 0.0  # polar night


def test_snow_stored_in_winter_waters_the_spring():
    # A cold midwinter: its snow does not reach the soil until it melts.
    climate = _climate((600, 300, 300, 300), temps=(-4.0, 6.0, 16.0, 6.0))
    _grid, water = _solve(climate)
    assert water.surplus_mm[0, 0] == 0.0 and water.aet_mm[0, 0] == 0.0
    # The spring evaporates more than its own rain: the winter's snow, melted.
    assert water.aet_mm[1, 0] > 300 * 0.25


def test_snowmelt_on_frozen_ground_is_the_spring_flood():
    # A hard winter: the ground is still frozen when its snow melts, so half
    # the melt runs off at once instead of soaking in. (Most, 0.6, while the
    # ground was judged by the colder of the season and the one before; it
    # is their mean since the air itself runs behind the sun, RD53 phase 1b:
    # 77 mm of 150.)
    climate = _climate((600, 300, 300, 300), temps=(-12.0, 6.0, 16.0, 6.0))
    _grid, water = _solve(climate)
    snow = 600 * 0.25
    assert water.surplus_mm[0, 0] == 0.0
    assert water.quick_mm[1, 0] > 0.5 * snow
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


def _whole_plane_step(water, demand, capacity, index, store):
    """The step as every cell computed both branches and np.where chose."""
    tiny = 1e-12
    wet = water > demand
    gain = np.maximum(water - demand, 0.0)
    fall = np.maximum(demand - water, 0.0) / capacity
    pull = water / capacity ** 2
    level = capacity * np.sqrt(gain / np.maximum(water, tiny))
    rate = np.sqrt(gain * water) / capacity
    small = fall < 1e-9
    safe_fall = np.where(small, 1.0, fall)
    grow = np.where(small, 1.0, np.expm1(safe_fall) / safe_fall)
    shrink = np.where(small, 1.0, -np.expm1(-safe_fall) / safe_fall)
    rise = np.exp(fall)
    w = water[index]
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = store / np.maximum(level[index], tiny)
        below = level[index] * np.tanh(rate[index] + np.arctanh(np.minimum(ratio, 1.0 - 1e-15)))
        above = level[index] / np.tanh(
            rate[index] + np.arctanh(np.minimum(1.0 / np.maximum(ratio, tiny), 1.0 - 1e-15)))
        filled = np.where(ratio < 1.0, below, above)
        drawn = store / (rise[index] + pull[index] * store * grow[index])
        held = pull[index] * store * shrink[index]
        given = fall[index] * np.where(pull[index] > tiny,
                                       np.log1p(held) / np.where(pull[index] > tiny, pull[index], 1.0),
                                       store * shrink[index])
    after = np.clip(np.where(wet[index], filled, drawn), 0.0, capacity)
    ran_off = np.where(wet[index], gain[index] - (after - store), store - after - given)
    ran_off = np.clip(ran_off, 0.0, w)
    return after, w + store - after - ran_off, ran_off


def test_a_step_takes_each_cells_own_branch_and_the_same_numbers():
    from world.soil_water import _saturated_steps
    rng = np.random.default_rng(11)
    n = 5000
    water = rng.gamma(0.6, 40.0, (4, n))
    demand = rng.gamma(2.0, 25.0, (4, n))
    water[:, :7] = 0.0
    demand[:, 7:15] = 0.0
    capacity = rng.uniform(10.0, 300.0, n)
    step = _saturated_steps(water, demand, capacity)
    for index in range(4):
        # Stores below, at and above each cell's level, empty and full.
        store = capacity * rng.choice([0.0, 0.2, 0.7, 1.0, 1.3], n) * rng.uniform(0.5, 1.5, n)
        got = step(index, store)
        want = _whole_plane_step(water, demand, capacity, index, store)
        assert all(a.tobytes() == b.tobytes() for a, b in zip(got, want))
