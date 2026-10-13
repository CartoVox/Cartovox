"""Waste qualifiers retain their authored meaning across Create and regions."""
import copy
from types import SimpleNamespace

import numpy as np
import pytest

from world.brief import compile_brief, normalize_brief, read_thesis, rule_wetness
from world.region_briefs import (climate_masks, explain, normalise_region,
                                paint_fantasy, read_description, region_mask)


@pytest.mark.parametrize("word", ["waste", "wastes", "wasteland", "wastelands", "dry wastes"])
def test_ordinary_wastes_agree_on_physical_dry_land(word):
    reading = read_description(word)
    assert reading["climate"] == "desert" and reading["fantasy"] == ""
    cues = read_thesis(word)["cues"]
    assert [(cue["field"], cue["value"]) for cue in cues] == [("climate.wetness", "arid")]
    for key, expected in (("must_have", "arid"), ("prefer", "arid"), ("avoid", "lush")):
        assert rule_wetness(normalize_brief({key: [word]}))["value"] == expected


@pytest.mark.parametrize("qualifier,fantasy,climate", [
    ("blighted", "blightland", ""), ("cursed", "blightland", ""),
    ("ashen", "ashland", ""), ("ash", "ashland", ""), ("frozen", "frostbound", "cold"),
    ("frostbound", "frostbound", "cold"), ("icebound", "frostbound", "cold"),
    ("glacial", "frostbound", "cold"), ("frostbitten", "frostbound", "cold"),
    ("glass", "glasswaste", ""),
])
@pytest.mark.parametrize("noun", ["waste", "wastes", "wasteland", "wastelands"])
def test_qualifiers_do_not_also_request_an_unrelated_desert(qualifier, fantasy, climate, noun):
    text = f"{qualifier} {noun}"
    region = read_description(text)
    assert (region["fantasy"], region["climate"]) == (fantasy, climate)
    assert len(region["understood"]) == 1
    assert all(cue["field"] != "climate.wetness" for cue in read_thesis(text)["cues"])
    for key in ("must_have", "prefer", "avoid"):
        assert rule_wetness(normalize_brief({key: [text]}))["value"] is None


@pytest.mark.parametrize("word,theme", [("ashen", "theme_volcanic"), ("ash", "theme_volcanic"), ("blighted", "theme_blight")])
@pytest.mark.parametrize("negative", ["No", "Not", "Without", "Avoid"])
def test_explicit_theme_qualifier_and_its_negation_stay_the_way_round_written(word, theme, negative):
    cue = next(c for c in read_thesis(f"{word} wastes")["cues"] if c["kind"] == "setting")
    assert cue["value"][theme] is True
    denied = read_thesis(f"{negative} {word} wastes.")["cues"]
    assert len(denied) == 1 and denied[0]["value"] == {theme: False}
    assert denied[0]["evidence"] == f"{negative.lower()} {word} wastes"
    assert denied[0]["agrees"] is False
    regional = read_description(f"{negative} {word} wastes.")
    assert regional["fantasy"] == regional["climate"] == ""
    for key in ("must_have", "prefer", "avoid"):
        assert rule_wetness(normalize_brief({key: [f"{negative} {word} wastes"]}))["value"] is None


@pytest.mark.parametrize("text", ["no wastes", "without frozen wastes", "not ashen wastes", "avoid blighted wastelands"])
def test_negative_waste_region_requests_remain_prose_instead_of_positive_places(text):
    reading = read_description(text)
    assert reading["text"] == text
    assert reading["fantasy"] == reading["climate"] == ""
    assert reading["understood"] == [] and reading["unread"]
    assert "stays as written" in explain(reading)


@pytest.mark.parametrize("qualifier", ["frozen", "glacial", "frostbound", "frostbitten", "icebound"])
@pytest.mark.parametrize("negative", ["No", "Not", "Without", "Avoid", "Never"])
@pytest.mark.parametrize("article", ["", "a ", "any "])
def test_rejected_cold_wastes_request_neither_positive_cold_nor_inverse_warm(qualifier, negative, article):
    text = f"{negative} {article}{qualifier} wastes."
    region = read_description(text)
    assert region["fantasy"] == region["climate"] == ""
    assert not read_thesis(text)["cues"]
    for key in ("must_have", "prefer", "avoid"):
        assert rule_wetness(normalize_brief({key: [text]}))["value"] is None


