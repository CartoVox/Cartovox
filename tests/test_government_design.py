"""Authored government choices survive the actual lore/roster canon paths."""
from copy import deepcopy
from dataclasses import replace
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import government as gov, nation_brief as nb
from world.config import CONFIG
from world.lore import LoreForge, apply_generated_lore_setting
from world.lore_override import apply_lore_overrides, save_lore_overrides, get_lore_overrides
from world.lore_status import field_status


def choices(**changes):
    return {"origin": "exile_clans", "values": ["trade", "faith"],
            "pillars": ["clergy", "fishing_guilds"], "authority": "council", **changes}


def forge(roster=None, *, names=None):
    # Seat order differs from roster order; an unclaimed third seat follows.
    seats = [{"nation_realm_id": key, "lat": 0, "lon": index * 20,
              "row": 0, "col": index, "kind": "rain-fed agrarian heartland"}
             for index, key in enumerate(("south", "north", ""))]
    return LoreForge(7, names or {}, SimpleNamespace(cradles=seats, secondary=[], towns=[]),
                     None, None, SimpleNamespace(realm=np.array([[0, 1, 2]]), realm_seats=seats),
                     {}, nation_brief=roster)


def realms(roster=None, *, names=None):
    return forge(roster, names=names)._generate_realms([
        {"id": f"culture_{i}", "name": f"Culture {i}"} for i in range(3)])


def roster():
    return nb.normalise({"realms": [
        {"id": "north", "name": "North", "government": choices()},
        {"id": "south", "name": "South", "government": choices(
            origin="wandering_god_islanders", pillars=["clan_houses"], authority="hereditary")}]})


def test_catalog_contract_is_bounded_independent_and_copy_safe():
    catalog = gov.catalog()
    assert catalog["basis"] == "authored_narrative" and not catalog["measured"]
    assert catalog["limits"] == {"values": 4, "pillars": 3, "origin_story": 800}
    for group in ("origins", "values", "pillars", "authorities"):
        assert len({row["id"] for row in catalog[group]}) == len(catalog[group])
        assert all(row["label"] and row["description"] for row in catalog[group])
    catalog["origins"][0]["label"] = "changed"
    assert gov.catalog()["origins"][0]["label"] != "changed"


@pytest.mark.parametrize("value", [None, {}, {"schema_version": 1},
    {"origin": "", "authority": "", "values": [], "pillars": [], "origin_story": "  "}])
def test_empty_choices_keep_existing_generator(value):
    assert gov.normalise(value) is None and gov.design(value) is None
    empty = nb.normalise({"realms": [{"name": "A", "government": value}]})
    assert "government" not in empty["realms"][0]
    assert gov.describe_rows(value) == []


@pytest.mark.parametrize("value", [False, [], "king", 3,
    {"schema_version": True}, {"schema_version": 2}, {"extra": 1},
    {"authority": "not-listed"}, {"origin": ["custom"]}, {"origin_story": 4},
    {"origin_story": "x" * 801}, {"origin_story": "a\x00b"},
    {"values": "trade"}, {"values": ["trade", "trade"]}, {"values": [False]},
    {"values": ["not-listed"]}, {"values": list(gov.VALUES)},
    {"pillars": list(gov.PILLARS)}, {"pillars": None}])
def test_malformed_design_is_refused(value):
    with pytest.raises(ValueError): gov.normalise(value)
    with pytest.raises(ValueError): gov.design(value)


def test_normalisation_is_idempotent_and_preserves_custom_prose():
    raw = choices(origin_story="  私たちは星の橋を渡った。\nThe gate remembers.  ", values=["faith", "trade"])
    normalized = gov.normalise(raw)
    assert normalized["values"] == ["trade", "faith"]
    assert normalized["origin_story"] == "私たちは星の橋を渡った。\nThe gate remembers."
    assert gov.normalise(normalized) == normalized
    assert raw["values"] == ["faith", "trade"]
    assert ("Origin story", normalized["origin_story"]) in gov.describe_rows(normalized)


