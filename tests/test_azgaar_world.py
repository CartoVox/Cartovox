"""D-1: an Azgaar map's markers, religions, cultures and name become the world's.

Markers are the author's landmarks on the map, with their notes; religions and
cultures are drawn where FMG says they are held and open as dossiers; the
realms of one FMG culture share that people; the map's name names the world;
and a file that is not quite the shape this reader expects says so, field by
field, in the import report.

The export is the one `test_azgaar_geometry` builds in FMG's own shape: no
real FMG file ships with CartoVox, which is why the loader checks itself.
"""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path

import numpy as np

from studio_routes.jobs import _terrain_upload
from test_azgaar_geometry import fmg_document
from test_gazetteer import build_world
from world import azgaar_geometry as ag
from world import imported_structure
from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
from world.lore_map import build_lore_overlay


def test_cultures_are_peoples_with_the_realms_that_are_theirs():
    cultures = {row["name"]: row for row in ag.read(fmg_document())["cultures"]}
    angshire, kotoshi = cultures["Angshire"], cultures["Kotoshi"]
    # A state names its own culture; FMG's answer is the one kept.
    assert angshire["realms"] == ["Ardenne"] and kotoshi["realms"] == ["Brask"]
    # Kotoshi settlers hold two of Ardenne's sixteen columns: listed, not its people.
    assert kotoshi["held"] == {"Ardenne": 0.125, "Brask": 1.0}
    assert angshire["language"] == "English" and angshire["family"] == "vahlen"
    assert kotoshi["language"] == "Japanese" and kotoshi["family"] == "shen"
    assert angshire["colour"] == "#c49a55" and angshire["type"] == "Naval"


def test_religions_and_cultures_are_areas_over_their_own_ground():
    geometry = ag.read(fmg_document())
    faiths = {}
    for row in geometry["religion_areas"]:
        faiths.setdefault(row["name"], []).extend(row["points"])
    assert set(faiths) == {"Church of the Tide", "Old Ways"}
    tide = np.array(faiths["Church of the Tide"])
    old = np.array(faiths["Old Ways"])
    # The Tide holds Ardenne and Brask's two western columns; the Old Ways the rest.
    # (columns 4 to 21 of 40, and 22 to 35: the line between is at 18° east)
    assert tide[:, 0].min() < -135 and 10 < tide[:, 0].max() < 25
    assert old[:, 0].min() > 10 and old[:, 0].max() > 130
    assert {row["colour"] for row in geometry["religion_areas"]
            if row["name"] == "Church of the Tide"} == {"#7a6ad8"}
    peoples = {row["name"] for row in geometry["culture_areas"]}
    assert peoples == {"Angshire", "Kotoshi"}


def test_the_map_name_names_the_world():
    assert ag.read(fmg_document())["world_name"] == "Ardenne"
    document = fmg_document()
    document["info"].pop("mapName")
    assert ag.world_name(document) == "Ardenne"          # settings.mapName, as older FMG
    document["settings"].pop("mapName")
    assert ag.world_name(document) is None


def test_the_loader_says_what_a_file_lacks_and_what_it_does_not_know():
    assert ag.check(fmg_document()) == {"version": "1.153.1", "missing": [], "unknown": []}
    document = fmg_document()
    document["regiments"] = []                            # a newer FMG, say
    document["pack"]["armies"] = []
    for cell in document["pack"]["cells"]:
        cell.pop("religion")
    document["pack"].pop("markers")
    document.pop("notes")
    found = ag.check(document)
    assert found["unknown"] == ["regiments", "pack.armies"]
    assert any(line.startswith("pack.cells[].religion: religions come through without")
               for line in found["missing"])
    assert "pack.markers: no markers come through." in found["missing"]
    # FMG's Minimal export: the entities without the cells.
    minimal = {"info": {"version": "1.99", "width": 400, "height": 240, "mapName": "Min"},
               "pack": {"states": [], "cultures": [], "religions": []}}
    missing = ag.check(minimal)["missing"]
    assert any(line.startswith("pack.cells:") for line in missing)
    assert any(line.startswith("grid.cellsX") for line in missing)


def _upload(tmp_path, document=None):
    data = json.dumps(document or fmg_document()).encode()
    upload = {"name": "Ardenne Full.json",
              "data_url": "data:application/json;base64," + base64.b64encode(data).decode(),
              "interpretation": {"confirmed": True}}
    return _terrain_upload(upload, str(tmp_path))["preparation"]["report"]


