"""A card is drawn from the inputs its build will be given.

Two audits measured candidates that did not keep their promise: the search
and every preview sent only the Advanced settings while the build added the
planet profile and the tectonic drawing (a thin, cold planet's six-continent
card built as one), the search counted thesis cues as unapplied after the
author applied them, and Mountains "None: flat" levelled the build but not
the preview. These pin the search, the previews and the build to one set of
structural inputs (world/generation_inputs.py).
"""
import copy
import dataclasses
import json
from unittest.mock import patch

import numpy as np
import pytest

from tests.test_story_contract import metrics as card_metrics
from world.brief import compile_brief, read_thesis, starter_brief
from world.config import apply_dict_overrides
from world.generation_inputs import (compiled_overrides, inputs_hash,
                                     intent_as_built, structural_inputs,
                                     tectonic_intent as accepted_intent)
from world.planet_classes import resolve
from world.presets import get_preset_config
from world.preview import generate_preview, structure_for_config
from world.search import search_candidates
from world.tectonic_intent import load_intent

# As the Tectonic Director sends it: every record carries its own id.
INTENT = {"plates": [{"id": "plate_north", "name": "North", "lat": 40, "lon": -30,
                      "continental": True, "drift_bearing_deg": 90},
                     {"id": "plate_south", "name": "South", "lat": -35, "lon": 60}],
          "cratons": [{"id": "craton_shield", "name": "Shield", "lat": 20, "lon": 10,
                       "radius_km": 1500}]}


def _request(profile="thin_cold", advanced=None, intent=INTENT, brief=None):
    """What AtlasCreateWorkflow.generationInputs sends, for one planet: the
    planet as itself and the Advanced changes as the overrides; the server
    composes the planet under the brief (world/composition.py)."""
    brief = brief or starter_brief("balanced")
    return {"brief": brief, "overrides": dict(advanced or {}),
            "planet_profile": profile, "tectonic_intent": copy.deepcopy(intent)}


def _fields(cfg):
    return {field.name: getattr(cfg, field.name) for field in dataclasses.fields(cfg)
            if field.name not in ("seed", "width", "height", "out_dir",
                                  "tectonic_intent_path")}


def _build_spec(body, tmp_path):
    """The GenerationSpec the generate route hands its runner, and its promise."""
    from studio_routes import jobs
    captured = {}

    def launch(_context, job):
        with patch.object(jobs.job_runners, "run_generation",
                          side_effect=lambda _handle, spec: captured.update(spec=spec)):
            job.runner(None)
        return jobs.JsonResponse({"world_id": job.world_id}, 200)

    with patch.object(jobs, "_launch", side_effect=launch):
        response = jobs.post_generate({"seed": 222, "atlas": False, "tier": "quick", **body},
                                      {"worlds_root": lambda: str(tmp_path)})
    assert response.status == 200, response.body
    return captured["spec"], tmp_path / response.body["world_id"]


@pytest.mark.parametrize("profile", ["thin_cold", "glaciated", "greenhouse", "young_violent"])
def test_the_search_compiles_exactly_the_config_the_build_compiles(profile, tmp_path):
    advanced = {"axial_tilt_deg": 31.0, "n_plates": 14}
    brief = starter_brief("balanced")
    brief["must_have"] = [{"rule": "four continents"}]
    body = _request(profile, advanced, brief=brief)
    spec, _world = _build_spec(body, tmp_path)
    assert spec.planet_profile == profile and dict(spec.user_overrides) == advanced
    built, _brief, _messages = compile_brief(spec.world_brief, seed=spec.seed,
                                             expert_overrides=dict(spec.user_overrides),
                                             planet_profile=spec.planet_profile)
    inputs = structural_inputs(body)
    archetype, compiled = compiled_overrides(inputs)
    searched = apply_dict_overrides(get_preset_config(archetype), compiled)
    assert _fields(searched) == _fields(built)
    # The planet's settings and the Advanced changes both reached it.
    assert searched.axial_tilt_deg == 31.0 and searched.n_plates == 14
    planet = resolve(profile, "balanced")["planet_config"]
    assert {key: getattr(searched, key) for key in planet if key not in advanced} == \
        pytest.approx({key: value for key, value in planet.items() if key not in advanced})
    # The tectonic drawing the build writes and reads back is the one the
    # search draws with.
    path = tmp_path / "intent.json"
    path.write_text(json.dumps(spec.tectonic_intent))
    assert intent_as_built(inputs["tectonic_intent"]) == load_intent(str(path))


