"""A World Brief is read through one schema, and every menu agrees with it.

`world.brief.BRIEF_SCHEMA` is the table of every field a brief holds. These
tests hold the rest of CartoVox to it:

* the page's menus offer exactly the schema's choices, in the schema's words,
  and the page's one copy of the Land coverage bands is the schema's;
* every starter brief, every thesis cue and every example thesis uses only
  those choices, and none of them makes a brief that will not build;
* a hostile brief — wrong types, unknown choices, unknown keys — never
  raises, never reaches the engine, and is said back field by field;
* a brief that contradicts itself is said back in words an author reads, and
  one with an error is refused a build rather than built and logged.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import pytest

from world import brief as B
from world.brief import (BRIEF_FIELDS, BRIEF_SCHEMA, DEFAULT_BRIEF, LAND_BANDS,
                         brief_overrides, build_refusal, normalize_brief,
                         read_brief, starter_brief, validate_brief)
from world.config import SETTING_CHOICES
from world.metrics import author_rule_spec, evaluate_brief_contract
from world.presets import PRESETS

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
NODE = shutil.which("node")


class _Selects(HTMLParser):
    """Every <select id> in the page, with its (value, words) options."""

    def __init__(self):
        super().__init__()
        self.selects: dict[str, list[list[str]]] = {}
        self._select = None
        self._option = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select" and attrs.get("id"):
            self._select = attrs["id"]
            self.selects[self._select] = []
        elif tag == "option" and self._select:
            self._option = [attrs.get("value", ""), ""]
            self.selects[self._select].append(self._option)

    def handle_endtag(self, tag):
        if tag == "select":
            self._select = None
        if tag == "option":
            self._option = None

    def handle_data(self, data):
        if self._option is not None:
            self._option[1] += data


_PARSER = _Selects()
_PARSER.feed(INDEX)
MENUS = {key: [(value, " ".join(words.split())) for value, words in rows]
         for key, rows in _PARSER.selects.items()}


def _options(path):
    return [(str(value), label) for value, label in BRIEF_FIELDS[path].options]


# --------------------------------------------------------------------------
# The schema is the one definition
# --------------------------------------------------------------------------

def test_the_default_brief_is_the_schema_and_reads_back_unchanged():
    assert [field.path for field in BRIEF_SCHEMA] == list(BRIEF_FIELDS)
    for field in BRIEF_SCHEMA:
        section, _, key = field.path.rpartition(".")
        holder = DEFAULT_BRIEF[section] if section else DEFAULT_BRIEF
        assert holder[key] == field.default, field.path
        if field.kind == "enum":
            assert field.default in field.values, field.path
        assert field.label and field.compiles_to, field.path
    brief, notes = read_brief(DEFAULT_BRIEF)
    assert brief == DEFAULT_BRIEF and notes == []
    assert validate_brief(DEFAULT_BRIEF) == []
    # Reading is idempotent: what comes out reads back as itself.
    assert normalize_brief(normalize_brief({"climate": {"temperature": "x"}})) \
        == normalize_brief({"climate": {"temperature": "x"}})


def test_the_dead_fields_are_gone():
    for dead in ("title", "author_notes", "topology.priority", "hydrology.lakes",
                 "civilisation.contact", "naming.readability",
                 "naming.related_languages"):
        assert dead not in BRIEF_FIELDS
        section, _, key = dead.rpartition(".")
        assert key not in (DEFAULT_BRIEF.get(section, {}) if section else DEFAULT_BRIEF)
    # The checkbox the page keeps in the brief is declared, not smuggled.
    assert BRIEF_FIELDS["civilisation.use_domestication_hearths"].kind == "flag"


def test_the_brief_choices_are_the_choices_the_engine_accepts():
    """The brief must never hand the config a value its own lists refuse.

    `apply_dict_overrides` does not check config.SETTING_CHOICES, which is how
    an unchecked magic source once reached the config as raw text.
    """
    pairs = {"magic.source": "magic_source", "magic.cost": "magic_cost",
             "naming.apostrophes": "name_apostrophe_policy",
             "naming.family_relation": "name_family_relation",
             "civilisation.lore": "generated_lore",
             "civilisation.realms": "realm_source"}
    for path, setting in pairs.items():
        assert set(BRIEF_FIELDS[path].values) == {
            value for value, _label in SETTING_CHOICES[setting]}, path
    assert set(BRIEF_FIELDS["story_frame"].values) == set(B.STORY_FRAME_OVERRIDES)
    assert set(BRIEF_FIELDS["geology.coasts"].values) - {B.AUTO} == set(B.COAST_OVERRIDES)
    assert set(BRIEF_FIELDS["climate.forests"].values) - {"natural"} == set(B.FOREST_COVER)
    assert set(BRIEF_FIELDS["topology.archetype"].values) == set(PRESETS)
    assert set(BRIEF_FIELDS["topology.land_fraction"].values) - {B.AUTO} == set(LAND_BANDS)


def test_every_graded_control_has_a_neutral_middle_and_steps_for_the_rest():
    """A graded control's default asks for nothing; every other choice is a
    step (or, for Land coverage, a target)."""
    graded = [field for field in BRIEF_SCHEMA if field.graded]
    assert {field.path for field in graded} == {
        "topology.land_fraction", "geology.age", "geology.coasts",
        "geology.mountains", "climate.temperature", "climate.wetness",
        "climate.seasonality", "climate.forests", "hydrology.great_rivers"}
    for field in graded:
        neutral = AUTO_OF.get(field.path, B.AUTO)
        assert neutral in field.values, field.path
        if field.path == "topology.land_fraction":
            assert field.default is None
            continue
        assert field.default == neutral, field.path
        if field.path in B.GRADED_STEPS:
            # A held season (world/author_seasons.py) is the author's own, the
            # same on every planet, and no step from one.
            held = set(B.SEASONS_HELD) if field.path == "climate.seasonality" else set()
            assert set(B.GRADED_STEPS[field.path]) == set(field.values) - {neutral} - held, field.path


AUTO_OF = {"climate.forests": "natural"}


def test_every_brief_menu_offers_exactly_the_schema_choices():
    special = {"header-preset-select", "brief-density", "brief-land",
               "brief-family-min"}
    checked = 0
    for field in BRIEF_SCHEMA:
        if field.kind != "enum" or field.control in special:
            continue
        assert field.control in MENUS, f"{field.path}: no #{field.control} menu"
        assert MENUS[field.control] == _options(field.path), field.path
        checked += 1
    assert checked >= 17
    assert MENUS["brief-land"] == _options("topology.land_fraction")
    for control in ("brief-family-min", "brief-family-max"):
        assert MENUS[control] == _options("naming.family_count"), control
    # One select answers two questions: "<density>" or "<density>:authored".
    density = {value.split(":")[0] for value, _ in MENUS["brief-density"]}
    realms = {value.split(":")[1] if ":" in value else "generated"
              for value, _ in MENUS["brief-density"]}
    assert density == set(BRIEF_FIELDS["civilisation.density"].values)
    assert realms == set(BRIEF_FIELDS["civilisation.realms"].values)
    words = dict(MENUS["brief-density"])
    for value, label in BRIEF_FIELDS["civilisation.density"].options:
        assert label in words.values(), value
    assert 'id="brief-domestication-hearths"' in INDEX


def test_the_thesis_cues_land_on_the_controls_the_schema_names():
    for field, control in B.THESIS_FIELD_CONTROLS.items():
        assert BRIEF_FIELDS[field].control == control, field


def test_the_pages_land_bands_are_the_schemas():
    if not NODE:
        pytest.skip("node is required to read the browser module")
    probes = [[0.18, 0.27], [0.26, 0.36], [0.34, 0.45], [0.86, 0.9], [1, 1],
              [0.2, 0.35], [0.27, 0.29], [0.32, 0.34], [0.5, 0.7], [0.99, 1],
              [0.0, 0.0], ["a", 1], None]
    module = (ROOT / "web" / "world-brief.js").as_posix()
    script = (f"const m=require({json.dumps(module)});"
              f"const probes={json.dumps(probes)};"
              "process.stdout.write(JSON.stringify({bands:m.LAND_BANDS,"
              "read:probes.map(p=>m.landBand(p))}));")
    result = subprocess.run([NODE, "-e", script], capture_output=True,
                            text=True, timeout=60, check=True)
    page = json.loads(result.stdout)
    assert page["bands"] == LAND_BANDS
    assert page["read"] == [B._land_band(probe) for probe in probes]
    source = (ROOT / "web" / "world-brief.js").read_text(encoding="utf-8")
    # One copy: fill and collect both read it; no second table of ranges.
    assert source.count("[0.34, 0.45]") == 1 and ".34, .45" not in source


# --------------------------------------------------------------------------
# Starters, cues and examples use only the schema's choices
# --------------------------------------------------------------------------

@pytest.mark.parametrize("archetype", list(PRESETS))
def test_every_starter_uses_only_offered_choices_and_builds(archetype):
    brief = starter_brief(archetype)
    read, notes = read_brief(brief)
    assert notes == [], f"{archetype}: {notes}"
    assert read == brief
    assert validate_brief(brief) == []
    assert build_refusal(brief) is None


def test_the_two_starters_that_used_unoffered_words_now_say_what_they_meant():
    assert starter_brief("drowned")["geology"]["mountains"] == "subtle"
    assert brief_overrides(starter_brief("drowned"))[1]["relief_scale"] == 0.78
    # The dim star's little tilt is its preset's own: its starter leaves
    # Seasons on the planet rather than stepping Gentle off a tilt that is
    # gentle already.
    assert starter_brief("dim_star")["climate"]["seasonality"] == B.AUTO
    assert "axial_tilt_deg" not in brief_overrides(starter_brief("dim_star"))[1]


@pytest.mark.parametrize("archetype", list(PRESETS))
def test_no_starter_asks_its_preset_for_what_the_preset_already_is(archetype):
    """Starters were written as absolutes. Read as steps, Cold on the ice age,
    Warm and Lush on the tropics, Drowned on the drowned interior and Gentle
    on the dim star would each have made the world twice what its preset is;
    and a land band beside the preset's own share replaced it."""
    brief = starter_brief(archetype)
    assert brief["topology"]["land_fraction"] is None
    preset = PRESETS[archetype]["config"]
    stepped = {name for path, choices in B.GRADED_STEPS.items()
               for choice, steps in choices.items()
               for name in steps
               if (B._brief_value(brief, path) == choice
                   or (path == "climate.wetness"
                       and B.effective_wetness(brief) == choice))}
    assert not stepped & set(preset), (archetype, stepped & set(preset))


