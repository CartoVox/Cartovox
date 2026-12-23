"""What the author wrote or drew beside the map follows its place through a rebuild."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import numpy as np

from world import name_continuity as nc
from world import rebuild_follow as follow
from world.config import CONFIG
from world.names import NameForge
from world.sphere import Grid


# ---------------------------------------------------------------------------
# Natural regions keep their numbers and names
# ---------------------------------------------------------------------------

def _save_map(tmp_path, raster):
    np.savez(tmp_path / "world_data.npz", physiographic_region=np.asarray(raster, np.int16))


def _regions(raster, names=None):
    count = int(np.max(raster)) + 1
    regions = []
    for index in range(count):
        others = sorted({int(v) for v in np.unique(raster) if v >= 0 and v != index})
        regions.append({"id": f"phys_{index:04d}", "name": (names or {}).get(index, f"Region {index}"),
                        "neighbours": [f"phys_{other:04d}" for other in others]})
    return {"regions": regions, "region_map": np.asarray(raster, np.int32)}


def test_regions_that_are_the_same_ground_keep_their_numbers(tmp_path):
    before = np.array([[0, 0, 0, 1, 1], [0, 0, 2, 1, 1], [3, 3, 2, -1, -1]])
    _save_map(tmp_path, before)
    # A sculpt grew region 2 until it ranks first by area: numbered by area,
    # every region would have moved. Region 3 is gone; a new one rose at sea.
    after = np.array([[1, 1, 0, 2, 2], [1, 0, 0, 2, 2], [0, 0, 0, 3, 3]])
    physiography = _regions(after)
    report = nc.keep_regions(str(tmp_path), physiography)
    ids = {region["name"]: region["id"] for region in physiography["regions"]}
    # "Region 1" (the old 0's ground) is phys_0000 again, the grown region is
    # phys_0002, the old 1 keeps phys_0001; the new region takes the free number.
    assert ids == {"Region 1": "phys_0000", "Region 0": "phys_0002", "Region 2": "phys_0001",
                   "Region 3": "phys_0003"}
    assert report["pairs"] == {"phys_0000": "phys_0000", "phys_0001": "phys_0001", "phys_0002": "phys_0002"}
    assert report["kept"] == 3 and report["of"] == 4
    # The raster, the list order and the neighbour lists all say the same.
    raster = physiography["region_map"]
    assert raster.dtype == np.int32
    assert [region["id"] for region in physiography["regions"]] == [f"phys_{i:04d}" for i in range(4)]
    assert (raster[0, :2] == 0).all() and (raster[0, 3:] == 1).all() and raster[2, 0] == 2
    by_id = {region["id"]: region for region in physiography["regions"]}
    assert "phys_0003" in by_id["phys_0001"]["neighbours"]


def test_a_rebuild_that_changed_no_region_leaves_them_untouched(tmp_path):
    raster = np.array([[0, 0, 1], [2, 2, 1]])
    _save_map(tmp_path, raster)
    physiography = _regions(raster)
    same_map = physiography["region_map"]
    report = nc.keep_regions(str(tmp_path), physiography)
    assert report["kept"] == 3 and physiography["region_map"] is same_map
    # Without a saved raster (or with another grid) nothing is paired.
    assert nc.keep_regions(str(tmp_path / "missing"), _regions(raster))["of"] == 0
    assert nc.keep_regions(str(tmp_path), _regions(np.array([[0, 1]])))["of"] == 0


def _forge():
    grid = Grid(48, 24, 6100.0)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 4}, {"row": 12, "col": 20}], secondary=[], towns=[])
    return NameForge(grid, CONFIG, civ, 4040)


def test_a_kept_region_keeps_its_name_and_a_new_one_in_a_vanished_number_gets_its_own():
    forge = _forge()
    regions = [{"id": "phys_0000", "name": "Drawn Again"}, {"id": "phys_0001", "name": "Old Wold"},
               {"id": "phys_0002", "name": "Kept Name"}]
    before = {"names": {"etymology": {"physiography": {
        "phys_0000": {"name": "The Ash Waste of Ur", "kind": "desert"},
        "phys_0001": {"name": "Old Wold", "kind": "range"},      # gone: phys_0001 is a new region now
        "phys_0003": {"name": "Kept Name", "kind": "range"}}}}}  # renumbered 3 -> 2
    carried = nc.carry_region_names(before, regions, {"phys_0000": "phys_0000", "phys_0002": "phys_0003"}, forge)
    assert carried == 1
    assert regions[0]["name"] == "The Ash Waste of Ur"
    assert forge.etymology["physiography"]["phys_0000"]["name"] == "The Ash Waste of Ur"
    assert regions[2]["name"] == "Kept Name"
    # The new region drew the vanished one's name from the number: redrawn.
    assert regions[1]["name"] not in ("Old Wold", "The Ash Waste of Ur", "Kept Name")


def test_a_region_whose_name_a_feature_now_holds_is_the_one_renamed():
    # The regions are named after every other feature, so nothing else
    # avoided the names they carry: a clash renames the region, never the town.
    forge = _forge()
    regions = [{"id": "phys_0000", "name": "Fresh Draw"}, {"id": "phys_0001", "name": "Ironmere"},
               {"id": "phys_0002", "name": "Hearthholm"}]
    before = {"names": {"etymology": {"physiography": {
        "phys_0000": {"name": "Stillwater", "kind": "range"},
        "phys_0001": {"name": "Ironmere", "kind": "range"}}}}}
    pairs = {"phys_0000": "phys_0000", "phys_0001": "phys_0001"}
    carried = nc.carry_region_names(before, regions, pairs, forge, taken=["Stillwater", "Hearthholm"])
    # A river took Stillwater: the region keeps its fresh name, the river its own.
    assert carried == 0 and regions[0]["name"] == "Fresh Draw"
    assert regions[1]["name"] == "Ironmere"
    # A fresh draw that repeats an author's town name draws again.
    assert regions[2]["name"] not in ("Stillwater", "Ironmere", "Fresh Draw", "Hearthholm")
    named = {"world": "Aeth", "cities": {"C1": "Hearthholm"}, "rivers": {"R1": "Stillwater"},
             "peoples": {"C1": "the Holmish"}}
    assert sorted(nc.names_in_use(named)) == ["Aeth", "Hearthholm", "Stillwater"]


def test_the_regions_are_named_after_every_other_feature():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "world" / "override.py").read_text(encoding="utf-8")
    assert source.index("forge.name_world(") < source.index("name_regions(forge")
    assert source.index("_continuity.carry(") < source.index("name_regions(forge")


def test_a_new_place_in_a_vanished_places_number_gets_a_new_name():
    before = {"names": {"cities": {"C1": "Hearth", "t1": "Stays", "t2": "Cuiledor"}, "deserts": {"D1": "Dust"}},
              "sites": {"cities": {"C1": [0.0, 0.0], "t1": [1.0, 1.0], "t2": [5.0, 5.0]},
                        "deserts": {"D1": [10.0, 10.0]}}}
    # t2 vanished and a town far away took its number -- and, drawn from the
    # number, its name. So did the desert. C1's capital moved too far to pair
    # but is still the first hearth's capital, named by it.
    named = {"cities": {"C1": "Hearth", "t1": "Stays", "t2": "Cuiledor"}, "deserts": {"D1": "Dust"},
             "realms": {}, "etymology": {}}
    sites = {"cities": {"C1": [40.0, 40.0], "t1": [1.0, 1.0], "t2": [-30.0, 90.0]},
             "deserts": {"D1": [-40.0, -100.0]}}
    fresh = iter(["Brandnew", "Newdust"])
    nc.carry(before, named, sites, settlement_pairs={"t1": "t1"}, feature_pairs={"deserts": {}},
             redraw=lambda bucket, key: (next(fresh), {"name": "x"}), reserve=lambda names: None)
    assert named["cities"] == {"C1": "Hearth", "t1": "Stays", "t2": "Brandnew"}
    assert named["deserts"] == {"D1": "Newdust"}


def test_region_renames_follow_their_region_or_are_released(tmp_path):
    (tmp_path / "lore_overrides.json").write_text(json.dumps({"renames": {"regions": {
        "phys_0000": "The Moors", "phys_0001": "Gone Fen", "phys_0003": "Kept Hills", "Old Wold": "By name"}}}))
    before = {"names": {"etymology": {"physiography": {key: {"name": key} for key in
                                                       ("phys_0000", "phys_0001", "phys_0003")}}},
              "sites": {}}
    pairs = {"regions": {"phys_0000": "phys_0000", "phys_0002": "phys_0003"}}
    report = nc.carry_author_data(str(tmp_path), pairs, before)
    renames = json.loads((tmp_path / "lore_overrides.json").read_text())["renames"]["regions"]
    assert renames == {"phys_0000": "The Moors", "Old Wold": "By name", "phys_0002": "Kept Hills"}
    assert [(row["bucket"], row["feature_id"], row["name"]) for row in report["released_names"]] \
        == [("regions", "phys_0001", "Gone Fen")]
    # A world rebuilt without its region raster judges no region.
    (tmp_path / "lore_overrides.json").write_text(json.dumps({"renames": {"regions": {"phys_0001": "Fen"}}}))
    assert nc.carry_author_data(str(tmp_path), {"cities": {}}, before)["released_names"] == []


def test_discovery_snapshots_reveal_the_same_places_after_a_rebuild(tmp_path):
    state = {"revealed_feature_ids": ["t1", "t2", "t3", "P1"], "visibility": {}}
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [
        {"id": "c1", "revealed_feature_ids": ["t1"],
         "snapshots": [{"id": "s1", "label": "Session 1", "state": state}]}]}))
    before = {"names": {"cities": {}}, "sites": {"cities": {"t1": [0, 0], "t2": [1, 1], "t3": [2, 2]}}}
    nc.carry_author_data(str(tmp_path), {"cities": {"t1": "t1", "t5": "t2"}}, before)
    snapshot = json.loads((tmp_path / "campaigns.json").read_text())["campaigns"][0]["snapshots"][0]
    assert snapshot["state"]["revealed_feature_ids"] == ["t1", "t5", "P1"]


# ---------------------------------------------------------------------------
# Drawn marks follow their place
# ---------------------------------------------------------------------------

CELL_KM = math.pi * 6371.0 / 180


def _anchors():
    before = {"cities": {"t1": [10.5, 20.5], "t2": [-5.5, 40.5], "t3": [30.5, -60.5]},
              "powers": {"P1": [0.5, 100.5]}}
    after = {"cities": {"t1": [11.5, 20.5], "t2": [-5.5, 40.5]}, "powers": {"P2": [2.5, 100.5]}}
    pairs = {"cities": {"t1": "t1", "t2": "t2"}, "powers": {"P2": "P1"}}
    return follow.Anchors(pairs, before, after, cell_km=CELL_KM, radius_km=6371.0)


def test_a_mark_on_a_place_moves_with_it_and_one_on_a_vanished_place_stays(tmp_path):
    (tmp_path / "regional_projects.json").write_text(json.dumps({"projects": [{
        "id": "r1", "title": "The March", "center": {"lat": 10.6, "lon": 20.4}, "radius_km": 800,
        "bounds": [0, 0, 0, 0],
        "pins": [{"id": "inn", "lat": 10.7, "lon": 20.3}, {"id": "far", "lat": 50.0, "lon": 50.0},
                 {"id": "still", "lat": -5.5, "lon": 40.5}, {"id": "lost", "lat": 30.4, "lon": -60.6}],
        "routes": [{"id": "road", "coordinates": [[20.5, 10.5], [40.5, -5.5], [100.5, 0.5]]}]}]}))
    (tmp_path / "historical_map.json").write_text(json.dumps({
        "eras": [{"id": "e1", "events": [{"id": "ev", "geometry": {"type": "point", "coordinates": [20.5, 10.5]}},
                                         {"id": "war", "geometry": {"type": "area", "coordinates": [
                                             [20.5, 10.5], [30.0, 10.0], [25.0, 20.0]]}}]}],
        "branches": [{"id": "b1", "eras": [{"id": "e1", "events": [
            {"id": "ev2", "geometry": {"type": "line", "coordinates": [[100.5, 0.5], [0.0, 0.0]]}}]}]}]}))
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [{
        "id": "c1", "tokens": [{"id": "party", "lat": 10.5, "lon": 20.5,
                                "trail": [{"day": 1, "lat": 10.5, "lon": 20.5}, {"day": 2, "lat": 0.0, "lon": 0.0}]}],
        "tracks": [{"id": "j", "coordinates": [[20.5, 10.5], [0.0, 0.0]]}]}]}))
    (tmp_path / "world_hotspots.json").write_text(json.dumps({"version": 1, "revision": 4, "pins": [
        {"id": "h1", "label": "Inn", "lat": 10.5, "lon": 20.5, "target": {}},
        {"id": "h2", "label": "Siege", "lat": 10.5, "lon": 20.5, "target": {},
         "area": [[20, 10], [21, 10], [21, 11]]}]}))
    written = []
    report = follow.follow_marks(str(tmp_path), _anchors(),
                                 write=lambda name, data: (written.append(name),
                                                           (tmp_path / name).write_text(json.dumps(data))))
    assert sorted(written) == ["campaigns.json", "historical_map.json", "regional_projects.json",
                               "world_hotspots.json"]
    hotspots = json.loads((tmp_path / "world_hotspots.json").read_text())
    assert hotspots["revision"] == 5
    assert [(pin["lat"], pin["lon"]) for pin in hotspots["pins"]] == [(11.5, 20.5), (10.5, 20.5)]
    project = json.loads((tmp_path / "regional_projects.json").read_text())["projects"][0]
    pins = {pin["id"]: (round(pin["lat"], 6), round(pin["lon"], 6)) for pin in project["pins"]}
    # The inn keeps its offset from the town that moved a cell north.
    assert pins == {"inn": (11.7, 20.3), "far": (50.0, 50.0), "still": (-5.5, 40.5), "lost": (30.4, -60.6)}
    assert project["center"] == {"lat": 11.6, "lon": 20.4}
    from world.regional_projects import _bounds
    assert project["bounds"] == [round(v, 6) for v in _bounds(11.6, 20.4, 800)]
    assert project["routes"][0]["coordinates"] == [[20.5, 11.5], [40.5, -5.5], [100.5, 2.5]]
    tally = report["projects"]["r1"]
    assert sorted(tally.moved) == [("cities", "t1"), ("powers", "P1")] and tally.stranded == [("cities", "t3")]
    chronicle = json.loads((tmp_path / "historical_map.json").read_text())
    assert chronicle["eras"][0]["events"][0]["geometry"]["coordinates"] == [20.5, 11.5]
    assert chronicle["eras"][0]["events"][1]["geometry"]["coordinates"][0] == [20.5, 10.5]
    assert chronicle["branches"][0]["eras"][0]["events"][0]["geometry"]["coordinates"] == [[100.5, 2.5], [0.0, 0.0]]
    campaign = json.loads((tmp_path / "campaigns.json").read_text())["campaigns"][0]
    assert (campaign["tokens"][0]["lat"], campaign["tokens"][0]["trail"][0]["lat"]) == (11.5, 11.5)
    assert campaign["tokens"][0]["trail"][1] == {"day": 2, "lat": 0.0, "lon": 0.0}
    assert campaign["tracks"][0]["coordinates"] == [[20.5, 11.5], [0.0, 0.0]]


def test_nothing_is_written_when_no_place_moved(tmp_path):
    (tmp_path / "regional_projects.json").write_text(json.dumps({"projects": [{
        "id": "r1", "pins": [{"id": "inn", "lat": 10.5, "lon": 20.5}]}]}))
    still = follow.Anchors({"cities": {"t1": "t1"}}, {"cities": {"t1": [10.5, 20.5]}},
                           {"cities": {"t1": [10.5, 20.5]}}, cell_km=CELL_KM, radius_km=6371.0)
    written = []
    assert follow.follow_marks(str(tmp_path), still, write=lambda *a: written.append(a)) \
        == {"projects": {}, "files": {}}
    assert written == []


# ---------------------------------------------------------------------------
# What changed under a regional project
# ---------------------------------------------------------------------------

def _grid():
    grid = Grid(36, 18, 6371.0)
    return grid


def test_a_regional_project_says_what_the_rebuild_changed_under_it(tmp_path):
    grid = _grid()
    old_elevation = np.full((18, 36), 200.0)
    old_land = np.ones((18, 36), bool)
    elevation = old_elevation.copy()
    land = old_land.copy()
    # Raise a hill and drown a cell inside the project at (5, 5), nothing at (-45, -150).
    row, col = 8, 18   # lat ~ 5, lon ~ 5
    elevation[row, col] += 900.0
    elevation[row, col + 1] = -50.0
    land[row, col + 1] = False
    (tmp_path / "regional_projects.json").write_text(json.dumps({"projects": [
        {"id": "near", "title": "Near", "center": {"lat": 5.0, "lon": 5.0}, "radius_km": 1500},
        {"id": "far", "title": "Far", "center": {"lat": -45.0, "lon": -150.0}, "radius_km": 600,
         "rebuild_changes": {"at": 5, "lines": ["An older note."]}}]}))
    before_sites = {"cities": {"t1": [5.0, 5.0], "t2": [6.0, 4.0], "t3": [4.0, 6.0], "t9": [-45.0, -150.0]}}
    after_sites = {"cities": {"t1": [6.0, 5.0], "t2": [6.0, 4.0], "t4": [5.0, 7.0], "t9": [-45.0, -150.0]}}
    pairs = {"cities": {"t1": "t1", "t2": "t2", "t9": "t9"}}
    tally = follow._Tally()
    tally.moved.append(("cities", "t1"))
    written = []
    notes = follow.regional_changes(
        str(tmp_path), grid, elevation, land, (old_elevation, old_land), pairs, before_sites, after_sites,
        {"near": tally}, old_name=lambda bucket, ident: f"Old {ident}", new_name=lambda bucket, ident: f"New {ident}",
        write=lambda name, data: (written.append(name), (tmp_path / name).write_text(json.dumps(data))), now=77)
    assert written == ["regional_projects.json"]
    projects = {row["id"]: row for row in json.loads((tmp_path / "regional_projects.json").read_text())["projects"]}
    lines = projects["near"]["rebuild_changes"]["lines"]
    assert projects["near"]["rebuild_changes"]["at"] == 77
    assert lines[0].startswith("The ground changed under ") and "raised up to 900 m" in lines[0] \
        and "lowered up to 250 m" in lines[0]
    assert lines[1].startswith("The coast moved: ") and "went under the sea" in lines[1]
    assert "Moved a little: Old t1; the pins and route points on it moved too." in lines
    assert "Not found after the rebuild: Old t3." in lines
    assert "New here: New t4. Refresh the parent features to add them." in lines
    # A project nothing happened to keeps its earlier note.
    assert projects["far"]["rebuild_changes"] == {"at": 5, "lines": ["An older note."]}
    assert [note["project"] for note in notes] == ["Near"]
    # Nothing changed anywhere: nothing written.
    written.clear()
    same = {"cities": {key: key for key in before_sites["cities"]}}
    assert follow.regional_changes(
        str(tmp_path), grid, old_elevation, old_land, (old_elevation, old_land), same, before_sites,
        before_sites, {}, old_name=lambda *a: "", new_name=lambda *a: "",
        write=lambda *a: written.append(a)) == []
    assert written == []


def test_the_rebuild_note_survives_a_save_until_the_author_dismisses_it(tmp_path, monkeypatch):
    from world import regional_projects
    from world.regional_projects import load_regional_projects, update_regional_projects
    monkeypatch.setattr(regional_projects, "build_lore_overlay", lambda directory: {"features": []})
    (tmp_path / "regional_projects.json").write_text(json.dumps({"projects": [
        {"id": "r1", "title": "R", "center": {"lat": 1, "lon": 2},
         "rebuild_changes": {"at": 9, "lines": ["The ground changed.", 7, ""]}},
        {"id": "r2", "title": "S", "center": {"lat": 3, "lon": 4}}]}))
    projects = load_regional_projects(str(tmp_path), decorate=False)["projects"]
    assert projects[0]["rebuild_changes"] == {"at": 9, "lines": ["The ground changed."]}
    assert "rebuild_changes" not in projects[1]
    update_regional_projects(str(tmp_path), {"action": "dismiss_rebuild_changes", "project_id": "r1"})
    saved = json.loads((tmp_path / "regional_projects.json").read_text())["projects"][0]
    assert "rebuild_changes" not in saved


# ---------------------------------------------------------------------------
# Prose links
# ---------------------------------------------------------------------------

def _index(*rows):
    index = {}
    for kind, ident, name in rows:
        keys = {name.casefold(), follow._slug(name).casefold()}
        if kind == "lands":
            keys |= {f"{follow._slug(name)} ({ident})".casefold()}
        for key in keys:
            index.setdefault(key, []).append((kind, ident, name))
    return index


BEFORE = _index(("cities", "t2", "Kurahara"), ("cities", "t7", "Kolg'Dumcrossing"), ("cities", "t1", "Stays"),
                ("lands", "phys_0119", "The Ash Waste of Ur"), ("lands", "phys_0240", "Deep Fen"),
                ("lands", "phys_0003", "Holt"), ("realms", "C1", "Vale"))
AFTER = _index(("cities", "t5", "Kazesato"), ("cities", "t1", "Stays"),
               ("lands", "phys_0119", "Elsewhere Wastes"), ("lands", "phys_0200", "Deep Fen"),
               ("lands", "phys_0003", "Holt"), ("realms", "C1", "Vale"))
PAIRS = {"cities": {"t5": "t2", "t1": "t1"}, "regions": {"phys_0200": "phys_0240", "phys_0003": "phys_0003"},
         "realms": {"C1": "C1"}}


def test_links_follow_a_renamed_or_renumbered_place_and_keep_their_shape():
    links = follow.Links(BEFORE, AFTER, PAIRS)
    found = []
    text = ("At [[Kurahara]] and [[Kurahara|the harbour]], past [[lands/Deep Fen (phys_0240)|the fen]] "
            "and [[Deep Fen (phys_0240)#Wildlife]]; [[KolgDumcrossing]] burned. ![[Kurahara]] "
            "[[Stays]] [[Holt (phys_0003)]] [[Vale]] [[Characters/Aki]]")
    out = links.rewrite(text, "The Long Road — One", found)
    assert out == ("At [[Kazesato]] and [[Kazesato|the harbour]], past [[lands/Deep Fen (phys_0200)|the fen]] "
                   "and [[Deep Fen (phys_0200)#Wildlife]]; [[KolgDumcrossing]] burned. ![[Kurahara]] "
                   "[[Stays]] [[Holt (phys_0003)]] [[Vale]] [[Characters/Aki]]")
    assert [row["fate"] for row in found] == ["follow", "follow", "follow", "follow", "gone"]
    assert found[-1]["place"] == ("cities", "t7", "Kolg'Dumcrossing")


def test_a_link_to_a_vanished_region_loses_the_number_another_region_now_holds():
    links = follow.Links(BEFORE, AFTER, PAIRS)
    found = []
    out = links.rewrite("[[lands/The Ash Waste of Ur (phys_0119)|the waste]]", "Notes", found)
    assert out == "[[The Ash Waste of Ur|the waste]]"
    assert found[0]["fate"] == "gone" and found[0]["place"][:2] == ("lands", "phys_0119")
    rows = follow.released_link_entries(found + found)
    assert rows == [{"section": "link", "bucket": "lands", "feature_id": "phys_0119",
                     "name": "The Ash Waste of Ur", "owner": "Notes", "released_by": "rebuild"}]


def test_a_title_that_is_also_an_author_page_is_left_alone():
    links = follow.Links(BEFORE, AFTER, PAIRS, vault=["Kurahara"])
    assert links.rewrite("[[Kurahara]]", "x", []) == "[[Kurahara]]"


def test_prose_in_chapters_codex_pages_and_notes_follows_its_place(tmp_path, monkeypatch):
    from world.manuscript.books import create_book, create_chapter
    from world.manuscript.storage import HISTORY_DIR
    world = str(tmp_path)
    create_book(world, "Road")
    create_chapter(world, "Road", "One", markdown="To [[Kurahara]] and [[Kolg'Dumcrossing]].\n")
    create_chapter(world, "Road", "Two", markdown="Nothing linked here.\n")
    (tmp_path / "codex" / "Notes").mkdir(parents=True)
    (tmp_path / "codex" / "Notes" / "Places.md").write_text("See [[Kurahara|the port]].\n")
    (tmp_path / "codex" / "_generated").mkdir()
    (tmp_path / "codex" / "_generated" / "Old.md").write_text("[[Kurahara]]\n")
    (tmp_path / "lore_overrides.json").write_text(json.dumps({
        "notes": {"trade": "Salt from [[Kurahara]]."}, "settlements": {"t5": {"history": "Plain."}}}))
    assert follow.has_links(world)
    monkeypatch.setattr(follow, "place_index", lambda directory: AFTER)
    result = follow.follow_links(world, BEFORE, PAIRS)
    book = tmp_path / "codex" / "novels" / "Road"
    assert (book / "One.md").read_text() == "To [[Kazesato]] and [[Kolg'Dumcrossing]].\n"
    history = list((book / HISTORY_DIR / "One").glob("*.md"))
    assert [path.read_text() for path in history] == ["To [[Kurahara]] and [[Kolg'Dumcrossing]].\n"]
    assert not (book / HISTORY_DIR / "Two").exists()
    assert (tmp_path / "codex" / "Notes" / "Places.md").read_text() == "See [[Kazesato|the port]].\n"
    assert (tmp_path / "codex" / "_generated" / "Old.md").read_text() == "[[Kurahara]]\n"
    overrides = json.loads((tmp_path / "lore_overrides.json").read_text())
    assert overrides["notes"]["trade"] == "Salt from [[Kazesato]]."
    assert len(result["followed"]) == 3
    assert [(row["owner"], row["place"][2]) for row in result["gone"]] == [("Road — One", "Kolg'Dumcrossing")]
    # A second pass finds nothing left to do.
    again = follow.follow_links(world, BEFORE, PAIRS)
    assert again["followed"] == [] and again["files"] == []


def test_a_world_without_links_is_not_indexed(tmp_path):
    (tmp_path / "lore_overrides.json").write_text(json.dumps({"notes": {"a": "No links."}}))
    assert not follow.has_links(str(tmp_path))


def test_plain_mentions_of_a_far_moved_or_vanished_place_go_to_the_rebuild_review(tmp_path):
    """F-7: a chapter's plain words cannot follow a place, so they are listed."""
    from world.manuscript.books import create_book, create_chapter
    world = str(tmp_path)
    before = {"cities": {"t1": [10.5, 20.5], "t2": [-5.5, 40.5], "t3": [30.5, -60.5], "t4": [0.5, 0.5]}}
    after = {"cities": {"t1": [15.5, 20.5], "t2": [-5.5, 40.5], "t4": [1.5, 0.5]}}
    pairs = {"cities": {"t1": "t1", "t2": "t2", "t4": "t4"}}
    anchors = follow.Anchors(pairs, before, after, cell_km=CELL_KM, radius_km=6371.0)
    names = {"t1": "Saltmere", "t2": "Eastmere", "t3": "The Varn", "t4": "Brindle"}
    places = follow.changed_places(anchors, lambda _bucket, ident: names[ident])
    # Saltmere moved five cells; The Varn is gone; Eastmere stayed and
    # Brindle moved one cell, as a sculpt moves any town near it.
    assert [(row["name"], row["fate"]) for row in places] == [("Saltmere", "moved"), ("The Varn", "gone")]
    assert 500 < places[0]["km"] < 600
    create_book(world, "Road")
    create_chapter(world, "Road", "One", markdown=(
        "The boats reached Saltmere at dusk. Saltmere slept.\n"
        "They forded the Varn, and [[Saltmere]] was behind them.\n"
        "Brindle and Eastmere are fine. `Saltmere` in code is not prose.\n"))
    create_chapter(world, "Road", "Two", markdown="Only [[The Varn]] here, linked.\n")
    rows = follow.plain_mentions(world, places)
    assert [(row["name"], row["chapter"], row["count"]) for row in rows] == [
        ("Saltmere", "One", 2), ("The Varn", "One", 1)]
    assert rows[0]["owner"] == "Road — One" and rows[0]["book"] == "Road"
    assert rows[0]["excerpt"] == "The boats reached Saltmere at dusk."
    assert rows[1]["fate"] == "gone" and "forded the Varn" in rows[1]["excerpt"]
    follow.write_mentions(world, rows)
    assert follow.read_mentions(world) == rows
    # The next rebuild's review replaces this one's; with nothing to check, it is gone.
    follow.write_mentions(world, [])
    assert follow.read_mentions(world) == [] and not (tmp_path / follow.MENTIONS_FILE).exists()


