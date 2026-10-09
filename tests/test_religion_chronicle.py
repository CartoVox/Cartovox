"""Phase 2.6 regressions for brief-bound faith and Chronicle proposals."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from world.codex import _write_religions, _write_timeline
from world.historical_maps import load_historical_map, update_historical_map
from world.lore import LoreForge
from world.search_index import build_world_records


def _realm(index: int) -> dict:
    return {
        "id": f"realm_{index}",
        "name": f"Realm {index}",
        "capital": f"Capital {index}",
        "presentation_tier": "promoted",
        "strategic_vulnerability": "a frontier without a natural barrier",
        "pressures": {
            "settlement_pattern": "river-valley irrigation",
            "annual_rainfall_mm": 730 + index,
            "coast_distance_km": 140 + index,
        },
        "provenance": {"seat": {"lat": 10.0 + index, "lon": 20.0 + index}},
    }


def _forge() -> LoreForge:
    stats = {
        "generation_intent": {
            "magic_source": "celestial",
            "magic_cost": "catastrophic",
        },
        "planet": {"radius_km": 6371},
    }
    return LoreForge(
        19, {}, SimpleNamespace(cradles=[]), None, None, None, stats)


def _trade() -> dict:
    return {"routes": [{
        "id": "trade_route_1",
        "name": "The Capital 1 Road",
        "origin": "Capital 1",
        "destination": "Capital 2",
        "goods_traded": "grain for copper",
        "major_hazard": "the flooded stages of River Glass",
    }]}


def _places() -> list[dict]:
    return [{
        "id": "power_1",
        "name": "The Ember Meridian",
        "kind": "celestial scar",
        "lat": 11.2,
        "lon": 21.1,
        "extent_km2": 1234,
        "system": {
            "physical_consequence": "night tides rise across the salt marsh",
        },
    }]


def test_faith_entries_are_questions_constrained_by_brief_and_map():
    religions = _forge()._generate_religions(
        [_realm(1), _realm(2)], _trade(), _places())

    assert len(religions) == 2
    first = religions[0]
    assert first["name"] == "Faith question for Realm 1"
    assert "Capital 1 Rite" not in json.dumps(religions)
    assert first["canon_status"] == "generated_suggestion"
    assert first["author_question"].endswith("?")
    assert all(first[field] is None for field in (
        "domain", "holy_symbol", "clergy_title", "primary_doctrine",
        "commandment"))
    visible = json.dumps(first, ensure_ascii=False)
    assert "celestial cycles" in visible
    assert "potentially catastrophic" in visible
    assert "night tides rise across the salt marsh" in visible
    assert len(first["symbol_suggestions"]) == 2
    assert all(row["canon_status"] == "generated_suggestion"
               for row in first["symbol_suggestions"])


def test_early_chronicle_is_a_small_measured_proposal_set():
    timeline = _forge()._generate_timeline(
        "Testworld", [_realm(1), _realm(2)], _trade(), _places())

    foundation = timeline[0]["events"][0]
    proposals = timeline[1]["events"]
    assert foundation["canon_status"] == "measured_foundation"
    assert 1 <= len(proposals) <= 2
    assert all(event["canon_status"] == "generated_proposal"
               for event in proposals)
    assert all(event["event"].startswith("Proposal:") for event in proposals)
    assert all(event["author_question"].endswith("?") for event in proposals)
    hearth = next(event for event in proposals if event['id'] == 'proposal_first_hearth')
    exchange = next(event for event in proposals if event['id'] == 'proposal_first_exchange')
    assert {row['label'] for row in hearth['measured_evidence']} == {
        'Settlement pattern', 'Annual rainfall', 'Coast distance'}
    # A route proves its endpoints, not the cargo/hazard prose of older saves.
    assert exchange['measured_evidence'] == [{'label': 'Recorded endpoints',
        'value': 'Capital 1 to Capital 2', 'source': 'trade.routes'}]
    assert 'grain for copper' not in json.dumps(exchange)
    assert 'flooded stages' not in json.dumps(exchange)
    assert all("If accepted" in event["result"] for event in proposals)


def test_codex_and_dashboard_keep_faith_and_history_outside_canon(
        tmp_path: Path):
    forge = _forge()
    religions = forge._generate_religions(
        [_realm(1), _realm(2)], _trade(), _places())
    timeline = forge._generate_timeline(
        "Testworld", [_realm(1), _realm(2)], _trade(), _places())
    _write_religions(str(tmp_path), "Testworld", religions)
    _write_timeline(str(tmp_path), "Testworld", timeline)

    faith = (tmp_path / "Religions.md").read_text(encoding="utf-8")
    history = (tmp_path / "Timeline.md").read_text(encoding="utf-8")
    chronicle = Path("web/chronicle.js").read_text(encoding="utf-8")
    assert "awaiting acceptance" in faith
    assert "Symbol suggestions — not canon" in faith
    assert "Holy Symbol**: —" not in faith
    assert "Capital 1 Rite" not in faith
    assert "Proposal · awaiting author acceptance" in history
    assert "Author decision:" in history
    # Accepting is editing: it is the event editor's button, not the list's.
    assert "getElementById('chronicle-accept-event')" in chronicle
    assert "action: 'accept_proposal'" in chronicle
    assert "event.canon_status !== 'generated_proposal'" in chronicle


def test_chronicle_acceptance_is_explicit_and_persistent(tmp_path: Path):
    lore = {
        "world_name": "Testworld",
        "realms": [{"name": "Realm 1", "capital": "Capital 1"}],
        "cultures": [], "places_of_power": [], "story_hooks": [],
        "timeline": [{
            "era": "II. The hearths",
            "summary": "Measured prompts, not canon.",
            "events": [{
                "id": "proposal_first_hearth",
                "year": "Proposal · early settlement",
                "event": "Proposal: Capital 1 becomes an early hearth.",
                "participants": ["Realm 1"],
                "location": "Capital 1",
                "cause": "The site has reliable water.",
                "result": "If accepted, it anchors later history.",
                "author_question": "Should this be accepted?",
                "measured_evidence": [{
                    "label": "Annual rainfall", "value": "731 mm",
                    "source": "realm.pressures.annual_rainfall_mm",
                }],
                "canon_status": "generated_proposal",
            }],
        }],
    }
    (tmp_path / "world_lore.json").write_text(
        json.dumps(lore), encoding="utf-8")
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "cradles": [{"lat": 11, "lon": 21}],
        "secondary_centres": [], "towns": [], "passes": [],
        "places_of_power": [], "names": {"cities": {"C1": "Capital 1"}},
    }), encoding="utf-8")
    (tmp_path / "world_features.geojson").write_text(json.dumps({
        "features": [{
            "geometry": {"type": "Point", "coordinates": [21, 11]},
            "properties": {"id": "C1", "name": "Capital 1",
                           "type": "Capital City"},
        }],
    }), encoding="utf-8")

    history = update_historical_map(str(tmp_path), {"action": "initialize"})
    era = history["eras"][0]
    proposal = era["events"][0]
    assert proposal["canon_status"] == "generated_proposal"
    assert proposal["author_question"] == "Should this be accepted?"
    assert proposal["measured_evidence"][0]["value"] == "731 mm"
    assert "this is not canon" in proposal["description"]

    accepted = update_historical_map(str(tmp_path), {
        "action": "accept_proposal", "era_id": era["id"],
        "event_id": proposal["id"],
    })
    accepted_event = accepted["eras"][0]["events"][0]
    assert accepted_event["canon_status"] == "author_canon"
    assert not accepted_event["title"].startswith("Proposal:")
    assert accepted_event["description"].startswith(
        "Accepted by the author from a measured proposal.")
    restored_event = load_historical_map(str(tmp_path))["eras"][0]["events"][0]
    assert restored_event["canon_status"] == "author_canon"
    assert "this is not canon" not in restored_event["description"]
    with pytest.raises(ValueError, match="pending proposal"):
        update_historical_map(str(tmp_path), {
            "action": "accept_proposal", "era_id": era["id"],
            "event_id": proposal["id"],
        })


def test_faith_questions_and_timeline_proposals_are_searchable(tmp_path: Path):
    lore = {
        "world_name": "Testworld", "realms": [], "cultures": [],
        "places_of_power": [], "story_hooks": [],
        "religions": [{
            "name": "Faith question for Realm 1",
            "author_question": "Who watches the Ember Meridian?",
            "focus_suggestion": "A practice concerned with the night tides.",
            "measured_basis": [{"value": "celestial cycles"}],
        }],
        "timeline": [{
            "era": "II. The hearths", "summary": "Open history.",
            "events": [{
                "event": "Proposal: the glass road opens.",
                "cause": "Measured trade connects the ports.",
                "author_question": "Was this road ancient?",
                "measured_evidence": [{"value": "grain for copper"}],
                "canon_status": "generated_proposal",
            }],
        }],
    }
    (tmp_path / "world_lore.json").write_text(
        json.dumps(lore), encoding="utf-8")
    (tmp_path / "world_summary.json").write_text(
        json.dumps({"names": {"world": "Testworld"}}), encoding="utf-8")

    records = build_world_records(str(tmp_path), "testworld")
    faith = next(row for row in records if row["title"].startswith("Faith question"))
    proposal = next(row for row in records if row["title"].startswith("Proposal:"))
    assert "celestial cycles" in faith["body"]
    assert "night tides" in faith["body"]
    assert "grain for copper" in proposal["body"]
    assert "generated_proposal" in proposal["body"]