def test_every_thesis_cue_and_its_opposite_is_an_offered_choice():
    for _pattern, field, value, _label in B.THESIS_CUES:
        assert value in BRIEF_FIELDS[field].values, (field, value)
    for (field, value), (opposite, _label) in B.THESIS_INVERSE.items():
        assert value in BRIEF_FIELDS[field].values, (field, value)
        assert opposite in BRIEF_FIELDS[field].values, (field, opposite)


def _apply(brief, cue):
    field, value = cue["field"], cue["value"]
    if field.startswith("must_have."):
        brief["must_have"] = [rule for rule in brief["must_have"]
                              if rule not in cue.get("replace_rules", [])]
        brief["must_have"].append(cue.get("rule") or cue["label"])
    elif field.startswith("climate_zones."):
        brief["climate_zones"].append(value)
    elif field == "topology.land_fraction":
        brief["topology"]["land_fraction"] = list(LAND_BANDS[value])
    elif "." in field:
        section, key = field.split(".", 1)
        brief[section][key] = value
    else:
        brief[field] = value


@pytest.mark.parametrize("archetype", list(PRESETS))
def test_every_example_thesis_applied_in_full_still_builds(archetype):
    """Apply all on the example the starter ships with, then validate."""
    brief = starter_brief(archetype)
    brief["thesis"] = B.EXAMPLE_THESES.get(archetype, B.EXAMPLE_THESES["balanced"])
    reading = B.read_thesis(brief["thesis"], brief)
    for cue in reading["cues"]:
        if cue["kind"] == "brief" and not cue["agrees"]:
            _apply(brief, cue)
    _read, notes = read_brief(brief)
    assert notes == [], f"{archetype}: {notes}"
    errors = [m for m in validate_brief(brief) if m["level"] == "error"]
    assert errors == [], f"{archetype}: {errors}"


