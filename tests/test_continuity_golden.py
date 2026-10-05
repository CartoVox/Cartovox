"""The Continuity Check, end to end: one small book with exactly one case of
every check, and one the author's Continuity Log settles.

Each scene below is written to trip one check and nothing else, so the
report must hold exactly these findings -- a new check that fires on prose
it was not meant for, or an old one that goes quiet, fails here first.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from test_gazetteer import build_world
from world.historical_maps import load_historical_map, update_historical_map
from world.manuscript import ManuscriptError, create_book, create_chapter, update_manuscript
from world.manuscript.canon import Canon, finding_id, load_accepted
from world.manuscript.characters import create_character
from world.manuscript.links import continuity_report
from world.manuscript.prose_claims import _number

# The fixture world (tests/test_gazetteer.py): Highport, a capital of the
# Kingdom of the Vale at 37.5°N; Eastwatch, a regional centre of the Sea
# Compact at the same latitude, about 9,900 km east; Vale's End, a town at
# 12.5°S. Spring is days 1-92, summer 93-183, autumn 184-274, winter
# 275-365; summer averages 23 °C there and midwinter 1 °C. Day 150 is a
# new moon.
CHAPTERS = (
    ("Summer", [
        ("open", {"location_id": "cities:C1", "day": 150, "year": 400},
         "Highport at dusk. They walked home under the full moon."),               # moon
        ("s1", {"location_id": "cities:C1", "day": 152, "hour": 2, "year": 400},
         "Sunlight lay on the harbour wall."),                                      # daylight
        ("s2", {"location_id": "cities:C1", "day": 151, "year": 400},
         "Snow drifted over the quay."),                                            # order, climate (low)
        ("s3", {"location_id": "cities:C1", "day": 160, "year": 400},
         "Eastwatch lay forty miles from Highport, the trader swore."),            # distance-claim
        ("s4", {"location_id": "cities:s1", "day": 170, "year": 400},
         "The gates were shut."),                                                   # travel
    ]),
    ("Autumn", [
        ("open", {"location_id": "cities:s1", "day": 300, "year": 400},
         "The harvest wagons rolled into the square."),                             # season
        ("s1", {"location_id": "cities:s1", "day": 301, "year": 400},
         "It was a week's ride from Vale's End, the trader said."),                 # distance (low)
        ("s2", {"location_id": "cities:s1", "day": 302, "year": 400},
         "Eastwatch belongs to the Kingdom of the Vale."),                          # realm
        ("s3", {"location_id": "cities:s1", "day": 303, "year": 400},
         "They rowed across Lake Long Water."),                                     # kind
        ("s4", {"location_id": "cities:s1", "day": 304, "year": 400},
         "Word came from Stilmere."),                                               # spelling
    ]),
    ("Return", [
        ("open", {"location_id": "cities:C1", "day": 10, "year": 412},
         "The quay was quiet."),                                                    # year
        ("s1", {"location_id": "cities:C1", "day": 12, "year": 412, "pov": "Mara Venn"},
         "Mara watched the ships."),                                                # birth
        ("s2", {"location_id": "cities:C1", "day": 14, "year": 412, "pov": "Old Tam"},
         "Old Tam mended nets."),                                                   # death
        ("s3", {"location_id": "cities:C1", "day": 16, "year": 412},
         "[[Brandt Stjarnkvist]] spoke for the guild."),                            # name (low)
    ]),
    ("Ruins", [
        ("open", {"location_id": "cities:t1", "day": 30, "year": 412},
         "Grass grew in the square."),                                              # gone
        ("s1", {"day": 31, "year": 412}, "Riders from Saltmere came."),            # later-name
        ("s2", {"day": 32}, "Old maps still said Valesend."),                     # current registry name
        ("s3", {"day": 33}, "The village of Highport was far away."),             # current kind, settled by the log
    ]),
)

EXPECTED = {
    ("Summer", "open", "moon", "high"), ("Summer", "s1", "daylight", "high"),
    ("Summer", "s2", "order", "high"), ("Summer", "s2", "climate", "low"),
    ("Summer", "s3", "distance-claim", "high"), ("Summer", "s4", "travel", "high"),
    ("Autumn", "open", "season", "high"), ("Autumn", "s1", "distance", "low"),
    ("Autumn", "s2", "realm", "high"), ("Autumn", "s3", "kind", "high"),
    ("Autumn", "s4", "spelling", "high"),
    ("Return", "open", "year", "high"), ("Return", "s1", "birth", "high"),
    ("Return", "s2", "death", "high"), ("Return", "s3", "name", "low"),
    ("Ruins", "open", "gone", "high"), ("Ruins", "s1", "later-name", "high"),
    ("Ruins", "s2", "renamed", "high"),
}
FIELDS = {"id", "kind", "kind_label", "chapter", "scene", "scene_index", "label", "message", "quote",
          "excerpt", "world", "confidence", "subjects", "claims", "actions"}


def _golden_world(tmp_path: Path) -> str:
    root = build_world(tmp_path)
    world = str(root)
    create_character(world, "Mara Venn", {"born": "Year 420"})
    create_character(world, "Old Tam", {"born": "Year 300", "died": "Year 405"})
    create_character(world, "Brandt Stjarnkvist", {"tongue": "Shen"})
    update_historical_map(world, {"action": "add_era", "era": {"title": "Founding", "start_year": 1}})
    era = load_historical_map(world)["eras"][0]["id"]
    # Ownership at a dated scene must be established, rather than borrowed
    # from the current world's political map.
    update_historical_map(world, {'action':'save_event','era_id':era,'event':{
        'id':'event_owner','type':'border','title':'The Compact held the eastern coast','year':1,
        'geometry':{'type':'area','coordinates':[[20,55],[80,55],[80,20],[20,20]]},
        'state_changes':[{'action':'owner','realm_id':'realm_2'}]}})
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_fire", "type": "war", "title": "The Burning", "year": 405, "ends": ["Vale's End"],
        "geometry": {"type": "point", "coordinates": [1, 1]}}})
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_charter", "type": "other", "title": "The Salt Charter", "year": 420,
        "renames": [{"from": "Highport", "to": "Saltmere"}],
        "geometry": {"type": "point", "coordinates": [1, 1]}}})
    (root / "name_registry.json").write_text(json.dumps({"records": [
        {"id": "cities:t1", "type": "cities", "generated": "Valesend", "canonical": "Vale's End"}]}),
        encoding="utf-8")
    (root / "codex").mkdir(exist_ok=True)
    (root / "codex" / "Continuity_Log.md").write_text(
        "# Continuity Log\n\n## Continuity log\n\n"
        "- 2026-10-01: the hill folk still call Highport a village; the book keeps it.\n"
        "- Highport and Eastwatch are at war.\n", encoding="utf-8")
    create_book(world, "Book")
    for title, scenes in CHAPTERS:
        text = "\n\n".join(prose if scene_id == "open" else f"<!-- atlas:scene id={scene_id} -->\n\n{prose}"
                           for scene_id, _card, prose in scenes) + "\n"
        create_chapter(world, "Book", title, markdown=text)
        for scene_id, card, _prose in scenes:
            update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": title,
                                      "scene": scene_id, "details": {"pov": "Traveller", **card,
                                          "chronology": "continuous",
                                          **({"travel_mode": "horse"} if title == "Summer" and scene_id == "s4" else {})}})
    return world


@pytest.fixture()
def golden(tmp_path):
    world = _golden_world(tmp_path)
    return world, continuity_report(world, "Book")


def _open(report):
    return [issue for chapter in report["chapters"] for issue in chapter["scene_issues"]]


def test_the_golden_book_reports_exactly_one_finding_of_every_check(golden):
    _world, report = golden
    found = {(issue["chapter"], issue["scene"], issue["kind"], issue["confidence"]) for issue in _open(report)}
    assert found == EXPECTED, sorted(found ^ EXPECTED)
    assert len(_open(report)) == len(EXPECTED)
    assert report["totals"] == {"unresolved_links": 0, "below_target": 0, "scene_issues": 18,
                                "low_confidence": 3, "settled": 1, "accepted": 0}


def test_every_finding_has_one_shape(golden):
    _world, report = golden
    for issue in _open(report):
        assert set(issue) == FIELDS, (issue["kind"], set(issue) ^ FIELDS)
        assert issue["kind_label"] and issue["message"] and issue["world"], issue
        assert issue["confidence"] in ("high", "low")
        assert isinstance(issue["scene_index"], int)
        assert [action["kind"] for action in issue["actions"]][0] == "jump"
        assert issue["actions"][-1] == {"kind": "accept"}
        # A finding about the prose quotes it, inside the sentence it is
        # in; one about a scene card (its viewpoint, its place) has no
        # sentence to show.
        if issue["excerpt"]:
            assert issue["quote"].casefold() in issue["excerpt"].casefold(), issue
    by_kind = {issue["kind"]: issue for issue in _open(report)}
    assert by_kind["spelling"]["message"] == "writes “Stilmere”; this world spells it Stillmere."
    assert by_kind["season"]["message"] == ("mentions “harvest” but day 300 is winter at Eastwatch, "
                                            "averaging 1 °C.")
    assert by_kind["realm"]["world"] == "Eastwatch is in The Sea Compact."
    assert by_kind["kind"]["message"] == "calls The Long Water a lake, but it is a river."
    assert by_kind["year"]["world"] == "Scene 5 of Autumn is set in year 400."
    assert by_kind["renamed"]["message"] == "still says Valesend; this world renamed it Vale's End."
    assert "forty miles" in by_kind["distance-claim"]["excerpt"]
    assert "Eastwatch to Highport is about 9,947 km (6,182 miles)" in by_kind["distance-claim"]["world"]


def test_journeys_offer_the_route_and_the_days_they_need(golden):
    _world, report = golden
    by_kind = {issue["kind"]: issue for issue in _open(report)}
    travel = {action["kind"]: action for action in by_kind["travel"]["actions"]}
    assert travel["route"] == {"kind": "route", "from": "C1", "to": "s1", "from_name": "Highport",
                               "to_name": "Eastwatch", "mode": "horse", "season": "midsummer", "profile": "balanced", "party_size": 4,
                               "year":400, "history_branch":"canon"}
    days = travel["add_days"]
    assert days["chapter"] == "Summer" and days["scene"] == "s4" and days["days"] > 200
    claim = {action["kind"] for action in by_kind["distance-claim"]["actions"]}
    assert claim == {"jump", "route", "accept"}
    # Only a journey between two settlements has a route to show.
    assert {action["kind"] for action in by_kind["realm"]["actions"]} == {"jump", "accept"}


def test_the_log_settles_what_it_names_and_says_and_nothing_else(golden):
    _world, report = golden
    settled = [issue for chapter in report["chapters"] for issue in chapter["settled"]]
    assert len(settled) == 1
    assert settled[0]["kind"] == "kind" and settled[0]["scene"] == "s3" and settled[0]["chapter"] == "Ruins"
    assert settled[0]["settled"] == {
        "by": "log", "line": "2026-10-01: the hill folk still call Highport a village; the book keeps it."}
    # "Highport and Eastwatch are at war" names both places of the travel
    # finding but says nothing of distance or days, so it settles nothing.
    assert any(issue["kind"] == "travel" for issue in _open(report))


def test_overrides_settle_like_the_log(tmp_path):
    world = _golden_world(tmp_path)
    (Path(world) / "lore_overrides.json").write_text(json.dumps({"settlements": {
        "s1": {"history": "Long ago the Kingdom of the Vale held Eastwatch, and the old songs say so."}}}),
        encoding="utf-8")
    report = continuity_report(world, "Book")
    settled = {issue["kind"]: issue["settled"] for chapter in report["chapters"] for issue in chapter["settled"]}
    assert settled["realm"]["by"] == "overrides"
    assert settled["realm"]["line"].startswith("Eastwatch: Long ago the Kingdom of the Vale held Eastwatch")
    assert report["totals"]["scene_issues"] == 17 and report["totals"]["settled"] == 2


def test_an_accepted_finding_stays_out_until_restored(golden):
    world, report = golden
    realm = next(issue for issue in _open(report) if issue["kind"] == "realm")
    update_manuscript(world, {"action": "accept_finding", "book": "Book", "finding": realm})
    assert set(load_accepted(world, "Book")) == {realm["id"]}
    again = continuity_report(world, "Book")
    assert realm["id"] not in {issue["id"] for issue in _open(again)}
    assert [issue["id"] for chapter in again["chapters"] for issue in chapter["accepted"]] == [realm["id"]]
    assert again["totals"]["accepted"] == 1 and again["totals"]["scene_issues"] == 17
    update_manuscript(world, {"action": "restore_finding", "book": "Book", "id": realm["id"]})
    assert continuity_report(world, "Book")["totals"]["scene_issues"] == 18
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "restore_finding", "book": "Book", "id": realm["id"]})
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "accept_finding", "book": "Book", "finding": {"id": "../x"}})


def test_a_finding_id_is_what_it_is_about_not_its_wording():
    one = {"kind": "realm", "scene": "s2", "subjects": ["Eastwatch", "Kingdom of the Vale"], "quote": "Eastwatch belongs"}
    assert finding_id(one, "Autumn") == finding_id({**one, "message": "anything"}, "Autumn")
    assert finding_id(one, "Autumn") != finding_id({**one, "quote": "Eastwatch, a port"}, "Autumn")
    assert finding_id(one, "Autumn") != finding_id(one, "Summer")


def test_canon_needs_every_subject_and_one_claim():
    canon = Canon([("log", "Highport lies forty miles from Eastwatch by the old road.")])
    assert canon.settles({"subjects": ["Highport", "Eastwatch"], "claims": ["mile"]})
    assert canon.settles({"subjects": ["Highport", "Eastwatch"], "claims": ["harvest"]}) is None
    assert canon.settles({"subjects": ["Highport", "Vale's End"], "claims": ["mile"]}) is None
    assert canon.settles({"subjects": [], "claims": ["mile"]}) is None
    # Whole words: "Highport" is not "Highportsmouth".
    assert Canon([("log", "Highportsmouth is a mile off.")]).settles(
        {"subjects": ["Highport"], "claims": ["mile"]}) is None


def test_add_travel_days_moves_the_scene_and_turns_the_year(golden):
    world, _report = golden
    moved = update_manuscript(world, {"action": "add_travel_days", "book": "Book", "chapter": "Summer",
                                      "scene": "s4", "days": 300})["travel_days"]
    assert moved["before"] == {"day": 170, "year": 400} and moved["after"] == {"day": 105, "year": 401}
    report = continuity_report(world, "Book")
    assert not any(issue["kind"] == "travel" for issue in _open(report))
    update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "Summer", "scene": "s4",
                              "details": moved["before"]})
    assert any(issue["kind"] == "travel" for issue in _open(continuity_report(world, "Book")))
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "add_travel_days", "book": "Book", "chapter": "Ruins",
                                  "scene": "nowhere", "days": 3})
    with pytest.raises(ManuscriptError):
        update_manuscript(world, {"action": "add_travel_days", "book": "Book", "chapter": "Summer",
                                  "scene": "s4", "days": 0})


def test_distances_read_numbers_as_written():
    assert _number("forty") == 40 and _number("a hundred") == 100
    assert _number("two hundred and fifty") == 250 and _number("three thousand") == 3000
    assert _number("a dozen") == 12 and _number("few") is None


def test_quiet_prose_reports_nothing(tmp_path):
    """The world's names used as the world has them, and ordinary English
    that looks like a claim: no finding at all."""
    world = str(build_world(tmp_path))
    create_book(world, "Book")
    create_chapter(world, "Book", "One", markdown=(
        "Highport, the capital of the Kingdom of the Vale, woke slowly. The city of Highport had walls "
        "older than the realm. She reaped what she had sown, and a harvest of years weighed on her. "
        "Many a mile lay between her and Eastwatch. They rode twenty miles that day. "
        "Eastwatch in the Sea Compact sent its envoy. They spoke of Stillmere and the Long Water. "
        "Next harvest, she said, I will go home. The old capital, Vale's End, lay to the south.\n"))
    update_manuscript(world, {"action": "set_scene", "book": "Book", "chapter": "One", "scene": "open",
                              "details": {"location_id": "cities:C1", "day": 150, "year": 400}})
    assert _open(continuity_report(world, "Book")) == []


def test_any_town_can_be_a_travel_endpoint_when_asked_for(tmp_path):
    from world.travel_inputs import travel_places
    world = str(build_world(tmp_path))
    assert "t1" not in {place["id"] for place in travel_places(world, town_limit=0)["places"]}
    assert "t1" in {place["id"] for place in travel_places(world, town_limit=0, include=["t1"])["places"]}
