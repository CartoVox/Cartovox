"""The audit brief's most basic clauses: number-first shares and plate counts,
pairs of continents, and leaving towns and realms for later.

"With 70% ocean, 30% land, five main continents and nine major tectonic
plates" was listed as Not understood; story sentences with the same words
must stay unread or be reported, never set.
"""
import pytest

from world import brief as B


def _settings(reading):
    return {key: value for cue in reading["cues"] if cue["kind"] == "setting"
            for key, value in cue["value"].items()}


@pytest.mark.parametrize(("thesis", "land"), [
    ("A world with 30% land.", 0.30),
    ("70% ocean and a few mountains.", 0.30),
    ("Seas cover the rest; 42 percent land.", 0.42),
    ("Some 25 per cent of the surface is land.", 0.25),
    ("A planet of 80% water.", 0.20),
])
def test_a_share_of_land_or_water_sets_land_coverage(thesis, land):
    assert _settings(B.read_thesis(thesis))["target_land_fraction"] == pytest.approx(land)


def test_two_shares_that_agree_are_one_request_and_two_that_do_not_are_said():
    agree = B.read_thesis("With 70% ocean, 30% land.")
    assert _settings(agree) == {"target_land_fraction": 0.3}
    assert [echo["same"] for echo in agree["echoes"]] == [True]
    rows = agree["ledger"]["rows"]
    assert [[item["state"] for item in row["items"]] for row in rows] == [["set"]]
    clash = B.read_thesis("70% ocean, 40% land.")
    assert [echo["same"] for echo in clash["echoes"]] == [False]
    assert clash["ledger"]["counts"]["conflict"] == 1


@pytest.mark.parametrize(("thesis", "plates"), [
    ("Nine major tectonic plates.", 9),
    ("A world of 9 plates drifting apart.", 9),
    ("The crust breaks into twelve plates.", 12),
    ("Twenty-one lithospheric plates.", 21),
])
def test_a_count_of_tectonic_plates_sets_the_plate_count(thesis, plates):
    assert _settings(B.read_thesis(thesis))["n_plates"] == plates


@pytest.mark.parametrize("thesis", [
    "30% of the people live in cities.",
    "Nine of the plates were broken.",
    "Servants carried nine plates to the table.",
    "A great island of radius 1200 km.",
    "The year of 300 days of rain.",
    "Maybe 30% land.",
    "Between 30 to 40% land.",
    "A 30% landslide of votes.",
])
def test_story_numbers_are_never_set(thesis):
    reading = B.read_thesis(thesis)
    assert not {"target_land_fraction", "n_plates", "radius_km",
                "year_length_days"} & set(_settings(reading))


@pytest.mark.parametrize(("thesis", "reported"), [
    ("Servants carried nine plates to the table.", "nine tectonic plates"),
    ("Maybe 30% land.", "one share"),
    ("A world of 120% land.", "land coverage runs from"),
    ("A great island of radius 1200 km.", "planet radius 1200 km"),
    ("The year of 300 days of rain.", "year length 300 days"),
])
def test_a_number_it_will_not_set_is_reported(thesis, reported):
    assert any(reported in note for note in B.read_thesis(thesis)["unsupported"])


def test_continental_pairs_and_an_isolated_continent_are_zones():
    reading = B.read_thesis(
        "Five main continents, arranged as two continental pairs and an "
        "isolated smaller temperate continent.")
    zones = next(cue for cue in reading["cues"] if "continent_zones" in cue["value"])
    assert zones["value"] == {"continent_zones": 3, "continent_cold_zones": 0,
                              "continent_isolated_zones": 1}
    # Five continents in all: the pairs agree with the count, and say nothing
    # about a continent's climate.
    assert not any("makes" in note for note in reading["unsupported"])
    assert not any(cue["field"] == "climate.temperature" for cue in reading["cues"])
    items = [item for row in reading["ledger"]["rows"] for item in row["items"]
             if item.get("field", "").startswith("settings.continent_")]
    assert items and items[0]["state"] == "pending"


def test_pairs_that_disagree_with_the_count_say_so():
    reading = B.read_thesis("Six continents in two continental pairs and an isolated continent.")
    assert any("makes 5 continents, not 6" in note for note in reading["unsupported"])
    plain = B.read_thesis("Two pairs of continents and a third continent.")
    zones = next(cue for cue in plain["cues"] if "continent_zones" in cue["value"])
    assert zones["value"]["continent_isolated_zones"] == 0
    assert B.read_thesis("The dancers formed two pairs.")["cues"] == []


@pytest.mark.parametrize("thesis", [
    "Generate the physical world first; leave settlements and realms for us to place later.",
    "We will place the towns ourselves.",
    "Leave the realms for later.",
])
def test_leaving_towns_and_realms_for_later_is_the_authored_civilisation(thesis):
    reading = B.read_thesis(thesis)
    assert _settings(reading) == {"civilisation": "authored", "realm_source": "authored"}
    cue = next(cue for cue in reading["cues"] if cue["kind"] == "setting")
    assert cue["keyword_preview"] is False


@pytest.mark.parametrize("thesis", [
    "Don't leave the towns for later.",
    "The dragon left the towns burning.",
    "Maybe leave the towns for later.",
])
def test_story_and_uncertain_deferrals_set_nothing(thesis):
    assert "civilisation" not in _settings(B.read_thesis(thesis))


def test_the_audit_brief_now_reads_its_opening_clauses():
    from tests.test_brief_counts_in_context import ELARIS
    rows = {row["text"]: [item["state"] for item in row["items"]]
            for row in B.read_thesis(
                ELARIS + " Generate the physical world first; leave settlements "
                "and realms for us to place later.")["ledger"]["rows"]}
    assert rows["with 70% ocean, 30% land"] == ["set"]
    assert rows["five main continents and nine major tectonic plates"] == ["pending", "pending"]
    assert "unread" not in rows["leave settlements and realms for us to place later"]