# --------------------------------------------------------------------------
# A hostile brief loses a field, never the session
# --------------------------------------------------------------------------

HOSTILE = [
    ({"naming": None}, "naming"),
    ({"topology": [0.3, 0.4]}, "topology"),
    ({"geology": None}, "geology"),
    ({"climate": "cold"}, "climate"),
    ({"naming": {"max_syllables": "four"}}, "naming.max_syllables"),
    ({"climate": {"temperature": "boiling"}}, "climate.temperature"),
    ({"story_frame": "space_opera"}, "story_frame"),
    ({"magic": {"source": "&lt;script&gt;"}}, "magic.source"),
    ({"magic": {"cost": ["high"]}}, "magic.cost"),
    ({"topology": {"land_fraction": "most of it"}}, "topology.land_fraction"),
    ({"naming": {"family_count": {"min": 2}}}, "naming.family_count"),
    ({"naming": {"allowed_families": "motu"}}, "naming.allowed_families"),
    ({"civilisation": {"use_domestication_hearths": "yes"}},
     "civilisation.use_domestication_hearths"),
    ({"thesis": 42}, "thesis"),
    ({"must_have": 7}, "must_have"),
    ({"climate_zones": "desert"}, "climate_zones"),
    ("a brief", "brief"),
]


@pytest.mark.parametrize(("raw", "field"), HOSTILE)
def test_a_hostile_field_falls_back_and_is_named(raw, field):
    brief = normalize_brief(raw)
    messages = validate_brief(raw)
    assert any(row["field"] == field and row["level"] == "warning"
               for row in messages), messages
    # Whatever came in, what goes out holds only offered choices.
    for path, spec in BRIEF_FIELDS.items():
        if spec.kind == "enum":
            section, _, key = path.rpartition(".")
            value = (brief[section] if section else brief)[key]
            assert value in spec.values, (path, value)
    archetype, overrides = brief_overrides(raw)
    assert archetype in PRESETS
    assert overrides["magic_source"] in BRIEF_FIELDS["magic.source"].values
    assert overrides["magic_cost"] in BRIEF_FIELDS["magic.cost"].values
    B.compile_brief(raw, seed=3, width=48, height=24)
    B.read_thesis("A cold world of rare magic.", raw if isinstance(raw, dict) else None)


