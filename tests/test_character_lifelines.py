"""Characters' ages: beside a scene's people, a Chronicle event's and a dossier's timeline."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.historical_maps import load_historical_map, update_historical_map
from world.manuscript.links import age_in, lifelines

ROOT = Path(__file__).resolve().parents[1]


def test_an_age_counts_the_world_years_between_birth_and_the_year_asked():
    assert age_in("Year 312", "", 346) == 34
    assert age_in(312, None, 312) == 0
    # Before the birth, after the death, or a year nobody gave: no age.
    assert age_in(312, None, 300) is None
    assert age_in(312, 340, 341) is None
    assert age_in(312, 340, 340) == 28
    assert age_in("312 or 313", None, 346) is None
    assert age_in(312, None, None) is None


def _world_with_a_book(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.manuscript import list_manuscript, save_chapter, set_scene_details, update_manuscript
    from world.manuscript.characters import create_character
    world = str(build_professionalization_world(tmp_path))
    create_character(world, "Mara Venn", {"aliases": "Mara", "born": "Year 10", "house": "Venn"})
    create_character(world, "Old Tam", {"born": "Year 1", "died": "Year 20"})
    create_character(world, "Kit", {"parents": "Mara Venn", "born": "unknown"})
    book = update_manuscript(world, {"action": "create_book", "title": "After"})["book"]["id"]
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "Ruins"})
    chapter = list_manuscript(world)["books"][0]["chapters"][0]["file"]
    save_chapter(world, book, chapter, "<!-- atlas:scene id=s1 -->\nMara walked.\n"
                                       "<!-- atlas:scene id=s2 -->\nNo year here.\n")
    set_scene_details(world, book, chapter, "s1", {"year": 42, "pov": "Mara", "characters": ["Old Tam", "Stranger"]})
    set_scene_details(world, book, chapter, "s2", {"pov": "Mara"})
    return world, book, chapter


def test_lifelines_give_each_page_its_years_and_the_dated_scenes_it_is_in(tmp_path):
    world, book, chapter = _world_with_a_book(tmp_path)
    data = lifelines(world)
    people = {row["name"]: row for row in data["people"]}
    assert (people["Mara Venn"]["born"], people["Mara Venn"]["house"]) == (10, "Venn")
    assert (people["Old Tam"]["born"], people["Old Tam"]["died"]) == (1, 20)
    # Kit's house is the first parent's; an unread birth stays unknown.
    assert (people["Kit"]["born"], people["Kit"]["house"]) == (None, "Venn")
    # Only the dated scene, with the people who have pages, by alias too.
    assert [(row["scene"], row["year"], row["people"], row["book"], row["chapter"]) for row in data["scenes"]] \
        == [("s1", 42, [people["Mara Venn"]["id"], people["Old Tam"]["id"]], book, chapter)]


def test_a_character_dossier_gives_the_age_at_each_chronicle_event(tmp_path):
    from world.gazetteer import build_gazetteer_entry
    world, _book, _chapter = _world_with_a_book(tmp_path)
    era = load_historical_map(world)["eras"][0]["id"]
    for event_id, year in (("event_crowned", 30), ("event_before", 5)):
        update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
            "id": event_id, "type": "other", "title": event_id, "year": year, "participants": ["Mara Venn"],
            "geometry": {"type": "point", "coordinates": [1, 1]}}})
    dossier = build_gazetteer_entry(world, "characters:Mara Venn")
    section = next(row for row in dossier["sections"] if row and row["id"] == "chronicle")
    ages = {row["title"].split(": ", 1)[1]: row.get("age") for row in section["items"]}
    assert ages == {"event_crowned": "aged 20", "event_before": None}


def test_the_lifelines_route_answers_the_world_s_people(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    world, _book, _chapter = _world_with_a_book(tmp_path)
    world_id = Path(world).name
    response = dispatch_world_read_route(f"/api/worlds/{world_id}/manuscript/lifelines", query={},
                                         worlds_root=str(Path(world).parent))
    assert response.status == 200
    assert {row["name"] for row in response.body["people"]} == {"Mara Venn", "Old Tam", "Kit"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_chronicle_shows_participants_ages_and_draws_lifelines_by_house():
    script = r"""
const views = require('./web/chronicle-views.js');
const people = [{id:'Mara Venn', name:'Mara Venn', aliases:['Mara'], house:'Venn', born:10, died:null},
                {id:'Old Tam', name:'Old Tam', aliases:[], house:'', born:1, died:20},
                {id:'Kit', name:'Kit', aliases:[], house:'Venn', born:null, died:null}];
views.setPeople(people);
const eras = [{title:'First', start_year:0, events:[{id:'e1', title:'Crowning', year:30, participants:['Mara', 'Old Tam']}]}];
const list = views.rows(eras);
const timeline = views.timeline(list);
const all = views.lifelinesMarkup(list, {people, scenes:[{scene:'s1', title:'Ruins', year:42, people:['Mara Venn']}]});
const venn = views.lifelinesMarkup(list, {people, scenes:[]}, 'Venn');
process.stdout.write(JSON.stringify({timeline, all, venn, none: views.lifelinesMarkup(list, {people:[], scenes:[]})}));
"""
    out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                    check=True).stdout)
    # Mara is 20 at the crowning; Old Tam died ten years before it.
    assert "Mara, aged 20" in out["timeline"] and "Old Tam, aged" not in out["timeline"]
    assert out["all"].count("<li>") == 2 and "lifeline-scene" in out["all"] and "lifeline-event" in out["all"]
    assert "Ruins, aged 32" in out["all"]
    assert out["venn"].count("<li>") == 1 and "Old Tam" not in out["venn"].split("</select>")[1]
    assert "Born year" in out["none"]
