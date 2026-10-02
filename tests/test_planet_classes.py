"""PF1: a planetary classification that claims exactly what CartoVox can do.

The failure mode this whole item exists to prevent is specific: turn a few
sliders to their limits, call the result an alien world, and imply a simulation
that was never run. So the properties defended here are:

* a class that CartoVox has no model for cannot be generated, and says why;
* every class carries the standing limits of the terrestrial model;
* the classification is *derived* on read, so no saved world changes; and
* every existing preset id still resolves.
"""

import dataclasses
import json

import pytest

from world import planet_classes as pc
from world.config import CONFIG
from world.presets import PRESETS, get_preset_config


def _resolved(preset_id):
    cfg = get_preset_config(preset_id)
    return {field.name: getattr(cfg, field.name)
            for field in dataclasses.fields(cfg)}


# ---------------------------------------------------------------------------
# The claim the taxonomy makes about itself
# ---------------------------------------------------------------------------

def test_the_taxonomy_says_it_is_not_an_official_standard():
    """Step 5 of PF1, and the difference between a tool and a pretence."""
    assert "not an official astrophysical standard" in pc.ONTOLOGY_NOTE
    assert pc.catalog()["ontology_note"] == pc.ONTOLOGY_NOTE
    world = pc.classify_planet(_resolved("balanced"))
    assert world["ontology_note"] == pc.ONTOLOGY_NOTE


def test_every_class_carries_the_standing_limits_of_the_model():
    """The things CartoVox does not do, stated where the class is read."""
    for entry in pc.CLASSES:
        if not entry["supported"]:
            continue
        report = pc.classify_planet(_resolved("balanced"))
        for limit in pc.STANDING_LIMITS:
            assert limit in report["limits"]

    joined = " ".join(pc.STANDING_LIMITS)
    # Each of these is a limitation the item itself names.
    assert "not composition, chemistry or radiative transfer" in joined
    assert "Gravity has limited downstream influence" in joined
    assert "Hydrology assumes water" in joined
    assert "spectrum is not" in joined
    assert "Volatile inventory is not represented" in joined


def test_the_marginal_class_admits_what_it_is_pretending(pc_marginal=None):
    """0.26 bar with rivers and cities is a claim worth qualifying."""
    entry = pc.planet_class("terrestrial_marginal")
    joined = " ".join(entry["limits"])
    assert "Whether 0.26 bar could sustain them is a question the model does "\
           "not ask" in joined
    assert entry["confidence"] == "low"


# ---------------------------------------------------------------------------
# Capability boundaries
# ---------------------------------------------------------------------------

def test_unsupported_classes_are_documented_and_cannot_be_generated():
    """Step 6: a future concept is shown and explained, never offered."""
    concepts = [entry for entry in pc.CLASSES if not entry["supported"]]
    assert len(concepts) >= 4
    for entry in concepts:
        assert entry["unsupported_reason"], entry["class_id"]
        assert entry["model_profile_id"] is None
        assert entry["confidence"] == "concept"

    catalog = pc.catalog()
    for row in catalog["classes"]:
        assert row["can_generate"] is row["supported"]
    assert any(not row["can_generate"] for row in catalog["classes"])


def test_no_planet_profile_points_at_a_class_atlas_cannot_build():
    """The invariant that keeps the Generate button honest.

    A profile is a thing an author can pick, so a profile naming a concept
    class would offer a world CartoVox has no model for. `resolve` refuses that
    combination, and this asserts the situation does not exist today.
    """
    for profile in pc.PLANET_PROFILES:
        entry = pc.planet_class(profile["class_id"])
        assert entry["supported"], (
            f"{profile['profile_id']} offers {entry['class_id']}, which has "
            "no model profile")


def test_resolving_a_concept_class_is_refused_if_one_ever_appears(monkeypatch):
    concept = dict(pc.planet_profile("earthlike"))
    concept["profile_id"] = "impossible"
    concept["class_id"] = "gas_giant"
    monkeypatch.setattr(pc, "PLANET_PROFILES",
                        pc.PLANET_PROFILES + (concept,))
    with pytest.raises(ValueError, match="documented concept"):
        pc.resolve("impossible", "balanced")


