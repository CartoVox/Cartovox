"""Counts in context, dismissals, manual values and the requirement ledger.

An author-experience audit (22 October 2026) wrote "five main continents"
and later "Two continents are large, one medium and two smaller". The
reading proposed exactly two continents and a twin-continent land shape,
called the description Good, and offered the wrong count again in Apply all
after the author had set five by hand.
"""
import numpy as np
import pytest

from world import brief as B
from world.generation_inputs import inputs_hash
from world.metrics import author_rule_spec, structural_metrics
from world.sphere import Grid
from world.story_contract import continent_reading
from world.thesis_ledger import clause_spans, with_outcomes

ELARIS = (
    "Elaris is a habitable rocky moon of the gas giant Vaelor, with 70% "
    "ocean, 30% land, five main continents and nine major tectonic plates. "
    "Two continents are large, one medium and two smaller, arranged as two "
    "continental pairs and an isolated smaller temperate continent. One pair "
    "is separating and the other is approaching collision, with both pairs "
    "still separate. Land has a modest northern majority; the south pole is "
    "land and the north pole is ocean. Mixed coasts, large inland seas and "
    "archipelagos provide some island routes, with at least one broad "
    "open-ocean gap.")


def _cue(reading, field):
    return next((cue for cue in reading["cues"] if cue["field"] == field), None)


# --- counts in context ---------------------------------------------------------

def test_the_audit_brief_reads_five_continents_ranked_by_size():
    reading = B.read_thesis(ELARIS)
    count = _cue(reading, "must_have.continent_count")
    assert count["rule"] == "exactly 5 major continents"
    assert count["evidence"] == "five main continents"
    # Not a pair of continents, and not a twin-continent land shape.
    assert not any(cue["field"] == "topology.archetype" for cue in reading["cues"])
    sizes = _cue(reading, "prefer.continent_size_ratio")
    assert sizes["rule"] == "graded continent sizes" and sizes["approximate"]
    assert sizes["evidence"].startswith("Two continents are large")
    # Archipelagos beside a stated count are islands among the continents.
    assert _cue(reading, "prefer.island_count")["rule"] == "many islands"
    assert _cue(reading, "must_have.inland_sea") is not None
    # Hemisphere and poles become measured Prefer checks.
    assert _cue(reading, "prefer.northern_land_share")["rule"] == "northern land majority"
    assert _cue(reading, "prefer.south_pole_land_share")["rule"] == "land at the south pole"
    assert _cue(reading, "prefer.north_pole_land_share")["rule"] == "sea at the north pole"
    # "temperate continent" is one continent's climate, not the planet's.
    assert _cue(reading, "climate.temperature") is None


@pytest.mark.parametrize(("thesis", "total", "graded"), [
    ("Elaris has five main continents. Two continents are large, one medium "
     "and two smaller.", 5, True),
    ("The world has five continents. Two of them are large and three are "
     "small.", 5, True),
    ("Five continents; two are large, three are small.", 5, True),
    ("Five continents: two large, one medium and two small.", 5, True),
    ("The world has five continents, two large and three small.", 5, True),
    ("Two large continents and three small ones.", 5, True),
    # One noun at the end names every size in the list.
    ("Two large and two small continents.", 4, True),
    ("The world has two large, one medium and two small continents.", 5, True),
    # A count and how it ranks, in one phrase.
    ("Three continents of different sizes.", 3, True),
    ("A moon with deep oceans and four major continents. Two continents are "
     "huge.", 4, False),
    ("Two large continents.", 2, False),
    ("Two continents face each other.", 2, False),
])
def test_an_explicit_total_wins_and_sizes_rank_it(thesis, total, graded):
    reading = B.read_thesis(thesis)
    count = _cue(reading, "must_have.continent_count")
    assert count["band"] == [total, total]
    assert (_cue(reading, "prefer.continent_size_ratio") is not None) is graded


def test_a_size_group_without_a_total_suggests_no_count_and_says_why():
    reading = B.read_thesis("Two continents are large.")
    assert _cue(reading, "must_have.continent_count") is None
    assert not any(cue["field"] == "topology.archetype" for cue in reading["cues"])
    assert "not how many there are" in reading["ambiguities"][0]["note"]
    assert reading["ambiguities"][0]["note_i18n"]["key"].startswith("“{said}” describes")


