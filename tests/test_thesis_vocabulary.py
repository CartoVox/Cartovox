"""Every phrase the thesis reading knows must land on a real control.

The reading used to know twenty-four phrases, all of them pointing at one of
eleven brief selects. A thesis could name a great moon, a braided river, a
salt pan, a ley line or a second sun and be answered with silence — which an
author reads as agreement, and which is the one thing a reading must never
do.

It now knows four vocabularies: the brief's own controls, the planet
profiles, the Advanced sheet, and the things CartoVox will not model at all.
That is only worth having if every entry is checked, so this file holds the
contract for each of them:

* a cue names a control that exists, with a value that control accepts;
* an Advanced cue stays inside `config.LIMITS` and keeps the field's type;
* an Advanced cue never touches a field the brief controls compile to, so a
  suggestion can never quietly fight the select beside it;
* what CartoVox cannot model is reported rather than passed over.

The last test is a regression guard for three controls that were offered,
collected, autosaved and never read by any stage of the pipeline.
"""

from __future__ import annotations

import copy
import re
from dataclasses import fields as dataclass_fields
from pathlib import Path

import pytest

from world import brief as B
from world.config import CONFIG, LIMITS, config_schema
from world.metrics import (RULE_PHRASES, SCALAR_METRICS, author_rule_spec,
                           rule_phrase_row)
from world.planet_classes import GEOGRAPHY_PRESETS, PLANET_PROFILES

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

VISIBLE_SETTINGS = {field["name"]
                    for group in config_schema(CONFIG)
                    for field in group["fields"]}
CONFIG_TYPES = {field.name: field.type for field in dataclass_fields(CONFIG)}


def _select_options(control_id: str) -> set[str]:
    """The values a select in Create actually offers."""
    match = re.search(rf'<select id="{control_id}"[^>]*>(.*?)</select>',
                      INDEX, re.S)
    assert match, f"no select #{control_id} in the Create markup"
    return set(re.findall(r'<option value="([^"]*)"', match.group(1)))


def _brief_override_keys() -> set[str]:
    """Every config field the brief's own controls compile to."""
    keys: set[str] = set()
    base = B.normalize_brief(B.DEFAULT_BRIEF)
    axes = (
        ("geology", "age", ("young", B.AUTO, "old")),
        ("geology", "coasts", (B.AUTO, "broken", "fjorded", "drowned", "smooth")),
        ("geology", "mountains", ("subtle", B.AUTO, "towering")),
        ("climate", "temperature", ("cold", B.AUTO, "warm")),
        ("climate", "wetness", ("arid", B.AUTO, "lush")),
        ("climate", "seasonality", ("gentle", B.AUTO, "extreme")),
        ("hydrology", "great_rivers", ("few", B.AUTO, "many")),
        ("civilisation", "density", ("sparse", "balanced", "dense")),
        ("civilisation", "maritime", ("inland", "mixed", "dominant")),
        ("magic", "prevalence", ("absent", "whispered", "rare", "regional",
                                 "common", "world_defining")),
    )
    for section, key, values in axes:
        for value in values:
            probe = copy.deepcopy(base)
            probe[section][key] = value
            keys |= set(B.brief_overrides(probe)[1])
    for frame in B.STORY_FRAME_OVERRIDES:
        probe = copy.deepcopy(base)
        probe["story_frame"] = frame
        keys |= set(B.brief_overrides(probe)[1])
    return keys


# --------------------------------------------------------------------------
# The brief's own controls
# --------------------------------------------------------------------------

def test_every_brief_cue_sets_a_value_its_control_offers():
    problems = []
    for pattern, field, value, label in B.THESIS_CUES:
        control = B.THESIS_FIELD_CONTROLS.get(field)
        if not control:
            problems.append(f"{label}: {field} names no control")
            continue
        if field == "topology.archetype":
            if value not in GEOGRAPHY_PRESETS:
                problems.append(f"{label}: {value} is not a geography preset")
            continue
        if value not in _select_options(control):
            problems.append(f"{label}: #{control} has no option {value!r}")
    assert problems == [], "; ".join(problems)


def test_every_inverse_is_a_value_the_same_control_offers():
    problems = []
    for (field, _value), (opposite, _label) in B.THESIS_INVERSE.items():
        control = B.THESIS_FIELD_CONTROLS.get(field, "")
        if control and opposite not in _select_options(control):
            problems.append(f"{field}: no option {opposite!r} in #{control}")
    assert problems == [], "; ".join(problems)