def test_every_inapplicable_stage_gives_a_reason():
    """"Not supported" is not an explanation."""
    for entry in pc.CLASSES:
        report = pc.capability_report(entry["class_id"])
        for row in report["stages"]:
            if row["state"] == "inapplicable":
                assert row["reason"], f"{entry['class_id']}/{row['id']}"
                assert len(row["reason"]) > 20


def test_a_gas_giant_switches_off_everything_that_needs_a_surface():
    report = pc.capability_report("gas_giant")
    disabled = set(report["disabled"])
    for stage in ("tectonics", "hydrosphere", "ecology", "settlement"):
        assert stage in disabled
    reasons = {row["id"]: row["reason"] for row in report["stages"]}
    assert "no solid surface" in reasons["tectonics"]


def test_an_airless_body_keeps_terrain_and_loses_the_rest():
    report = pc.capability_report("airless_body")
    states = {row["id"]: row["state"] for row in report["stages"]}
    assert states["tectonics"] == "required"
    assert states["atmosphere"] == "inapplicable"
    assert states["hydrosphere"] == "inapplicable"


def test_a_greenhouse_world_has_no_glacial_history_to_reconstruct():
    report = pc.capability_report("terrestrial_greenhouse")
    states = {row["id"]: row["state"] for row in report["stages"]}
    assert states["glaciation"] == "inapplicable"


def test_capability_ids_are_the_declared_ones():
    for entry in pc.CLASSES:
        capabilities = entry["capabilities"]
        named = (set(capabilities["required"]) | set(capabilities["optional"])
                 | set(capabilities["inapplicable"]))
        assert named <= set(pc.CAPABILITY_IDS), entry["class_id"]


# ---------------------------------------------------------------------------
# Nothing existing breaks
# ---------------------------------------------------------------------------

def test_every_existing_preset_id_still_resolves_to_something():
    """Step 2, and the reason saved worlds and shared links keep working."""
    for preset_id in PRESETS:
        alias = pc.alias_for(preset_id)
        assert alias is not None, preset_id
        assert alias["kind"] in {"planet_profile", "geography"}
        assert alias["class_id"] in pc.CLASS_IDS


def test_the_two_families_partition_the_presets():
    profiles = {entry["preset"] for entry in pc.PLANET_PROFILES
                if entry["preset"]}
    geographies = set(pc.GEOGRAPHY_PRESETS)
    assert not (profiles & geographies), "a preset is one thing or the other"
    assert profiles | geographies == set(PRESETS)


def test_an_unknown_preset_has_no_alias():
    assert pc.alias_for("dyson_sphere") is None


def test_the_classification_is_derived_and_never_a_simulation_input():
    """PF1 requires every existing world to stay reproducible.

    The way that is guaranteed is that nothing in the pipeline reads a class:
    the taxonomy is computed *from* a saved configuration, so it cannot change
    a single number in a run.
    """
    import inspect

    source = inspect.getsource(pc)
    # The module reads configuration and returns descriptions. It must never
    # be in the business of writing one.
    assert "def apply" not in source
    assert "dataclasses.replace" not in source

    fields = {field.name for field in dataclasses.fields(CONFIG)}
    for name in ("class_id", "subclass_id", "classification_schema_version",
                 "model_profile_id"):
        assert name not in fields, (
            f"{name} became a config field; that needs a config migration, "
            "which PF1 explicitly defers")


# ---------------------------------------------------------------------------
# Classifying a finished world
# ---------------------------------------------------------------------------

def test_every_preset_classifies_into_a_supported_class():
    for preset_id in PRESETS:
        report = pc.classify_planet(_resolved(preset_id))
        assert report["class_id"] in pc.SUPPORTED_CLASS_IDS, preset_id
        assert report["confidence"] == "high", preset_id


def test_the_specific_classes_win_over_the_general_one():
    """Their ranges sit inside the habitable class's wider bounds."""
    assert pc.classify_planet(
        _resolved("greenhouse_ocean"))["class_id"] == "terrestrial_greenhouse"
    assert pc.classify_planet(
        _resolved("thin_cold"))["class_id"] == "terrestrial_marginal"
    assert pc.classify_planet(
        _resolved("balanced"))["class_id"] == "terrestrial_habitable"


