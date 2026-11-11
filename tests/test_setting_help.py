"""UX2 — what each setting actually changes.

The module's whole claim is that its answers are measured from the code rather
than written down beside it, so most of these tests are guards on that claim:
if a new pipeline module appears, or a driver starts reading a setting with
nowhere declared for it to land, or a gate is asserted over a field the gate
cannot reach, the suite fails rather than the panel quietly lying.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from world import setting_help as sh
from world.config import CONFIG, config_schema
from world.presets import get_preset_config


EXPOSED = [f["name"] for group in config_schema() for f in group["fields"]]


# ---------------------------------------------------------------------------
# The measurement itself
# ---------------------------------------------------------------------------

def test_every_reading_module_belongs_to_a_declared_system():
    """A module nobody attributed makes every setting it reads under-report.

    This is the guard that matters most. Without it a new stage could read
    thirty settings and each of their panels would silently omit it.
    """
    assert sh.unattributed_modules() == {}


def test_no_driver_reads_a_setting_with_nowhere_to_land():
    assert sh.undeclared_driver_reads() == ()


def test_declared_systems_are_all_reachable():
    """A system nothing maps to is a name in a table, not a fact."""
    mapped = set(sh.MODULE_SYSTEM.values()) | {
        s for targets in sh.DRIVER_ROUTES.values() for s in targets}
    declared = {s["id"] for s in sh.SYSTEMS}
    assert declared - mapped == set()


def test_driver_routes_name_real_systems():
    declared = {s["id"] for s in sh.SYSTEMS}
    for field, targets in sh.DRIVER_ROUTES.items():
        for target in targets:
            assert target in declared, f"{field} routes to unknown {target}"


def test_every_exposed_setting_gets_an_answer():
    described = {f["field"] for g in sh.describe()["groups"] for f in g["fields"]}
    assert described == set(EXPOSED)


def test_reach_is_measured_not_guessed():
    """Spot-check the measurement against reads anybody can go and read."""
    assert "climate" in sh.systems_for("lapse_rate_c_per_km")
    assert "tectonics" in sh.systems_for("n_plates")
    assert "hydrology" in sh.systems_for("river_threshold_km2")
    assert "atlas" in sh.systems_for("atlas_coast_weight_px")
    assert "lore" in sh.systems_for("magic_source")


# ---------------------------------------------------------------------------
# The claim UX2 exists to protect
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field", ["magic_source", "magic_cost"])
def test_a_story_parameter_does_not_claim_to_move_the_planet(field):
    """The item's own example. These decide prose and nothing else."""
    systems = sh.systems_for(field)
    kinds = {sh._SYSTEM_BY_ID[s]["kind"] for s in systems}
    assert not (kinds & {"physical", "biosphere"}), \
        f"{field} reaches {systems}; the help must not say otherwise"
    absent = {a["id"] for a in sh.help_for(field)["does_not_affect"]}
    assert {"tectonics", "climate", "hydrology"} <= absent


def test_does_not_affect_is_silent_where_it_would_be_noise():
    """A climate setting is not told it does not affect the climate."""
    assert sh.does_not_affect("lapse_rate_c_per_km") == ()
    assert sh.does_not_affect("n_plates") == ()


def test_a_physical_setting_is_never_sold_as_presentation():
    for field in EXPOSED:
        systems = sh.systems_for(field)
        kinds = {sh._SYSTEM_BY_ID[s]["kind"] for s in systems}
        cost = sh.cost_for(field)["id"]
        if kinds & {"physical", "biosphere"}:
            assert cost in ("deep", "late"), \
                f"{field} reaches {systems} but is described as {cost}"


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------

def test_no_gate_claims_more_than_it_can_deliver():
    """Every gated reader can see its gate, or is exempted with a reason.

    This is what caught the graticule step claiming to be switched off by a
    flag Render Studio never reads, and the two port settings being claimed as
    part of sea lanes when they decide which settlements are ports either way.
    """
    assert sh.broken_gates() == {}


def test_a_setting_read_either_way_is_not_gated_and_says_who_reads_it():
    """The moon settings, the realm reach, the wilderness and the realm grid
    were claimed as switched off by tides, realms or roads while Sky & planet
    and the Nations preview read them with the switch off. They are not gated
    now, and the sheet names the reader instead."""
    reads = sh.measure_reads()
    assert {"moon_mass_lunar", "moon_distance_km", "moon_orbital_period_days",
            "moon_inclination_deg", "realm_reach_km", "wilderness_share",
            "road_coarsen"} <= set(sh.READ_EITHER_WAY)
    for field, (switch, module, text) in sh.READ_EITHER_WAY.items():
        assert field not in sh.GATES.get(switch, ()), f"{field} is still gated"
        assert module in reads[field]["modules"], f"{module} no longer reads {field}"
        assert module not in reads[switch]["modules"], f"{module} reads {switch} now"
        off = sh.warnings_for(field, {switch: False})
        kinds = {w["kind"] for w in off}
        assert "either" in kinds and not kinds & {"gated", "ignored"}
        assert text in [w["text"] for w in off]
        assert switch not in {item["field"] for item in sh.related_for(field)
                              if item["kind"] == "gate"}