def test_two_totals_are_said_to_conflict_instead_of_the_first_winning():
    reading = B.read_thesis("The world has three continents. There are four continents.")
    assert _cue(reading, "must_have.continent_count") is None
    assert "give different totals" in reading["ambiguities"][0]["note"]
    assert reading["strength"] != "strong"


def test_sizes_that_overflow_the_total_are_reported():
    reading = continent_reading("The world has four continents, three large and two small.")
    assert reading["total"][0] == (4, 4)
    assert "add up to 5" in str(reading["notes"][0]["note"])


def test_a_silhouette_that_contradicts_the_total_is_reported_not_applied():
    reading = B.read_thesis("Five main continents. Twin continents rule the north.")
    assert _cue(reading, "must_have.continent_count")["band"] == [5, 5]
    assert not any(cue["field"] == "topology.archetype" for cue in reading["cues"])
    assert any("twin continents" in row["note"].lower() for row in reading["ambiguities"])
    ledger = reading["ledger"]
    assert ledger["counts"]["conflict"] == 1


def test_inland_seas_in_the_plural_are_read():
    reading = B.read_thesis("Large inland seas cut into the land.")
    assert _cue(reading, "topology.archetype")["value"] == "inland_sea"
    # "Inland seas only" is still the land coverage with no world ocean.
    only = B.read_thesis("Inland seas only, no open ocean.")
    assert _cue(only, "topology.archetype") is None


@pytest.mark.parametrize(("thesis", "field", "rule"), [
    ("Most of the land lies in the south.", "prefer.northern_land_share", "southern land majority"),
    ("A continent covers the north pole.", "prefer.north_pole_land_share", "land at the north pole"),
    ("Open sea at the south pole.", "prefer.south_pole_land_share", "sea at the south pole"),
    ("Continents of a similar size.", "prefer.continent_size_ratio", "even continent sizes"),
    ("Five continents of a similar size.", "prefer.continent_size_ratio", "even continent sizes"),
    ("A few islands dot the coast.", "prefer.island_count", "some islands"),
])
def test_shape_phrases_become_measured_prefer_checks(thesis, field, rule):
    cue = _cue(B.read_thesis(thesis), field)
    assert cue["rule"] == rule and cue["control"] == "brief-prefer"
    assert author_rule_spec(rule, "prefer")["scored"]


# --- set by hand, and dismissed ------------------------------------------------

def test_a_suggestion_that_replaces_a_hand_set_count_says_so():
    brief = B.starter_brief()
    brief["must_have"] = ["exactly 5 major continents"]
    reading = B.read_thesis("Two large continents.", brief)
    cue = _cue(reading, "must_have.continent_count")
    assert not cue["agrees"]
    assert cue["overrides"] == {"by": "limits", "current": "exactly 5 major continents"}
    assert reading["ledger"]["counts"]["manual"] == 1


def test_advanced_and_brief_values_set_by_hand_are_named():
    reading = B.read_thesis("A moonless world. A warm world.",
                            settings={"moon_mass_lunar": 2.0},
                            touched=["brief-temperature"],
                            raw_brief={**B.starter_brief(),
                                       "climate": {"temperature": "cold"}})
    moon = next(cue for cue in reading["cues"] if "moon_mass_lunar" in cue["field"])
    assert moon["overrides"]["by"] == "advanced"
    assert "moon mass lunar 2" in moon["overrides"]["current"]
    warm = _cue(reading, "climate.temperature")
    assert warm["overrides"] == {"by": "brief", "current": "Cold"}


def test_a_dismissal_lasts_until_its_clause_changes():
    thesis = "Two large continents. A cold world."
    first = B.read_thesis(thesis)
    cue = _cue(first, "must_have.continent_count")
    brief = {**B.starter_brief(), "dismissed": [{"field": cue["field"], "clause": cue["clause"]}]}
    again = B.read_thesis(thesis, brief)
    assert _cue(again, cue["field"])["dismissed"] is True
    assert again["conflict_count"] == first["conflict_count"] - 1
    assert again["dismissed_count"] == 1
    assert again["ledger"]["counts"]["dismissed"] == 1
    edited = B.read_thesis("Three large continents. A cold world.", brief)
    assert not _cue(edited, cue["field"]).get("dismissed")


