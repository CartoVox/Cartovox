"""Divisions within divisions: provinces cut into counties, counties into baronies, as deep as an author asks."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import divisions, provinces

H, W = 90, 180        # two-degree cells


def lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


def place(row, col, score=0.5):
    return {"row": row, "col": col, "lat": lat(row), "lon": lon(col), "suitability": score}


def world():
    """Two realms: a large one with a ridge through it, and one that runs
    across the sheet's seam (the date line)."""
    realm = np.full((H, W), -1, np.int16)
    realm[20:70, 30:110] = 0
    realm[25:60, 165:180] = 1
    realm[25:60, 0:20] = 1
    elevation = np.where(realm >= 0, 300.0, -3000.0).astype(np.float32)
    elevation[20:70, 69:71] = 3200.0
    towns = [place(r, c, 0.2 + 0.05 * i) for i, (r, c) in enumerate(
        [(25, 40), (35, 45), (45, 38), (60, 50), (28, 80), (40, 95), (55, 85), (65, 100), (50, 60),
         (30, 170), (50, 175), (35, 5), (55, 12), (42, 15)])]
    summary = {
        "cradles": [place(45, 55)],
        "secondary_centres": [place(40, 2)],
        "towns": towns,
        "names": {"cities": {"C1": "Aldhaven", "s1": "Seamark", **{f"t{i}": f"Town{i}" for i in range(1, 15)}},
                  "languages": {"C1": "aeloria", "C2": "qadir"}},
    }
    lore = {"realms": [
        {"id": "realm_a", "name": "Westmark", "capital": "Aldhaven",
         "provenance": {"realm_owner_id": 0, "seat": {"lat": lat(45), "lon": lon(55)}}},
        {"id": "realm_b", "name": "Seaward", "capital": "Seamark",
         "provenance": {"realm_owner_id": 1, "seat": {"lat": lat(40), "lon": lon(2)}}},
    ]}
    return realm, elevation, summary, lore


def divided(depth=4, size="balanced"):
    realm, elevation, summary, lore = world()
    geometry, raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7,
                                        size="more")
    deeper, rasters = divisions.divide(raster, geometry["provinces"], elevation, None, summary,
                                       radius_km=6100.0, seed=7, depth=depth, size=size)
    return geometry, raster, deeper, rasters


def test_every_level_nests_exactly_in_the_one_above():
    geometry, raster, deeper, rasters = divided()
    assert len(geometry["provinces"]) >= 4
    assert [entry["level"] for entry in deeper["levels"]] == [2, 3, 4]
    parents, parent_raster = geometry["provinces"], raster.astype(np.int32)
    places = {row["id"]: row for row in provinces.settlements(world()[2])}
    for entry in deeper["levels"]:
        level, rows = entry["level"], entry["divisions"]
        child = rasters[f"level{level}"].astype(np.int32)
        assert rows, f"level {level} divided nothing"
        index_of = {row["id"]: index for index, row in enumerate(parents)}
        # Nothing outside the level above; every child inside its own parent.
        assert (child[parent_raster < 0] == -1).all()
        for index, row in enumerate(rows):
            cells = child == index
            assert cells.any()
            assert (parent_raster[cells] == index_of[row["parent_id"]]).all()
            assert row["level"] == level and row["id"].startswith(f"d{level}_")
            # The seat stands in its own division.
            seat = row["seat_cell"] if row.get("manor") else places[row["seat_id"]]
            assert child[seat["row"], seat["col"]] == index
        # A divided parent is its children's union, no cell left out; an
        # undivided one has no children at all.
        for index, parent in enumerate(parents):
            inside = child[parent_raster == index]
            kids = {i for i, row in enumerate(rows) if row["parent_id"] == parent["id"]}
            if kids:
                assert len(kids) >= 2 and (inside >= 0).all() and set(np.unique(inside)) == kids
                assert abs(sum(rows[i]["share_pct"] for i in kids) - 100.0) < 0.5
            else:
                assert (inside == -1).all()
        # The parent's own seat seats one of its parts.
        for parent in parents:
            kids = [row for row in rows if row["parent_id"] == parent["id"]]
            if kids:
                assert any(row["seat_id"] == parent["seat_id"] for row in kids)
        ids = [row["id"] for row in rows]
        assert len(ids) == len(set(ids))
        parents, parent_raster = rows, child
    again = divided()
    assert json.dumps(again[2]) == json.dumps(deeper)
    assert all(np.array_equal(again[3][key], rasters[key]) for key in rasters)


