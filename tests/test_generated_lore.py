"""Generated lore can be left out: an author who brings their own.

Delta V1 feedback: "is it possible to just delete all the generated lore
stuff or not have it generated in the first place? I already have lore and
names for my stuff". ``generated_lore = "none"`` keeps what the maps are made
of -- realm and culture names, capitals, territories, measured trade -- and
none of the invented histories, faiths, governments, rulers or hooks.
"""
from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from world.brief import brief_overrides, read_thesis
from world.config import CONFIG, SETTING_CHOICES, apply_dict_overrides
from world.lore import SUGGESTION_LISTS, apply_generated_lore_setting, without_suggestions
from world.lore_status import ensure_lore_field_status


def _lore():
    lore = {
        "world_name": "Amamiya", "seed": 7,
        "cultures": [{"id": "culture_1", "name": "The Morimi", "demonym": "Morimi",
                      "environment": "monsoon delta", "archetype": "delta people",
                      "philosophy": "centred on the delta", "primary_hearth": "Morimiya"}],
        "realms": [{"id": "realm_1", "name": "Miyakoku", "capital": "Morimiya",
                    "culture_name": "The Morimi", "government_type": "Estuary Throne",
                    "government_desc": "A court at the river mouth.",
                    "government_alternatives": [{"type": "Harbour Compact"}],
                    "territory_share_pct": 3.5, "strategic_strength": "Holds the delta.",
                    "strategic_vulnerability": "Open frontier.", "allies": [],
                    "neighbours": ["Skirathing"], "rivals": ["Skirathing"], "disputes": [],
                    "presentation_tier": "promoted", "promotion_sources": ["primary_cradle"],
                    "ruler": {"name": "Kawadera", "title": "Tide Sovereign"}}],
        "religions": [{"id": "religion_1", "name": "The Tide"}],
        "trade": {"resources": [{"id": "r1", "name": "rice"}], "routes": [{"id": "t1"}]},
        "timeline": [{"era": "I.", "summary": "Deep time.", "events": []}],
        "story_hooks": [{"title": "The drowned seal"}],
        "places_of_power": [{"id": "poi_1", "name": "Parthelas' Chase", "kind": "feywood",
                             "lat": 23.9, "lon": 122.6, "location": "23.9N",
                             "extent_km2": 363571, "origin_legend": "deep old forest",
                             "supernatural_phenomenon": "whispers",
                             "system": {"source": "fey", "cost": "a year"}}],
        "author_questions": [{"question": "Who rules?"}],
        "interpretation_alternatives": [{"text": "or not"}],
    }
    return ensure_lore_field_status(lore, generated=True)


def test_the_setting_and_its_default():
    assert CONFIG.generated_lore == "suggestions"
    assert [key for key, _ in SETTING_CHOICES["generated_lore"]] == ["suggestions", "none"]
    assert apply_dict_overrides(CONFIG, {"generated_lore": "none"}).generated_lore == "none"
    lore = _lore()
    assert apply_generated_lore_setting(lore, CONFIG) is lore


def test_suggestions_go_and_what_the_maps_need_stays():
    lore = without_suggestions(_lore())
    for key in SUGGESTION_LISTS:
        assert lore[key] == [], key
    realm = lore["realms"][0]
    # The maps, labels, gazetteer and city plans read these.
    assert (realm["name"], realm["capital"], realm["culture_name"]) == (
        "Miyakoku", "Morimiya", "The Morimi")
    assert realm["territory_share_pct"] == 3.5 and realm["neighbours"] == ["Skirathing"]
    assert realm["rivals"] == []
    assert realm["presentation_tier"] == "promoted"
    # The invented parts are empty, and say so.
    for field in ("government_type", "government_desc", "strategic_strength",
                  "strategic_vulnerability"):
        assert realm[field] is None, field
        assert realm["field_status"][field] == "unset", field
    assert realm["government_alternatives"] == []
    assert realm["ruler"]["name"] is None and realm["ruler"]["title"] is None
    culture = lore["cultures"][0]
    assert culture["name"] == "The Morimi" and culture["demonym"] == "Morimi"
    assert culture["environment"] == "monsoon delta"
    assert culture["philosophy"] is None and culture["archetype"] is None
    place = lore["places_of_power"][0]
    assert place["name"] == "Parthelas' Chase" and place["lat"] == 23.9
    assert place["origin_legend"] is None and place["supernatural_phenomenon"] is None
    assert lore["trade"]["resources"] == []
    assert lore["generated_lore"] == "none"