def test_unknown_choices_fall_back_to_the_default_rather_than_being_stored():
    brief = normalize_brief({"climate": {"temperature": "boiling"},
                             "story_frame": "space_opera",
                             "naming": {"max_syllables": "four"}})
    assert brief["climate"]["temperature"] == B.AUTO
    assert brief["story_frame"] == "epic"
    assert brief["naming"]["max_syllables"] == 4
    assert normalize_brief({"naming": {"max_syllables": "5"}})["naming"]["max_syllables"] == 5


def test_rules_are_lists_of_words():
    assert normalize_brief({"must_have": "deserts"})["must_have"] == ["deserts"]
    # One rule, not one per character: it reads as the one word it is.
    assert B.rule_wetness(normalize_brief({"must_have": "deserts"}))["rules"] == [
        "Must have: deserts"]
    raw = {"avoid": [1, None, {"rule": 5}, "  ", "polar land",
                     {"rule": "many islands", "priority": "avoid"},
                     {"metric": "island_count", "min": 3, "colour": "red"}]}
    assert normalize_brief(raw)["avoid"] == [
        "polar land", {"rule": "many islands"},
        {"metric": "island_count", "min": 3}]
    notes = [row for row in validate_brief(raw) if row["field"] == "avoid"]
    assert len(notes) == 1 and "the number 1, empty, the number 5" in notes[0]["message"]


