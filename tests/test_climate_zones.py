"""Climates with a place (tester round 2026-09-23).

"When I say there is a large desert in the center of the continent (which is
the main location in the world), it never inserts a desert." The reading
offered an arid planet instead. A climate with a place and a size is a zone:
the thesis proposes it, the brief keeps it, and generation resolves it on the
land it builds. A described region can name one too, and "manmade city"
seals its ground so no river rises there.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from world import region_briefs
from world.biomes import koppen_offset
from world.brief import normalize_brief, read_thesis
from world.climate_zones import apply_zones, describe_zone, zone_fields
from world.config import CONFIG
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]


def _cues(text, brief=None):
    return {cue["field"]: cue for cue in read_thesis(text, brief)["cues"]}


def test_the_testers_sentence_proposes_one_desert_not_an_arid_planet():
    cues = _cues("There is a large desert in the center of the continent, "
                 "which is the main location in the world.")
    assert "climate.wetness" not in cues
    zone = cues["climate_zones.desert.centre"]
    assert zone["value"] == {"climate": "desert", "where": "centre",
                             "size": "large"}
    assert zone["label"] == describe_zone(zone["value"])
    assert zone["agrees"] is False


def test_other_ways_of_saying_it():
    assert "climate_zones.desert.centre" in _cues(
        "The heart of the continent is a vast desert.")
    assert "climate_zones.desert.centre" in _cues("A desert interior.")
    assert "climate_zones.cold.north" in _cues("A northern tundra.")
    assert "climate_zones.wet.south" in _cues(
        "A jungle covers the south of the mainland.")
    # Without a place it is still the planet-wide request it always was.
    plain = _cues("Deserts everywhere; a parched world.")
    assert plain["climate.wetness"]["value"] == "arid"
    assert not any(field.startswith("climate_zones") for field in plain)


def test_the_brief_keeps_zones_and_the_reading_sees_them_applied():
    brief = normalize_brief({"climate_zones": [
        {"climate": "desert", "where": "centre", "size": "large"},
        {"climate": "nonsense", "where": "centre"},
        {"climate": "desert", "where": "centre", "size": "small"},
    ]})
    assert brief["climate_zones"] == [
        {"climate": "desert", "where": "centre", "size": "large"}]
    cue = _cues("A large desert in the centre of the continent.", brief)[
        "climate_zones.desert.centre"]
    assert cue["agrees"] is True


def _continent():
    grid = Grid(180, 90, 6100.0)
    land = np.zeros((90, 180), bool)
    land[20:70, 40:140] = True          # one big continent
    land[10:14, 160:170] = True         # and an islet
    return grid, land


def test_a_centre_zone_sits_inland_on_the_largest_landmass():
    grid, land = _continent()
    fields = zone_fields(grid, land, [
        {"climate": "desert", "where": "centre", "size": "large"}])
    conf = fields["moisture_confidence"]
    assert conf[45, 90] > 0.95                      # the middle
    assert conf[~land].max() == 0.0                 # never the sea
    assert conf[10:14, 160:170].max() == 0.0        # never the islet
    assert np.isnan(fields["moisture"][~land]).all()
    north = zone_fields(grid, land, [
        {"climate": "desert", "where": "north", "size": "small"}])["placed"][0]
    centre = fields["placed"][0]
    assert north["lat"] > centre["lat"] + 5


def test_applying_a_desert_dries_its_ground_and_nothing_else():
    grid, land = _continent()
    rain = np.full(land.shape, 900.0)
    climate = SimpleNamespace(precip_annual=rain.copy(),
                              temp_annual=np.full(land.shape, 18.0),
                              seasons={})
    report = apply_zones(climate, grid, land, [
        {"climate": "desert", "where": "centre", "size": "large"}], cfg=CONFIG)
    assert report["applied"]
    assert climate.precip_annual[45, 90] < 250.0     # a desert, not a steppe
    assert climate.precip_annual[5, 5] == 900.0      # the sea is the model's
    assert climate.precip_annual[22, 42] > 600.0     # the far coast barely moves


def _steered(zone, temp_c, rain_mm):
    """A uniform climate with ``zone`` applied, and Köppen's aridity after."""
    grid, land = _continent()
    climate = SimpleNamespace(precip_annual=np.full(land.shape, float(rain_mm)),
                              temp_annual=np.full(land.shape, float(temp_c)),
                              precip_warm_half_share=np.full(land.shape, 0.5),
                              seasons={})
    apply_zones(climate, grid, land, [{"climate": zone, "where": "centre",
                                       "size": "large"}], cfg=CONFIG)
    line = np.maximum(20.0 * climate.temp_annual + koppen_offset(CONFIG, climate), 60.0)
    return climate, climate.precip_annual / line


