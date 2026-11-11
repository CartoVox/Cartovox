"""Phase 2.2 regressions for measured, actionable author questions."""

from __future__ import annotations

from app_composition_probe import run_app_section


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
            "shore_distance_km": 186 + index * 50,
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


def _water_question(*, coast_km: float, features: list[dict]) -> dict:
    realm = _realm(1, tier="promoted", lat=10.0, lon=20.0)
    # The questions quote the capital's distance to the sea's edge
    # (civilization.shore_distance_km), not to the nearest sea cell's centre.
    realm["pressures"]["coast_distance_km"] = coast_km + 14
    realm["pressures"]["shore_distance_km"] = coast_km
    realm["pressures"]["nearby_features"] = features
    forge = LoreForge(
        7, {}, SimpleNamespace(cradles=[{}, {}]), None, None, None,
        {"planet": {"radius_km": 6371.0}})
    questions = forge._generate_author_questions(
        [realm], {"resources": [], "routes": []}, [])
    return next(q for q in questions if "water" in q["dimensions"])


def test_distant_water_never_displaces_the_coast_in_a_water_question():
    """Measured on seed 424242: two of seven realms framed the question
    around a river 1,634 km and 1,447 km away while their coasts were 94 km
    and 104 km, and the coast was dropped from the sentence entirely.

    `nearby_features` is ordered by the realm's own listing, not by distance,
    so the first river-or-lake won however far away it was.
    """
    question = _water_question(coast_km=94, features=[
        {"id": "R7", "name": "The Running Water of Wakamoana",
         "distance_km": 1634}])
    assert "1,634" not in question["why_now"]
    assert "Wakamoana" not in question["why_now"]
    assert "the coast is about 94 km away" in question["why_now"]
    # Evidence and prose agree: nothing is labelled "Nearby water" at 1,634 km.
    assert "Nearby water" not in {
        row["label"] for row in question["measured_evidence"]}


def test_genuinely_nearer_water_is_named_alongside_the_coast():
    question = _water_question(coast_km=94, features=[
        {"id": "R7", "name": "Far River", "distance_km": 1634},
        {"id": "K2", "name": "Near Lake", "distance_km": 40},
    ])
    # The nearest candidate wins, not the first one listed.
    assert "Near Lake lies about 40 km away" in question["why_now"]
    assert "Far River" not in question["why_now"]
    # Both facts survive, so the reader can see why this one was chosen.
    assert "nearer than the coast at about 94 km" in question["why_now"]
    assert "Near Lake · 40 km" in {
        row["value"] for row in question["measured_evidence"]}


def test_a_capital_on_its_river_stands_on_it_rather_than_0_km_from_it():
    """A river is measured to its course, so a capital can lie on it."""
    question = _water_question(coast_km=334, features=[
        {"id": "R21", "name": "The Nebunakhla", "distance_km": 0}])
    # 334 km said to two significant figures (0ee88f472).
    assert "it stands on The Nebunakhla, and the coast is about 330 km away" in question["why_now"]
    assert "about 0 km" not in question["why_now"]


def test_a_realm_with_no_named_water_still_gets_a_measured_question():
    question = _water_question(coast_km=118, features=[])
    assert "the coast is about 120 km away" in question["why_now"]


def test_a_capital_on_the_coast_is_not_placed_a_cell_away_from_it():
    question = _water_question(coast_km=0, features=[
        {"id": "R7", "name": "Harbour River", "distance_km": 30}])
    assert "it stands on the coast" in question["why_now"]
    assert "Harbour River" not in question["why_now"]
    assert {"label": "Coast distance", "value": "on the coast",
            "source": "realm.pressures.shore_distance_km"} in question["measured_evidence"]


def test_an_unreadable_distance_does_not_win_the_comparison():
    question = _water_question(coast_km=94, features=[
        {"id": "R7", "name": "Unmeasured Creek", "distance_km": None}])
    assert "Unmeasured Creek" not in question["why_now"]
    assert "the coast is about 94 km away" in question["why_now"]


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
    assert f"[[Author_Notes#Realm 1: {questions[0]['question']}|Write or read the answer]]" in document


def test_dashboard_exposes_question_navigation_map_and_editor_actions():
    browser = Path("web/codex-browser.js").read_text(encoding="utf-8")
    markup = Path("web/index.html").read_text(encoding="utf-8")
    assert 'data-view="questions"' in markup
    assert '#atlas-question-map-' in browser and '#atlas-question-edit-' in browser
    result = run_app_section('compendium-content', """
      window.AtlasWorldCharts=webModule('world-charts.js');
      const calls=[];let config;window.AtlasCodexBrowser={create:options=>{config=options;return {};}};
      services.codexContentDomain={questions:world=>'Questions for '+world.id,
        showQuestionOnMap:id=>calls.push(['map',id]),openQuestionEditor:id=>calls.push(['edit',id])};
      section.composeCodexBrowserDomain();
      config.showAuthorQuestionOnMap('q1');config.openAuthorQuestionEditor('q2');
      return {calls,questions:config.renderers.questions({id:'world1'})};
    """)
    assert result == {'calls': [['map', 'q1'], ['edit', 'q2']], 'questions': 'Questions for world1'}
