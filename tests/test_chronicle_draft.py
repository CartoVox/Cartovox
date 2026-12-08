"""A new world's Chronicle opens on the history its lore tells, written as the
author's only when the author keeps it (world/historical_maps.py)."""
import json

import pytest

from world.historical_maps import (HISTORY_FILE, chronicle_eras, load_historical_map,
                                   update_historical_map)


def _realm(index, neighbour=None, tier="primary"):
    realm = {"id": f"realm_{index}", "name": f"Realm {index}", "capital": f"Capital {index}",
             "culture_name": f"People {index}", "government_type": "Kingdom",
             "presentation_tier": tier, "territory_share_pct": 12.5,
             "pressures": {"settlement_pattern": "river-valley irrigation"},
             "border_evidence": []}
    if neighbour:
        realm["border_evidence"].append({"realm_id": f"realm_{neighbour}", "name": f"Realm {neighbour}",
                                         "sample": {"lat": 5.0, "lon": 6.0}})
    return realm


def _world(tmp_path):
    lore = {
        "world_name": "Testworld",
        "realms": [_realm(1, 2), _realm(2, 1), _realm(3, tier="secondary")],
        "religions": [{"id": "religion_1", "name": "Faith question for Realm 1",
                       "sacred_site": "Ember Well", "author_question": "Who keeps the Ember Well?",
                       "focus_suggestion": "A practice shaped by the well's heat.",
                       "measured_basis": [{"label": "Brief magic source", "value": "world and geology"}]}],
        "places_of_power": [{"id": "P1", "name": "Ember Well", "system": {"physical_consequence": "a volcanic eruption"}},
                            {"id": "P2", "name": "Quiet Stone", "magical": False}],
        "timeline": [
            {"era": "I. Before the hearths", "summary": "Deep time.", "events": [
                {"id": "event_continents_form", "year": "Deep time", "event": "The continents form.",
                 "canon_status": "measured_foundation"}]},
            {"era": "II. The hearths", "summary": "Proposals.", "events": [
                {"id": "proposal_first_hearth", "year": "Proposal · early settlement",
                 "event": "Proposal: [[Capital 1]] becomes an early hearth.", "location": "Capital 1",
                 "participants": ["Realm 1"], "canon_status": "generated_proposal"}]},
            {"era": "III. The present", "summary": "Now.", "events": [
                {"id": "event_present_frontier", "year": "Present",
                 "event": "[[Realm 1]] and [[Realm 2]] share a mapped land border.",
                 "canon_status": "measured_foundation"}]},
        ],
    }
    (tmp_path / "world_lore.json").write_text(json.dumps(lore), encoding="utf-8")
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"lat": 11, "lon": 21}, {"lat": -4, "lon": 30}],
        "secondary_centres": [], "towns": [], "passes": [], "places_of_power": [],
        "names": {"cities": {"C1": "Capital 1", "C2": "Capital 2"}},
    }), encoding="utf-8")
    (tmp_path / "world_features.geojson").write_text(json.dumps({"features": [
        {"geometry": {"type": "Point", "coordinates": [21, 11]},
         "properties": {"id": "C1", "name": "Capital 1", "type": "Capital City"}},
        {"geometry": {"type": "Point", "coordinates": [30, -4]},
         "properties": {"id": "C2", "name": "Capital 2", "type": "Capital City"}},
    ]}), encoding="utf-8")
    return str(tmp_path)


def _titles(data):
    return [event["title"] for era in data["eras"] for event in era["events"]]


def test_a_new_world_reads_a_drafted_history_without_writing_it(tmp_path):
    world = _world(tmp_path)
    data = load_historical_map(world, draft=True)
    assert data["draft"]["source"] == "lore"
    assert [era["title"] for era in data["eras"]] == [
        "I. Before the hearths", "II. The hearths", "III. The present"]
    titles = _titles(data)
    # The lore's own timeline comes first in each era, word for word.
    assert data["eras"][1]["events"][0]["title"] == "Proposal: Capital 1 becomes an early hearth."
    # Its records add what no era says yet: a founding (not the one the lore
    # already proposes), the border, the faith, the place of power.
    assert "Proposal: Capital 2 is founded as the seat of Realm 2" in titles
    assert not any("Capital 1 is founded" in title for title in titles)
    assert not any("Capital 3" in title for title in titles)   # a secondary realm
    assert "Proposal: Realm 1 and Realm 2 contest the land along their border" in titles
    assert "Proposal: A faith gathers around Ember Well" in titles
    assert "Proposal: Ember Well first marks the land" in titles
    assert not any("Quiet Stone" in title for title in titles)  # not a place of magic
    founding = next(event for era in data["eras"] for event in era["events"]
                    if event["title"].startswith("Proposal: Capital 2"))
    assert founding["canon_status"] == "generated_proposal"
    assert founding["geometry"]["coordinates"] == [30.0, -4.0]
    assert founding["author_question"] == "When was Capital 2 founded, and who founded it?"
    place = next(event for era in data["eras"] for event in era["events"]
                 if event["title"].startswith("Proposal: Ember Well first"))
    assert place["type"] == "disaster"
    assert data["draft"]["events"] == len(titles)
    # Nothing was written, and every other reader still reads an empty Chronicle.
    assert not (tmp_path / HISTORY_FILE).exists()
    assert load_historical_map(world)["eras"] == []
    assert chronicle_eras(world)[1] == []