def test_every_pattern_compiles_and_needs_real_words():
    """A pattern that matches nothing, or everything, is not a cue."""
    tables = (B.THESIS_CUES, B.THESIS_PLANET_CUES, B.THESIS_SETTING_CUES,
              B.THESIS_UNSUPPORTED)
    for table in tables:
        for row in table:
            expression = re.compile(row[0])
            assert not expression.search(""), f"{row[0]} matches empty text"
            assert not expression.search("the quick brown fox jumped"), (
                f"{row[0]} fires on unrelated prose")


# --------------------------------------------------------------------------
# The planet profiles
# --------------------------------------------------------------------------

def test_every_planet_cue_names_a_buildable_profile():
    known = {entry["profile_id"] for entry in PLANET_PROFILES}
    for _pattern, profile_id, label in B.THESIS_PLANET_CUES:
        assert profile_id in known, f"{label}: no planet profile {profile_id}"


def test_each_shipped_example_thesis_suggests_its_own_planet():
    """CartoVox ships one example thesis per preset, including the seven that
    change the planet. Before this vocabulary those seven read as ordinary
    Earth-like worlds: the app's own example for "The long day" suggested
    nothing about a long day."""
    for profile in PLANET_PROFILES:
        preset = profile["preset"]
        if not preset or preset not in B.EXAMPLE_THESES:
            continue
        reading = B.read_thesis(B.EXAMPLE_THESES[preset], B.starter_brief(preset))
        suggested = {cue["value"] for cue in reading["cues"]
                     if cue["kind"] == "planet"}
        assert profile["profile_id"] in suggested, (
            f"the example thesis for {preset} does not suggest "
            f"{profile['profile_id']}; it read {suggested or 'no planet'}")


# --------------------------------------------------------------------------
# The Advanced sheet
# --------------------------------------------------------------------------

def test_every_advanced_cue_names_a_real_visible_setting():
    problems = []
    for _pattern, values, label in B.THESIS_SETTING_CUES:
        for name, value in values.items():
            if name not in VISIBLE_SETTINGS:
                problems.append(f"{label}: {name} is not on the Advanced sheet")
                continue
            current = getattr(CONFIG, name)
            if isinstance(current, bool) != isinstance(value, bool):
                problems.append(f"{label}: {name} is {type(current).__name__}")
            elif isinstance(current, int) and not isinstance(current, bool) \
                    and not isinstance(value, int):
                problems.append(f"{label}: {name} is a whole number")
    assert problems == [], "; ".join(problems)


def test_every_advanced_cue_stays_inside_the_settings_limits():
    problems = []
    for _pattern, values, label in B.THESIS_SETTING_CUES:
        for name, value in values.items():
            bounds = LIMITS.get(name)
            if not bounds or isinstance(value, bool):
                continue
            if not bounds[0] <= float(value) <= bounds[1]:
                problems.append(f"{label}: {name}={value} outside {bounds}")
    assert problems == [], "; ".join(problems)


def test_no_advanced_cue_fights_a_brief_control():
    """The one rule that keeps two vocabularies from contradicting each other.

    A cue writing `n_themes` while the Magic control also compiles to
    `n_themes` would mean the author's select silently loses, or silently
    wins, depending on which was touched last.
    """
    owned = _brief_override_keys()
    problems = []
    for _pattern, values, label in B.THESIS_SETTING_CUES:
        clash = sorted(set(values) & owned)
        if clash:
            problems.append(f"{label}: {clash} belongs to a brief control")
    assert problems == [], "; ".join(problems)


# --------------------------------------------------------------------------
# Reading a thesis
# --------------------------------------------------------------------------

def test_the_phrase_written_first_wins_its_control():
    early = B.read_thesis("An ancient, worn-down shield. Volcanoes everywhere.")
    late = B.read_thesis("Volcanoes everywhere. An ancient, worn-down shield.")
    assert [cue["value"] for cue in early["cues"]
            if cue["field"] == "geology.age"] == ["old"]
    assert [cue["value"] for cue in late["cues"]
            if cue["field"] == "geology.age"] == ["young"]


def test_local_volcanoes_propose_a_region_without_reaging_the_whole_world():
    for thesis in ("An ancient, worn-down shield. Volcanoes in the south.",
                   "Volcanoes in the south. An ancient, worn-down shield."):
        result = B.read_thesis(thesis)
        assert [cue["value"] for cue in result["cues"]
                if cue["field"] == "geology.age"] == ["old"]
        proposal = result['places']['proposals'][0]
        assert proposal['feature'] == 'volcanoes'
        assert proposal['region']['lat'] == -45
        assert proposal['region']['text'] == 'volcanoes'


def test_a_cue_agrees_when_the_setting_is_already_applied():
    thesis = "Ley lines run between the places of power."
    fresh = B.read_thesis(thesis)
    cue = next(cue for cue in fresh["cues"] if cue["kind"] == "setting")
    assert cue["agrees"] is False
    applied = B.read_thesis(thesis, settings=cue["value"])
    assert next(row for row in applied["cues"]
                if row["kind"] == "setting")["agrees"] is True