def test_a_realm_across_the_seam_is_divided_whole():
    geometry, raster, deeper, rasters = divided(depth=2)
    seaward = [index for index, row in enumerate(geometry["provinces"]) if row["realm_id"] == "realm_b"]
    assert seaward
    rows = deeper["levels"][0]["divisions"]
    child = rasters["level2"]
    for index in seaward:
        kids = [i for i, row in enumerate(rows) if row["parent_id"] == geometry["provinces"][index]["id"]]
        if kids:
            assert (child[raster == index] >= 0).all()
    # Some division of the seam realm holds ground on both sides of the date line.
    spans = [((child == i)[:, :20].any() and (child == i)[:, 160:].any())
             for i, row in enumerate(rows) if row["realm_id"] == "realm_b"]
    assert any(spans)


def test_the_depth_is_bounded_and_one_level_is_the_provinces_alone():
    assert divisions.clean_depth(9) == 4 and divisions.clean_depth("x") == 1 and divisions.clean_depth(0) == 1
    assert divisions.depth_of({"depth": 3}) == 3 and divisions.depth_of({}) == 1 and divisions.depth_of(None) == 1
    _geometry, _raster, deeper, rasters = divided(depth=2)
    assert [entry["level"] for entry in deeper["levels"]] == [2] and list(rasters) == ["level2"]
    fewer = divided(depth=2, size="fewer")[2]["levels"][0]["divisions"]
    more = divided(depth=2, size="more")[2]["levels"][0]["divisions"]
    assert len(fewer) < len(more)


def test_each_realm_names_its_levels_one_rank_down_its_own_ladder():
    assert divisions.level_terms("Duchy of {}", "aeloria", {}) == {
        2: "County of {}", 3: "Barony of {}", 4: "Domain of {}"}
    assert divisions.level_terms("County of {}", "default", {}) == {
        2: "Barony of {}", 3: "Domain of {}", 4: "Manor of {}"}
    assert divisions.level_terms("Barony of {}", "khorash", {})[2] == "Delving of {}"
    assert divisions.level_terms("Wilayat of {}", "qadir", {})[2] == "Sanjak of {}"
    tongue = {"tongue": {"flavours": {"greek": 2, "norse": 1}}}
    assert divisions.level_terms("Theme of {}", "tongue_x", {"tongue_x": tongue})[2] == "Tourma of {}"
    # Past the smallest rank the smallest word repeats rather than failing.
    assert divisions.level_terms("Vill of {}", "old_english", {})[4] == "Hide of {}"
    assert divisions.term_word("County of {}") == "County" and divisions.term_word("{} Shire") == "Shire"
    assert divisions.plural("Barony") == "Baronies" and divisions.plural("Domain") == "Domains"
    assert divisions.plural("Kin-lands") == "Kin-lands" and divisions.plural("Lands") == "Lands"
    assert divisions.plural("Pagus") == "Paguses" and divisions.plural("March") == "Marches"
    _geometry, _raster, deeper, _rasters = divided()
    westmark = [row for row in deeper["levels"][0]["divisions"] if row["realm_id"] == "realm_a"]
    assert {row["term"] for row in westmark} <= set(divisions.level_terms(
        next(row for row in _geometry["provinces"] if row["realm_id"] == "realm_a")["term"], "aeloria", {}).values())


def test_names_follow_the_seat_and_an_author_keeps_theirs():
    geometry, _raster, deeper, _rasters = divided(depth=3)
    rows = divisions.rows_of(deeper)
    town = next(row for row in rows if not row.get("manor") and row["level"] == 2)
    manor = next(row for row in rows if row.get("manor"))
    lore = {"realms": world()[3]["realms"], "provinces": geometry["provinces"]}
    named = {row["id"]: row for row in divisions.apply(
        rows, {"edits": {town["id"]: {"name": "The Low Weald", "description": "Sheep and flint."}}},
        {"cities": {town["seat_id"]: "Renamed"}}, lore)}
    assert named[town["id"]]["name"] == "The Low Weald" and named[town["id"]]["authored"] is True
    assert named[town["id"]]["generated_name"] == provinces.name_for(town["term"], "Renamed")
    assert named[manor["id"]]["seat"] == manor["seat"] and named[manor["id"]]["name"] == provinces.name_for(
        manor["term"], manor["seat"])
    child = next(row for row in rows if row["parent_id"] == town["id"])
    assert named[child["id"]]["parent_name"] == "The Low Weald"
    # A rename of the seat town is carried to every level it seats, and the
    # ids (level and seat) do not move.
    renamed = {row["id"]: row for row in divisions.apply(rows, {}, {"cities": {town["seat_id"]: "Renamed"}}, lore)}
    assert all(renamed[row["id"]]["seat"] == "Renamed" for row in rows if row["seat_id"] == town["seat_id"])


