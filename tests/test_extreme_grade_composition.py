"""Planet-supplied temperature/relief grades and exact author intent."""
import copy
import dataclasses
import itertools
import hashlib
import json
from pathlib import Path

import pytest

from world import brief as B
from world.composition import compose, reading, setting_sources
from world.config import CONFIG, apply_dict_overrides
from world.generation_inputs import compiled_overrides
from world.presets import get_preset_config


def chosen(profile, *, preset="balanced", mountains="auto", temperature="auto", age="auto"):
    brief = B.starter_brief(preset)
    brief["geology"].update(mountains=mountains, age=age)
    brief["climate"]["temperature"] = temperature
    return brief, compose(brief, profile)


def test_towering_does_not_repeat_the_young_planets_relief():
    brief, row = chosen("young_violent", mountains="towering")
    assert row["baseline"].relief_scale == row["config"].relief_scale == 1.9
    text = {r["field"]: r for r in reading(brief, "young_violent")["rows"]}
    assert text["geology.mountains"]["values"] == {"relief_scale": 1.9}
    assert text["geology.mountains"]["source"] == "Towering, already supplied by Young and violent"


@pytest.mark.parametrize("profile,preset", [("glaciated", "balanced"), (None, "ice_age")])
def test_cold_completes_only_the_unsupplied_part_of_the_ice_age(profile, preset):
    brief, row = chosen(profile, preset=preset, temperature="cold")
    assert (row["config"].equator_sst_c, row["config"].polar_sst_c) == (23.0, -22.0)
    texts = {r["field"]: r for r in reading(brief, profile)["rows"]}
    assert "completes the grade from" in texts["climate.temperature"]["source"]
    assert "already supplied by" in setting_sources(row)["polar_sst_c"]["text"]


EVIDENCE = Path(__file__).resolve().parent / "fixtures/delta-v9/extreme-grades"


def _legacy_values(config, recorded):
    """Check newer settings retain their defaults and compare the original schema."""
    values = dataclasses.asdict(config)
    defaults = dataclasses.asdict(CONFIG)
    for key in values.keys() - recorded.keys():
        assert values[key] == defaults[key], key
    return {key: values[key] for key in recorded}


def test_all_earth_age_mountains_temperature_combinations_are_exact_legacy():
    artifact = EVIDENCE / "earth-combinations.json"
    before = json.loads(artifact.read_text())
    recorded = json.loads((EVIDENCE / "before.json").read_text())["exact_controls"]["earth"]
    assert len(before["combinations"]) == 36
    for record in before["combinations"]:
        age, mountains, temperature = (record[name] for name in ("age", "mountains", "temperature"))
        _, row = chosen("earthlike", age=age, mountains=mountains, temperature=temperature)
        payload = json.dumps(_legacy_values(row["config"], recorded), sort_keys=True, separators=(',', ':'))
        assert hashlib.sha256(payload.encode()).hexdigest() == record["config_sha256"], record


def test_opposite_direction_steps_and_advanced_numeric_choices_are_exact():
    brief, row = chosen("young_violent", mountains="subtle")
    assert row["config"].relief_scale == 1.482
    cold, row = chosen("tropical", temperature="cold")
    assert (row["config"].equator_sst_c, row["config"].polar_sst_c) == (25.5, -4.0)
    warm, row = chosen("glaciated", temperature="warm")
    assert (row["config"].equator_sst_c, row["config"].polar_sst_c) == (30.0, -15.0)
    numeric = {"relief_scale": 2.755, "equator_sst_c": 15.5, "polar_sst_c": -24.0}
    brief, _ = chosen("young_violent", mountains="towering", temperature="cold")
    cfg = compose(brief, "young_violent", numeric)["config"]
    assert {name: getattr(cfg, name) for name in numeric} == numeric


def test_mountain_grade_cannot_reverse_the_age_adjusted_relief():
    baseline = dataclasses.replace(CONFIG, relief_scale=0.5)
    brief = B.starter_brief()
    brief["geology"]["age"] = "young"
    young, _ = B.compile_choices(brief, baseline)
    brief["geology"]["mountains"] = "subtle"
    subtle, _ = B.compile_choices(brief, baseline)
    assert young["relief_scale"] == 0.64
    assert subtle["relief_scale"] == 0.5 <= young["relief_scale"]
    brief["geology"]["mountains"] = "towering"
    towering, _ = B.compile_choices(brief, baseline)
    assert towering["relief_scale"] == 0.725 > young["relief_scale"]


@pytest.mark.parametrize("profile,temperature,mountains", [
    ("young_violent", "auto", "towering"), ("glaciated", "cold", "auto")])
def test_reading_settings_search_preview_and_build_share_the_resolved_config(profile, temperature, mountains):
    from studio_routes.settings import post_config
    brief, composed = chosen(profile, temperature=temperature, mountains=mountains)
    archetype, overrides = compiled_overrides({"brief": brief, "planet_profile": profile,
                                              "overrides": {}, "tectonic_intent": None})
    cards = apply_dict_overrides(get_preset_config(archetype), overrides)
    built, _, _ = B.compile_brief(brief, seed=CONFIG.seed, planet_profile=profile)
    assert cards == built == composed["config"]
    settings = post_config({"brief": brief, "preset": archetype, "planet_profile": profile}).body
    values = {f["name"]: f["value"] for g in settings["groups"] for f in g["fields"]}
    for name in ("relief_scale", "equator_sst_c", "polar_sst_c"):
        assert values[name] == getattr(built, name)


def test_blank_default_earth_and_saved_resolved_numbers_match_recorded_baseline():
    evidence = EVIDENCE / "before.json"
    before = json.loads(evidence.read_text())
    for name, brief, profile in [("blank", None, None), ("default", B.DEFAULT_BRIEF, None),
                                 ("earth", B.DEFAULT_BRIEF, "earthlike")]:
        recorded = before["exact_controls"][name]
        values = _legacy_values(compose(brief, profile)["config"], recorded)
        assert json.loads(json.dumps(values)) == recorded
    # Saved resolved configs are numbers, not a request to compile grades.
    for case in before["cases"]:
        cfg = apply_dict_overrides(CONFIG, case["chosen_config"])
        for name in ("relief_scale", "equator_sst_c", "polar_sst_c"):
            assert getattr(cfg, name) == case["chosen_config"][name]