def test_a_planet_cue_agrees_when_that_planet_is_already_chosen():
    thesis = "A great moon drags vast tides across the flats."
    assert B.read_thesis(thesis)["cues"][0]["agrees"] is False
    chosen = B.read_thesis(thesis, planet_profile="macrotidal")
    assert next(cue for cue in chosen["cues"]
                if cue["kind"] == "planet")["agrees"] is True


def test_what_atlas_cannot_model_is_said_rather_than_ignored():
    reading = B.read_thesis(
        "A ringed world with two moons, tidally locked under twin suns.")
    settings = {key: value for cue in reading["cues"] if cue["kind"] == "setting"
                for key, value in cue["value"].items()}
    assert settings["star_system"] == "circumbinary"
    assert settings["rings_enabled"] is True
    assert not any("one star" in note or "no shadow" in note for note in reading["unsupported"])
    assert all("moon" not in cue["label"] for cue in reading["cues"]), (
        "an unmodelled request must not be dressed up as an applied control")
    assert any("Sky setup" in note for note in reading["unsupported"])


def test_the_reading_still_only_suggests():
    brief = B.starter_brief("balanced")
    before = copy.deepcopy(brief)
    B.read_thesis("A moonless world of braided rivers and salt pans.", brief)
    assert brief == before


# --------------------------------------------------------------------------
# Must-have and Avoid
# --------------------------------------------------------------------------

def test_every_constraint_phrase_measures_something_the_preview_has():
    for terms, (metric, low, high, _unit), _remedy in RULE_PHRASES:
        assert metric in SCALAR_METRICS, f"{terms[0]}: {metric} is not measured"
        assert low is not None or high is not None, f"{terms[0]}: no bound"


def test_no_phrase_is_swallowed_by_an_earlier_one():
    """First match wins, so a phrase containing another must sit above it.

    Both of these were live: "unbroken coast" contains "broken coast" and
    was scored as a demand for one, and "no tropical" contains "tropical"
    and asked for a tropical world. Phrases are matched as whole words now,
    by the reader itself, so this asks the reader.
    """
    swallowed = []
    for index, (terms, _spec, _remedy) in enumerate(RULE_PHRASES):
        for term in terms:
            first = rule_phrase_row(term)[0]
            if first != index:
                swallowed.append(
                    f"{term!r} is caught first by {RULE_PHRASES[first][0][0]!r}")
    assert swallowed == [], "; ".join(swallowed)


def test_a_phrase_is_read_only_as_whole_words():
    # "tropical" sits inside "subtropical"; a plural and a hyphen still read.
    assert author_rule_spec("subtropical deserts", "must")["kind"] == "unread"
    assert author_rule_spec("unbroken world", "must")["kind"] == "unread"
    assert author_rule_spec("two inland seas", "must")["metric"] == "inland_sea_area_mkm2"
    assert author_rule_spec("Ice-covered poles.", "must")["metric"] == "polar_land_share"
    assert author_rule_spec("fjorded coasts", "must")["low"] == 30
    assert author_rule_spec("a broken coastline", "must")["low"] == 30


def test_avoiding_a_feature_is_requiring_its_complement():
    wanted = author_rule_spec("many islands", "must")
    avoided = author_rule_spec("many islands", "avoid")
    assert (wanted["low"], wanted["high"]) == (12, None)
    assert (avoided["low"], avoided["high"]) == (None, 11)
    # A phrase already written as a complaint is its own remedy, so putting
    # it under Avoid must not invert it back into a demand for a blob.
    blob = author_rule_spec("one round blob", "avoid")
    assert (blob["low"], blob["high"]) == (None, 82)


#: Words that used to be read backwards, and what they ask for now: the
#: metric, then (low, high) under Must have and Prefer, then under Avoid.
READ_FORWARDS = [
    # Feature words that sat in the complaint rows: a Must have of polar land
    # asked for at most 28% of it.
    ("polar land", "polar_land_share", (10, None), (None, 10)),
    ("ice-covered poles", "polar_land_share", (10, None), (None, 10)),
    ("mostly land", "land_fraction", (42, None), (None, 42)),
    ("overwhelming landmass", "largest_land_share", (82, None), (None, 82)),
    # Negation was ignored: "no inland sea" asked for one.
    ("no inland sea", "inland_sea_area_mkm2", (None, 3.0), (3.0, None)),
    ("not tropical", "tropical_land_share", (None, 30), (30, None)),
    ("not far apart", "primary_separation_deg", (None, 70), (70, None)),
    # A coast ceiling is left to the author (None): a coastline reads far
    # more broken at the build than on its card; the floor is still counted.
    ("no fjords", "coast_complexity", None, (30, None)),
    ("not many islands", "island_count", (None, 11), (12, None)),
    # A complaint is its own remedy in every mode.
    ("too much polar land", "polar_land_share", (None, 28), (None, 28)),
    ("too much land", "land_fraction", (None, 42), (None, 42)),
    ("one round blob", "largest_land_share", (None, 82), (None, 82)),
    ("no round blob", "largest_land_share", (None, 82), (None, 82)),
]