@pytest.mark.parametrize("authority", gov.AUTHORITIES)
def test_authority_controls_form_and_title_without_random_or_geographic_inputs(authority):
    result = gov.design(choices(authority=authority))
    assert result["effective_authority"] == authority
    assert result["authority_source"] == "chosen"
    assert result["government_type"].endswith(gov._FORMS[authority][0])
    assert result["ruler_title"] == gov._FORMS[authority][1]
    assert result["provenance"]["measured"] is False
    assert result["display_rows"] == [{"label": k, "value": v} for k, v in gov.describe_rows(choices(authority=authority))]


def test_inferred_authority_and_internal_tension_are_explained():
    result = gov.design(choices(authority=""))
    assert result["effective_authority"] == "priesthood"
    assert result["authority_source"] == "inferred_from_authored_choices"
    assert "Sacred Stewardship" in result["government_type"]
    sealed = gov.design(choices(origin="persecuted_refuge", values=["openness"]))
    assert sealed["warnings"] and "closed its borders" in sealed["government_desc"]
    assert gov.design({"values": ["hive"], "authority": "elected"})["warnings"]
    assert gov.design({"origin": "custom"})["warnings"]


@pytest.mark.parametrize("origin,authority", [("exile_clans", "decentralized"),
    ("wandering_god_islanders", "priesthood"), ("persecuted_refuge", "council"),
    ("free_settlers", "elected"), ("liberation", "elected")])
def test_origin_fallback_contributes_to_type_without_overriding_other_choices(origin,authority):
    origin_only = gov.design({"origin": origin})
    assert origin_only["effective_authority"] == authority and origin_only["authority_basis"] == "origin"
    assert origin_only["government_type"] == gov._FORMS[authority][0]
    explicit = gov.design({"origin": origin, "authority": "hereditary"})
    assert explicit["effective_authority"] == "hereditary" and explicit["authority_source"] == "chosen"
    pillars = gov.design({"origin": origin, "pillars": ["fishing_guilds"]})
    assert pillars["government_type"] == "Fishing Guild Council" and pillars["authority_basis"] == "pillars"


def test_roster_save_read_and_report_keep_design_separate_from_ground(tmp_path):
    saved = nb.save_roster(str(tmp_path), roster())
    assert nb.load_roster(str(tmp_path)) == saved
    report = nb.reconcile(saved, SimpleNamespace())
    assert all(not row["government_design"]["provenance"]["measured"] for row in report["realms"])
    assert all("government" not in finding["request"] for row in report["realms"] for finding in row["findings"])


def test_malformed_saved_design_keeps_realm_with_explicit_warning_but_writes_refuse(tmp_path):
    raw = {"realms": [{"name": "Keep me", "government": {"authority": "wrong"}}]}
    read = nb.normalise(raw)
    assert read["realms"][0]["name"] == "Keep me" and read["realms"][0]["government_error"]
    assert read["realms"][0]["warnings"] and "government" not in read["realms"][0]
    with pytest.raises(ValueError, match="Keep me"): nb.save_roster(str(tmp_path), raw)
    assert not (tmp_path / nb.ROSTER_FILE).exists()


def test_lore_uses_founded_identity_not_roster_order_and_preserves_rng_draws():
    requested = roster()
    plain_forge, designed_forge = forge(), forge(requested)
    cultures = [{"id": f"culture_{i}", "name": f"Culture {i}"} for i in range(3)]
    plain = plain_forge._generate_realms(cultures)
    designed = designed_forge._generate_realms(cultures)
    assert designed[0]["government_type"] == "Clan Crown"
    assert designed[1]["government_type"] == "Temple and Fishing Guild Council"
    assert "government" not in designed[2] and designed[2] == plain[2]
    assert plain_forge.rng.bit_generator.state == designed_forge.rng.bit_generator.state
    for index in (0, 1):
        row = designed[index]
        assert row["government_design"]["provenance"]["roster_realm_id"] == ("south", "north")[index]
        assert row["ruler"]["name"].startswith(row["government_design"]["ruler_title"] + " ")
        assert field_status(row, "government_type") == field_status(row["ruler"], "title") == "author"
        assert row["pressures"] == plain[index]["pressures"]
        assert row["neighbours"] == plain[index]["neighbours"]


def test_name_implied_government_conflict_is_recorded_without_renaming():
    result = realms(roster(), names={"realms": {"C2": "Kingdom of North"}})[1]
    assert result["name"] == "Kingdom of North"
    assert result["government_type"] == "Temple and Fishing Guild Council"
    assert any("realm name suggests" in note for note in result["government_design"]["warnings"])


