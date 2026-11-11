"""The Chronicle read by year (F-2): dated eras and events, what holds in a year, and two years compared."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.historical_maps import _normalise_era, _year, update_historical_map, load_historical_map

MODULE = Path(__file__).resolve().parents[1] / "web" / "chronicle.js"


def test_a_year_is_read_only_from_a_number():
    assert [_year(value) for value in ("340", "Year 12", "-80 BR", "y. 5", 7, 12.9)] == [340, 12, -80, 5, 7, 12]
    assert [_year(value) for value in ("Deep time", "The present", "", None, True, "123456789")] == [None] * 6


def test_eras_and_events_keep_their_years_and_an_era_reads_its_label():
    era = _normalise_era({"title": "The Long Peace", "year_label": "Year 300 to 410",
                          "events": [{"title": "The charter", "year": "312", "end_year": 340},
                                     {"title": "Undated", "year": "Present"}]}, 0)
    assert (era["start_year"], era["end_year"]) == (300, None)
    assert [(row["year"], row["end_year"]) for row in era["events"]] == [(312, 340), (None, None)]
    given = _normalise_era({"title": "A", "year_label": "Year 5", "start_year": -20, "end_year": 40}, 0)
    assert (given["start_year"], given["end_year"]) == (-20, 40)


def test_years_survive_the_editing_commands(tmp_path):
    update_historical_map(str(tmp_path), {"action": "add_era", "era": {"title": "Founding", "start_year": 1}})
    data = load_historical_map(str(tmp_path))
    era = data["eras"][0]
    update_historical_map(str(tmp_path), {"action": "save_event", "era_id": era["id"], "event": {
        "id": "event_wall", "type": "war", "title": "The wall war", "year": 40, "end_year": 52,
        "geometry": {"type": "point", "coordinates": [10, 10]}}})
    update_historical_map(str(tmp_path), {"action": "update_era", "era_id": era["id"], "updates": {"end_year": 100}})
    era = load_historical_map(str(tmp_path))["eras"][0]
    assert (era["start_year"], era["end_year"]) == (1, 100)
    assert (era["events"][0]["year"], era["events"][0]["end_year"]) == (40, 52)


def test_what_holds_in_a_year_and_what_changes_between_two():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    eras = [
        {"start_year": 100, "events": [{"id": "war", "year": 110, "end_year": 130},
                                       {"id": "crown", "persistent": True},
                                       {"id": "plague", "year": 150}]},
        {"start_year": 200, "events": [{"id": "proposal", "year": 205, "persistent": True,
                                        "canon_status": "generated_proposal"},
                                       {"id": "fair"}]},
        {"title": "The present", "events": [{"id": "undated"}]},
    ]
    script = f"""const c=require({json.dumps(str(MODULE))});
const eras={json.dumps(eras)};
const ids=rows=>rows.map(row=>row.event.id);
const out={{range:c.yearRange(eras)}};
for (const y of [100,115,150,199,200,205,260]) out[y]=[ids(c.atYear(eras,y)),ids(c.atYear(eras,y,{{cumulative:false}})),c.eraAt(eras,y)];
const d=c.compareYears(eras,115,200); out.compare=[ids(d.began),ids(d.ended),ids(d.held)];
process.stdout.write(JSON.stringify(out));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["range"] == {"min": 100, "max": 205}
    assert out["100"] == [["crown"], ["crown"], 0]
    assert out["115"] == [["war", "crown"], ["war", "crown"], 0]
    # Without an end, an event holds for the rest of its era; a lasting one
    # for good, unless persistent consequences are off.
    assert out["199"] == [["crown", "plague"], ["crown", "plague"], 0]
    assert out["200"] == [["crown", "fair"], ["fair"], 1]
    # A proposal nobody has accepted stays in its own era.
    assert out["205"] == [["crown", "proposal", "fair"], ["proposal", "fair"], 1]
    assert out["260"] == [["crown"], [], 1]
    assert out["compare"] == [["fair"], ["war"], ["crown"]]