def test_the_authors_own_lore_still_lands_on_an_empty_world():
    from world.lore_override import apply_lore_overrides

    lore = without_suggestions(_lore())
    edited = apply_lore_overrides(lore, {
        "realms": {"realm_1": {"motto": "By the tide", "ruler": {"name": "Queen Aoi"}}},
        "timeline": {"append": [{"year": "412", "event": "The seal is found."}], "eras": {}},
        "story_hooks": {"append": [{"title": "My hook", "synopsis": "Mine."}]},
    })
    realm = edited["realms"][0]
    assert realm["motto"] == "By the tide"
    assert realm["ruler"]["name"] == "Queen Aoi"
    assert edited["timeline"][0]["events"][0]["event"] == "The seal is found."
    assert [hook["title"] for hook in edited["story_hooks"]] == ["My hook"]


def test_switching_it_does_not_invalidate_the_saved_simulation(tmp_path):
    from world.stage_checkpoint import PUBLISH_ONLY_FIELDS, head_inputs

    assert "generated_lore" in PUBLISH_ONLY_FIELDS
    ctx = SimpleNamespace(
        name_continuity=False, cfg=CONFIG, overrides_data={}, terrain_protection=None,
        names_before=None, previous_summary={}, seed=7, out_dir=str(tmp_path),
        story_seed=7)
    base = head_inputs(ctx)
    off = head_inputs(ctx, cfg=dataclasses.replace(CONFIG, generated_lore="none"))
    spun = head_inputs(ctx, cfg=dataclasses.replace(CONFIG, n_towns=CONFIG.n_towns + 1))
    assert off["config"] == base["config"]
    assert spun["config"] != base["config"]


def test_the_brief_and_the_thesis_can_ask_for_it():
    _archetype, overrides = brief_overrides({"civilisation": {"lore": "none"}})
    assert overrides["generated_lore"] == "none"
    _archetype, overrides = brief_overrides({"civilisation": {"lore": "suggestions"}})
    assert "generated_lore" not in overrides
    for thesis in ("I already have my own lore and names for these kingdoms.",
                   "Don't generate lore; the map is for my novel."):
        reading = read_thesis(thesis)
        cues = [cue for cue in reading.get("cues", []) if cue.get("field") == "civilisation.lore"]
        assert cues and cues[0]["value"] == "none", (thesis, reading.get("cues"))


def test_a_saved_world_route_refuses_nonsense_and_no_ops(tmp_path):
    from studio_routes.jobs import post_generated_lore

    world = tmp_path / "world_x"
    world.mkdir()
    (world / "world_config.json").write_text(json.dumps({"seed": 7, "generated_lore": "none"}))
    bad = post_generated_lore("world_x", str(world), {"mode": "forget"}, {})
    assert bad.status == 400
    same = post_generated_lore("world_x", str(world), {"mode": "none"}, {})
    assert same.status == 409 and same.body["reason"] == "unchanged"


def test_measurements_said_with_about_are_rounded_to_what_the_model_knows():
    """"about 1,601 mm of rain" claimed a one-cell climate's precision;
    prose that says "about" keeps two significant figures."""
    from world.lore import about
    assert about(1601) == "1,600"
    assert about(931.4) == "930"
    assert about(12_345) == "12,000"
    assert about(88) == "88"
    assert about(None) == "0"


def test_prose_names_a_few_of_a_markets_goods_and_counts_the_rest():
    from world.lore import few_goods
    goods = ", ".join(f"good {n}" for n in range(1, 48))
    assert few_goods(goods) == "good 1, good 2, good 3, good 4, good 5 and 42 more goods"
    assert few_goods("salt, wine, ale and beer") == "salt, wine, ale and beer"
    assert few_goods("a, b, c, d, e, f") == "a, b, c, d, e, f"