def test_a_desert_on_a_cool_continent_is_a_desert_by_the_biome_maps_own_test():
    # At 0 °C Köppen's line is 140 mm on evenly watered ground, so the
    # 150 mm a desert used to be steered to came out at 165 mm: humid.
    climate, aridity = _steered("desert", 0.0, 300.0)
    assert aridity[45, 90] < 0.5
    assert climate.precip_annual[45, 90] < 0.5 * 140.0
    # Pulled in ratio, wet cold ground dries too: a linear pull kept a tenth
    # of 600 mm, 60 mm, and came out at 92 mm, steppe.
    wet, wet_aridity = _steered("desert", 0.0, 600.0)
    assert wet_aridity[45, 90] < 0.5
    # On hot ground the line is far above 150 mm, and a desert still aims there.
    hot, hot_aridity = _steered("desert", 24.0, 900.0)
    assert hot_aridity[45, 90] < 0.5
    assert 150.0 < hot.precip_annual[45, 90] < 250.0


def test_a_painted_map_is_still_pulled_in_millimetres():
    from world.map_intent import apply_climate_intent
    land = np.ones((4, 4), bool)
    climate = SimpleNamespace(precip_annual=np.full((4, 4), 900.0),
                              temp_annual=np.full((4, 4), 10.0), seasons={})
    apply_climate_intent(climate, {"moisture": np.zeros((4, 4)),
                                   "moisture_confidence": np.ones((4, 4)),
                                   "temperature": np.full((4, 4), np.nan),
                                   "temperature_confidence": np.zeros((4, 4))},
                         land, precip_steer=0.9, precip_floor=0.05)
    np.testing.assert_allclose(climate.precip_annual, 900.0 + (150.0 - 900.0) * 0.9)


def test_a_desert_never_adds_rain_to_ground_already_drier():
    climate, aridity = _steered("desert", 24.0, 60.0)
    np.testing.assert_array_equal(climate.precip_annual, np.full((90, 180), 60.0))
    assert aridity[45, 90] < 0.5


def test_dry_country_aims_at_the_middle_of_the_steppe_band_wherever_it_lies():
    for temp_c, rain in ((-4.0, 150.0), (8.0, 700.0), (22.0, 1200.0)):
        _climate, aridity = _steered("dry", temp_c, rain)
        assert 0.5 <= aridity[45, 90] < 1.0, (temp_c, aridity[45, 90])


def test_a_described_region_can_name_a_climate_or_seal_its_ground():
    desert = region_briefs.read_description("a desert of red dunes")
    assert desert["climate"] == "desert"
    city = region_briefs.read_description("my manmade city, all stone")
    assert city["hydrology"] == "sealed"
    grid, land = _continent()
    brief = {"shape": "circle", "lat": 0.0, "lon": 0.0, "radius_km": 800.0,
             "text": "a manmade city"}
    sealed = region_briefs.sealed_mask(grid, [brief])
    assert sealed is not None and sealed.any()
    masks, climates = region_briefs.climate_masks(
        grid, [dict(brief, text="sand sea")])
    assert climates == ["desert"] and masks[0].any()


def test_the_pipeline_places_the_zones_and_hydrology_honours_sealed_ground():
    override = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    settled = (ROOT / "world" / "settled_water.py").read_text(encoding="utf-8")
    assert "load_zones(cfg.out_dir)" in override
    assert "sealed=sealed_ground" in override
    # Built ground drains into the routing (tests/test_sealed_runoff.py measures
    # it); only a hollow mostly under built ground is kept dry.
    assert "contributes = land\n" in settled and "_built_hollow(" in settled


def _cooled(zone, annual_c, coldest_c, size="large"):
    """A uniform climate with ``zone`` applied; the zone's confidence too."""
    grid, land = _continent()
    shape = land.shape
    climate = SimpleNamespace(precip_annual=np.full(shape, 800.0),
                              temp_annual=np.full(shape, float(annual_c)),
                              temp_coldest=np.full(shape, float(coldest_c)),
                              temp_warmest=np.full(shape, float(annual_c) + 2.0),
                              precip_warm_half_share=np.full(shape, 0.5),
                              seasons={"djf": {"temperature": np.full(shape, float(coldest_c))}})
    zones = [{"climate": zone, "where": "centre", "size": size}]
    apply_zones(climate, grid, land, zones, cfg=CONFIG)
    confidence = zone_fields(grid, land, zones)["confidence"][0]
    return climate, land, confidence


def test_a_cold_zone_on_the_equator_is_frozen_in_winter():
    # The ten-degree pull took a 24 °C winter to 14 °C and left the zone's
    # check failing within about 18° of the equator (2026-10-15).
    from world.climate_zones import COLD_LINE_C, COLD_MARGIN_C, CORE_CONFIDENCE
    climate, land, confidence = _cooled("cold", 26.0, 24.0)
    core = (confidence > CORE_CONFIDENCE) & land
    assert core.any()
    np.testing.assert_allclose(climate.temp_coldest[core], COLD_LINE_C - COLD_MARGIN_C)
    # Every temperature moves by the one shift, so the seasons stay the model's.
    shift = climate.temp_coldest - 24.0
    np.testing.assert_allclose(climate.temp_annual - 26.0, shift)
    np.testing.assert_allclose(climate.seasons["djf"]["temperature"] - 24.0, shift)
    assert (shift[~land] == 0.0).all()                   # the sea is the model's