def test_a_branch_is_a_copy_changed_apart_from_the_canon_history(tmp_path):
    import json as _json
    world = str(tmp_path)
    update_historical_map(world, {"action": "add_era", "era": {"title": "Founding", "start_year": 1}})
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_road", "title": "The road", "year": 5, "geometry": {"type": "point", "coordinates": [1, 1]}}})
    made = update_historical_map(world, {"action": "create_branch", "title": "No road", "fork_year": "4"})
    branch = made["branch_id"]
    assert [row["title"] for row in made["branches"]] == ["Canon", "No road"]
    assert made["branches"][1]["fork_year"] == 4 and made["branches"][1]["forked_from"] == "canon"
    update_historical_map(world, {"action": "delete_event", "era_id": era, "event_id": "event_road"})
    saved = _json.loads((tmp_path / "historical_map.json").read_text())
    assert saved["active_branch_id"] == branch and len(saved["eras"][0]["events"]) == 1      # canon untouched
    assert load_historical_map(world, branch="canon")["eras"][0]["events"][0]["id"] == "event_road"
    # Adopting the branch makes it canon and keeps the old canon as a branch.
    adopted = update_historical_map(world, {"action": "adopt_branch", "branch_id": branch})
    assert adopted["branch_id"] == "canon" and adopted["eras"][0]["events"] == []
    assert adopted["branches"][1]["title"] == "Before “No road”"
    assert adopted["branches"][1]["eras"][0]["events"][0]["id"] == "event_road"
    with pytest.raises(ValueError):
        update_historical_map(world, {"action": "delete_branch", "branch_id": "canon"})
    update_historical_map(world, {"action": "delete_branch", "branch_id": branch})
    # With no branch left the file is the plain chronicle it always was.
    assert set(_json.loads((tmp_path / "historical_map.json").read_text())) == {
        "schema_version", "active_era_id", "base_map_view", "eras"}


def test_two_histories_compare_by_the_events_they_share():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    canon = [{"start_year": 1, "events": [{"id": "road", "year": 5, "persistent": True},
                                          {"id": "war", "year": 20, "end_year": 30}]}]
    branch = [{"start_year": 1, "events": [{"id": "road", "year": 5, "persistent": True},
                                           {"id": "plague", "year": 22, "end_year": 40}]}]
    script = f"""const c=require({json.dumps(str(MODULE))});
const d=c.compareLines({json.dumps(canon)},25,{json.dumps(branch)},25);
const ids=rows=>rows.map(row=>row.event.id);
process.stdout.write(JSON.stringify([ids(d.began),ids(d.ended),ids(d.held)]));"""
    began, ended, held = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert (began, ended, held) == (["plague"], ["war"], ["road"])


def test_a_place_the_chronicle_ends_and_a_dead_character_are_flagged_in_later_scenes(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.manuscript import list_manuscript, save_chapter, set_scene_details, update_manuscript, continuity_report
    from world.manuscript.characters import create_character
    world = str(build_professionalization_world(tmp_path))
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_sack", "type": "war", "title": "The Sack of Eastmere", "year": 30, "ends": ["Eastmere", " "],
        "geometry": {"type": "point", "coordinates": [1, 1]}}})
    assert load_historical_map(world)["eras"][0]["events"][-1]["ends"] == ["Eastmere"]
    create_character(world, "Old Tam", {"born": "Year 1", "died": "Year 20"})
    book = update_manuscript(world, {"action": "create_book", "title": "After"})["book"]["id"]
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "Ruins"})
    chapter = list_manuscript(world)["books"][0]["chapters"][0]["file"]
    save_chapter(world, book, chapter, "<!-- atlas:scene id=s1 -->\nOld Tam walked the market of [[Eastmere]].\n"
                                       "<!-- atlas:scene id=s2 -->\nEarlier, all was well in [[Eastmere]].\n")
    set_scene_details(world, book, chapter, "s1", {"year": 42, "pov": "Old Tam", "location_id": "cities:s1"})
    set_scene_details(world, book, chapter, "s2", {"year": 25})
    issues = continuity_report(world, book)["chapters"][0]["scene_issues"]
    kinds = sorted((issue["scene"], issue["kind"]) for issue in issues)
    assert kinds == [("s1", "death"), ("s1", "gone")]
    gone = next(issue for issue in issues if issue["kind"] == "gone")
    assert "The Sack of Eastmere ended in year 30" in gone["message"]