@pytest.mark.parametrize("words,metric,wanted,avoided", READ_FORWARDS)
@pytest.mark.parametrize("mode", ["must", "prefer", "avoid"])
def test_rules_are_read_the_way_round_they_are_written(mode, words, metric,
                                                       wanted, avoided):
    check = author_rule_spec(words, mode)
    expected = avoided if mode == "avoid" else wanted
    if expected is None:
        assert check["kind"] == "unread" and check.get("unmeasured")
        return
    assert check["kind"] == "range" and check["metric"] == metric
    low, high = expected
    assert check["low"] == (None if low is None else pytest.approx(low))
    assert check["high"] == (None if high is None else pytest.approx(high))
    assert check["hard"] is (mode != "prefer")


@pytest.mark.parametrize("mode", ["must", "prefer", "avoid"])
def test_words_the_search_cannot_measure_stay_left_to_the_author(mode):
    for words in ("subtropical deserts", "an ancient rivalry"):
        check = author_rule_spec(words, mode)
        assert check["kind"] == "unread" and check["scored"] is False
        assert check["target"] == "left to you" and check["passed"] is None


# --------------------------------------------------------------------------
# The controls that were offered and never read
# --------------------------------------------------------------------------

@pytest.mark.parametrize("field,values", [
    ("story_frame", tuple(B.STORY_FRAME_OVERRIDES)),
    ("geology.coasts", (B.AUTO, "broken", "fjorded", "drowned", "smooth")),
    ("magic.prevalence", ("absent", "whispered", "rare", "regional", "common",
                          "world_defining")),
])
def test_every_option_of_these_controls_builds_a_different_world(field, values):
    """Three controls used to compile to fewer worlds than they offered.

    `story_frame` reached nothing at all: seven options, one world. Broken,
    fjorded and drowned coasts shared one identical set of three numbers.
    Common and World-defining magic both asked for seven themes when only
    six exist.
    """
    base = B.normalize_brief(B.DEFAULT_BRIEF)
    compiled = {}
    for value in values:
        probe = copy.deepcopy(base)
        if "." in field:
            section, key = field.split(".")
            probe[section][key] = value
        else:
            probe[field] = value
        archetype, overrides = B.brief_overrides(probe)
        compiled[value] = (archetype, tuple(sorted(
            (name, str(setting)) for name, setting in overrides.items())))
    duplicates = [values for values in
                  {compiled[value]: [other for other in compiled
                                     if compiled[other] == compiled[value]]
                   for value in compiled}.values() if len(values) > 1]
    assert duplicates == [], (
        f"{field}: these options compile to the same world: {duplicates}")


# --- a recognised phrase that loses its control still says so ---------------
#
# A tester wrote "permafrost and tundra cover the north continent", saw only
# permafrost quoted back, and reasonably concluded tundra was not in the
# vocabulary. It is. Both words sit in the same phrase family and ask the
# same control for the same value, so the second one is dropped. Dropping it
# in silence is indistinguishable from not knowing the word, which teaches
# authors to stop using words that work.


def test_a_synonym_that_agrees_is_reported_rather_than_dropped():
    reading = B.read_thesis("permafrost and tundra cover the north continent")
    cue = [row for row in reading["cues"] if row["field"] == "climate.temperature"]
    assert len(cue) == 1 and cue[0]["evidence"] == "permafrost"
    echoes = {row["evidence"]: row for row in reading["echoes"]}
    assert "tundra" in echoes, "tundra was understood and must be reported"
    assert echoes["tundra"]["same"] is True
    assert "permafrost" in echoes["tundra"]["note"]


def test_a_second_phrase_that_disagrees_is_reported_as_a_clash():
    reading = B.read_thesis("a cold world of warm southern shores")
    echoes = {row["evidence"]: row for row in reading["echoes"]}
    assert "warm" in echoes and echoes["warm"]["same"] is False
    assert "cold" in echoes["warm"]["note"]


def test_repeating_the_same_word_is_not_reported_back():
    """An echo names a different word. Quoting "cold" against "cold" is noise."""
    assert B.read_thesis("a cold world. a cold world.")["echoes"] == []