def test_a_cold_zone_cools_by_no_more_than_its_limit():
    from world.climate_zones import COLD_LIMIT_C, CORE_CONFIDENCE
    climate, land, confidence = _cooled("cold", 42.0, 40.0)
    shift = climate.temp_coldest - 40.0
    assert shift.min() >= -COLD_LIMIT_C - 1e-9
    core = (confidence > CORE_CONFIDENCE) & land
    np.testing.assert_allclose(shift[core], -COLD_LIMIT_C)


def test_a_cold_zone_never_warms_anything():
    # Pulled toward its -8 °C year, a cold zone used to warm a polar zone
    # colder than that by up to eight degrees.
    for annual, coldest in ((-25.0, -40.0), (-9.0, -20.0), (0.0, -4.0), (30.0, 25.0)):
        climate, _land, _conf = _cooled("cold", annual, coldest)
        assert (climate.temp_coldest <= coldest).all(), (annual, coldest)
        assert (climate.temp_annual <= annual).all(), (annual, coldest)


def test_a_cold_zone_cools_only_as_far_as_it_needs_to():
    from world.climate_zones import CORE_CONFIDENCE, TEMP_STEER
    from world.map_intent import TEMP_LIMIT_C
    # Already colder than the aim and the year below -8 °C: left as it was.
    climate, _land, _conf = _cooled("cold", -12.0, -25.0)
    np.testing.assert_array_equal(climate.temp_coldest, np.full((90, 180), -25.0))
    # Where the ordinary pull already reaches under the line it is the pull,
    # no colder: a 2 °C year is pulled 8 degrees, the winter to -12 °C.
    climate, land, confidence = _cooled("cold", 2.0, -4.0)
    core = (confidence > 0.99) & land
    pull = np.clip((-8.0 - 2.0) * TEMP_STEER * confidence, -TEMP_LIMIT_C, 0.0)
    np.testing.assert_allclose(climate.temp_coldest[core], (-4.0 + pull)[core])
    # Where the pull falls short, just enough to reach the aim.
    climate, land, confidence = _cooled("cold", 20.0, 12.0)
    core = (confidence > CORE_CONFIDENCE) & land
    np.testing.assert_allclose(climate.temp_coldest[core], -5.0)


def test_a_cold_zones_edge_eases_out_without_a_step():
    from world.climate_zones import CORE_CONFIDENCE
    for size in ("small", "large"):
        climate, land, confidence = _cooled("cold", 26.0, 24.0, size=size)
        shift = climate.temp_coldest - 24.0
        both_ns, both_ew = land[1:] & land[:-1], land[:, 1:] & land[:, :-1]
        steps = np.concatenate([np.abs(np.diff(shift, axis=0))[both_ns],
                                np.abs(np.diff(shift, axis=1))[both_ew]])
        eased = np.concatenate([np.abs(np.diff(confidence, axis=0))[both_ns],
                                np.abs(np.diff(confidence, axis=1))[both_ew]])
        # The shift follows the zone's own soft edge, a smoothstep over its
        # outer half (steepest 1.5 / CORE_CONFIDENCE per unit of
        # confidence): no step beyond what the edge itself has.
        need = 24.0 + 5.0
        assert (steps <= need * 1.5 / CORE_CONFIDENCE * eased + 1e-9).all(), size
        # Beyond the zone's edge nothing moves, and between it and the core
        # the shift passes through every degree on the way.
        assert (shift[land & (confidence == 0.0)] == 0.0).all()
        between = -shift[land & (confidence > 0.0) & (confidence < CORE_CONFIDENCE)]
        assert ((between > 0.25 * need) & (between < 0.75 * need)).any(), size


def test_the_cooling_reaches_a_desert_inside_a_cold_zone():
    # A cold zone over a desert lowers the dryness line the desert aims under,
    # by the same shift the temperatures are given.
    from world.climate_zones import cooling_targets, dryness_targets
    grid, land = _continent()
    shape = land.shape
    climate = SimpleNamespace(precip_annual=np.full(shape, 900.0),
                              temp_annual=np.full(shape, 26.0),
                              temp_coldest=np.full(shape, 24.0),
                              precip_warm_half_share=np.full(shape, 0.5), seasons={})
    zones = [{"climate": "desert", "where": "centre", "size": "large"},
             {"climate": "cold", "where": "centre", "size": "large"}]
    fields = zone_fields(grid, land, zones)
    plain = dryness_targets(CONFIG, climate, fields, land)
    fields["temperature_cooling_c"] = cooling_targets(climate, fields, land)
    cooled = dryness_targets(CONFIG, climate, fields, land)
    assert cooled[45, 90] < plain[45, 90]


def test_zones_without_cold_carry_no_cooling():
    from world.climate_zones import cooling_targets
    grid, land = _continent()
    climate = SimpleNamespace(temp_annual=np.full(land.shape, 26.0),
                              temp_coldest=np.full(land.shape, 24.0))
    for zone in ("desert", "dry", "wet", "warm"):
        fields = zone_fields(grid, land, [{"climate": zone, "where": "centre",
                                           "size": "large"}])
        assert cooling_targets(climate, fields, land) is None, zone