def _saved_world(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world_dir = build_professionalization_world(tmp_path)
    summary_path = world_dir / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    grid = 24, 48

    def town(row, col, score):
        return {"row": row, "col": col, "lat": 90.0 - (row + 0.5) * 180.0 / grid[0],
                "lon": -180.0 + (col + 0.5) * 360.0 / grid[1], "suitability": score, "kind": "market town"}

    summary["towns"] = [town(7, 6, 0.6), town(17, 6, 0.5), town(7, 16, 0.9), town(17, 16, 0.4), town(12, 14, 0.3)]
    summary["names"]["cities"].update({"t1": "Northwick", "t2": "Southwick", "t3": "Highcross", "t4": "Lowcross",
                                       "t5": "Midden"})
    summary_path.write_text(json.dumps(summary))
    return world_dir


def test_a_saved_world_is_divided_deeper_only_when_asked_and_every_reader_agrees(tmp_path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    from world.lore_map import build_lore_overlay
    from world.lore_override import reapply_to_world, save_lore_overrides
    from world.regional_projects import update_regional_projects

    world_dir = _saved_world(tmp_path)
    save_lore_overrides(str(world_dir), {"provinces": {"depth": 1}})
    reapply_to_world(str(world_dir))
    assert not (world_dir / divisions.FILE).exists() and divisions.current(str(world_dir)) is None
    ids = {row["id"] for row in build_lore_overlay(str(world_dir))["categories"]}
    assert "realm_borders" in ids and not any(key.startswith("divisions_") for key in ids)

    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 2, "edits": {}}})
    reapply_to_world(str(world_dir))
    assert (world_dir / divisions.FILE).is_file() and (world_dir / divisions.RASTER).is_file()
    rows = divisions.named_rows(str(world_dir))
    assert rows and {row["level"] for row in rows} == {2}
    county = rows[0]
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert "divisions" not in lore                     # written beside the world, not into its lore

    # A name given to a county is kept through a re-divide, and every reader says it.
    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 2, "edits": {
        county["id"]: {"name": "The Salt County", "description": "Brine pans."}}}})
    reapply_to_world(str(world_dir))
    (world_dir / divisions.FILE).unlink()               # as a rebuild leaves it: divided again on read
    named = {row["id"]: row for row in divisions.named_rows(str(world_dir))}
    assert named[county["id"]]["name"] == "The Salt County" and named[county["id"]]["authored"]
    dossier = build_gazetteer_entry(str(world_dir), f"divisions:{county['id']}")
    assert dossier["name"] == "The Salt County" and dossier["child_map"]["region_id"] == f"division:{county['id']}"
    assert any(row["id"] == f"divisions:{county['parent_id']}" for row in dossier["related"])
    parent = build_gazetteer_entry(str(world_dir), f"divisions:{county['parent_id']}")
    assert any(row["id"] == f"divisions:{county['id']}" for row in parent["related"])
    assert any(entry["id"] == f"divisions:{county['id']}" for entry in build_gazetteer_index(str(world_dir))["entries"])
    overlay = build_lore_overlay(str(world_dir))
    level = next(row for row in overlay["categories"] if row["id"] == "divisions_2")
    assert level["count"] == len(named)
    assert any(row["category"] == "divisions_2" for row in overlay["routes"])
    label = next(row for row in overlay["features"] if row["id"] == county["id"])
    assert label["name"] == "The Salt County" and label["region_id"] == f"division:{county['id']}"
    assert any(row["category"] == "realm_borders" for row in overlay["features"])

    # A child map of the county: framed on it, its outline drawn in, and
    # opened again rather than made twice.
    first = update_regional_projects(str(world_dir), {"action": "open_region", "region_id": f"division:{county['id']}"})
    project = next(row for row in first["projects"] if row["id"] == first["active_id"])
    assert project["title"] == "The Salt County" and project["region_id"] == f"division:{county['id']}"
    assert project["region_outline"]["rings"]
    south, north, west, east = project["bounds"]
    if project["radius_km"] < 5000:
        for ring in project["region_outline"]["rings"]:
            for x, y in ring:
                assert south - 0.01 <= y <= north + 0.01 and west - 0.01 <= x <= east + 0.01
    else:
        # A county larger than the lens maximum is framed at its centre; the
        # outline honestly runs past the capped frame, or past the margin
        # round it, instead of shrinking.
        lats = [y for ring in project["region_outline"]["rings"] for _x, y in ring]
        assert (max(lats) - min(lats)) * 1.12 > north - south
        assert south <= (max(lats) + min(lats)) / 2 <= north
    again = update_regional_projects(str(world_dir), {"action": "open_region", "region_id": f"division:{county['id']}"})
    assert len(again["projects"]) == len(first["projects"]) and again["active_id"] == project["id"]
    realm_map = update_regional_projects(str(world_dir), {"action": "open_region", "region_id": "realm:realm_0"})
    assert len(realm_map["projects"]) == len(first["projects"]) + 1
    with pytest.raises(KeyError):
        update_regional_projects(str(world_dir), {"action": "open_region", "region_id": "division:d2_nowhere"})

    # Back to the provinces alone: the deeper files go.
    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 1, "edits": {}}})
    reapply_to_world(str(world_dir))
    assert not (world_dir / divisions.FILE).exists() and divisions.named_rows(str(world_dir)) == []