def test_the_earliest_phrase_still_wins_its_control():
    """Reporting the losers must not change which phrase won."""
    for thesis, expected in [
        ("a cold world of warm southern shores", "cold"),
        ("warm shores below a cold interior", "warm"),
    ]:
        cue = [row for row in B.read_thesis(thesis)["cues"]
               if row["field"] == "climate.temperature"]
        assert cue and cue[0]["evidence"] == expected, thesis


def test_every_echo_carries_the_text_the_reader_needs():
    reading = B.read_thesis(
        "ice ages and glaciers grip a frozen tundra of permafrost")
    assert reading["echoes"], "expected the synonyms to be reported"
    for echo in reading["echoes"]:
        assert echo["evidence"] and echo["agrees_with"]
        assert echo["evidence"] != echo["agrees_with"]
        assert echo["note"].strip()
        assert echo["kind"] == "echo"


# --- the vocabulary describes itself ---------------------------------------
#
# The phrases were undiscoverable: no doc listed them and the app never
# showed them, so authors mapped the table by feeding the reading isolated
# sentences. `vocabulary()` prints the tables that implement the reading, so
# a published list cannot drift from the behaviour.


def test_vocabulary_covers_every_table_entry():
    published = B.vocabulary()
    assert published["counts"]["brief"] == len(B.THESIS_CUES)
    assert published["counts"]["planet"] == len(B.THESIS_PLANET_CUES)
    assert published["counts"]["settings"] == len(B.THESIS_SETTING_CUES)
    assert published["counts"]["unsupported"] == len(B.THESIS_UNSUPPORTED)


def test_insertable_examples_reach_the_advertised_fields():
    from world.metrics import describe_brief_contract

    examples = B.vocabulary()["examples"]
    story_fields = (
        "settings.axial_tilt_deg", "settings.radius_km",
        "must_have.continent_count", "climate_zones.desert.south",
    )
    for (phrase, _), field in zip(examples["story"], story_fields, strict=True):
        assert any(cue["field"] == field for cue in B.read_thesis(phrase)["cues"]), phrase

    limit_fields = {
        "must_have": ("island_count", "land_fraction"),
        "prefer": ("highest_peak_m",),
        "avoid": ("polar_land_share",),
    }
    for field, metrics in limit_fields.items():
        for (phrase, _), metric in zip(examples[field], metrics, strict=True):
            checks = describe_brief_contract(B.normalize_brief({field: [phrase]}))["checks"]
            check = next(row for row in checks if row.get("metric") == metric)
            assert check["kind"] == "range"
            assert check["hard"] is (field != "prefer")
            assert bool(check.get("outside")) is (field == "avoid")


def test_every_published_phrase_is_actually_recognised():
    """The list must be true: a phrase it advertises has to fire the reading.

    Phrases carrying a placeholder are skipped — "glaciat…" stands for a
    family of endings and "(s)" for an optional letter, so neither is a
    literal an author types verbatim.
    """
    misses = []
    for row in B.vocabulary()["brief"]:
        for phrase in row["phrases"]:
            if any(token in phrase for token in ("…", "(", ")", "[", "]")):
                continue
            reading = B.read_thesis(phrase)
            fields = {cue["field"] for cue in reading["cues"]}
            if row["sets"] not in fields:
                misses.append((phrase, row["sets"]))
    assert misses == [], f"advertised but not recognised: {misses}"


# --- an exact realm count gets an answer, not silence -----------------------
#
# A tester tried "divided into 6 warring realms", "6 territories" and "Six
# regions" and got nothing back from any of them. Nothing back is the worst
# answer: it cannot be told apart from a typo, so they kept rewording. The
# count genuinely is not targetable — realms grow from finished geography,
# after the seed search that counts continents — and saying that points them
# at Peoples density, which is the control that does move it.


@pytest.mark.parametrize("thesis", [
    "the world is divided into 6 warring realms",
    "6 territories",
    "Six regions",
    "four rival nations share the coast",
    "twelve kingdoms",
])
def test_an_exact_realm_count_is_answered(thesis):
    notes = " ".join(B.read_thesis(thesis)["unsupported"])
    assert "exact number of realms" in notes, thesis
    assert "density" in notes, "the answer must name the control that does work"


@pytest.mark.parametrize("thesis", [
    "one great continent",
    "a world of three continents",
    "three great rivers run to the sea",
    "two moons hang over the world",
    "five cities on the coast",
])
def test_counting_other_things_is_not_mistaken_for_realms(thesis):
    notes = " ".join(B.read_thesis(thesis)["unsupported"])
    assert "exact number of realms" not in notes, thesis