def test_no_generated_lore_keeps_authored_design_and_title_but_no_invented_person():
    lore = {"realms": realms(roster()), "cultures": []}
    from world.lore_status import ensure_lore_field_status
    ensure_lore_field_status(lore, generated=True)
    result = apply_generated_lore_setting(lore, replace(CONFIG, generated_lore="none"))
    north = result["realms"][1]
    assert north["government_type"] == "Temple and Fishing Guild Council"
    assert north["government"] == roster()["realms"][0]["government"]
    assert north["government_design"]["government_type"] == north["government_type"]
    assert north["ruler"]["title"] == "Council Speaker" and north["ruler"]["name"] is None
    assert north["government_alternatives"] == []
    assert result["realms"][2]["government_type"] is None


def test_override_save_is_normalised_validated_and_does_not_mutate_caller(tmp_path):
    raw = {"realms": {"realm_1": {"government": choices(values=["faith", "trade"]),
                                  "government_design": {"government_type": "Forged preview"}}}}
    original = deepcopy(raw)
    save_lore_overrides(str(tmp_path), raw)
    saved = get_lore_overrides(str(tmp_path))["realms"]["realm_1"]
    assert saved["government"] == gov.normalise(raw["realms"]["realm_1"]["government"])
    assert "government_design" not in saved and raw == original
    before = (tmp_path / "lore_overrides.json").read_bytes()
    with pytest.raises(ValueError): save_lore_overrides(str(tmp_path), {"realms": {"realm_1": {"government": {"values": "wrong"}}}})
    assert (tmp_path / "lore_overrides.json").read_bytes() == before


def test_reapplication_rederives_stale_design_and_explicit_changes_idempotently():
    lore = {"realms": realms(roster())}
    lore["realms"][0]["government_design"]["government_type"] = "stale"
    lore["realms"][0]["government"]["authority"] = "collective"
    restored = apply_lore_overrides(lore, {})
    assert restored["realms"][0]["government_type"] == "Clan Collective"
    edited = apply_lore_overrides(restored, {"realms": {"realm_1": {"government": choices(authority="elected")}}})
    assert edited["realms"][0]["government_type"] == "Temple and Fishing Guild Republic"
    assert edited["realms"][0]["government_design"]["provenance"]["source"] == "author_lore_override"
    assert edited["realms"][0]["ruler"]["name"].startswith("First Delegate ")
    assert apply_lore_overrides(edited, {}) == edited
    assert lore["realms"][0]["government_design"]["government_type"] == "stale"


def test_clear_designer_keeps_separately_authored_government_and_ruler_prose():
    lore = {"realms": realms(roster())}
    cleared = apply_lore_overrides(lore, {"realms": {"realm_1": {
        "government": None, "government_type": "The Open Hearth", "government_desc": "Our chosen law.",
        "ruler": {"name": "Mira", "title": "Keeper"}}}})
    realm = cleared["realms"][0]
    assert "government" not in realm and "government_design" not in realm
    assert realm["government_type"] == "The Open Hearth" and realm["government_desc"] == "Our chosen law."
    assert realm["ruler"]["name"] == "Mira" and realm["ruler"]["title"] == "Keeper"
    assert field_status(realm, "government") == "missing"


@pytest.mark.parametrize("preview", ["stale", {"provenance": "stale"}, {"provenance": {"source": False}}])
def test_bad_saved_preview_is_replaced_from_valid_canonical_input(preview):
    lore = {"realms": [{"id": "realm_1", "name": "North", "government": choices(),
                        "government_design": preview, "ruler": None}]}
    restored = apply_lore_overrides(lore, {})["realms"][0]
    assert restored["government_design"]["government_type"] == "Temple and Fishing Guild Council"
    assert restored["government_design"]["provenance"]["source"] == "author_lore_override"
    assert restored["ruler"]["title"] == "Council Speaker"