def test_the_upload_carries_markers_areas_cultures_and_the_name(tmp_path):
    report = _upload(tmp_path)
    drawn = report["drawn_canvas"]
    assert drawn["world_name"] == "Ardenne"
    assert [row["name"] for row in drawn["markers"]] == ["Hot springs", "Ruins of Kel", "Mount Ember"]
    # The people held in the most realms first.
    assert [row["name"] for row in drawn["cultures"]] == ["Kotoshi", "Angshire"]
    assert drawn["religion_areas"] and drawn["culture_areas"]
    rows = {row["what"]: row["detail"] for row in report["import_report"]["preserved"]}
    assert "each with its note" in rows["Markers"]
    assert "called Ardenne" in rows["World name"]


def test_a_file_missing_fields_says_so_in_the_import_report(tmp_path):
    document = fmg_document()
    for cell in document["pack"]["cells"]:
        cell.pop("culture")
    document["pack"]["armies"] = []
    lists = _upload(tmp_path, document)["import_report"]
    uncertain = [row for row in lists["uncertain"] if row["what"].startswith("Missing from the Azgaar file")]
    assert [row["detail"] for row in uncertain] == [
        "pack.cells[].culture: cultures come through without their areas or peoples."]
    assert "(FMG 1.153.1)" in uncertain[0]["what"]
    not_read = next(row for row in lists["not_carried"] if row["what"].startswith("Parts of the Azgaar"))
    assert not_read["detail"].startswith("pack.armies:")


# --- the built world -----------------------------------------------------------

def _imported_world(tmp_path: Path) -> Path:
    """The gazetteer's small world, as if built from an FMG file whose two
    states are its two realms: one people, one faith, a marker."""
    world = build_world(tmp_path)
    recipe = {"drawn_canvas": {
        "source": "azgaar", "world_name": "Ardenne",
        "cultures": [{"name": "Angshire", "type": "Naval", "language": "English",
                      "realms": ["Kingdom of the Vale", "The Sea Compact"],
                      "held": {"Kingdom of the Vale": 1.0}, "lon": 10.0, "lat": 20.0}],
        "religions": [{"name": "Church of the Tide", "type": "Organized", "form": "Monotheism",
                       "deity": "Maren", "culture": "Angshire", "realms": ["Kingdom of the Vale"],
                       "held": {"Kingdom of the Vale": 0.9, "The Sea Compact": 0.2},
                       "lon": 12.0, "lat": 22.0}],
        "religion_areas": [{"name": "Church of the Tide", "colour": "#7a6ad8",
                            "points": [[0, 10], [30, 10], [30, 30], [0, 30]]},
                           {"name": "Church of the Tide", "colour": "#7a6ad8",
                            "points": [[40, 10], [45, 10], [45, 15]]}],
        "culture_areas": [{"name": "Angshire", "colour": "#c49a55",
                           "points": [[0, 0], [60, 0], [60, 40], [0, 40]]}],
        "markers": [{"name": "Mount Ember", "type": "volcanoes", "icon": "🌋",
                     "note": "Smokes every spring.", "lon": 25.0, "lat": 18.0},
                    {"name": "Ruins of Kel", "type": "ruins", "note": "", "lon": 5.0, "lat": 12.0}],
    }}
    (world / "terrain_import_recipe.json").write_text(json.dumps(recipe), encoding="utf-8")
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    assert imported_structure.apply_religions(lore, str(world)) == 1
    assert imported_structure.apply_cultures(lore, str(world)) == 1
    (world / "world_lore.json").write_text(json.dumps(lore), encoding="utf-8")
    return world


def test_the_realms_of_one_culture_share_that_people(tmp_path):
    world = _imported_world(tmp_path)
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in lore["cultures"]] == ["culture_imported_1"]
    people = lore["cultures"][0]
    assert people["name"] == "Angshire" and people["way_of_life"] == "a seafaring people"
    # The first realm's measured hearth stays with the people.
    assert people["primary_hearth"] == "Highport" and people["archetype"] == "hill farmers"
    assert {row["culture_id"] for row in lore["realms"]} == {"culture_imported_1"}
    assert {row["culture_name"] for row in lore["realms"]} == {"Angshire"}
    assert imported_structure.world_name(str(world)) == "Ardenne"