def test_a_continent_count_still_reads_beside_a_realm_count():
    """Two counts in one sentence: one is a check, the other is a limit."""
    reading = B.read_thesis(
        "a world of six continents divided into 6 warring realms")
    assert any(cue["field"] == "must_have.continent_count"
               for cue in reading["cues"])
    assert any("exact number of realms" in note
               for note in reading["unsupported"])


# --- the everyday words (2026-11-11) -----------------------------------------
#
# Fifteen ordinary descriptions ("a frozen archipelago ruled by sea-kings",
# "a misty, rainy land of moors", "a waterworld with volcanic islands") were
# read back with half their words passed over: rainy, icy, mountainous,
# hilly, pirates, vikings, waterworld and a broken coastline all read as
# nothing. Each one now lands on a control, and the value it proposes
# compiles to a different world from the default brief's.

EVERYDAY_WORDS = [
    ("a rainy world", "climate.wetness", "lush"),
    ("a wet and windy land", "climate.wetness", "lush"),
    ("a dry world", "climate.wetness", "arid"),
    ("a dusty interior", "climate.wetness", "arid"),
    ("an icy world", "climate.temperature", "cold"),
    ("a snowy land", "climate.temperature", "cold"),
    ("glacial valleys", "climate.temperature", "cold"),
    ("a scorching world", "climate.temperature", "warm"),
    ("a Mediterranean climate", "climate.temperature", "warm"),
    ("a mountainous world", "geology.mountains", "towering"),
    ("jagged peaks", "geology.mountains", "towering"),
    ("snow-capped mountains", "geology.mountains", "towering"),
    ("a hilly land", "geology.mountains", "subtle"),
    ("the great plains", "geology.mountains", "subtle"),
    ("a broken coastline", "geology.coasts", "broken"),
    ("a rugged coastline", "geology.coasts", "broken"),
    ("rising seas drowned the shore", "geology.coasts", "drowned"),
    ("a waterworld", "topology.land_fraction", "low"),
    ("an endless sea", "topology.land_fraction", "low"),
    ("huge continents", "topology.land_fraction", "high"),
    ("the oceans boiled away", "topology.land_fraction", "dry"),
    ("island nations", "topology.archetype", "archipelago"),
    ("the Mediterranean", "topology.archetype", "inland_sea"),
    ("one huge continent", "topology.archetype", "pangaea"),
    ("a rifted continent", "topology.archetype", "rifted"),
    ("drowned continents", "topology.archetype", "drowned"),
    ("reaching peninsulas", "topology.archetype", "fjordland"),
    ("a ring of land around the equator", "topology.archetype", "equatorial_belt"),
    ("elven forests", "climate.forests", "abundant"),
    ("ancient forests", "climate.forests", "abundant"),
    ("woodlands", "climate.forests", "abundant"),
    ("no forests", "climate.forests", "open"),
    ("a world of rivers", "hydrology.great_rivers", "many"),
    ("eternal spring", "climate.seasonality", "gentle"),
    ("hard winters", "climate.seasonality", "extreme"),
    ("ruled by sea-kings", "civilisation.maritime", "dominant"),
    ("pirates and corsairs", "civilisation.maritime", "dominant"),
    ("vikings", "civilisation.maritime", "dominant"),
    ("longships", "civilisation.maritime", "dominant"),
    ("horse clans", "civilisation.maritime", "inland"),
    ("an old world", "geology.age", "old"),
    ("a young world", "geology.age", "young"),
    ("big rivers", "hydrology.great_rivers", "few"),
    ("a dense population", "civilisation.density", "dense"),
    ("a densely populated coast", "civilisation.density", "dense"),
    ("few people", "civilisation.density", "sparse"),
    ("a sparsely populated land", "civilisation.density", "sparse"),
]


def _compiled(field=None, value=None):
    probe = B.normalize_brief(B.DEFAULT_BRIEF)
    if field:
        section, key = field.split(".")
        probe[section][key] = (B.LAND_BANDS[value]
                               if field == "topology.land_fraction" else value)
    archetype, overrides = B.brief_overrides(probe)
    return archetype, tuple(sorted((name, str(setting))
                                   for name, setting in overrides.items()))


@pytest.mark.parametrize("thesis,field,value", EVERYDAY_WORDS)
def test_an_everyday_word_reaches_a_control_that_changes_the_world(thesis, field, value):
    cues = {cue["field"]: cue["value"] for cue in B.read_thesis(thesis)["cues"]}
    assert cues.get(field) == value, f"{thesis!r} read as {cues}"
    assert _compiled(field, value) != _compiled(), (
        f"{thesis!r} proposes {field}={value}, which builds the default world")