def test_a_preview_draws_the_tectonic_drawing_as_the_build_reads_it(tmp_path):
    cfg = dataclasses.replace(get_preset_config("balanced"), width=120, height=60, seed=11)
    path = tmp_path / "tectonic_intent.json"
    path.write_text(json.dumps(accepted_intent(INTENT)))
    from_file = dataclasses.replace(cfg, tectonic_intent_path="tectonic_intent.json",
                                    out_dir=str(tmp_path))
    _grid, built_tec, built, built_land = structure_for_config(from_file, 11)
    drawn = intent_as_built(INTENT)
    _grid, preview_tec, preview, preview_land = structure_for_config(cfg, 11, drawn)
    assert built_tec.intent is not None and preview_tec.intent is not None
    assert np.array_equal(built, preview) and np.array_equal(built_land, preview_land)
    _grid, _tec, plain, _land = structure_for_config(cfg, 11)
    assert not np.array_equal(plain, preview), "the drawing changes the world"


def test_every_search_request_and_its_cards_carry_the_inputs_they_were_drawn_from():
    body = _request("glaciated", {"axial_tilt_deg": 30.0})

    def preview(seed, archetype, width, height, overrides, include_image,
                tectonic_intent=None):
        calls.append((archetype, overrides, tectonic_intent))
        return {"seed": seed, "metrics": card_metrics(), "stats": {}, "thumbnail": "x"}

    calls = []
    with patch("world.search._cached_preview", side_effect=preview):
        from studio_routes.actions import post_search, post_variations
        searched = post_search({**body, "budget": 4, "count": 2}, {}, {}).body
        varied = post_variations({**body, "parent_seed": 5, "count": 2}, {}, {}).body
    archetype, compiled = compiled_overrides(structural_inputs(body))
    drawn = intent_as_built(structural_inputs(body)["tectonic_intent"])
    assert calls and all(call == (archetype, compiled, drawn) for call in calls[:5])
    for call_archetype, call_overrides, call_intent in calls[5:]:
        assert call_archetype == archetype and call_intent == drawn
        assert {key: value for key, value in call_overrides.items()
                if key not in {"coast_raggedness", "craton_warp", "craton_gulf_warp", "continental_relief_m"}} == {
                key: value for key, value in compiled.items()
                if key not in {"coast_raggedness", "craton_warp", "craton_gulf_warp", "continental_relief_m"}}
    stamp = inputs_hash(structural_inputs(body))
    assert {row["inputs_hash"] for row in searched["results"]} == {stamp}
    for result in (searched, varied):
        assert result["inputs_hash"] == stamp
        assert {row["search_seed"] for row in result["results"]} == {result["search_seed"]}
    for row in varied["results"]:
        effective = {**body, "overrides": {**body.get("overrides", {}), **row["variation_overrides"]}}
        assert row["inputs_hash"] == inputs_hash(structural_inputs(effective))


def test_the_search_counts_unapplied_cues_as_the_reading_the_author_sees():
    brief = starter_brief("balanced")
    brief["thesis"] = "A glaciated world of ice sheets and cold seas."
    body = _request("glaciated", {}, intent=None, brief=brief)
    seen = read_thesis(brief["thesis"], brief, settings={}, planet_profile="glaciated")
    planetless = read_thesis(brief["thesis"], brief)
    assert seen["conflict_count"] < planetless["conflict_count"], "the planet answers a cue"
    with patch("world.search._cached_preview", side_effect=lambda seed, *_a, **_k: {
            "seed": seed, "metrics": card_metrics(), "stats": {}, "thumbnail": "x"}):
        result = search_candidates(brief, budget=2, count=1,
                                   **{"expert_overrides": body["overrides"],
                                      "planet_profile": "glaciated"})
    assert result["search_contract"]["unapplied_cue_count"] == seen["conflict_count"]
    assert result["results"][0]["contract"]["unapplied_cue_count"] == seen["conflict_count"]


def test_flat_mountains_level_the_preview_as_they_level_the_build():
    flat = generate_preview(222, width=120, height=60, include_image=False,
                            overrides={"land_relief": "flat"})
    raised = generate_preview(222, width=120, height=60, include_image=False)
    assert raised["stats"]["highest_peak_m"] > 3000
    assert flat["stats"]["highest_peak_m"] < 600
    # Levelled land keeps its coastline: the same land, only lower.
    assert flat["metrics"]["shape_signature"] == raised["metrics"]["shape_signature"]
    assert flat["stats"]["land_fraction_pct"] == raised["stats"]["land_fraction_pct"]


def test_a_flat_brief_cannot_pass_a_high_mountains_check_on_its_cards():
    brief = starter_brief("balanced")
    brief["geology"]["mountains"] = "flat"
    brief["prefer"] = [{"rule": "high mountains"}]
    result = search_candidates(brief, budget=2, count=2, width=120, height=60)
    for row in result["results"]:
        check = next(item for item in row["contract"]["checks"]
                     if item["label"] == "high mountains")
        assert check["passed"] is False and row["stats"]["highest_peak_m"] < 600