def test_unknown_keys_are_left_out_and_named_once():
    raw = {"title": "Old", "author_notes": "x", "topology": {"priority": "must"},
           "hydrology": {"lakes": "some"}, "civilisation": {"contact": "old"},
           "naming": {"readability": "novel_friendly"}, "schema_version": 1}
    brief = normalize_brief(raw)
    assert brief == DEFAULT_BRIEF
    notes = [row for row in validate_brief(raw) if "not part of" in row["message"]]
    assert len(notes) == 1
    assert notes[0]["code"] == "unknown_fields"
    for key in ("title", "author_notes", "topology.priority", "hydrology.lakes",
                "civilisation.contact", "naming.readability"):
        assert key in notes[0]["message"]


def test_a_land_band_name_reads_as_its_range():
    # The reading's cue value for Land coverage is a band name, and the
    # keyword preview builds from it.
    assert normalize_brief({"topology": {"land_fraction": "low"}})[
        "topology"]["land_fraction"] == LAND_BANDS["low"]


# --------------------------------------------------------------------------
# Briefs that contradict themselves
# --------------------------------------------------------------------------

def _messages(raw, field=None):
    return [row for row in validate_brief(raw)
            if field is None or row["field"] == field]


def test_land_coverage_that_runs_backwards_or_off_the_planet_is_an_error():
    for land in ([0.5, 0.3], [1.2, 1.5], [-0.1, 0.3]):
        rows = _messages({"topology": {"land_fraction": land}}, "topology.land_fraction")
        assert [row["level"] for row in rows] == ["error"], land
        assert build_refusal({"topology": {"land_fraction": land}})


def test_one_great_continent_with_a_count_of_several_is_said():
    raw = {"topology": {"archetype": "pangaea"},
           "must_have": ["exactly 3 major continents"]}
    rows = _messages(raw, "must_have")
    assert rows and rows[0]["level"] == "warning"
    assert "One Great Continent" in rows[0]["message"]
    assert not _messages({"topology": {"archetype": "pangaea"},
                          "must_have": ["exactly 1 major continent"]}, "must_have")


def test_flat_land_with_high_mountains_cannot_be_built():
    raw = {"geology": {"mountains": "flat"}, "must_have": ["high mountains"],
           "prefer": ["towering peaks"]}
    assert [row["level"] for row in _messages(raw, "must_have")] == ["error"]
    assert [row["level"] for row in _messages(raw, "prefer")] == ["warning"]
    assert "None: flat land to sculpt" in build_refusal(raw)
    assert build_refusal({"geology": {"mountains": "flat"},
                          "avoid": ["high mountains"]}) is None


def test_a_smooth_coast_is_left_to_the_author_and_said_to_be():
    raw = {"must_have": ["a smooth coast"]}
    rows = _messages(raw, "must_have")
    assert rows and rows[0]["level"] == "warning"
    assert "left to you" in rows[0]["message"]
    spec = author_rule_spec("a smooth coast", "must")
    assert spec["scored"] is False and spec["kind"] == "unread"
    check = evaluate_brief_contract(normalize_brief(raw), {
        "coast_complexity": 40.0, "major_continent_count": 3,
        "largest_land_share": 0.5})["checks"][-1]
    assert check["scored"] is False and check["passed"] is None
    # A broken coast is still counted.
    assert author_rule_spec("a broken coast", "must")["scored"] is True


def test_no_peoples_with_drawn_realms_is_said():
    rows = _messages({"civilisation": {"density": "none", "realms": "authored"}},
                     "civilisation.realms")
    assert rows and rows[0]["level"] == "warning"
    assert not _messages({"civilisation": {"density": "none"}}, "civilisation.realms")


