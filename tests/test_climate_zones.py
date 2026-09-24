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
from world.brief import normalize_brief, read_thesis
from world.climate_zones import apply_zones, describe_zone, zone_fields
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
        {"climate": "desert", "where": "centre", "size": "large"}])
    assert report["applied"]
    assert climate.precip_annual[45, 90] < 250.0     # a desert, not a steppe
    assert climate.precip_annual[5, 5] == 900.0      # the sea is the model's
    assert climate.precip_annual[22, 42] > 600.0     # the far coast barely moves


def test_a_described_region_can_name_a_climate_or_seal_its_ground():
    desert = region_briefs.read_brief("a desert of red dunes")
    assert desert["climate"] == "desert"
    city = region_briefs.read_brief("my manmade city, all stone")
    assert city["hydrology"] == "sealed"
    grid, land = _continent()
    brief = {"shape": "circle", "lat": 0.0, "lon": 0.0, "radius_km": 800.0,
             "text": "a manmade city"}
    sealed = region_briefs.sealed_mask(grid, [brief])
    assert sealed is not None and sealed.any()
    masks, climates = region_briefs.climate_masks(
        grid, [dict(brief, text="sand sea")])
    assert climates == ["desert"] and masks[0].any()


def test_both_pipelines_place_the_zones_and_hydrology_honours_sealed_ground():
    generate = (ROOT / "generate.py").read_text(encoding="utf-8")
    override = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    hydrology = (ROOT / "world" / "hydrology.py").read_text(encoding="utf-8")
    assert "load_zones(cfg.out_dir)" in generate
    assert "load_zones(cfg.out_dir)" in override
    assert "sealed=sealed_ground" in override
    assert "contributes = self.land if self.sealed is None" in hydrology
