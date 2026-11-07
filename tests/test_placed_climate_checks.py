"""Placed climates are proposed by the rules, drawn on the cards and measured.

"It would be nice if I could use normal language to describe where I wanted
specific geological elements. One of the main things in my world is a large
desert in the center of continent. No matter how I prompt it, I never get a
desert." The description was understood and the build honoured an applied
zone, but no card showed the desert, no check measured it, and the same
sentence under Must have was left to the author. These pin the three fixes:
rules propose the zone as the description does (world/brief.py), cards
apply and measure it (world/card_climate.py, world/climate_zones.py), and
the built world is re-checked against the card by the check's id
(world/candidate_promise.py).
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np

from world.brief import normalize_brief, read_thesis, rule_wetness, starter_brief, validate_brief
from world.candidate_promise import PROMISE_FILE, promise_record, promise_report, saved_checks
from world.card_climate import downsample, upsample
from world.climate_zones import (ZONE_TESTS, rule_zones, zone_checks, zone_metric,
                                 zone_plan, zone_shares)
from world.generation_inputs import inputs_hash, structural_inputs
from world.metrics import (CHECK_SCHEMA_VERSION, describe_brief_contract,
                           evaluate_brief_contract)
from world.presets import get_preset_config
from world.preview import generate_preview
from world.search import search_candidates
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
DESERT = {"climate": "desert", "where": "centre", "size": "large"}
METRIC = zone_metric(DESERT)


def _brief(**rules):
    brief = starter_brief("balanced")
    brief.update(rules)
    return normalize_brief(brief)


def _cues(brief):
    return {cue["field"]: cue for cue in read_thesis(brief.get("thesis"), brief)["cues"]}


def _checks(brief, metrics=None):
    contract = (evaluate_brief_contract(brief, metrics) if metrics is not None
                else describe_brief_contract(brief))
    return contract["checks"]


# --- A: Must have and Prefer place climates ---------------------------------

def test_a_must_have_proposes_the_zone_the_description_would_with_an_apply():
    brief = _brief(thesis="Rival kingdoms.",
                   must_have=[{"rule": "a large desert in the centre"}],
                   prefer=[{"rule": "jungle in the south"}])
    cues = _cues(brief)
    desert = cues["climate_zones.desert.centre"]
    assert desert["value"] == DESERT and desert["agrees"] is False
    assert desert["source"] == "rules"
    assert desert["rules"] == ["Must have: a large desert in the centre"]
    assert cues["climate_zones.wet.south"]["value"]["climate"] == "wet"
    # One desert in one place, not a drier planet: Rainfall is not offered.
    assert "climate.wetness" not in cues
    assert rule_wetness(brief)["value"] is None
    # Offered, never set: the brief has no zone until the author applies it.
    assert brief["climate_zones"] == []


def test_until_it_is_placed_the_rule_says_how_rather_than_left_to_you_silently():
    brief = _brief(must_have=[{"rule": "a large desert in the centre"}])
    (check,) = _checks(brief)
    assert check["kind"] == "unread" and check["mode"] == "must"
    assert "Apply “a large desert across the centre" in check["unmeasured"]
    notes = [message["message"] for message in validate_brief(brief)]
    assert any(note.startswith("Must have: “a large desert in the centre” is left "
                               "to you until it is placed. A climate in a place")
               for note in notes)


def test_once_placed_the_rule_is_a_measured_must_and_the_description_a_preference():
    placed = _brief(must_have=[{"rule": "a large desert in the centre"}],
                    climate_zones=[DESERT])
    (check,) = _checks(placed)
    assert check["kind"] == "range" and check["metric"] == METRIC
    assert check["mode"] == "must" and check["hard"] is True
    assert check["schema"] == CHECK_SCHEMA_VERSION
    assert check["label"] == "Placed desert, centre: share of the zone that is desert"
    assert check["target"] == f"≥ {ZONE_TESTS['desert']['floor']}%"
    # The reading says it is placed, and nothing is left to apply.
    assert _cues(placed)["climate_zones.desert.centre"]["agrees"] is True
    assert not [note for note in validate_brief(placed) if "until it is placed" in note["message"]]
    described = _brief(thesis="A large desert in the center of the continent.",
                       climate_zones=[DESERT])
    (preference,) = _checks(described)
    assert preference["mode"] == "prefer" and preference["hard"] is False
    # The id is the same whenever the brief is the same: the card's check
    # and the saved world's re-check are matched by it.
    assert _checks(described)[0]["id"] == preference["id"]
    assert preference["id"] != check["id"]


def test_a_placed_check_is_measured_from_the_share_and_rules_the_contract():
    brief = _brief(must_have=[{"rule": "a large desert in the centre"}],
                   climate_zones=[DESERT])
    passing = [c for c in _checks(brief, {METRIC: 0.71}) if c["metric"] == METRIC][0]
    assert passing["value"] == 71.0 and passing["passed"] is True
    failing = evaluate_brief_contract(brief, {METRIC: 0.2})
    assert failing["passed"] is False
    # A card that could not measure it says so rather than passing it.
    unmeasured = [c for c in _checks(brief, {}) if "Placed desert" in c["label"]][0]
    assert unmeasured["kind"] == "unread"


def test_avoid_places_nothing_and_is_measured_on_the_climate_as_it_comes():
    brief = _brief(avoid=[{"rule": "a desert in the centre"}])
    # Nothing to apply, and no wetter planet offered either.
    assert not any(field.startswith("climate_zones") for field in _cues(brief))
    assert rule_wetness(brief)["value"] is None
    plan = zone_plan(brief)
    assert plan["applied"] == []
    assert plan["measured"] == [{"climate": "desert", "where": "centre", "size": "medium"}]
    metric = zone_metric(plan["measured"][0])
    check = next(c for c in _checks(brief, {metric: 0.1}) if c["metric"] == metric)
    assert check["mode"] == "avoid" and check["hard"] is True
    assert check["target"] == f"≤ {ZONE_TESTS['desert']['ceiling']}%"
    assert check["passed"] is True
    # "No desert in the centre" under Must have asks the same.
    negated = _brief(must_have=[{"rule": "no desert in the centre"}])
    assert [row["places"] for row in rule_zones(negated)] == [False]
    # Placing a desert in the centre and avoiding one there cannot both hold.
    both = _brief(avoid=[{"rule": "a desert in the centre"}], climate_zones=[DESERT])
    assert describe_brief_contract(both)["conflicts"]
    assert any(message["level"] == "error" for message in validate_brief(both))


def test_two_rules_for_one_placed_zone_are_one_check():
    brief = _brief(must_have=[{"rule": "a large desert in the centre"}],
                   prefer=[{"rule": "a desert in the middle of the continent"}],
                   climate_zones=[DESERT])
    by_rule, placed = zone_checks(brief)
    assert placed == []
    assert by_rule[("must_have", 0)]["mode"] == "must"
    assert by_rule[("prefer", 0)] is None
    assert len([c for c in _checks(brief) if c.get("metric") == METRIC]) == 1


# --- B: the share, on cards and on saved worlds -------------------------------

def _continent():
    grid = Grid(120, 60, 6100.0)
    land = np.zeros((60, 120), bool)
    land[12:48, 25:95] = True
    return grid, land


def test_the_share_counts_the_zones_own_land_by_the_biome_maps_dryness_test():
    grid, land = _continent()
    dry = np.where(land, 0.2, 2.0)
    temp = np.full(land.shape, 20.0)
    shares = zone_shares(grid, land, [DESERT], seed=4, aridity=dry,
                         temp_annual=temp, temp_coldest=temp)
    assert shares == {METRIC: 1.0}
    wet = zone_shares(grid, land, [DESERT], seed=4, aridity=np.full(land.shape, 0.9),
                      temp_annual=temp, temp_coldest=temp)
    assert wet == {METRIC: 0.0}


def test_the_card_climate_is_carried_between_grids_without_moving_its_mean():
    field = np.random.default_rng(3).normal(size=(120, 240))
    small = downsample(field, 60, 120)
    assert small.shape == (60, 120)
    assert np.isclose(small.mean(), field.mean())
    back = upsample(small, 120, 240)
    assert back.shape == (120, 240)
    assert abs(back.mean() - small.mean()) < 0.01


def test_a_card_applies_and_draws_the_placed_desert_and_others_are_untouched():
    plain = generate_preview(42, preset="balanced", width=120, height=60)
    again = generate_preview(42, preset="balanced", width=120, height=60,
                             climate_zones=[], measured_zones=[])
    # A brief with no placed climate draws exactly the card it always drew.
    assert again["thumbnail"] == plain["thumbnail"]
    assert again["metrics"] == plain["metrics"]
    placed = generate_preview(42, preset="balanced", width=120, height=60,
                              climate_zones=[DESERT], measured_zones=[DESERT])
    assert 0.0 <= placed["metrics"][METRIC] <= 1.0
    assert placed["metrics"][METRIC] > 0.3
    assert placed["thumbnail"] != plain["thumbnail"]
    assert {key: value for key, value in placed["metrics"].items() if key != METRIC} \
        == plain["metrics"]


def test_every_card_of_a_search_measures_the_placed_desert():
    brief = _brief(thesis="A large desert in the center of the continent.",
                   climate_zones=[DESERT])
    result = search_candidates(brief, count=2, budget=2, width=120, height=60)
    assert result["results"]
    for card in result["results"]:
        check = next(c for c in card["contract"]["checks"] if c["metric"] == METRIC)
        assert check["kind"] == "range" and check["value"] is not None
    planned = next(c for c in result["search_contract"]["checks"] if c["metric"] == METRIC)
    assert planned["id"] == check["id"]


def _latlon(anchor, shift_deg=0.0):
    x, y, z = anchor["centre"]
    lon = (np.degrees(np.arctan2(y, x)) - shift_deg + 180.0) % 360.0 - 180.0
    return float(np.degrees(np.arcsin(np.clip(z, -1, 1)))), float(lon)


def test_a_card_and_a_sharper_preview_lay_the_zone_in_the_same_place():
    """Seed 99's card and its build moved the seam 92° apart; the zone is
    resolved once, in the plates' own frame, and turned by each frame's
    own shift (climate_zones.reference_anchors)."""
    import dataclasses
    from world.card_climate import anchors_for
    from world.climate_zones import reference_anchors, rotate_anchors
    from world.preview import structure_for_config
    base = get_preset_config("balanced")
    raw = reference_anchors(base, [DESERT], seed=99)
    places = []
    for width in (240, 480):
        cfg = dataclasses.replace(base, seed=99, width=width, height=width // 2)
        grid, tec, _elev, land = structure_for_config(cfg, 99)
        shift = tec.seam_shift_cells * 360.0 / width
        (anchor,) = anchors_for(cfg, grid, land, [DESERT], seed=99, seam_shift_deg=shift)
        places.append(_latlon(anchor, shift))
        assert anchor["radius_km"] == raw[0]["radius_km"]
    for lat, lon in places:
        assert abs(lat - _latlon(raw[0])[0]) < 0.2
        assert abs(lon - _latlon(raw[0])[1]) < 0.2
    turned = rotate_anchors(raw, 90.0)
    assert abs(_latlon(turned[0], 90.0)[1] - _latlon(raw[0])[1]) < 1e-6


def test_the_build_lays_the_zone_where_its_card_did():
    override = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    # Placed once by the climate steps a build and the Climate panel share (a704a5e43).
    assert "reference_anchors(cfg, zones, seed=cfg.seed)" in override
    assert "anchors=placed.anchors" in override


def test_placed_climates_are_part_of_the_inputs_a_card_and_its_build_share():
    body = {"brief": starter_brief("balanced"), "overrides": {},
            "planet_profile": "earthlike", "tectonic_intent": None}
    bare = inputs_hash(structural_inputs(body))
    placed = inputs_hash(structural_inputs({**body, "brief": {
        **body["brief"], "climate_zones": [DESERT]}}))
    smaller = inputs_hash(structural_inputs({**body, "brief": {
        **body["brief"], "climate_zones": [{**DESERT, "size": "small"}]}}))
    assert len({bare, placed, smaller}) == 3


def _saved_world(folder, brief, *, aridity):
    cfg = dataclasses.replace(get_preset_config("balanced"), width=120, height=60, seed=4)
    config = {field.name: getattr(cfg, field.name) for field in dataclasses.fields(cfg)}
    folder.mkdir()
    (folder / "world_config.json").write_text(json.dumps(config, default=list))
    _grid, land = _continent()
    temp = np.full(land.shape, 20.0, dtype=np.float32)
    np.savez_compressed(folder / "world_data.npz",
                        elevation=np.where(land, 800.0, -3000.0).astype(np.float32),
                        land=land, aridity=aridity.astype(np.float32),
                        temp_annual=temp, temp_coldest=temp)
    (folder / "world.json").write_text(json.dumps({"name": folder.name}))
    (folder / "world_brief.json").write_text(json.dumps(brief))
    (folder / "world_summary.json").write_text(json.dumps({
        "landmasses": [{"area_km2": 9_000_000}]}))


def test_the_built_world_is_rechecked_against_the_card_by_id(tmp_path):
    from world.manager import get_world
    brief = _brief(must_have=[{"rule": "a large desert in the centre"}],
                   climate_zones=[DESERT])
    card = evaluate_brief_contract(brief, {METRIC: 0.64})
    record = promise_record({"seed": 4, "search_seed": 1, "inputs_hash": "h",
                             "contract": card}, seed=4, build_inputs_hash="h")
    _grid, land = _continent()
    _saved_world(tmp_path / "desert", brief, aridity=np.where(land, 0.3, 2.0))
    (tmp_path / "desert" / PROMISE_FILE).write_text(json.dumps(record))
    with patch("world.paths.worlds_root", return_value=tmp_path):
        world = get_world("desert")
    saved = next(c for c in world["story_checks"] if c.get("metric") == METRIC)
    assert saved["value"] == 100.0 and saved["passed"] is True
    assert saved["actual"] == "100%"
    row = next(row for row in world["candidate_promise"]["checks"]
               if row["label"].startswith("Placed desert"))
    assert (row["on_card"], row["saved"], row["held"]) == ("64%", "100%", True)
    # A saved world whose zone came out green says the promise changed.
    _saved_world(tmp_path / "green", brief, aridity=np.where(land, 1.4, 2.0))
    checks = saved_checks(str(tmp_path / "green"), brief, 1)
    green = next(c for c in checks if c.get("metric") == METRIC)
    report = promise_report(record, checks)
    assert green["passed"] is False
    assert next(r for r in report["checks"] if r["id"] == green["id"])["changed"] is True


def test_the_measured_zone_follows_the_build_not_a_second_reading(tmp_path):
    """The card and the saved world resolve the zone with the same function
    at the same seed: on the same land they measure the same share."""
    grid, land = _continent()
    aridity = np.where(land, np.linspace(0.1, 1.2, land.shape[1])[None, :], 2.0)
    temp = np.full(land.shape, 20.0)
    card = zone_shares(grid, land, [DESERT], seed=4, aridity=aridity,
                       temp_annual=temp, temp_coldest=temp)
    brief = _brief(climate_zones=[DESERT])
    _saved_world(tmp_path / "same", brief, aridity=aridity)
    from world.climate_zones import saved_zone_metrics
    assert saved_zone_metrics(str(tmp_path / "same"), brief) == card