EVERYDAY_SETTINGS = [
    ("a misty land", "evaporation_rate"),
    ("foggy moors", "evaporation_rate"),
    ("windswept heights", "max_wind_ms"),
    ("mesas and buttes", "dissection_m"),
    ("geysers and hot springs", "n_hotspots"),
    ("a shallow continental shelf", "shelf_sea_depth_m"),
    ("an eyeball planet", "illumination_mode"),
    ("nomadic tribes", "w_agriculture"),
    ("lots of lakes", "lake_min_area_km2"),
]


@pytest.mark.parametrize("thesis,name", EVERYDAY_SETTINGS)
def test_an_everyday_word_reaches_an_advanced_setting_off_its_default(thesis, name):
    cue = next((cue for cue in B.read_thesis(thesis)["cues"]
                if cue["kind"] == "setting" and name in cue["value"]), None)
    assert cue, f"{thesis!r} did not reach {name}"
    assert cue["value"][name] != getattr(CONFIG, name)


@pytest.mark.parametrize("thesis,profile", [
    ("snowball earth", "glaciated"),
    ("a world covered in ice", "glaciated"),
    ("a jungle planet", "tropical"),
    ("an Earth-like world", "earthlike"),
])
def test_an_everyday_planet_word_names_its_profile(thesis, profile):
    planets = [cue["value"] for cue in B.read_thesis(thesis)["cues"]
               if cue["kind"] == "planet"]
    assert planets == [profile]
    # With another planet chosen, every one of them proposes a change.
    chosen = B.read_thesis(thesis, planet_profile="dim_star")
    assert not next(cue for cue in chosen["cues"] if cue["kind"] == "planet")["agrees"]


def test_hot_springs_are_volcanic_ground_not_a_hot_climate():
    reading = B.read_thesis("hot springs steam in the cold north")
    temperatures = [cue["value"] for cue in reading["cues"]
                    if cue["field"] == "climate.temperature"]
    assert temperatures == ["cold"]
    assert any(cue["kind"] == "setting" and "n_hotspots" in cue["value"]
               for cue in reading["cues"])


def test_genre_and_earth_names_are_answered_rather_than_passed_over():
    genre = " ".join(B.read_thesis("a high fantasy world")["unsupported"])
    assert "genre" in genre.lower()
    earth = " ".join(B.read_thesis("Earth-like but with no Atlantic")["unsupported"])
    assert "Earth's own oceans" in earth


def test_each_land_shape_example_suggests_its_own_shape():
    """The four land shapes added after the first five had no words, so the
    app's own example for "rifted" suggested no land shape at all."""
    for preset in ("rifted", "drowned", "fjordland", "equatorial_belt"):
        reading = B.read_thesis(B.EXAMPLE_THESES[preset])
        shapes = [cue["value"] for cue in reading["cues"]
                  if cue["field"] == "topology.archetype"]
        assert preset in shapes, f"{preset}: read {shapes}"


# --- genres to start from -----------------------------------------------------

@pytest.mark.parametrize("genre", B.GENRE_STARTS, ids=lambda row: row["id"])
def test_a_genre_start_is_written_in_words_the_reader_acts_on(genre):
    """A genre is a description, so everything it asks for is a suggestion
    the author sees; one that read as nothing, or argued with itself, would
    start the author from a world that is not the genre."""
    reading = B.read_thesis(genre["thesis"])
    assert reading["strength"] == "strong", genre["id"]
    assert len(reading["cues"]) >= 5, genre["id"]
    assert not [echo for echo in reading["echoes"] if not echo["same"]], (
        f"{genre['id']} contradicts itself")


def test_every_genre_start_asks_for_a_different_world():
    readings = {genre["id"]: frozenset((cue["field"], str(cue["value"]))
                                       for cue in B.read_thesis(genre["thesis"])["cues"])
                for genre in B.GENRE_STARTS}
    assert len(set(readings.values())) == len(readings)



@pytest.mark.parametrize("story, field, value", [
    ("Only a scattering of islands above it.", "topology.archetype", "archipelago"),
    ("Warm green islands scattered across tropical seas.", "topology.archetype", "archipelago"),
    ("A string of islands.", "topology.archetype", "archipelago"),
    ("Two continents divided by a narrow strait.", "topology.archetype", "rifted"),
    ("2 landmasses separated by a sea channel.", "topology.archetype", "rifted"),
    ("Two continents across a wide ocean.", "topology.archetype", "twin_hemispheres"),
    ("A belt of hot land along the equator.", "topology.archetype", "equatorial_belt"),
    ("A great continent splitting along deep rift valleys.", "topology.archetype", "rifted"),
    ("A continent tearing itself apart.", "topology.archetype", "rifted"),
    ("A world of ergs.", "climate.wetness", "arid"),
    ("Strong tides.", "planet.profile", "macrotidal"),
    ("Fast spin and long seasons.", "settings.day_length_hours", {"day_length_hours": 15.0}),
    ("Fast spin and long seasons.", "settings.year_length_days", {"year_length_days": 900.0}),
    ("Two suns cross a belt of desert.", "settings.star_system", {"star_system": "circumbinary"}),
    ("Girdled by broad bright rings.", "settings.rings_enabled", {"rings_enabled": True}),
])
def test_discover_and_tester_phrases_reach_their_controls(story, field, value):
    reading = B.read_thesis(story)
    assert any(cue["field"] == field and cue["value"] == value for cue in reading["cues"])