def test_keeping_the_draft_writes_it_once_and_it_is_not_offered_again(tmp_path):
    world = _world(tmp_path)
    shown = _titles(load_historical_map(world, draft=True))
    kept = update_historical_map(world, {"action": "initialize"})
    assert _titles(kept) == shown
    assert not kept.get("draft")
    saved = json.loads((tmp_path / HISTORY_FILE).read_text())
    assert saved["lore_draft"] == "kept"
    assert kept["undo"]["undo"] == "keeping the history drafted from the lore"
    # Emptied by the author, the Chronicle stays empty rather than drafting again.
    for era in kept["eras"]:
        update_historical_map(world, {"action": "delete_era", "era_id": era["id"]})
    assert load_historical_map(world, draft=True)["eras"] == []
    # Undo all the way back reaches the draft again, unwritten.
    for _ in range(len(kept["eras"]) + 1):
        update_historical_map(world, {"action": "undo"})
    assert load_historical_map(world, draft=True)["draft"]


def test_an_edit_made_on_the_draft_keeps_it(tmp_path):
    world = _world(tmp_path)
    draft = load_historical_map(world, draft=True)
    era = draft["eras"][0]
    edited = update_historical_map(world, {"action": "update_era", "era_id": era["id"], "draft": True,
                                           "updates": {"title": "Deep time"}})
    assert edited["eras"][0]["title"] == "Deep time"
    assert len(_titles(edited)) == draft["draft"]["events"]
    assert json.loads((tmp_path / HISTORY_FILE).read_text())["lore_draft"] == "kept"


def test_an_edit_that_never_saw_the_draft_leaves_it_alone(tmp_path):
    world = _world(tmp_path)
    added = update_historical_map(world, {"action": "add_era", "era": {"title": "My age"}})
    assert [era["title"] for era in added["eras"]] == ["My age"]
    assert "lore_draft" not in json.loads((tmp_path / HISTORY_FILE).read_text())


def test_choosing_the_base_map_leaves_the_draft_a_draft(tmp_path):
    world = _world(tmp_path)
    answered = update_historical_map(world, {"action": "set_base_map", "base_map_view": "relief", "draft": True})
    assert answered["draft"] and answered["eras"]
    data = load_historical_map(world, draft=True)
    assert data["draft"] and data["base_map_view"] == "relief"
    assert json.loads((tmp_path / HISTORY_FILE).read_text())["eras"] == []


def test_setting_the_draft_aside_leaves_a_blank_chronicle_that_can_begin_again(tmp_path):
    world = _world(tmp_path)
    blank = update_historical_map(world, {"action": "set_aside_draft"})
    assert blank["eras"] == [] and not blank.get("draft")
    assert blank["undo"]["undo"] == "setting the drafted history aside"
    assert load_historical_map(world, draft=True)["eras"] == []
    with pytest.raises(ValueError, match="no drafted history"):
        update_historical_map(world, {"action": "set_aside_draft"})
    # Asked for, the world's history comes in after all.
    begun = update_historical_map(world, {"action": "initialize"})
    assert "Proposal: Capital 2 is founded as the seat of Realm 2" in _titles(begun)


def test_an_authors_chronicle_is_never_drafted_over(tmp_path):
    world = _world(tmp_path)
    update_historical_map(world, {"action": "set_aside_draft"})
    update_historical_map(world, {"action": "add_era", "era": {"title": "My age"}})
    for data in (load_historical_map(world, draft=True), update_historical_map(world, {"action": "initialize"})):
        assert data["eras"][0]["title"] == "My age"
        assert not data.get("draft")
    # A history file from before the marker, with eras, is the author's too.
    (tmp_path / HISTORY_FILE).write_text(json.dumps({"eras": [{"id": "era_a", "title": "Old age"}]}))
    joined = load_historical_map(world, draft=True)
    assert joined["eras"][0]["title"] == "Old age"
    assert joined["eras"][1]["title"] == "I. Before the hearths"
    assert not joined.get("draft")


def test_a_campaign_writing_play_does_not_take_up_the_draft(tmp_path):
    world = _world(tmp_path)
    played = update_historical_map(world, {"action": "write_play", "name": "Run one",
                                           "era": {"id": "era_play", "title": "The campaign"}, "events": []})
    assert [era["title"] for era in played["eras"]] == ["The campaign"]


def test_a_world_without_a_timeline_has_no_draft(tmp_path):
    (tmp_path / "world_lore.json").write_text(json.dumps({"timeline": []}), encoding="utf-8")
    data = load_historical_map(str(tmp_path), draft=True)
    assert data["eras"] == [] and not data.get("draft")