def test_the_editor_keeps_a_deliberately_shallow_depth():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "province-editor.js"
    script = f"""const p=require({json.dumps(str(module))});
const deep=p.nextOverrides({{size:'balanced',edits:{{}}}},[{{id:'d2_t1',name:'Low Weald',generated:'County of Brack',description:''}}],'balanced',3);
const flat=p.nextOverrides({{size:'balanced',depth:3,edits:{{}}}},[],'balanced',1);
const kept=p.nextOverrides({{size:'more',depth:4,edits:{{}}}},[],'more');
const cleared=p.withoutProvinces({{size:'more',depth:2,edits:{{d2_t1:{{name:'x'}}}}}},['d2_t1']);
process.stdout.write(JSON.stringify([deep,flat,kept,cleared,p.termWord('{{}} Shire')]));"""
    deep, flat, kept, cleared, word = json.loads(
        subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert deep == {"size": "balanced", "depth": 3, "edits": {"d2_t1": {"name": "Low Weald"}}}
    assert flat == {"size": "balanced", "depth": 1, "edits": {}}
    assert kept == {"size": "more", "depth": 4, "edits": {}}
    assert cleared == {"size": "more", "depth": 2, "edits": {}}
    assert word == "Shire"


# --- per-realm depth, vault pages, names on crowded levels (Delta V3 follow-ups) ---

def _divide(depth, realm_depths=None):
    realm, elevation, summary, lore = world()
    geometry, raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7,
                                        size="more")
    return divisions.divide(raster, geometry["provinces"], elevation, None, summary, radius_km=6100.0,
                            seed=7, depth=depth, realm_depths=realm_depths)


def test_a_realm_can_be_divided_deeper_or_shallower_than_the_world():
    assert divisions.realm_depths_of({"depth": 2, "realm_depths": {"a": 4, "b": 2, "c": "x"}}) == {"a": 4, "c": 1}
    assert divisions.deepest({"depth": 1, "realm_depths": {"a": 3}}) == 3
    whole, whole_rasters = _divide(3)
    # Nothing asked of any realm: the very same division as before.
    same, same_rasters = _divide(3, {})
    assert json.dumps(same) == json.dumps(whole) and "realm_depths" not in whole
    assert all(np.array_equal(same_rasters[key], whole_rasters[key]) for key in whole_rasters)

    def by_realm(geometry):
        out = {}
        for row in divisions.rows_of(geometry):
            out.setdefault(row["realm_id"], set()).add(row["level"])
        return out

    # Only Westmark goes deeper than its provinces; Seaward keeps its provinces alone.
    deep, _rasters = _divide(1, {"realm_a": 3})
    assert by_realm(deep) == {"realm_a": {2, 3}}
    assert deep["depth"] == 3 and deep["world_depth"] == 1 and deep["realm_depths"] == {"realm_a": 3}
    # Westmark's divisions are the ones a whole-world division gives it.
    ours = [row for row in divisions.rows_of(deep)]
    theirs = [row for row in divisions.rows_of(whole) if row["realm_id"] == "realm_a"]
    assert ours == theirs
    # And a realm held back while the rest go deeper.
    shallow, _rasters = _divide(3, {"realm_b": 1})
    assert by_realm(shallow) == {"realm_a": {2, 3}}