def test_a_culture_no_imported_realm_took_keeps_the_generated_one(tmp_path):
    world = build_world(tmp_path)
    (world / "terrain_import_recipe.json").write_text(json.dumps({"drawn_canvas": {
        "source": "azgaar", "cultures": [{"name": "Angshire", "realms": ["Kingdom of the Vale"]},
                                         {"name": "Far folk", "realms": []}]}}), encoding="utf-8")
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    assert imported_structure.apply_cultures(lore, str(world)) == 2
    assert [row["id"] for row in lore["cultures"]] == [
        "culture_imported_1", "culture_imported_2", "culture_2"]
    assert lore["cultures"][1]["primary_hearth"] is None
    assert [row["culture_id"] for row in lore["realms"]] == ["culture_imported_1", "culture_2"]


def test_faiths_and_peoples_open_as_dossiers(tmp_path):
    world = _imported_world(tmp_path)
    index = build_gazetteer_index(str(world))
    ids = {row["id"]: row for row in index["entries"]}
    # The imported faith and the generated world's faith questions each
    # have a page.
    assert "religions:religion_imported_1" in ids
    assert all(ids[key]["subtitle"] == "faith question · unwritten" for key in ids
               if key.startswith("religions:religion_") and "imported" not in key)
    faith = build_gazetteer_entry(str(world), "religions:religion_imported_1")
    facts = {row["label"]: row["value"] for section in faith["sections"] if section
             for row in section["facts"]}
    assert facts["Deity"] == "Maren" and facts["Form"] == "Monotheism"
    followers = {row["label"]: row["value"] for section in faith["sections"]
                 if section["id"] == "followers" for row in section["facts"]}
    assert followers == {"Kingdom of the Vale": "90% of its ground", "The Sea Compact": "20% of its ground"}
    assert {row["name"] for row in faith["related"]} >= {"Kingdom of the Vale", "Angshire"}
    people = build_gazetteer_entry(str(world), "cultures:culture_imported_1")
    facts = {row["label"]: row["value"] for section in people["sections"] if section
             for row in section["facts"]}
    assert facts["Way of life"] == "a seafaring people" and facts["Naming language"] == "English"
    assert {row["name"] for row in people["related"] if row["kind"] == "realms"} == {
        "Kingdom of the Vale", "The Sea Compact"}


def test_markers_are_landmarks_and_faiths_and_peoples_are_filled_on_the_map(tmp_path):
    world = _imported_world(tmp_path)
    overlay = build_lore_overlay(str(world))
    pins = {row["name"]: row for row in overlay["features"] if row["category"] == "story_pins"}
    assert pins["Mount Ember"]["summary"] == "Smokes every spring."
    assert pins["Mount Ember"]["canon_status"] == "author_canon"
    assert pins["Ruins of Kel"]["icon"] == "ruins"
    assert "in the imported Azgaar map" in pins["Ruins of Kel"]["summary"]
    areas = {row["name"]: row for row in overlay["areas"]}
    assert len(areas["Church of the Tide"]["rings"]) == 2          # one faith, two rings
    assert areas["Church of the Tide"]["colour"] == "#7a6ad8"
    assert areas["Angshire"]["category"] == "cultures"
    categories = {row["id"]: row for row in overlay["categories"]}
    assert categories["religions"]["count"] == 1 and categories["religions"]["geometry"] == "area"
    labels = {row["name"]: row for row in overlay["features"] if row.get("label_kind") == "religion"}
    assert labels["Church of the Tide"]["gazetteer_id"] == "religions:religion_imported_1"
    assert (labels["Church of the Tide"]["lat"], labels["Church of the Tide"]["lon"]) == (22.0, 12.0)


def test_a_world_without_an_imported_map_offers_only_its_own_tongues_and_faiths(tmp_path):
    overlay = build_lore_overlay(str(build_world(tmp_path)))
    # No imported faiths or peoples; only the generated world's own tongue
    # families and recorded faiths by realm (world/culture_maps.py).
    assert {area["source"] for area in overlay.get("areas") or []} <= {"generated"}
    assert {area["category"] for area in overlay.get("areas") or []} <= {"languages", "religions"}
    assert "cultures" not in {row["id"] for row in overlay["categories"]}
    # Its faith question opens its own page from the faith's name on the map.
    faiths = [row["gazetteer_id"] for row in overlay["features"] if row.get("label_kind") == "religion"]
    pages = {row["id"] for row in build_gazetteer_index(str(tmp_path / "world_gazetteer"))["entries"]}
    assert faiths and set(faiths) <= pages