def test_dismissals_are_kept_with_the_brief_but_never_reach_the_world():
    raw = {**B.starter_brief(), "thesis": "Two large continents.",
           "dismissed": [{"field": "must_have.continent_count", "clause": "Two large continents"},
                         {"field": 3, "clause": "bad"}, "junk"]}
    brief = B.normalize_brief(raw)
    assert brief["dismissed"] == [{"field": "must_have.continent_count",
                                   "clause": "Two large continents"}]
    assert not [note for note in B.read_brief(raw)[1] if note.get("code") == "unknown_fields"]
    plain = {**raw, "dismissed": []}
    assert inputs_hash({"brief": raw}) == inputs_hash({"brief": plain})
    # A saved, exported or imported recipe carries them with its brief.
    from world.world_recipe import normalise_recipe
    recipe = normalise_recipe({"schema_version": 1, "kind": "cartovox-world-recipe",
                               "seed": 5, "preset": "balanced", "brief": raw})["recipe"]
    assert recipe["brief"]["dismissed"] == brief["dismissed"]


# --- the ledger -------------------------------------------------------------------

def test_every_clause_has_a_state_and_nothing_is_claimed_unread():
    reading = B.read_thesis(ELARIS)
    rows = reading["ledger"]["rows"]
    states = {row["text"]: [item["state"] for item in row["items"]] for row in rows}
    assert states["Elaris is a habitable rocky moon of the gas giant Vaelor"] == ["unsupported"]
    assert states["Mixed coasts"] == ["unread"]
    assert states["Two continents are large, one medium and two smaller"] == ["pending"]
    # One requirement spanning three commas is one row.
    assert "one medium and two smaller" not in states
    assert set(states["the south pole is land and the north pole is ocean"]) == {"pending"}
    covered = sum(row["end"] - row["start"] for row in rows)
    assert covered >= 0.9 * sum(end - start for start, end in clause_spans(ELARIS))


def test_applied_checks_read_checked_and_carry_the_saved_outcome():
    brief = B.starter_brief()
    brief["must_have"] = ["exactly 5 major continents"]
    brief["prefer"] = ["northern land majority"]
    reading = B.read_thesis(ELARIS, brief)
    items = [item for row in reading["ledger"]["rows"] for item in row["items"]]
    checked = [item for item in items if item["state"] == "checked"]
    assert {item["field"] for item in checked} == {"must_have.continent_count",
                                                  "prefer.northern_land_share"}
    north = next(item for item in checked if item["field"] == "prefer.northern_land_share")
    saved = with_outcomes(reading["ledger"], [
        {"id": north["check_id"], "passed": False, "value": 48.2, "unit": "%",
         "target": "≥ 55%"}])
    item = next(item for row in saved["rows"] for item in row["items"]
                if item.get("check_id") == north["check_id"])
    assert item["outcome"] == "missed" and item["measured"] == "48.2%"
    assert saved["counts"]["missed"] == 1
    # A suggestion never applied was never built.
    assert saved["counts"]["not_built"] >= 1 and saved["counts"]["pending"] == 0


def test_a_saved_world_reads_its_brief_against_its_own_settings():
    from world.thesis_ledger import saved_ledger
    brief = {**B.starter_brief(), "thesis": "Elaris has no moon of its own."}
    built = saved_ledger(brief, [], {"moon_mass_lunar": 0.0, "tidal_amplification": 0.6,
                                     "not_a_setting": 1})
    assert [item["state"] for row in built["rows"] for item in row["items"]] == ["set"]
    unbuilt = saved_ledger(brief, [], {"moon_mass_lunar": 1.0})
    assert [item["state"] for row in unbuilt["rows"] for item in row["items"]] == ["not_built"]
    assert saved_ledger({**brief, "thesis": " "}, [], {}) is None


# --- the new measurements ------------------------------------------------------

def test_hemisphere_poles_and_size_ranks_are_measured():
    grid = Grid(120, 60, 6100.0)
    land = np.zeros((60, 120), dtype=bool)
    land[:4, :] = True          # land over the north pole
    land[10:25, 10:50] = True   # a large northern continent
    land[12:24, 60:95] = True   # another, a little smaller
    land[38:44, 20:32] = True   # two small southern ones
    land[38:44, 70:82] = True
    elevation = np.where(land, 500.0, -3000.0)
    measured = structural_metrics(grid, land, elevation)
    area = grid.cell_area_km2
    north = area[land & (grid.lat2d_deg > 0)].sum() / area[land].sum()
    assert measured["northern_land_share"] == pytest.approx(north)
    assert measured["north_pole_land_share"] > 0.9
    assert measured["south_pole_land_share"] == 0.0
    assert measured["continent_size_ratio"] > 2.0