def test_a_realms_own_depth_divides_the_saved_world_again(tmp_path):
    from world.lore_override import reapply_to_world, save_lore_overrides
    world_dir = _saved_world(tmp_path)
    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 1, "edits": {},
                                                       "realm_depths": {"realm_0": 2}}})
    reapply_to_world(str(world_dir))
    rows = divisions.named_rows(str(world_dir))
    assert rows and {row["realm_id"] for row in rows} == {"realm_0"} and {row["level"] for row in rows} == {2}
    saved = json.loads((world_dir / divisions.FILE).read_text())
    assert saved["world_depth"] == 1 and saved["realm_depths"] == {"realm_0": 2}
    # Given back to the world's depth, the deeper files go.
    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 1, "edits": {}}})
    reapply_to_world(str(world_dir))
    assert not (world_dir / divisions.FILE).exists()


def test_custom_political_titles_follow_names_through_maps_dossiers_and_exports(tmp_path):
    from world.lore_override import reapply_to_world, save_lore_overrides
    from world.lore_map import build_lore_overlay
    from world.gazetteer import build_gazetteer_entry
    world_dir = _saved_world(tmp_path)
    settings = {"size": "balanced", "realm_depths": {"realm_0": 2},
                "realm_level_names": {"realm_0": {"0": "Country", "1": "State", "2": "County"}},
                "edits": {"province_C1": {"name": "Harbour State"}}}
    save_lore_overrides(str(world_dir), {"provinces": settings})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert all(row["term"] == "State of {}" for row in lore["provinces"])
    assert lore["provinces"][0]["name"] == "Harbour State"
    rows = divisions.named_rows(str(world_dir))
    assert rows and all(row["term"] == "County of {}" for row in rows)
    assert any(row["parent_name"] == "Harbour State" for row in rows)
    overlay = build_lore_overlay(str(world_dir))
    assert next(row for row in overlay["categories"] if row["id"] == "provinces")["label"] == "Level 1: states"
    assert any(row.get("kind") == "state" for row in overlay["features"])
    dossier = build_gazetteer_entry(str(world_dir), "realms:C1")
    assert next(row for row in dossier["sections"] if row["id"] == "provinces")["title"] == "States"
    assert "## States" in next((world_dir / "codex" / "_generated" / "realms").glob("Westreach*.md")).read_text()
    # Removing custom vocabulary restores the original culture, keeping canon.
    del settings["realm_level_names"]
    save_lore_overrides(str(world_dir), {"provinces": settings})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert lore["provinces"][0]["name"] == "Harbour State"
    assert all(row["term"] == row["generated_term"] for row in lore["provinces"])


def test_custom_titles_can_mix_realms_and_world_defaults_without_repartitioning():
    geometry, _raster, deeper, _rasters = divided(depth=2)
    lore = {"realms": world()[3]["realms"], "provinces": json.loads(json.dumps(geometry["provinces"]))}
    settings = {"level_names": {"1": "Region", "2": "District"},
                "realm_level_names": {"realm_a": {"1": " State {} ", "2": "County"}}}
    provinces.apply(lore, settings, world()[2]["names"])
    assert {row["term"] for row in lore["provinces"] if row["realm_id"] == "realm_a"} == {"State of {}"}
    assert {row["term"] for row in lore["provinces"] if row["realm_id"] == "realm_b"} == {"Region of {}"}
    rows = divisions.apply(divisions.rows_of(deeper), settings, world()[2]["names"], lore)
    assert {row["term"] for row in rows if row["realm_id"] == "realm_a"} == {"County of {}"}
    assert {row["term"] for row in rows if row["realm_id"] == "realm_b"} == {"District of {}"}
    assert all(row["term"] != "State of {}" for row in geometry["provinces"])
    assert all(row["term"] != "District of {}" for row in divisions.rows_of(deeper))