def test_every_gate_exemption_carries_a_reason():
    for key, reason in sh.GATE_EXEMPTIONS.items():
        assert reason.strip(), f"{key} is exempted with no reason given"


def test_gates_and_gated_fields_all_exist():
    known = set(EXPOSED)
    for gate, gated in sh.GATES.items():
        assert gate in known, f"unknown gate {gate}"
        for field in gated:
            assert field in known, f"{gate} gates unknown {field}"


def test_a_gated_field_says_it_is_ignored_only_when_it_is():
    kinds = lambda records: {w["kind"] for w in records}
    on = sh.warnings_for("glacial_max_erosion_m", {"glaciation_enabled": True})
    off = sh.warnings_for("glacial_max_erosion_m", {"glaciation_enabled": False})
    assert "gated" in kinds(on) and "ignored" not in kinds(on)
    assert "ignored" in kinds(off) and "gated" not in kinds(off)


def test_a_gate_says_how_much_it_switches_off():
    warnings = sh.warnings_for("glaciation_enabled")
    assert any(w["kind"] == "gate" for w in warnings)


# ---------------------------------------------------------------------------
# Controls that do nothing
# ---------------------------------------------------------------------------

def test_no_studio_control_is_read_by_nothing():
    """Every number the studio puts in front of an author does something.

    This list held two, and both were removed from PlanetConfig rather than
    wired up, because measuring what wiring them would have done is what
    settled it. If this fails, a control has appeared that nothing reads:
    wire it up, or take it out and bump CONFIG_SCHEMA_VERSION.
    """
    assert sorted(sh.inert_fields()) == sorted(sh.KNOWN_INERT) == []


def test_the_two_removed_controls_are_gone_rather_than_hidden():
    """Not moved to _HIDDEN_IN_STUDIO — removed from the model.

    Hiding an unread field silences `inert_fields`, which only looks at what
    the studio exposes, and leaves the field in PlanetConfig for the next
    reader to wonder about. Deletion is what the migration path is for.
    """
    known = {f.name for f in __import__("dataclasses").fields(CONFIG)}
    for gone in ("atlas_river_meander", "lake_seasonal_storage_years",
                 # schema 20: one hydrology model, and the retired pool solver's
                 "hydrology_model_version", "lake_shore_depth_m",
                 "lake_min_drainage_km2", "saltpan_min_depth_m",
                 "saltpan_min_drainage_km2", "saltpan_evaporative_threshold"):
        assert gone not in known
        assert gone not in sh.DEFINITIONS


def test_an_inert_setting_would_still_say_so_plainly():
    """The machinery that reports one is kept, even with nothing to report.

    `warnings_for` answers for any field, including one that is inert because
    nothing reads it rather than because it is named in KNOWN_INERT — which is
    how the next one would be caught.
    """
    warnings = sh.warnings_for("a_field_no_module_reads")
    assert any(w["kind"] == "inert" for w in warnings)
    assert sh.cost_for("a_field_no_module_reads")["id"] == "none"


# ---------------------------------------------------------------------------
# Definitions
# ---------------------------------------------------------------------------

def test_every_setting_has_some_explanation():
    """Ninety-three fields had no comment beside them at all."""
    missing = [f["field"] for g in sh.describe()["groups"] for f in g["fields"]
               if not f["definition"]]
    assert missing == []


def test_definitions_declare_where_they_came_from():
    for group in sh.describe()["groups"]:
        for field in group["fields"]:
            assert field["definition_source"] in ("authored", "note")


def test_language_family_bounds_explain_their_effective_limits():
    described = sh.describe()
    by_field = {field["field"]: field
                for group in described["groups"] for field in group["fields"]}
    minimum = by_field["name_family_min"]
    maximum = by_field["name_family_max"]
    assert minimum["definition_source"] == "authored"
    assert "fewest distinct language families" in minimum["definition"]
    assert "one-family mode" in minimum["definition"]
    assert maximum["definition_source"] == "authored"
    assert "most distinct language families" in maximum["definition"]
    assert "realm locks may exceed it" in maximum["definition"]