@pytest.mark.parametrize("story", ["A temperate world.", "Lands in the temperate belts.",
                                  "The continents lie in temperate latitudes.", "No tropical land."])
def test_placing_temperate_land_uses_the_same_latitude_as_a_limit(story):
    name = "craton_min_latitude_deg"
    reading = B.read_thesis(story)
    by_field = {cue["field"]: cue for cue in reading["cues"]}
    rule = B.normalize_brief({"must_have": ["temperate world"]})
    overrides, _ = B.compile_choices(rule, CONFIG)
    assert by_field[f"settings.{name}"]["value"] == {name: overrides[name]} == {name: 40.0}
    assert "climate.wetness" not in by_field
    agreed = B.read_thesis(story, settings={name: 40.0})
    assert next(cue for cue in agreed["cues"] if cue["field"] == f"settings.{name}")["agrees"]


@pytest.mark.parametrize("story", ["", "A temperate climate.", "A temperate forest.",
                                  "Not a temperate world.", "No tropical land mammals."])
def test_climate_or_incidental_words_leave_continental_latitude_alone(story):
    cues = B.read_thesis(story)["cues"]
    assert all(cue["field"] != "settings.craton_min_latitude_deg" for cue in cues)
    if story == "A temperate climate.":
        assert [(cue["field"], cue["value"]) for cue in cues] == [("climate.temperature", "auto")]


def test_temperate_belts_can_have_independently_authored_heat_and_rain():
    story = "Lands in the temperate belts, with a warm climate and wet forests."
    cues = {cue["field"]: cue["value"] for cue in B.read_thesis(story)["cues"]}
    assert cues["climate.temperature"] == "warm" and cues["climate.wetness"] == "lush"
    assert cues["settings.craton_min_latitude_deg"] == {"craton_min_latitude_deg": 40.0}


@pytest.mark.parametrize("story", ["The rings of a tree.", "No twin suns.", "Not a ringed world."])
def test_incidental_or_declined_sky_phrases_leave_the_sky_alone(story):
    assert not any(cue["field"] in {"settings.rings_enabled", "settings.star_system"}
                   for cue in B.read_thesis(story)["cues"])


def test_several_moons_names_the_sky_setup_instead_of_changing_the_primary():
    reading = B.read_thesis("Several moons rise over the coast.")
    assert any("Sky setup" in note for note in reading["unsupported"])
    assert not any("moon" in cue["field"] for cue in reading["cues"])

def test_channel_between_continents_keeps_both_the_count_and_local_limit():
    reading = B.read_thesis("Two continents divided by a narrow strait.")
    assert any(cue["field"] == "must_have.continent_count" for cue in reading["cues"])
    assert any("Inspect the channels" in note for note in reading["unsupported"])
    assert not any(cue["value"] == "twin_hemispheres" for cue in reading["cues"])


@pytest.mark.parametrize("thesis, field, value", [
    ("An island world", "topology.archetype", "archipelago"),
    ("A world made of islands", "topology.archetype", "archipelago"),
    ("One big continent with a few small islands", "topology.archetype", "pangaea"),
    ("Water covers most of the planet", "topology.land_fraction", "low"),
    ("A world covered in thick forest", "climate.forests", "abundant"),
    ("A dry, dying world", "climate.wetness", "arid"),
    ("Huge mountains and deep valleys", "geology.mountains", "towering"),
    ("Lots of small islands and pirates", "prefer.island_count", "many islands"),
    ("Thousands of islands in a stormy sea", "prefer.island_count", "many islands"),
])
def test_a_first_description_in_everyday_words_is_read(thesis, field, value):
    """What a newcomer types first; each of these read as nothing."""
    found = {cue["field"]: cue["value"] for cue in B.read_thesis(thesis)["cues"]}
    assert value in str(found.get(field)), found


def test_islands_beside_a_big_continent_do_not_break_it_up():
    fields = {cue["field"] for cue in B.read_thesis("A big continent with lots of islands around it")["cues"]}
    assert "topology.archetype" not in fields and "prefer.island_count" in fields
    ranked = {cue["field"] for cue in B.read_thesis("One big continent and two small ones.")["cues"]}
    assert "topology.archetype" not in ranked