def test_a_crowded_level_names_its_largest_divisions(tmp_path, monkeypatch):
    from world.lore_map import build_lore_overlay
    from world.lore_override import reapply_to_world, save_lore_overrides
    world_dir = _saved_world(tmp_path)
    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 2, "edits": {}}})
    reapply_to_world(str(world_dir))
    rows = divisions.named_rows(str(world_dir))
    assert len(rows) >= 3
    monkeypatch.setattr(divisions, "LABEL_CAP", 2)
    overlay = build_lore_overlay(str(world_dir))
    named = [row for row in overlay["features"] if row["category"] == "divisions_2"]
    largest = sorted(rows, key=lambda row: (-row["area_km2"], row["id"]))[:2]
    assert sorted(row["id"] for row in named) == sorted(row["id"] for row in largest)
    level = next(row for row in overlay["categories"] if row["id"] == "divisions_2")
    assert level["named"] == 2 and level["count"] == len(rows) and "(the 2 largest named)" in level["label"]
    # Every border is still drawn.
    assert any(row["category"] == "divisions_2" for row in overlay["routes"])


def test_the_vault_has_a_page_for_every_division_only_when_divided_deeper(tmp_path):
    from world.lore_override import reapply_to_world, save_lore_overrides
    world_dir = _saved_world(tmp_path)
    save_lore_overrides(str(world_dir), {"provinces": {"depth": 1}})
    reapply_to_world(str(world_dir))
    generated = world_dir / "codex" / "_generated"
    assert generated.is_dir()
    assert not (generated / "divisions").exists() and not (generated / "Divisions.md").exists()

    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 2, "edits": {}}})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    rows = divisions.named_rows(str(world_dir))
    county = rows[0]
    pages = {path.stem: path.read_text() for path in (generated / "divisions").glob("*.md")}
    assert len(pages) == len(lore["provinces"]) + len(rows)
    page = pages[county["name"]]
    parent = next(row for row in lore["provinces"] if row["id"] == county["parent_id"])
    assert f'division_id: "{county["id"]}"' in page and "level: 2" in page
    assert f"# {county['name']}" in page and f"[[{parent['name']}]]" in page
    assert f"{county['area_km2']:,} km²" in page
    province_page = pages[parent["name"]]
    assert "## Divided into" in province_page and f"[[{county['name']}]]" in province_page
    index = (generated / "Divisions.md").read_text()
    assert f"- [[{parent['name']}]]" in index and f"  - [[{county['name']}]]" in index


def test_a_towns_page_and_dossier_name_the_divisions_it_sits_in(tmp_path):
    """Divided deeper, a capital's vault page links its province and county
    and its dossier says both; the Overview reaches the Divisions index.
    Divided only into provinces, neither says a word more than before."""
    from world.division_pages import chains_of, vault_divisions
    from world.gazetteer import build_gazetteer_entry
    from world.lore_override import reapply_to_world, save_lore_overrides
    world_dir = _saved_world(tmp_path)
    save_lore_overrides(str(world_dir), {"provinces": {"depth": 1}})
    reapply_to_world(str(world_dir))
    generated = world_dir / "codex" / "_generated"
    lore = json.loads((world_dir / "world_lore.json").read_text())
    stats = json.loads((world_dir / "world_summary.json").read_text())
    assert vault_divisions(str(world_dir), lore, stats) == {}
    assert "[[Divisions]]" not in (generated / "Overview.md").read_text()
    capital = generated / "cities" / f"{stats['names']['cities']['C1']}.md"
    before = capital.read_text()
    assert "**Province**: " in before and "**County**" not in before
    facts = [row["label"] for section in build_gazetteer_entry(str(world_dir), "cities:C1")["sections"]
             for row in section["facts"]]
    assert "Province" in facts and "County" not in facts

    save_lore_overrides(str(world_dir), {"provinces": {"size": "balanced", "depth": 2, "edits": {}}})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    rows = divisions.named_rows(str(world_dir))
    county = next(row for row in rows if "C1" in row["settlements"])
    province = next(row for row in lore["provinces"] if "C1" in row["settlements"])
    assert county["parent_id"] == province["id"]
    # One source for both readers: the province first, the county below it.
    chain = chains_of([{**row, "level": 1} for row in lore["provinces"]] + rows)["C1"]
    assert [row["id"] for row in chain] == [province["id"], county["id"]]
    divided = vault_divisions(str(world_dir), lore, stats)
    # The realm's own words: its provinces are marches, their parts counties.
    assert divided["deeper"] == len(rows) and [link["word"] for link in divided["chains"]["C1"]] == ["March", "County"]

    page = capital.read_text()
    assert f"**Province**: [[{province['name']}]] (its seat)" in page
    assert f"**County**: [[{county['name']}]] (its seat)" in page
    assert (generated / "divisions" / f"{county['name']}.md").is_file()
    assert (generated / "divisions" / f"{province['name']}.md").is_file()
    # The rest of the page is as it was: only the division lines changed.
    unchanged = [line for line in before.splitlines() if not line.startswith("**Province**")]
    assert [line for line in page.splitlines() if not line.startswith(("**Province**", "**County**"))] == unchanged
    dossier = build_gazetteer_entry(str(world_dir), "cities:C1")
    facts = {row["label"]: row["value"] for section in dossier["sections"] for row in section["facts"]}
    assert facts["Province"] == f"{province['name']}, its seat" and facts["County"] == f"{county['name']}, its seat"
    overview = (generated / "Overview.md").read_text()
    assert f"- **[[Divisions]]**: every realm's provinces and the {len(rows)} divisions below them" in overview