def test_rejected_cold_waste_does_not_outvote_independent_positive_temperature_or_rewrite_prose():
    raw = {"thesis": "Not frozen wastes. A cold world with warm shores.",
           "climate": {"temperature": "warm"}}
    original = copy.deepcopy(raw)
    reading = read_thesis(raw["thesis"], raw)
    temperature = [cue for cue in reading["cues"] if cue["field"] == "climate.temperature"]
    assert len(temperature) == 1
    assert (temperature[0]["value"], temperature[0]["evidence"]) == ("cold", "cold")
    assert raw == original
    assert any(echo["evidence"] == "warm" for echo in reading["echoes"])
    # The correction is specific to rejected waste phrases; this general
    # temperature wording retains the existing reader's interpretation.
    assert next(c for c in read_thesis("Not a cold planet.")["cues"]
                if c["field"] == "climate.temperature")["value"] == "cold"


def test_separate_dry_words_and_local_frozen_zones_retain_their_existing_meaning():
    cues = read_thesis("Frozen wastes and dry deserts.")["cues"]
    assert next(c for c in cues if c["field"] == "climate.wetness")["evidence"] == "deserts"
    local = read_thesis("Frozen wastes in the north.")["cues"]
    assert [(c["field"], c["value"]["climate"]) for c in local] == [("climate_zones.cold.north", "cold")]


@pytest.mark.parametrize("noun", ["waste", "wastes", "wasteland", "wastelands"])
def test_placed_waste_zones_preserve_the_explicit_climate(noun):
    for prefix, wanted in (("", "desert"), ("frozen ", "cold"), ("glacial ", "cold"), ("frostbitten ", "cold")):
        cues = read_thesis(f"{prefix}{noun} in the north.")["cues"]
        assert [(c["field"], c["value"]["climate"]) for c in cues] == [(f"climate_zones.{wanted}.north", wanted)]
    for prefix in ("ashen", "blighted"):
        cues = read_thesis(f"{prefix} {noun} in the north.")["cues"]
        assert all(not c["field"].startswith(("climate.wetness", "climate_zones.desert")) for c in cues)


def test_reading_preserves_prose_and_deliberate_controls_until_application():
    raw = {"thesis": "Blighted wastes and frozen wastes.",
           "climate": {"wetness": "lush"}, "magic": {"prevalence": "absent"}}
    before = copy.deepcopy(raw)
    initial = vars(compile_brief(raw, seed=3, width=180, height=90)[0]).copy()
    read_thesis(raw["thesis"], raw)
    assert raw == before
    assert vars(compile_brief(raw, seed=3, width=180, height=90)[0]) == initial
    assert initial["fantasy_enabled"] is False


@pytest.mark.parametrize("text,climate_kind", [("waste", "desert"), ("frozen waste", "cold"), ("blighted waste", "")])
def test_applied_region_changes_only_its_footprint_and_preserves_explicit_blight(text, climate_kind):
    from world.card_climate import _PRECIP_FIELDS, _TEMP_FIELDS
    from world.climate_zones import apply_zones
    from world.config import CONFIG
    from world.fantasy import FANTASY_INDEX
    from world.reference_worlds import tilted_plane
    from world.sphere import Grid

    reference = tilted_plane()
    grid = Grid(65, 33, 6371)
    land = reference.fields["land"]
    region = normalise_region({"id": "authored", "shape": "circle", "lat": 0, "lon": 0,
                               "radius_km": 1600, "text": text})
    footprint = region_mask(grid, region)
    fields = {name: np.full(land.shape, 20.) for name in _TEMP_FIELDS}
    fields.update({name: np.full(land.shape, 1200.) for name in _PRECIP_FIELDS})
    fields["precip_warm_half_share"] = np.full(land.shape, .5)
    climate = SimpleNamespace(**copy.deepcopy(fields))
    masks, climates = climate_masks(grid, [region])
    assert climates == ([climate_kind] if climate_kind else [])
    apply_zones(climate, grid, land, [], cfg=CONFIG, masks=masks, mask_climates=climates, seed=3)
    for name, original in fields.items():
        np.testing.assert_array_equal(getattr(climate, name)[~footprint], original[~footprint])
    if climate_kind:
        assert any(np.any(getattr(climate, name)[footprint] != fields[name][footprint]) for name in fields)
    fantasy = np.zeros(land.shape, dtype=np.int16)
    paint_fantasy(grid, fantasy, [region], land)
    assert not fantasy[~footprint].any()
    if text == "blighted waste":
        assert np.all(fantasy[footprint] == FANTASY_INDEX["blightland"])
    if text == "waste":
        assert not fantasy.any()
