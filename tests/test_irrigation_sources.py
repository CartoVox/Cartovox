"""Oases, springs and flooding rivers water fields beside reliable rivers and lakes."""
from types import SimpleNamespace

import numpy as np
import pytest

from world import species_ranges as sr
from world.decision_maps import (
    IRRIGATION_AVAILABILITY_MM_YEAR, OASIS_REACH_KM, SEASONAL_IRRIGATION_CREDIT,
    groundwater_sources, growing_season_scores, irrigated_cells, irrigation_classes,
    irrigation_credit, irrigation_source_at, seasonal_rivers)
from tests.test_habitat_geometry import fields

OASIS = (8, 10)
FLOOD = (8, 25)


def dry_world(shape=(18, 36)):
    """A rainless plain over thin rock, one oasis hollow and one flooding river."""
    f = fields(shape)
    f["precip_annual"][:] = 0
    f["aridity"] = np.full(shape, 0.1, np.float32)
    f["depth_to_water_m"] = np.full(shape, 40.0, np.float32)
    f["aquifer_thickness_m"] = np.full(shape, 400.0, np.float32)
    f["salt_pan"] = np.zeros(shape, bool)
    f["channel_regime_id"] = np.zeros(shape, np.int8)
    f["discharge_peak_m3s"] = np.zeros(shape, np.float32)
    # The oasis: the water table comes within 5 m here, 9 m around it.
    r, c = OASIS
    f["depth_to_water_m"][r - 1:r + 2, c - 1:c + 2] = 9.0
    f["depth_to_water_m"][OASIS] = 5.0
    # The flood: a river that runs low in its dry season and high in its wet.
    f["is_river"][FLOOD] = True
    f["channel_regime_id"][FLOOD] = 2
    f["discharge_min_m3s"][FLOOD] = 1.0
    f["discharge_peak_m3s"][FLOOD] = 400.0
    return f


def test_an_oasis_is_where_shallow_groundwater_comes_out_on_dry_ground():
    f = dry_world()
    sources = groundwater_sources(f)
    assert sources[OASIS]
    # Its shallow neighbours are not points of their own, the deep plain is nothing.
    assert int(sources.sum()) == 1
    for name, value in (("aridity", 1.2), ("aquifer_thickness_m", 150.0),
                        ("depth_to_water_m", 13.0), ("salt_pan", True)):
        changed = {**f, name: f[name].copy()}
        changed[name][OASIS] = value
        assert not groundwater_sources(changed)[OASIS], name
    # A world saved without the aquifer fields has no oasis.
    assert not groundwater_sources({k: v for k, v in f.items()
                                    if k != "depth_to_water_m"}).any()


def test_dry_ground_beside_the_sea_is_a_sabkha_not_an_oasis():
    f = dry_world()
    r, c = OASIS
    # The sea one cell away: the shallow water is the sea's wedge.
    f["land"] = f["land"].copy()
    f["land"][r + 1, c + 1] = False
    assert not groundwater_sources(f)[OASIS]
    # Two cells away it is inland, and an oasis again.
    f["land"][r + 1, c + 1] = True
    f["land"][r + 2, c + 2] = False
    assert groundwater_sources(f)[OASIS]


def test_a_river_that_floods_but_runs_low_is_seasonal_not_reliable():
    f = dry_world()
    assert seasonal_rivers(f)[FLOOD]
    weak = {**f, "discharge_peak_m3s": f["discharge_peak_m3s"].copy()}
    weak["discharge_peak_m3s"][FLOOD] = 29.0
    assert not seasonal_rivers(weak)[FLOOD]
    reliable = {**f, "discharge_min_m3s": f["discharge_min_m3s"].copy(),
                "channel_regime_id": f["channel_regime_id"].copy()}
    reliable["discharge_min_m3s"][FLOOD] = 12.0
    reliable["channel_regime_id"][FLOOD] = 1
    assert not seasonal_rivers(reliable)[FLOOD]
    assert irrigation_classes(reliable, radius_km=6100.0)[FLOOD] == 1