def test_a_classification_reports_what_it_measured():
    report = pc.classify_planet(_resolved("thin_cold"))
    assert report["measured"]["surface_pressure_bar"] == pytest.approx(0.26)
    assert report["measured"]["radius_km"] == pytest.approx(4200.0)
    for field, bounds in report["ranges"].items():
        value = report["measured"][field]
        assert bounds["min"] <= value <= bounds["max"], field


def test_a_world_outside_every_range_is_a_guess_and_says_so():
    """A confident answer about a planet nothing describes would be a lie."""
    report = pc.classify_planet({
        "surface_pressure_bar": 400.0, "gravity": 90.0,
        "day_length_hours": 0.4, "star_luminosity_solar": 60.0,
        "target_land_fraction": 0.0})
    assert report["confidence"] == "low"
    assert "of" in report["matched_on"]


def test_an_empty_configuration_does_not_crash():
    report = pc.classify_planet({})
    assert report["class_id"] in pc.CLASS_IDS
    assert report["confidence"] == "low"


def test_a_non_numeric_value_is_treated_as_absent():
    report = pc.classify_planet({"surface_pressure_bar": "one bar",
                                 "gravity": float("nan")})
    assert report["measured"]["surface_pressure_bar"] is None
    assert report["measured"]["gravity"] is None


def test_describe_gives_one_readable_line():
    line = pc.describe(pc.classify_planet(_resolved("greenhouse_ocean")))
    assert line.startswith("Greenhouse terrestrial (Tg)")
    assert "confidence high" in line
    assert pc.ONTOLOGY_NOTE in line
    assert pc.describe({}) == ""


# ---------------------------------------------------------------------------
# Composing planet and geography
# ---------------------------------------------------------------------------

def test_the_two_decisions_compose_into_one_configuration():
    """Step 3, and the combination the old flat list could not express."""
    resolved = pc.resolve("thin_cold", "archipelago")
    assert resolved["class_id"] == "terrestrial_marginal"
    assert resolved["code"] == "Tm"
    config = resolved["config"]
    # From the planet.
    assert config["surface_pressure_bar"] == pytest.approx(0.26)
    # From the geography.
    assert config["n_assemblies"] == PRESETS["archipelago"]["config"]["n_assemblies"]


def test_where_the_two_disagree_the_field_owner_wins_and_it_is_reported():
    """The geography decides how the land is arranged; the planet decides the
    rest.

    "The planet always wins" quietly destroyed the author's geography: asking
    for a Pangaea in an ice age moved craton_max_latitude_deg from 50 to 89,
    which is the one field that makes a supercontinent a supercontinent. Every
    disagreement is still reported -- an author who picked two things that
    fight is told which one they got.
    """
    resolved = pc.resolve("thin_cold", "archipelago")
    rows = {row["field"]: row for row in resolved["overridden"]}
    assert "target_land_fraction" in rows
    for field, row in rows.items():
        assert row["geography_wanted"] != row["planet_set"]
        assert row["owner"] in ("geography", "planet")
        assert row["winner"] in ("geography", "planet")
        expected = (row["planet_set"] if row["winner"] == "planet"
                    else row["geography_wanted"])
        assert resolved["config"][field] == expected, field
        assert ("Your geography wins" in row["note"]
                if row["winner"] == "geography"
                else "The planet wins" in row["note"]), field
    # The land arrangement is the archipelago's, not the thin-cold planet's.
    assert rows["target_land_fraction"]["winner"] == "geography"
    assert resolved["config"]["target_land_fraction"] == (
        PRESETS["archipelago"]["config"]["target_land_fraction"])


def test_a_supercontinent_survives_a_planet_that_disagrees_with_it():
    resolved = pc.resolve("glaciated", "pangaea")
    pangaea = PRESETS["pangaea"]["config"]
    for field in ("craton_max_latitude_deg", "target_land_fraction",
                  "continental_crust_fraction"):
        assert resolved["config"][field] == pangaea[field], field
    # The ice age still gets its own axis.
    assert resolved["config"]["equator_sst_c"] == (
        PRESETS["ice_age"]["config"]["equator_sst_c"])