def test_no_manuscript_books_means_no_chapter_enumeration(tmp_path, monkeypatch):
    """A world without a novel does not scan the manuscript index for links."""
    from world import manuscript

    def unexpected(*_args, **_kwargs):
        raise AssertionError("list_manuscript must not run for an empty novels folder")

    monkeypatch.setattr(manuscript, "list_manuscript", unexpected)
    assert follow._chapters(str(tmp_path)) == []
    (tmp_path / "codex" / "novels").mkdir(parents=True)
    assert follow._chapters(str(tmp_path)) == []


def test_history_pins_and_dated_map_changes_follow_their_place(tmp_path):
    """Removing a town shifted the numbers after it: a pin and a dated rename
    written for one town then held for, and renamed, another."""
    change = {"action": "rename", "target_id": "s1", "name": "Old Zhar", "realm_id": ""}
    (tmp_path / "historical_map.json").write_text(json.dumps({
        "eras": [{"id": "e", "events": [
            {"id": "a", "title": "The siege", "state_changes": [change, {**change, "target_id": "s2", "name": "New Ryu"}]},
            {"id": "b", "title": "The partition", "state_changes": [
                {"action": "owner", "target_id": "", "realm_id": "realm_3"},
                {"action": "close", "target_id": "road:7", "realm_id": ""}]}]}],
        "branches": [{"id": "x", "eras": [{"id": "e", "events": [
            {"id": "c", "title": "Elsewhere", "state_changes": [{**change, "target_id": "s2"}]}]}]}]}))
    (tmp_path / "history_pins.json").write_text(json.dumps({"schema_version": 1, "dismissed": ["gone"], "pins": [
        {"id": "p1", "kind": "settlement_endures", "settlement": "s1"},
        {"id": "p2", "kind": "settlement_endures", "settlement": "s2"},
        {"id": "p3", "kind": "never_annexed_by", "realm": "realm_1", "other": "realm_3"}]}))
    places = {"C1": [0, 0], "C2": [5, 5], "C3": [9, 9], "s1": [1, 1], "s2": [2, 2]}
    before = {"names": {"cities": {"s1": "Zhar'Azoth", "s2": "Ryugund"}, "realms": {}}, "sites": {"cities": places}}
    report = nc.carry_author_data(str(tmp_path), {"cities": {"C1": "C1", "C2": "C3", "s1": "s2"},
                                                  "realms": {"C1": "C1", "C2": "C3"}}, before)
    chronicle = json.loads((tmp_path / "historical_map.json").read_text())
    siege, partition = chronicle["eras"][0]["events"]
    assert [(row["target_id"], row["name"]) for row in siege["state_changes"]] == [("s1", "New Ryu")]
    assert [(row["target_id"], row["realm_id"]) for row in partition["state_changes"]] == [("", "realm_2"), ("road:7", "")]
    assert chronicle["branches"][0]["eras"][0]["events"][0]["state_changes"][0]["target_id"] == "s1"
    pins = json.loads((tmp_path / "history_pins.json").read_text())
    assert [(pin["id"], pin.get("settlement"), pin.get("other")) for pin in pins["pins"]] == [
        ("p2", "s1", None), ("p3", None, "realm_2")]
    assert pins["dismissed"] == ["gone"]
    assert [(row["section"], row["feature_id"], row.get("owner")) for row in report["released_entries"]] == [
        ("history_pin", "s1", None), ("chronicle", "s1", "The siege")]