def test_the_inputs_hash_names_every_structural_input_and_nothing_else():
    body = _request("thin_cold", {"n_plates": 12})
    stamp = inputs_hash(structural_inputs(body))
    reordered = {key: body[key] for key in reversed(list(body))}
    reordered["overrides"] = dict(reversed(list(body["overrides"].items())))
    assert inputs_hash(structural_inputs(reordered)) == stamp
    assert inputs_hash(structural_inputs({**body, "seed": 9, "tier": "full"})) == stamp
    changed = []
    for key, value in (("planet_profile", "glaciated"),
                       ("overrides", {**body["overrides"], "n_plates": 13}),
                       ("tectonic_intent", None),
                       ("brief", {**body["brief"], "thesis": "Another world."})):
        changed.append(inputs_hash(structural_inputs({**body, key: value})))
    assert stamp not in changed and len(set(changed)) == 4


def test_a_brief_without_placed_features_keeps_its_delta_v8_inputs_name():
    """Recent searches from V8 must still match the same inputs."""
    inputs = {"brief": {"thesis": "A desert in the south.", "topology": {"archetype": "balanced"}},
              "overrides": {}, "planet_profile": None, "tectonic_intent": None}
    assert inputs_hash(inputs) == "3d99e13151d668c3"  # as Delta V8 (8b566f04) named it
    assert inputs_hash({**inputs, "brief": {**inputs["brief"], "region_briefs": []}}) == "3d99e13151d668c3"
    from world.thesis_places import read_places
    regions = [p["region"] for p in read_places("mountains in the north")["proposals"]]
    assert inputs_hash({**inputs, "brief": {**inputs["brief"], "region_briefs": regions}}) != "3d99e13151d668c3"


def test_an_advanced_grid_size_does_not_resize_the_cards():
    _archetype, compiled = compiled_overrides(structural_inputs(
        {"brief": starter_brief("balanced"), "overrides": {"width": 1440, "height": 720,
                                                           "seed": 3, "n_plates": 9}}))
    assert "width" not in compiled and "height" not in compiled and "seed" not in compiled
    assert compiled["n_plates"] == 9


def test_the_search_says_what_fell_back_in_the_brief_as_it_was_sent():
    brief = starter_brief("balanced")
    brief["climate"]["temperature"] = "boiling"
    with patch("world.search._cached_preview", side_effect=lambda seed, *_a, **_k: {
            "seed": seed, "metrics": card_metrics(), "stats": {}, "thumbnail": "x"}):
        result = search_candidates(brief, budget=1, count=1)
    assert any(message["field"] == "climate.temperature" for message in result["messages"])


@pytest.mark.parametrize("free,total,body,started", [
    (4.5, 7.6, {"memory_check": True}, False),
    (4.5, 7.6, {"memory_check": True, "accept_memory": True}, True),
    (4.5, 7.6, {}, True),                       # a caller that cannot ask is not stopped
    (3.0, 4.0, {"accept_memory": True}, False),  # but no one can start an impossible one
    (12.0, 15.0, {"memory_check": True}, True),
])
def test_create_is_asked_before_a_build_that_does_not_fit(free, total, body, started, tmp_path, monkeypatch):
    from studio_routes import jobs
    monkeypatch.setattr("world.read_caches.room_for_work",
                        lambda: (int(free * 1024**3), int(total * 1024**3)))
    launched = []
    monkeypatch.setattr(jobs, "_launch", lambda _context, job: (
        launched.append(job), jobs.JsonResponse({"world_id": job.world_id}, 200))[1])
    response = jobs.post_generate({"seed": 222, "atlas": False, "tier": "full", **body},
                                  {"worlds_root": lambda: str(tmp_path)})
    assert (response.status == 200) is started is bool(launched)
    if not started:
        assert response.status == 409 and response.body["refused"] is True
        assert response.body["memory"]["offer"] == "quick"
        assert response.body["memory"]["i18n"]["text"]["key"].startswith("This build needs about")
        assert not list(tmp_path.iterdir()), "nothing is made for a build that never starts"


def test_a_finer_custom_grid_is_judged_on_its_own_memory():
    from studio_routes.jobs import _new_world_peak
    usual = _new_world_peak("full", "standard", {}, None, None)
    finer = _new_world_peak("full", "standard", {"width": 2880, "height": 1440}, None, None)
    assert finer > 2.5 * usual
    assert _new_world_peak("quick", "standard", {"width": "?"}, None, None) \
        == _new_world_peak("quick", "standard", {}, None, None)