def test_a_planet_may_force_a_land_field_only_with_a_stated_reason():
    """Past 54 degrees of tilt the habitable ground really has moved to the
    poles, so that planet overrules the geography's craton limit -- and says
    why, in the note the author reads."""
    resolved = pc.resolve("high_obliquity", "pangaea")
    rows = {row["field"]: row for row in resolved["overridden"]}
    forced = rows["craton_max_latitude_deg"]
    assert forced["forced"] is True
    assert forced["winner"] == "planet"
    assert "poles collect more sunlight" in forced["note"]
    assert resolved["config"]["craton_max_latitude_deg"] == 84.0
    # Every forced field is a land field with a reason; nothing is forced by
    # accident.
    for profile_id, claims in pc.FORCED_FIELDS.items():
        pc.planet_profile(profile_id)
        for field, reason in claims.items():
            assert field in pc.GEOGRAPHY_FIELDS, field
            assert len(reason) > 20, field


def test_the_overrides_the_studio_sends_are_only_what_the_planet_won():
    """planet_config becomes generator overrides on top of the geography
    preset. Sending everything the profile asked for would re-apply the values
    the geography just kept and undo the composition on the way out."""
    resolved = pc.resolve("glaciated", "pangaea")
    assert "craton_max_latitude_deg" in resolved["planet_requested"]
    assert "craton_max_latitude_deg" not in resolved["planet_config"]
    assert resolved["planet_config"]["equator_sst_c"] == -0.0 + (
        PRESETS["ice_age"]["config"]["equator_sst_c"])
    for field, value in resolved["planet_config"].items():
        assert resolved["config"][field] == value, field


def test_an_earthlike_planet_leaves_the_geography_untouched():
    resolved = pc.resolve("earthlike", "pangaea")
    assert resolved["overridden"] == []
    assert resolved["config"] == PRESETS["pangaea"]["config"]


def test_an_unknown_geography_or_profile_is_refused():
    with pytest.raises(ValueError, match="no geography preset"):
        pc.resolve("earthlike", "ringworld")
    with pytest.raises(ValueError, match="no planet profile"):
        pc.resolve("dyson", "balanced")


def test_a_resolved_composition_carries_its_limits_and_capabilities():
    resolved = pc.resolve("greenhouse", "inland_sea")
    assert "glaciation" in resolved["capabilities"]["disabled"]
    assert resolved["limits"], "a composition must state what it cannot do"
    assert resolved["model_profile_id"] == "atlas.terrestrial.v1"
    assert resolved["schema_version"] == pc.CLASSIFICATION_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------

def test_the_catalogue_offers_every_class_and_marks_the_buildable_ones():
    catalog = pc.catalog()
    assert [row["class_id"] for row in catalog["classes"]] == list(pc.CLASS_IDS)
    assert [row["profile_id"] for row in catalog["planet_profiles"]] \
        == list(pc.PROFILE_IDS)
    assert [row["id"] for row in catalog["geographies"]] \
        == list(pc.GEOGRAPHY_PRESETS)
    for row in catalog["planet_profiles"]:
        assert row["can_generate"] is True, row["profile_id"]


def test_the_catalogue_is_json_serialisable():
    """It crosses an HTTP boundary, so tuples and sets would fail late."""
    json.dumps(pc.catalog())
    json.dumps(pc.classify_planet(_resolved("balanced")))
    json.dumps(pc.resolve("glaciated", "twin_hemispheres"))


def test_class_codes_are_unique_and_short():
    codes = [entry["code"] for entry in pc.CLASSES]
    assert len(codes) == len(set(codes))
    for code in codes:
        assert 1 <= len(code) <= 3


def test_the_code_is_not_the_only_identity():
    """The letters can be revised; the class_id is what a world is stored as."""
    for entry in pc.CLASSES:
        assert entry["class_id"] and entry["class_id"] != entry["code"]
    ids = [entry["class_id"] for entry in pc.CLASSES]
    assert len(ids) == len(set(ids))


def test_an_override_note_names_the_field_it_is_about():
    """Two numbers about nothing is not a report.

    An author cannot judge whether they mind losing a value they cannot
    identify, so every conflict names the setting that lost.
    """
    resolved = pc.resolve("thin_cold", "archipelago")
    assert resolved["overridden"]
    for row in resolved["overridden"]:
        assert row["note"].startswith(pc._setting_name(row["field"]) + ":"), row["note"]
        assert not row["note"].startswith(row["field"] + ":") or "_" not in row["field"]