def test_a_name_used_before_the_chronicle_gives_it_is_flagged(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.manuscript import list_manuscript, save_chapter, set_scene_details, update_manuscript, continuity_report
    world = str(build_professionalization_world(tmp_path))
    era = load_historical_map(world)["eras"][0]["id"]
    update_historical_map(world, {"action": "save_event", "era_id": era, "event": {
        "id": "event_charter", "type": "other", "title": "The Salt Charter", "year": 30,
        "renames": ["Westhaven → Saltmere", "Eastmere -> Eastmere", {"from": "Old Ford", "to": "Kingsbridge"}, "no arrow"],
        "geometry": {"type": "point", "coordinates": [1, 1]}}})
    saved = load_historical_map(world)["eras"][0]["events"][-1]["renames"]
    assert saved == [{"from": "Westhaven", "to": "Saltmere"}, {"from": "Old Ford", "to": "Kingsbridge"}]
    book = update_manuscript(world, {"action": "create_book", "title": "Before"})["book"]["id"]
    update_manuscript(world, {"action": "create_chapter", "book": book, "title": "Harbour"})
    chapter = list_manuscript(world)["books"][0]["chapters"][0]["file"]
    save_chapter(world, book, chapter, "<!-- atlas:scene id=s1 -->\nThe boats came into Saltmere at dusk.\n"
                                       "<!-- atlas:scene id=s2 -->\nYears on, [[Saltmere]] thrived; Saltmereans too.\n"
                                       "<!-- atlas:scene id=s3 -->\nNobody said Saltmereish then.\n")
    set_scene_details(world, book, chapter, "s1", {"year": 12})
    set_scene_details(world, book, chapter, "s2", {"year": 30})
    set_scene_details(world, book, chapter, "s3", {"year": 5})
    issues = continuity_report(world, book)["chapters"][0]["scene_issues"]
    later = [issue for issue in issues if issue["kind"] == "later-name"]
    # Set before the charter and saying the new name: flagged. In its year,
    # or only a longer word that starts with it: not.
    assert [issue["scene"] for issue in later] == ["s1"]
    assert "says Saltmere, a name Westhaven took only in year 30 (The Salt Charter)" in later[0]["message"]


def test_a_name_dated_in_the_naming_studio_is_checked_like_a_chronicle_rename(tmp_path):
    """G-2: a Naming studio rename with a year reads like an event's renames."""
    from tests.professionalization_world import build_professionalization_world
    from studio_routes.world_mutations import patch_name
    from world.manuscript import list_manuscript, save_chapter, set_scene_details, update_manuscript, continuity_report
    from world.naming import load_name_choices, names_revision, write_name_registry
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    write_name_registry(str(world), summary["names"], 20260830)

    def rename(selected, **extra):
        return patch_name(world.name, str(world), {
            "entity_id": "cities:C1", "selected": selected,
            "revision": names_revision(str(world)), **extra}, {})

    assert rename("Saltmere", since_year="Year 30").status == 400
    assert rename("Saltmere", since_year="30").status == 200
    registry = json.loads((world / "name_registry.json").read_text())
    record = next(row for row in registry["records"] if row["id"] == "cities:C1")
    assert (record["canonical"], record["since_year"]) == ("Saltmere", 30)
    book = update_manuscript(str(world), {"action": "create_book", "title": "Before"})["book"]["id"]
    update_manuscript(str(world), {"action": "create_chapter", "book": book, "title": "Harbour"})
    chapter = list_manuscript(str(world))["books"][0]["chapters"][0]["file"]
    save_chapter(str(world), book, chapter, "<!-- atlas:scene id=s1 -->\nThe boats came into Saltmere at dusk.\n"
                                            "<!-- atlas:scene id=s2 -->\nYears on, Saltmere thrived.\n")
    set_scene_details(str(world), book, chapter, "s1", {"year": 12})
    set_scene_details(str(world), book, chapter, "s2", {"year": 30})

    def later():
        issues = continuity_report(str(world), book)["chapters"][0]["scene_issues"]
        return [issue for issue in issues if issue["kind"] == "later-name"]

    (flagged,) = later()
    assert flagged["scene"] == "s1"
    assert "says Saltmere, a name Westhaven took only in year 30 (dated in the Naming studio)" in flagged["message"]
    # Saving the same name without a year keeps its date; a blank year clears it.
    assert rename("Saltmere").status == 200
    assert load_name_choices(str(world))["entities"]["cities:C1"]["since_year"] == 30
    assert rename("Saltmere", since_year="").status == 200
    assert "since_year" not in load_name_choices(str(world))["entities"]["cities:C1"]
    assert later() == []
    # A date belongs to the name it was given for: another name starts undated.
    assert rename("Saltmere", since_year=30).status == 200
    assert rename("Brinemouth").status == 200
    assert "since_year" not in load_name_choices(str(world))["entities"]["cities:C1"]


def test_the_realms_grow_over_the_years_the_author_gives(tmp_path):
    world = str(tmp_path)
    saved = update_historical_map(world, {"action": "set_realm_growth", "realm_growth": {
        "enabled": True, "start_year": "Year 40", "end_year": 10}})
    # An end before the start is the year after it; the setting survives a reload.
    assert saved["realm_growth"] == {"enabled": True, "start_year": 40, "end_year": 41}
    assert load_historical_map(world)["realm_growth"] == saved["realm_growth"]
    off = update_historical_map(world, {"action": "set_realm_growth", "realm_growth": {"enabled": False}})
    assert off["realm_growth"] == {"enabled": False, "start_year": None, "end_year": None}
    assert "realm_growth" not in json.loads((tmp_path / "historical_map.json").read_text())

    node = shutil.which("node")
    if not node:
        return
    script = """const c=require('./web/chronicle.js');
const g={enabled:true,start_year:100,end_year:200};
process.stdout.write(JSON.stringify([c.growthReach(g,50,2000),c.growthReach(g,100,2000),c.growthReach(g,150,2000),
  c.growthReach(g,199,2000),c.growthReach(g,200,2000),c.growthReach({...g,enabled:false},150,2000),c.growthReach(g,150,0)]));"""
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    # Before the start every realm is its seat; halfway, half its reach; at the end, its borders.
    assert out == [0, 0, 1000, 1950, None, None, None]


def test_the_saved_world_knows_how_far_each_realm_grew(tmp_path):
    import numpy as np
    from world.realm_shapes import realm_shapes
    from world.settlement import fit_reach
    realm = np.full((20, 40), -1, np.int16)
    realm[5:15, 5:15] = 0
    realm[5:15, 20:35] = 1
    reach = np.full(realm.shape, np.nan, np.float32)
    for r in range(20):
        for c in range(40):
            reach[r, c] = abs(r - 10) * 100 + abs(c - 10) * 100 if c < 18 else abs(r - 10) * 100 + abs(c - 27) * 100
    reach[5, 34] = np.nan                                   # held, but never reached first
    fitted = fit_reach(reach, realm)
    assert fitted[0, 0] == -1 and fitted[5, 34] == np.nanmax(reach[realm == 1])
    (tmp_path / "world_lore.json").write_text(json.dumps({"realms": [{"id": "realm_1", "name": "West"},
                                                                      {"id": "realm_2", "name": "East"}]}))
    np.savez_compressed(tmp_path / "world_data.npz", realm=realm, realm_growth_km=reach)
    whole = realm_shapes(str(tmp_path))
    assert whole["growth"] is True and whole["max_reach_km"] == float(np.nanmax(fitted))
    early = realm_shapes(str(tmp_path), 250)
    assert early["reach_km"] == 250 and early["unheld"] and {row["name"] for row in early["realms"]} == {"West", "East"}
    np.savez_compressed(tmp_path / "world_data.npz", realm=realm)
    assert realm_shapes(str(tmp_path), 250)["growth"] is False