def test_the_editor_keeps_a_realms_own_depth_only_when_it_differs():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "province-editor.js"
    script = f"""const p=require({json.dumps(str(module))});
const own=p.nextOverrides({{size:'balanced',edits:{{}}}},[],'balanced',1,{{realm_0:3}});
const same=p.nextOverrides(own,[],'balanced',3,{{realm_1:3}});
const back=p.nextOverrides(own,[],'balanced',1,{{realm_0:null}});
const kept=p.withoutProvinces(own,[]);
process.stdout.write(JSON.stringify([own,same,back,kept]));"""
    own, same, back, kept = json.loads(
        subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert own == {"size": "balanced", "depth": 1, "realm_depths": {"realm_0": 3}, "edits": {}}
    # At the world's own depth a realm has nothing of its own to keep.
    assert same == {"size": "balanced", "depth": 3, "edits": {}}
    assert back == {"size": "balanced", "depth": 1, "edits": {}}
    assert kept == own


def test_a_manor_that_still_seats_its_division_keeps_its_name():
    realm, elevation, summary, lore = world()
    geometry, raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7,
                                        size="more")

    def divide(saved=None):
        return divisions.divide(raster, geometry["provinces"], elevation, None, summary,
                                radius_km=6100.0, seed=7, depth=4, saved=saved)[0]

    whole = divide()
    # Divided again over its own saved divisions: the same, byte for byte.
    assert json.dumps(divide(whole)) == json.dumps(whole)
    manors = [row for row in divisions.rows_of(whole) if row.get("manor")]
    assert len(manors) >= 3
    near, far, other = manors[0], manors[1], manors[2]
    # The near manor is new (an edit seated it) and draws first the name the
    # far one was given: the far manor keeps it and the new one draws another
    # (local-rebuilds-4: a far manor Wicefjordr became Knarreford).
    saved = json.loads(json.dumps(whole))
    for row in divisions.rows_of(saved):
        if row["id"] == near["id"]:
            row["id"], row["seat"] = "d2_gone", "Elsewhere"
        elif row["id"] == far["id"]:
            row["seat"] = near["seat"]
        elif row["id"] == other["id"]:
            row["seat"] = "Town3"            # a town bears it now, so it is drawn again
    again = {row["id"]: row for row in divisions.rows_of(divide(saved))}
    assert again[far["id"]]["seat"] == near["seat"]
    assert again[near["id"]]["seat"] not in (near["seat"], "Elsewhere")
    assert again[other["id"]]["seat"] != "Town3"
    # Every other division is as it was, and no two manors share a name.
    moved = {near["seat_id"], far["seat_id"], other["seat_id"]}
    assert all(again[row["id"]] == row for row in divisions.rows_of(whole)
               if row["seat_id"] not in moved)
    assert len({again[row["id"]]["seat"] for row in manors}) == len(
        {row["seat_id"] for row in manors})