def test_hover_lines_are_short_and_for_real_fields():
    """The sheet shows only the hint, behind an "i": one sentence, fifteen
    words at most, and none at all for a setting its name already says."""
    known = {f.name for f in __import__("dataclasses").fields(CONFIG)}
    assert sorted(set(sh.HINTS) - known) == []
    long = {name: len(text.split()) for name, text in sh.HINTS.items()
            if len(text.split()) > sh.HINT_MAX_WORDS}
    assert long == {}
    assert sh.help_for("rotation_direction")["hint"]
    # A familiar idea carries no hover line; its definition still stands.
    assert sh.help_for("radius_km", note="Earth 6371")["hint"] == ""
    assert sh.help_for("radius_km", note="Earth 6371")["definition"]


def test_authored_definitions_are_for_real_fields():
    known = {f.name for f in __import__("dataclasses").fields(CONFIG)}
    unknown = sorted(set(sh.DEFINITIONS) - known)
    assert unknown == []


def test_expensive_and_surprise_notes_are_for_real_fields():
    known = set(EXPOSED)
    assert sorted(set(sh.EXPENSIVE) - known) == []
    assert sorted(set(sh.SURPRISES) - known) == []


# ---------------------------------------------------------------------------
# Resolved values
# ---------------------------------------------------------------------------

def test_provenance_separates_the_preset_from_the_author():
    cfg = get_preset_config("ice_age")
    described = sh.describe(cfg, values={"target_land_fraction": 0.55})
    by_field = {f["field"]: f for g in described["groups"] for f in g["fields"]}

    mine = by_field["target_land_fraction"]["provenance"]
    assert mine["source"] == "author" and mine["changed"] is True
    assert mine["value"] == 0.55

    # ice_age moves the tilt; the author did not.
    theirs = by_field["axial_tilt_deg"]["provenance"]
    assert theirs["source"] == "preset"
    assert theirs["from_preset"] is True
    assert theirs["changed"] is False


def test_an_untouched_default_says_it_is_a_default():
    described = sh.describe()
    by_field = {f["field"]: f for g in described["groups"] for f in g["fields"]}
    record = by_field["hillshade_azimuth_deg"]["provenance"]
    assert record["source"] == "default"
    assert record["from_preset"] is False


# ---------------------------------------------------------------------------
# It is a description, never an input
# ---------------------------------------------------------------------------

def test_the_module_never_changes_a_config():
    """PF1 made the same promise about the planet classifier and enforced it
    by reading its own source. The same reasoning applies here: a help module
    that could write into a config would be a simulation input pretending to
    be documentation."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "world", "setting_help.py")
    with open(path, encoding="utf-8") as handle:
        source = handle.read()
    for forbidden in ("setattr(", "dataclasses.replace", "apply_dict_overrides",
                      "clamp_field("):
        assert forbidden not in source, \
            f"setting_help must not be able to {forbidden}"


def test_describing_a_config_leaves_it_alone():
    cfg = get_preset_config("balanced")
    before = {f.name: getattr(cfg, f.name)
              for f in __import__("dataclasses").fields(cfg)}
    sh.describe(cfg, values={"n_plates": 3, "glaciation_enabled": False})
    after = {f.name: getattr(cfg, f.name)
             for f in __import__("dataclasses").fields(cfg)}
    assert before == after


# ---------------------------------------------------------------------------
# The client contract
# ---------------------------------------------------------------------------

def test_the_settings_sheet_renders_every_cost_it_styles():
    """A cost id with no rule in settings-help.css falls back to unstyled."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "settings-help.css"), encoding="utf-8") as h:
        css = h.read()
    for cost in sh.COSTS:
        assert f".setting-cost-{cost}" in css, f"no style for cost {cost}"


def test_the_settings_sheet_styles_every_system_kind():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "settings-help.css"), encoding="utf-8") as h:
        css = h.read()
    for system in sh.SYSTEMS:
        assert f".kind-{system['kind']}" in css, \
            f"no chip style for kind {system['kind']}"


def test_the_help_stylesheet_is_actually_loaded():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "index.html"), encoding="utf-8") as h:
        markup = h.read()
    assert "settings-help.css" in markup
    assert 'id="settings-resolved"' in markup


# ---------------------------------------------------------------------------
# The cheap parameter-preview harness
# ---------------------------------------------------------------------------
# Its one rule is that a preview calls the code the simulation calls. These
# check the rule holds rather than that the pictures look nice.

from world import setting_preview as sp


def test_a_preview_only_exists_where_the_simulation_has_a_closed_form():
    known = set(EXPOSED)
    for field in sp.PREVIEWS:
        assert field in known, f"preview for unknown setting {field}"


def test_a_setting_with_no_honest_demonstration_says_so():
    record = sp.preview("target_land_fraction")
    assert record["available"] is False
    assert record["why_not"]
    # And points somewhere real rather than apologising.
    assert record["instead"]["tab"] == "explorer"