def test_classes_credit_and_reach():
    f = dry_world()
    classes = irrigation_classes(f, radius_km=6100.0)
    assert classes[OASIS] == 2 and classes[FLOOD] == 3
    # On a coarse grid each waters its own cell only.
    assert int((classes == 2).sum()) == 1 and int((classes == 3).sum()) == 1
    credit = irrigation_credit(f, radius_km=6100.0)
    assert credit[OASIS] == 1.0 and credit[FLOOD] == SEASONAL_IRRIGATION_CREDIT
    assert credit.sum() == 1.0 + SEASONAL_IRRIGATION_CREDIT
    watered = irrigated_cells(f, radius_km=6100.0)
    assert watered[OASIS] and not watered[FLOOD]
    # On a small enough planet the oasis waters its neighbours within 8 km.
    small = irrigation_classes(f, radius_km=40.0)
    lat = np.deg2rad(90.0 - (OASIS[0] + 0.5) * 10.0)
    east_km = 2 * np.pi * 40.0 * np.cos(lat) / 36
    assert east_km < OASIS_REACH_KM
    assert small[OASIS[0], OASIS[1] + 1] == 2


def test_the_source_at_a_cell_is_the_strongest_in_reach():
    f = dry_world()
    assert irrigation_source_at(f, *OASIS, radius_km=6100.0) == {
        "kind": "oasis", "row": OASIS[0], "col": OASIS[1], "distance_km": 0.0}
    assert irrigation_source_at(f, *FLOOD, radius_km=6100.0)["kind"] == "seasonal"
    assert irrigation_source_at(f, 2, 2, radius_km=6100.0) is None


def test_the_calendar_reads_full_and_partial_credit():
    shape = (1, 4)
    common = dict(
        temperatures=np.full((1, *shape), 20.0), precipitation=np.zeros((1, *shape)),
        fertility=np.full(shape, 0.8), depth_m=np.full(shape, 2.0),
        drainage=np.full(shape, 0.65), rockiness=np.zeros(shape), slope=np.zeros(shape),
        groundwater_mm=np.zeros(shape), surface_access=np.zeros(shape),
        too_cold=np.zeros(shape, bool))
    credit = np.array([[0.0, 0.5, 1.0, 1.0]])
    graded = growing_season_scores(irrigated=credit, **common)["scores"][0, 0]
    boolean = growing_season_scores(
        irrigated=np.array([[False, False, True, True]]), **common)["scores"][0, 0]
    assert graded[0] < graded[1] < graded[2] == graded[3]
    # True reads as a full credit, exactly as before.
    np.testing.assert_array_equal(boolean[[0, 2, 3]], graded[[0, 2, 3]])
    # Rain above the credit is not lowered by it.
    wet = dict(common, precipitation=np.full((1, *shape), 450.0))
    np.testing.assert_array_equal(
        growing_season_scores(irrigated=np.array([[0.0, 0.5, 0.0, 0.0]]), **wet)["scores"][0, 0, :2],
        growing_season_scores(**wet)["scores"][0, 0, :2])


@pytest.mark.parametrize("crop", ["wheat", "barley"])
def test_cereals_grow_at_an_oasis_and_partly_on_the_flood(crop):
    f = dry_world()
    f["precip_annual"][:] = 100.0
    h = sr.Habitat(f)
    row = sr.species_by_id(crop)
    rain_only = {k: v for k, v in row.items() if k not in ("water", "id")}
    fit = h.suitability(row)
    for cell, credit in ((OASIS, 1.0), (FLOOD, SEASONAL_IRRIGATION_CREDIT)):
        lifted = {**f, "precip_annual": f["precip_annual"].copy()}
        lifted["precip_annual"][cell] = credit * IRRIGATION_AVAILABILITY_MM_YEAR
        assert fit[cell] == sr.Habitat(lifted).suitability(rain_only)[cell]
    # Half the canal's water is still the 300 mm/year a dry-farmed cereal can live on.
    assert fit[OASIS] >= fit[FLOOD] > h.suitability(rain_only)[FLOOD]
    assert fit[2, 2] == h.suitability(rain_only)[2, 2]


