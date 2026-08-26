"""Phase 2.2 regressions for measured, actionable author questions."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from world.codex import _write_author_questions, _write_overview
from world.lore import LoreForge


def _realm(index: int, *, tier: str, lat: float, lon: float) -> dict:
    name = f"Realm {index}"
    capital = f"Capital {index}"
    return {
        "id": f"realm_{index}", "name": name, "capital": capital,
        "presentation_tier": tier,
        "culture_id": f"culture_{index}", "culture_name": f"Culture {index}",
        "government_type": "Council", "government_desc": "A council.",
        "motto": None, "territory_share_pct": 10.0,
        "ruler": {"name": f"Warden {index}", "title": "Warden",
                  "personality": None, "secret_motive": None},
        "pressures": {
            "settlement_pattern": "river-valley irrigation",
            "annual_rainfall_mm": 600 + index * 100,
            "coast_distance_km": 200 + index * 50,
            "elevation_m": 100,
            "nearby_features": [{
                "id": f"R{index}", "name": f"River {index}",
                "distance_km": 80,
            }],
        },
        "provenance": {"seat": {"lat": lat, "lon": lon}},
        "strategic_strength": f"Holds {capital} and River {index}.",
        "strategic_vulnerability": "One mapped pass carries the road.",
        "allies": [], "rivals": [], "disputes": [],
    }


def _questions() -> list[dict]:
    realms = [
        _realm(1, tier="promoted", lat=10.0, lon=20.0),
        _realm(2, tier="promoted", lat=14.0, lon=30.0),
        _realm(3, tier="secondary", lat=-20.0, lon=100.0),
    ]
    realms[0]["rivals"] = [realms[1]["name"]]
    realms[1]["rivals"] = [realms[0]["name"]]
    realms[0]["disputes"] = ["Realm 2: contest over the course of [[River 1]]"]
    realms[1]["disputes"] = ["Realm 1: contest over the course of [[River 1]]"]
    trade = {
        "resources": [
            {"id": f"resource_{index}", "realm_id": f"realm_{index}",
             "name": f"grain {index}"}
            for index in (1, 2, 3)
        ],
        "routes": [{
            "id": "route_1", "name": "The River Road",
            "origin": "Capital 1", "destination": "Capital 2",
            "major_hazard": "the River 1 crossing",
        }],
    }
    places = [{
        "id": "poi_1", "name": "The Glass Ford", "lat": 12.0, "lon": 24.0,
        "extent_km2": 240, "location": "12.0°N, 24.0°E",
    }]
    forge = LoreForge(
        7, {}, SimpleNamespace(cradles=[{}, {}]), None, None, None,
        {"planet": {"radius_km": 6371.0}})
    return forge._generate_author_questions(realms, trade, places)


def test_promoted_realms_receive_three_to_five_measured_questions():
    questions = _questions()
    counts = Counter(question["realm_id"] for question in questions)

    assert set(counts) == {"realm_1", "realm_2"}
    assert all(3 <= count <= 5 for count in counts.values())
    assert counts == {"realm_1": 4, "realm_2": 4}

    dimensions = defaultdict(set)
    for question in questions:
        dimensions[question["realm_id"]].update(question["dimensions"])
        assert question["measured_evidence"]
        assert question["map_focus"]["name"]
        assert -90 <= question["map_focus"]["lat"] <= 90
        assert -180 <= question["map_focus"]["lon"] <= 180
        assert question["override_target"]["id"] == question["realm_id"]
        assert question["override_target"]["note_slug"] == question["id"]
        assert question["canon_status"] == "author_question"
        visible = f"{question['question']} {question['why_now']}".lower()
        assert not any(word in visible for word in (
            "simulation", "generator", "algorithm", "the model"))

    expected = {"climate", "water", "borders", "resources", "travel",
                "places_of_power"}
    assert all(expected <= found for found in dimensions.values())


def test_codex_writes_and_prominently_links_author_questions(tmp_path: Path):
    questions = _questions()
    lore = {
        "timeline": [], "author_questions": questions,
        "realms": [], "cultures": [], "places_of_power": [],
        "religions": [], "story_hooks": [],
    }
    _write_overview(str(tmp_path), "Questionworld", lore, {},
                    {"by_index": [], "by_id": {}})
    _write_author_questions(str(tmp_path), "Questionworld", questions)

    overview = (tmp_path / "Overview.md").read_text(encoding="utf-8")
    document = (tmp_path / "Author_Questions.md").read_text(encoding="utf-8")
    assert "[[Author_Questions]]" in overview
    assert overview.index("[[Author_Questions]]") < overview.index("[[Timeline]]")
    assert "Questions Questionworld Raises" in document
    assert "decisions for the author" in document
    assert "[[Realm 1]]" in document
    assert "Measured evidence" in document
    assert "[[Author_Notes#decision_realm_1_water]]" in document


def test_dashboard_exposes_question_navigation_map_and_editor_actions():
    app = Path("web/app.js").read_text(encoding="utf-8")
    markup = Path("web/index.html").read_text(encoding="utf-8")
    assert 'data-view="questions"' in markup
    assert "function generateAuthorQuestionsMarkdown" in app
    assert "#atlas-question-map-" in app
    assert "#atlas-question-edit-" in app
    assert "window.showAuthorQuestionOnMap" in app
    assert "window.openAuthorQuestionEditor" in app
    assert "Author decision queue" not in app