def test_every_refusal_offers_preview_instead():
    for field in EXPOSED:
        if field in sp.PREVIEWS:
            continue
        record = sp.preview(field)
        assert record["available"] is False
        assert record["why_not"].strip()
        assert record["instead"]["label"]


def test_a_preview_shows_both_the_current_and_the_proposed_value():
    record = sp.preview("axial_tilt_deg", 45.0)
    assert record["available"] is True
    roles = [s["role"] for s in record["series"]]
    assert roles == ["current", "proposed"]
    assert len(record["series"][0]["y"]) == len(record["x"])


def test_an_unchanged_value_draws_one_line_not_two():
    record = sp.preview("axial_tilt_deg", CONFIG.axial_tilt_deg)
    assert [s["role"] for s in record["series"]] == ["current"]


def test_the_tilt_preview_reproduces_the_physics():
    """A high obliquity gives the poles more annual sun, not less.

    If this ever fails the preview has stopped agreeing with orbit.py, which
    is the only thing making it honest.
    """
    record = sp.preview("axial_tilt_deg", 60.0)
    now, then = record["series"][0]["y"], record["series"][1]["y"]
    assert then[-1] > now[-1], "60 degrees of tilt must brighten the pole"
    assert then[len(then) // 2] < now[len(now) // 2], "and dim the equator"


def test_a_preview_clamps_like_the_generator_does():
    """A curve for a value the generator would refuse is a lie about it."""
    record = sp.preview("axial_tilt_deg", 999.0)
    labels = [s["label"] for s in record["series"]]
    assert not any("999" in label for label in labels)


def test_a_preview_never_changes_the_config_it_was_given():
    cfg = get_preset_config("balanced")
    before = {f.name: getattr(cfg, f.name)
              for f in __import__("dataclasses").fields(cfg)}
    for field in sp.previewable():
        sp.preview(field, None, cfg)
    after = {f.name: getattr(cfg, f.name)
             for f in __import__("dataclasses").fields(cfg)}
    assert before == after


def test_an_unknown_setting_is_refused_rather_than_invented():
    with pytest.raises(KeyError):
        sp.preview("no_such_setting")


def test_every_preview_names_the_code_it_called():
    """The source line is the whole claim; a preview without one is a drawing."""
    for field in sp.previewable():
        record = sp.preview(field, None)
        assert record["source"].strip(), f"{field} does not say what it called"


# --- everyday search words (2026-11-11) --------------------------------------

def test_every_search_word_pattern_finds_a_real_setting():
    import re
    names = [field["name"] for group in config_schema(CONFIG) for field in group["fields"]]
    idle = [pattern for pattern, _words in sh.SEARCH_WORDS
            if not any(re.search(pattern, name) for name in names)]
    assert idle == []


@pytest.mark.parametrize("word,field", [
    ("volcano", "n_hotspots"),
    ("kingdom", "n_minor_realms"),
    ("fog", "evaporation_rate"),
    ("monsoon", "itcz_shift_deg"),
    ("coral", "reef_max_depth_m"),
    ("harbours", "port_share"),
    ("language", "name_family_relation"),
])
def test_an_everyday_word_finds_its_setting(word, field):
    assert word in sh.help_for(field)["keywords"]


def test_search_words_do_not_reach_into_the_middle_of_a_name():
    # "rain" sits inside "terrain", "ore" inside "nearshore", "port"
    # inside "transport".
    assert "rainfall" not in sh.search_words("terrain_image_mode")
    assert "mining" not in sh.search_words("nearshore_depth_m_per_km")
    assert "harbours" not in sh.search_words("heat_transport_passes")


def test_every_question_names_settings_on_the_sheet():
    names = {field["name"] for group in config_schema(CONFIG) for field in group["fields"]}
    for question in sh.QUESTIONS:
        missing = [name for name in question["fields"] if name not in names]
        assert missing == [], (question["id"], missing)
        assert question["question"].endswith("?")
    described = sh.describe()
    assert [row["id"] for row in described["questions"]] == [row["id"] for row in sh.QUESTIONS]


def test_the_physical_questions_span_more_than_one_group():
    """The point of asking by question: how wet, how warm or how rugged a
    world is is spread over groups laid out by simulation stage. Peoples,
    names, magic, the sky and the maps' look each live in one group, where
    the chip is a shortcut rather than a gathering."""
    group_of = {field["name"]: group["id"] for group in config_schema(CONFIG)
                for field in group["fields"]}
    for question in sh.QUESTIONS:
        if question["id"] in ("names", "people", "magic", "sky", "look"):
            continue
        groups = {group_of[name] for name in question["fields"]}
        assert len(groups) > 1, question["id"]