def test_the_date_palm_grows_at_an_oasis():
    f = dry_world()
    for name, value in (("temp_annual", 26.0), ("temp_warmest", 34.0), ("temp_coldest", 15.0)):
        f[name][:] = value
    f["soil_drainage"][:] = 0.7
    palm = sr.Habitat(f).suitability(sr.species_by_id("date_palm"))
    assert palm[OASIS] > 0.0
    assert palm[2, 2] == 0.0
    # A flooding river is not water a palm grove can stand in all year.
    assert palm[FLOOD] == 0.0


def test_towns_value_water_they_can_draw_on_all_year():
    from world.civilization import Civilization
    f = dry_world()
    hydro = SimpleNamespace(
        is_river=f["is_river"], lake=f["lake"], discharge_min_m3s=f["discharge_min_m3s"],
        channel_regime_id=f["channel_regime_id"], salt_pan=f["salt_pan"],
        discharge_peak_m3s=f["discharge_peak_m3s"])
    civ = Civilization.__new__(Civilization)
    civ.g = SimpleNamespace(radius_km=6100.0)
    civ.land, civ.hydro, civ.aridity = f["land"], hydro, f["aridity"]
    civ.groundwater = {"depth_to_water_m": f["depth_to_water_m"],
                       "saturated_thickness_m": f["aquifer_thickness_m"]}
    credit = civ._irrigation_credit()
    assert credit[OASIS] == 1.0 and credit[FLOOD] == SEASONAL_IRRIGATION_CREDIT
    np.testing.assert_array_equal(credit, irrigation_credit(f, radius_km=6100.0))
    # Without the aquifers no oasis waters a field.
    civ = Civilization.__new__(Civilization)
    civ.g = SimpleNamespace(radius_km=6100.0)
    civ.land, civ.hydro, civ.aridity, civ.groundwater = f["land"], hydro, f["aridity"], None
    assert civ._irrigation_credit()[OASIS] == 0.0


def test_settlement_suitability_prefers_water_drawn_on_all_year():
    from dataclasses import replace
    from world.biomes import BIOME_INDEX
    from world.civilization import Civilization, RELIABLE_WATER_SHARE
    from world.config import CONFIG
    from world.sphere import Grid
    width, height = 40, 20
    shape = (height, width)
    grid = Grid(width, height, CONFIG.radius_km)
    seasons = {str(i): {"temperature": np.full(shape, t)}
               for i, t in enumerate((9.0, 16.0, 23.0, 15.0))}
    climate = SimpleNamespace(
        temp_annual=np.full(shape, 16.0), temp_coldest=np.full(shape, 5.0),
        temp_warmest=np.full(shape, 25.0), precip_annual=np.full(shape, 850.0), seasons=seasons)
    river = np.zeros(shape, bool)
    river[:, 10] = True
    hydro = SimpleNamespace(
        max_slope=np.full(shape, 0.006), discharge_m3yr=np.full(shape, 2.0e8),
        drainage_km2=np.full(shape, 4000.0), water=np.zeros(shape, bool), tides=None,
        is_river=river, lake=np.zeros(shape, bool),
        discharge_min_m3s=np.where(river, 20.0, 0.0).astype(np.float32),
        channel_regime_id=river.astype(np.int8))
    surface = SimpleNamespace(
        fertility=np.full(shape, 0.62), rockiness=np.full(shape, 0.18),
        drainage=np.full(shape, 0.70), soil_depth_m=np.full(shape, 1.8))
    civ = Civilization(
        grid, replace(CONFIG, width=width, height=height), np.full(shape, 250.0),
        np.ones(shape, bool), climate, hydro,
        np.full(shape, BIOME_INDEX["temperate_grass"], np.int16), np.zeros(shape),
        np.full(shape, 1.0), surface=surface)
    suitability = civ.score()
    assert RELIABLE_WATER_SHARE > 0
    np.testing.assert_array_equal(civ.components["reliable_water"][:, 10], 1.0)
    assert not civ.components["reliable_water"][:, 25].any()
    assert float(suitability[:, 10].mean()) > float(suitability[:, 25].mean())