def test_fast_rename_refreshes_and_removes_conflict_warning_without_replacing_manual_text():
    base = {"realms": realms(roster())}
    edits = {"realms": {"realm_2": {"government_type": "Our charter", "government_desc": "Our law.",
                                   "ruler": {"title": "Keeper", "name": "Aru"}}},
             "renames": {"realms": {"realm_2": "Kingdom of North"}}}
    renamed = apply_lore_overrides(base, edits)
    north = renamed["realms"][1]
    assert any("realm name suggests" in warning for warning in north["government_design"]["warnings"])
    assert north["government_type"] == "Our charter" and north["government_desc"] == "Our law."
    assert north["ruler"]["title"] == "Keeper" and north["ruler"]["name"] == "Aru"
    neutral = apply_lore_overrides(base, {**edits, "renames": {"realms": {"realm_2": "North"}}})
    assert not any("realm name suggests" in warning for warning in neutral["realms"][1]["government_design"]["warnings"])


def test_realm_name_equal_to_choice_key_does_not_rewrite_canonical_government_ids():
    base = {"realms": realms(roster())}
    base["realms"][1]["name"] = "clergy"
    original = deepcopy(base["realms"][1]["government"])
    renamed = apply_lore_overrides(base, {"renames": {"realms": {"realm_2": "New Name"}}})
    assert renamed["realms"][1]["government"] == original
    assert renamed["realms"][1]["government_design"]["government_type"] == "Temple and Fishing Guild Council"


@pytest.mark.parametrize("manual_description", [None, "Our charter protects the people of Haven."])
def test_place_rename_follows_origin_story_and_fresh_preview_without_replacing_manual_fields(manual_description):
    requested = roster()
    requested["realms"][0]["government"]["origin_story"] = "The founders sailed from Haven with the house archives."
    names = {"cities": {"C1": "Haven"}}
    base = {"realms": realms(requested, names=names)}
    edits = {"renames": {"cities": {"C1": "Port Haven"}}}
    if manual_description is not None:
        edits["realms"] = {"realm_2": {"government_desc": manual_description,
                                       "ruler": {"title": "Keeper", "name": "Mira"}}}
    result = apply_lore_overrides(base, edits, names=deepcopy(names))
    north = result["realms"][1]
    expected_story = "The founders sailed from Port Haven with the house archives."
    assert north["government"]["origin_story"] == expected_story
    assert {row["label"]: row["value"] for row in north["government_design"]["display_rows"]}["Origin story"] == expected_story
    assert expected_story in north["government_design"]["government_desc"]
    assert "Port Haven" in north["government_desc"]
    assert north["government"]["pillars"] == ["clergy", "fishing_guilds"]
    assert north["government_design"]["provenance"]["roster_realm_id"] == "north"
    if manual_description is not None:
        assert north["government_desc"] == "Our charter protects the people of Port Haven."
        assert north["ruler"]["title"] == "Keeper" and north["ruler"]["name"] == "Mira"
    else:
        assert north["government_desc"] == north["government_design"]["government_desc"]
    assert base["realms"][1]["government"]["origin_story"] == requested["realms"][0]["government"]["origin_story"]


def test_readable_labels_retain_existing_declared_scenario_effects():
    from world.regiments import martial_factor
    assert martial_factor(gov.design(choices())["government_type"]) == .7
    assert martial_factor(gov.design(choices(pillars=["clan_houses"], authority="hereditary"))["government_type"]) == 1


def test_recipe_rejects_malformed_government_instead_of_building_a_default():
    from world.world_recipe import normalise_recipe, RECIPE_KIND
    invalid = {"kind": RECIPE_KIND, "seed": 7, "nation_brief": {
        "realms": [{"name": "North", "government": {"authority": "unknown"}}]}}
    result = normalise_recipe(invalid)
    assert result["recipe"] is None and any("North:" in error for error in result["problems"])
    # Saved-world compatibility reads keep the realm and expose the bad input.
    compatible = nb.normalise(invalid["nation_brief"])
    assert compatible["realms"][0]["name"] == "North" and compatible["realms"][0]["government_error"]


def test_recipe_restore_round_trip_keeps_canonical_choices_and_has_no_preview_canon():
    from world.world_recipe import normalise_recipe, RECIPE_KIND
    result = normalise_recipe({"kind": RECIPE_KIND, "seed": 7, "nation_brief": roster()})
    assert not result["problems"] and result["recipe"]["nation_brief"] == roster()
    government = result["recipe"]["nation_brief"]["realms"][0]["government"]
    assert gov.design(government)["government_type"] == "Temple and Fishing Guild Council"
    assert "government_design" not in result["recipe"]["nation_brief"]["realms"][0]