def test_saved_seats_follow_a_renumbered_town_and_leave_out_one_not_found():
    geometry = {"levels": [{"level": 2, "divisions": [
        {"id": "d2_t8", "parent_id": "province_t8", "seat_id": "t8"},
        {"id": "d2_x50_109", "parent_id": "province_t8", "seat_id": "x50_109", "manor": True},
        {"id": "d2_t3", "parent_id": "province_t8", "seat_id": "t3"}]},
        {"level": 3, "divisions": [
            {"id": "d3_t8", "parent_id": "d2_t8", "seat_id": "t8"},
            {"id": "d3_x51_100", "parent_id": "d2_x50_109", "seat_id": "x51_100"}]}]}
    renamed = {"t8": "t14", "t1": "t1"}
    assert divisions.saved_seats(geometry, renamed) == {
        "province_t14": ["t14", "x50_109"], "d2_t14": ["t14"], "d2_x50_109": ["x51_100"]}
    assert divisions.saved_seats(geometry)["province_t8"] == ["t8", "x50_109", "t3"]
    assert provinces.saved_seats({"provinces": [
        {"realm_key": "C1", "seat_id": "C1"}, {"realm_key": "C1", "seat_id": "t8"},
        {"realm_key": "C1", "seat_id": "t3"}]}, {"C1": "C1", "t8": "t14"}) == {"C1": ["C1", "t14"]}


def test_a_provinces_counties_follow_its_seat_when_a_rebuild_moves_it():
    """A local rebuild moves a province's seat a cell and renumbers it (t8
    becomes t14). Followed through the rebuild's pairs, the province keeps
    its seat and every division keeps its seat while it stands on its
    parent's ground; divided afresh, divisions far from the move were
    seated again too."""
    import copy

    def divide(summary, renamed=None, before=None):
        realm, elevation, _summary, lore = world()
        seats = provinces.saved_seats(before[0], renamed) if before else None
        geometry, raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0,
                                            seed=7, size="more", seats_of=seats)
        deeper, rasters = divisions.divide(
            raster, geometry["provinces"], elevation, None, summary, radius_km=6100.0, seed=7,
            depth=3, saved=before[2] if before else None,
            seats_of=divisions.saved_seats(before[2], renamed) if before else None)
        return geometry, raster, deeper, rasters

    _realm, _elevation, summary, _lore = world()
    before = divide(summary)
    moved = copy.deepcopy(summary)
    town = moved["towns"].pop(7)                    # t8, a province's seat
    town.update(row=town["row"] + 1, col=town["col"] + 1, lat=lat(town["row"] + 1), lon=lon(town["col"] + 1))
    moved["towns"].append(town)
    old_ids = [f"t{i}" for i in range(1, 15) if i != 8] + ["t8"]
    renamed = {"C1": "C1", "s1": "s1", **{old: f"t{new}" for new, old in enumerate(old_ids, 1)}}
    moved["names"] = {**moved["names"], "cities": {
        "C1": "Aldhaven", "s1": "Seamark",
        **{renamed[old]: summary["names"]["cities"][old] for old in old_ids}}}
    assert "province_t8" in {row["id"] for row in before[0]["provinces"]}
    followed = divide(moved, renamed, before)
    afresh = divide(moved)
    assert "province_t14" in {row["id"] for row in followed[0]["provinces"]}

    def seats(result):
        return {row["seat"] for row in divisions.rows_of(result[2])}

    kept, fresh = seats(before) & seats(followed), seats(before) & seats(afresh)
    assert len(kept) > len(fresh)
    # Every seat lost was a manor under the moved province, whose flood from
    # its moved seat gave some of its edge to a neighbour.
    rows = {row["id"]: row for row in divisions.rows_of(before[2])}
    for row in rows.values():
        if row["seat"] in kept:
            continue
        assert row.get("manor"), row["id"]
        county = row if row["level"] == 2 else rows[row["parent_id"]]
        assert county["parent_id"] == "province_t8", row["id"]
    # The moved seat's own county and barony carry its new number.
    ids = {row["id"] for row in divisions.rows_of(followed[2])}
    assert {"d2_t14", "d3_t14"} <= ids


def test_a_level_label_is_said_in_the_interface_language():
    """The German View menu read "Level 2: kin-lands and the like" in English:
    the label carries the message the client says it from."""
    from world.ui_text import say
    rows = [{"term": "{} Kin-lands"}, {"term": "{} Kin-lands"}, {"term": "County of {}"}]
    category = divisions.said_label({"id": "divisions_2"}, divisions.level_label(2, rows, 2))
    assert category["label"] == "Level 2: kin-lands and the like (the 2 largest named)"
    joined = category["i18n"]["label"]["join"]
    assert joined[0]["key"] == "Level {level}: {divisions}"
    assert joined[0]["values"]["divisions"]["key"] == "{divisions} and the like"
    assert say(category["label"], "de") == "Ebene 2: kin-lands und Ähnliches (die 2 größten benannt)"
    assert divisions.level_label(3, rows[:1]) == "Level 3: kin-lands"