# --------------------------------------------------------------------------
# An error stops a build
# --------------------------------------------------------------------------

BROKEN = {"topology": {"land_fraction": [0.5, 0.3]}}


def test_the_generate_route_refuses_a_brief_with_an_error(tmp_path):
    from studio_routes import jobs
    with patch.object(jobs, "_launch") as launch:
        response = jobs.post_generate(
            {"seed": 5, "atlas": False, "brief": BROKEN},
            {"worlds_root": lambda: str(tmp_path)})
    assert response.status == 400
    assert response.body["error"].startswith("Fix the World Brief before building:")
    assert "Swap them" in response.body["error"]
    launch.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_the_runner_refuses_one_that_reaches_it_another_way(tmp_path):
    from world.job_runners import GenerationSpec, run_generation
    spec = GenerationSpec(
        world_id="w", out_dir=str(tmp_path / "w"), seed=5, preset="balanced",
        atlas=False, atlas_options={}, tier="sketch", world_name="",
        user_overrides={}, world_brief=BROKEN, foundation_history_id="",
        foundation_path="", terrain_bytes=None, terrain_filename="",
        terrain_source_bytes=None, terrain_source_filename="",
        terrain_preparation=None, nation_brief=None, tectonic_intent=None)
    with pytest.raises(ValueError, match="Fix the World Brief before building"):
        run_generation(object(), spec)
    assert not (tmp_path / "w").exists()


def test_the_reading_says_the_briefs_messages_while_it_is_written():
    from studio_routes.create import post_brief_reading
    response = post_brief_reading({"thesis": "", "brief": {
        "climate": {"temperature": "boiling"}, **BROKEN}})
    levels = {row["field"]: row["level"] for row in response.body["messages"]}
    assert levels == {"climate.temperature": "warning",
                      "topology.land_fraction": "error"}
    assert post_brief_reading({"thesis": "", "brief": starter_brief()}).body[
        "messages"] == []


# --------------------------------------------------------------------------
# A recipe file can only lose a field
# --------------------------------------------------------------------------

RECIPE = {"kind": "cartovox-world-recipe", "schema_version": 1, "seed": 4,
          "preset": "balanced", "overrides": {}, "brief": {"thesis": "x"},
          "tier": "quick", "atlas": False, "atlas_options": {}, "notes": [],
          "world_name": "W"}


@pytest.mark.parametrize(("raw", "field"), [row for row in HOSTILE
                                            if isinstance(row[0], dict)])
def test_a_hostile_recipe_brief_loses_only_that_field(raw, field):
    from world.world_recipe import normalise_recipe
    result = normalise_recipe({**RECIPE, "brief": raw})
    assert result["recipe"] is not None and result["problems"] == []
    assert result["recipe"]["brief"] == normalize_brief(raw)
    assert any(note.startswith("World Brief:") for note in result["notes"])


def test_no_part_of_a_recipe_can_raise():
    from world.world_recipe import normalise_recipe
    hostile = [None, 5, "x", [1, 2], {"a": 1}, True, 1.5, -1, [None], {"a": None}]
    for key in RECIPE:
        for value in hostile:
            normalise_recipe({**RECIPE, key: value})
    errors = normalise_recipe({**RECIPE, "brief": BROKEN})["notes"]
    assert any("Swap them" in note for note in errors)


def test_a_retired_choice_is_coded_so_create_can_leave_it_unsaid():
    """A Delta V6 brief's middles ("prominent", "temperate") read as the
    controls' defaults; the note says so for API callers, coded so Describe
    does not list it under the story."""
    brief, notes = B.read_brief({"geology": {"mountains": "prominent"},
                               "climate": {"temperature": "temperate"}})
    assert brief["geology"]["mountains"] == "auto"
    assert brief["climate"]["temperature"] == "auto"
    coded = {note["field"]: note.get("code") for note in notes}
    assert coded["geology.mountains"] == "unread_choice"
    assert coded["climate.temperature"] == "unread_choice"