def _oasis_civilization(groundwater=True, aridity=None):
    from world.civilization import Civilization
    f = dry_world()
    if aridity is not None:
        f["aridity"][:] = aridity
    hydro = SimpleNamespace(
        is_river=f["is_river"], lake=f["lake"], discharge_min_m3s=f["discharge_min_m3s"],
        channel_regime_id=f["channel_regime_id"], salt_pan=f["salt_pan"],
        discharge_peak_m3s=f["discharge_peak_m3s"])
    civ = Civilization.__new__(Civilization)
    civ.g = SimpleNamespace(radius_km=6100.0)
    civ.land, civ.hydro, civ.aridity = f["land"], hydro, f["aridity"]
    civ.groundwater = ({"depth_to_water_m": f["depth_to_water_m"],
                        "saturated_thickness_m": f["aquifer_thickness_m"]}
                       if groundwater else None)
    civ.suitability = np.full(f["land"].shape, 0.3)
    return civ


def test_a_desert_oasis_lifts_only_the_town_tier_score():
    from world.civilization import OASIS_TOWN_BONUS
    civ = _oasis_civilization()
    score = civ._town_score()
    oasis = OASIS[0] * civ.land.shape[1] + OASIS[1]
    assert OASIS_TOWN_BONUS > 0 and score[oasis] == pytest.approx(0.3 + OASIS_TOWN_BONUS)
    # Only the oasis: not the flooding river, not the plain; and the
    # suitability the capitals and regional centres are chosen on is untouched.
    assert np.count_nonzero(score > 0.3) == 1
    assert (civ.suitability == 0.3).all()
    # Without the aquifers there is no oasis to stop at.
    assert (_oasis_civilization(groundwater=False)._town_score() == 0.3).all()
    # A spring in the steppe is a well, not a stop: the bonus fades out
    # across the desert's edge, half on Köppen's desert line.
    for aridity, share in ((0.4, 1.0), (0.5, 0.5), (0.6, 0.0), (0.9, 0.0)):
        civ = _oasis_civilization(aridity=aridity)
        assert civ._irrigation_classes()[OASIS] == 2
        assert civ._town_score()[oasis] == pytest.approx(0.3 + share * OASIS_TOWN_BONUS)


@pytest.mark.parametrize("cell,kind", [(OASIS, "oasis"), (FLOOD, "seasonal")])
def test_the_inspector_says_could_until_a_settlement_farms_the_ground(tmp_path, cell, kind):
    """The audit: a world with no towns read "Irrigated from the Rasiduat-Ahr:
    fields are watered in any season short of rain"; the reading is what the
    water could do, and says so until a settlement stands within reach."""
    from world.cell_inspector import FIELDS_REACH_KM, _farmed, _irrigation_reading
    f = dry_world()
    data = SimpleNamespace(files=list(f), saved=f)
    shape = f["land"].shape
    read = lambda farmed: _irrigation_reading(  # noqa: E731
        str(tmp_path), {}, data, *cell, shape, 6100.0, {}, farmed=farmed)
    potential, worked = read(False), read(True)
    assert potential["kind"] == worked["kind"] == kind
    assert potential["farmed"] is False and worked["farmed"] is True
    assert "No settlement farms it yet." in potential["text"]
    assert "could be" in potential["text"].lower() or "possible" in potential["text"]
    assert "No settlement" not in worked["text"]
    assert not any(claim in potential["text"] for claim in (
        "fields are watered", "waters its fields", "crops are sown"))
    # Fields reach a few hours' walk, or a neighbouring cell on a coarse grid.
    assert _farmed(FIELDS_REACH_KM, (720, 1440), 5606.0) and not _farmed(None, shape, 6100.0)
    assert not _farmed(FIELDS_REACH_KM * 3, (720, 1440), 5606.0)
    assert _farmed(1000.0, (18, 36), 6100.0)
