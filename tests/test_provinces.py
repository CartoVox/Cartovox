"""Provinces (F-3): every realm's land divided among its towns, named, and kept by every reader."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import provinces

H, W = 60, 120        # three-degree cells


def lat(row):
    return 90.0 - (row + 0.5) * 180.0 / H


def lon(col):
    return -180.0 + (col + 0.5) * 360.0 / W


def place(row, col, score=0.5, **extra):
    return {"row": row, "col": col, "lat": lat(row), "lon": lon(col), "suitability": score, **extra}


def world():
    """Two realms on one landmass; the western one split by a high ridge."""
    realm = np.full((H, W), -1, np.int16)
    realm[15:45, 20:60] = 0
    realm[15:45, 60:100] = 1
    elevation = np.where(realm >= 0, 300.0, -3000.0).astype(np.float32)
    elevation[15:45, 39:42] = 3400.0
    summary = {
        "cradles": [place(30, 25)],
        "secondary_centres": [place(30, 80)],
        "towns": [place(22, 30, 0.4), place(38, 30, 0.3), place(30, 52, 0.9), place(22, 55, 0.2),
                  place(38, 55, 0.1)],
        "names": {"cities": {"C1": "Aldhaven", "s1": "Eastfold", "t1": "Brack", "t2": "Cole", "t3": "Dunmere",
                             "t4": "Esk", "t5": "Farrow"},
                  "languages": {"C1": "vahlen", "C2": "shen"}},
    }
    lore = {"realms": [
        {"id": "realm_a", "name": "Westmark", "capital": "Aldhaven",
         "provenance": {"realm_owner_id": 0, "seat": {"lat": lat(30), "lon": lon(25)}}},
        {"id": "realm_b", "name": "Eastmark", "capital": "Eastfold",
         "provenance": {"realm_owner_id": 1, "seat": {"lat": lat(30), "lon": lon(80)}}},
    ]}
    return realm, elevation, summary, lore


def divide(**kwargs):
    realm, elevation, summary, lore = world()
    return provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7, **kwargs)


def test_every_cell_of_a_divided_realm_lies_in_exactly_one_of_its_provinces():
    geometry, raster = divide()
    realm = world()[0]
    rows = geometry["provinces"]
    assert [row["realm_id"] for row in rows] == ["realm_a", "realm_a"]
    assert (raster[realm == 0] >= 0).all()
    assert (raster[realm != 0] == -1).all()          # one town cannot be divided
    capital, other = rows
    assert capital["capital"] and capital["seat_id"] == "C1" and capital["id"] == "province_C1"
    assert other["seat_id"] == "t3"                  # the best-scored town far enough from the capital
    # Every seat stands in its own province, and every town is in one.
    for index, row in enumerate(rows):
        seat = next(p for p in provinces.settlements(world()[2]) if p["id"] == row["seat_id"])
        assert raster[seat["row"], seat["col"]] == index
        assert row["seat"] in ("Aldhaven", "Dunmere")
    assert sorted(capital["settlements"] + other["settlements"]) == ["C1", "t1", "t2", "t3", "t4", "t5"]
    assert capital["term"] in provinces.TERMS["vahlen"]
    assert capital["name"] == provinces.name_for(capital["term"], "Aldhaven")
    assert abs(capital["share_pct"] + other["share_pct"] - 100.0) < 0.2
    for index, row in enumerate(rows):   # a province's name is set on its own ground
        r = int((90.0 - row["label"]["lat"]) / 180.0 * H)
        c = int((row["label"]["lon"] + 180.0) / 360.0 * W)
        assert raster[r, c] == index
    again, raster_again = divide()
    assert json.dumps(again) == json.dumps(geometry) and np.array_equal(raster, raster_again)


def test_a_ridge_is_where_two_provinces_meet():
    geometry, raster = divide()
    west, east = raster[15:45, 20:39], raster[15:45, 42:60]
    assert (west == 0).mean() > 0.97 and (east == 1).mean() > 0.97
    (border,) = geometry["borders"]
    assert {border["a"], border["b"]} == {"province_C1", "province_t3"}
    points = [point for line in border["lines"] for point in line]
    assert points and all(lon(37) <= x <= lon(43) for x, _y in points)


def test_the_size_asked_for_changes_how_finely_a_realm_is_divided():
    assert len(divide(size="fewer")[0]["provinces"]) == 2          # six places, four to a province
    more = divide(size="more")[0]["provinces"]
    assert len(more) == 3 and more[0]["seat_id"] == "C1"
    assert divide(size="nonsense")[0]["size"] == "balanced"


def test_a_coarsened_world_still_puts_every_cell_somewhere(monkeypatch):
    monkeypatch.setattr(provinces, "MAX_NODES", 60)
    geometry, raster = divide()
    realm = world()[0]
    assert provinces._coarsening(int((realm >= 0).sum()), W) > 1
    assert len(geometry["provinces"]) == 2 and (raster[realm == 0] >= 0).all()
    assert (raster[realm != 0] == -1).all()


def test_an_island_of_the_realm_goes_to_the_nearest_seat():
    realm, elevation, summary, lore = world()
    realm[50:53, 20:23] = 0          # across the water, south of the capital
    elevation[50:53, 20:23] = 200.0
    _geometry, raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7)
    assert (raster[50:53, 20:23] == 0).all()


def test_names_follow_the_seat_and_an_author_keeps_theirs():
    geometry, _raster = divide()
    lore = {"realms": world()[3]["realms"], "provinces": json.loads(json.dumps(geometry["provinces"]))}
    provinces.apply(lore, {"edits": {"province_t3": {"name": "  The   Ridge March ", "description": "Held by the Ashlords."},
                                     "province_C1": {"name": "", "description": ""}}},
                    names={"cities": {"C1": "Newhaven"}})
    capital, other = lore["provinces"]
    assert capital["name"] == provinces.name_for(capital["term"], "Newhaven") and capital["seat"] == "Newhaven"
    assert capital["authored"] is False and capital["realm_name"] == "Westmark"
    assert other["name"] == "The Ridge March" and other["description"] == "Held by the Ashlords."
    assert other["authored"] is True and other["generated_name"] == provinces.name_for(other["term"], "Dunmere")
    cleaned = provinces.clean_overrides({"size": "huge", "edits": {"x": {"name": "a" * 500}, "y": "no"}})
    assert cleaned["size"] == "balanced" and len(cleaned["edits"]["x"]["name"]) == provinces.NAME_LIMIT
    assert "y" not in cleaned["edits"]


def test_a_tongues_word_for_a_province_is_its_dominant_flavours():
    assert provinces._terms_for("shen", {}) == provinces.TERMS["shen"]
    tongue = {"tongue": {"flavours": {"french": 1, "norse": 2}}}
    assert provinces._terms_for("tongue_x", {"tongue_x": tongue}) == provinces.TERMS["norse"]
    assert provinces._terms_for("tongue_x", {"tongue_x": {**tongue, "sounds": {"consonants": "k"}}}) == provinces.TERMS["default"]
    assert provinces._terms_for("unknown", {}) == provinces.TERMS["default"]


def test_the_codex_the_dossiers_and_the_map_say_the_same(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.lore_map import build_lore_overlay
    from world.lore_override import reapply_to_world, save_lore_overrides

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

    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert (world_dir / provinces.FILE).is_file() and (world_dir / provinces.RASTER).is_file()
    rows = lore["provinces"]
    assert [row["realm_id"] for row in rows] == ["realm_0", "realm_0"] and rows[0]["id"] == "province_C1"

    save_lore_overrides(str(world_dir), {"provinces": {"size": "more", "edits": {
        "province_C1": {"name": "The Harbour Shire", "description": "Where the charter was signed."}}}})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert len(lore["provinces"]) == 3 and json.loads((world_dir / provinces.FILE).read_text())["size"] == "more"
    harbour = lore["provinces"][0]
    assert harbour["name"] == "The Harbour Shire" and harbour["authored"] is True

    realm_page = next((world_dir / "codex" / "_generated" / "realms").glob("Westreach*.md")).read_text()
    assert "## Provinces" in realm_page
    assert "- **The Harbour Shire** — seat [[Westhaven]]" in realm_page and "Where the charter was signed." in realm_page
    dossier = build_gazetteer_entry(str(world_dir), "realms:C1")
    section = next(row for row in dossier["sections"] if row["id"] == "provinces")
    assert section["facts"][0]["label"] == "The Harbour Shire" and section["facts"][0]["status"] == "authored"
    assert section["facts"][0]["note"] == "Where the charter was signed."
    assert "charter" not in section["facts"][0]["value"]     # a player vault prints values, not notes
    city = build_gazetteer_entry(str(world_dir), "cities:C1")
    fact = next(row for section in city["sections"] for row in section["facts"] if row["label"] == "Province")
    assert fact["value"] == "The Harbour Shire, its seat"
    overlay = build_lore_overlay(str(world_dir))
    names = {row["name"] for row in overlay["features"] if row["category"] == "provinces"}
    assert "The Harbour Shire" in names and len(names) == 3
    assert any(row["category"] == "provinces" for row in overlay["routes"])
    assert next(row for row in overlay["categories"] if row["id"] == "provinces")["count"] == 3


def test_the_editor_keeps_only_what_is_the_authors():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "province-editor.js"
    script = f"""const p=require({json.dumps(str(module))});
const after=p.nextOverrides({{size:'balanced',edits:{{province_t9:{{name:'Old'}},province_C1:{{name:'Gone'}}}}}},[
  {{id:'province_C1',name:'County of Ash',generated:'County of Ash',description:''}},
  {{id:'province_t3',name:' Ridge March ',generated:'County of Dunmere',description:'Held.'}}],'more');
const cleared=p.withoutProvinces({{size:'more',edits:{{province_t3:{{name:'x'}},province_t9:{{name:'y'}}}}}},['province_t3']);
process.stdout.write(JSON.stringify([after,cleared]));"""
    after, cleared = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert after == {"size": "more", "depth": 1, "edits": {"province_t9": {"name": "Old"},
                                               "province_t3": {"name": "Ridge March", "description": "Held."}}}
    assert cleared == {"size": "more", "depth": 1, "edits": {"province_t9": {"name": "y"}}}


def test_a_realm_seated_in_a_centre_or_a_town_has_that_place_for_its_capital():
    """Most realms sit in a regional centre or a town, not a founding hearth.
    Readers that took the hearth tier for "capital" built and filed those
    capitals as ordinary towns while the realm and its guard said otherwise."""
    summary = {"names": {"cities": {"C1": "Ashford", "s1": "Brightwater", "t1": "Coldhill", "t2": "Brightwater"}},
               "cradles": [place(10, 10)], "secondary_centres": [place(20, 20)],
               "towns": [place(30, 30), place(40, 40)]}
    lore = {"realms": [{"id": "realm_1", "capital": "Ashford"},
                       {"id": "realm_2", "capital": "Coldhill"},
                       {"id": "realm_3", "capital": "Brightwater"}],
            "realm_settlements": {"realm_1": [{"id": "C1"}], "realm_2": ["t1"],
                                  "realm_3": [{"id": "t2", "name": "Brightwater"}]}}
    # The capital is the named place among the realm's own: the second
    # Brightwater, not the regional centre of that name in another realm.
    assert provinces.capitals(lore, summary) == {"C1": "realm_1", "t1": "realm_2", "t2": "realm_3"}
    # A capital renamed since its realm's members were listed is the seat of
    # the realm's capital province.
    renamed = dict(lore, realms=[{"id": "realm_2", "capital": "Coldmere"}],
                   provinces=[{"realm_id": "realm_2", "seat_id": "t1", "capital": True}])
    assert provinces.capitals(renamed, summary) == {"t1": "realm_2"}
    # An import that never listed its realms' towns is read by name alone.
    assert provinces.capitals({"realms": [{"id": "realm_9", "capital": "Coldhill"}]}, summary) == {"t1": "realm_9"}


def test_territory_overlay_keeps_a_minor_town_capital_above_the_sampling_limit(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.lore_map import build_lore_overlay
    world_dir = build_professionalization_world(tmp_path)
    summary = json.loads((world_dir / "world_summary.json").read_text())
    summary["towns"] = [{"row": 8, "col": 8, "lat": 30, "lon": -120,
                         "suitability": 1 if index < 120 else 0, "port": True}
                        for index in range(121)]
    summary["names"]["cities"]["t121"] = "New Capital"
    (world_dir / "world_summary.json").write_text(json.dumps(summary))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    lore["realms"][0]["capital"] = "New Capital"
    lore["realm_settlements"] = {lore["realms"][0]["id"]: ["t121"]}
    (world_dir / "world_lore.json").write_text(json.dumps(lore))
    overlay = build_lore_overlay(str(world_dir))
    capital = next(row for row in overlay["features"] if row["id"] == "t121")
    assert capital["category"] == "capitals" and capital["icon"] == "capital"


def test_a_local_rebuild_offers_a_realm_the_towns_it_was_seated_among_first():
    """``seats_of`` (a local rebuild's saved division): a realm is seated
    among the towns it was seated among while they stand on its ground, so
    its borders hold away from the edit; a seat no longer on it is passed
    over."""
    geometry, _raster = divide()
    assert [row["seat_id"] for row in geometry["provinces"]] == ["C1", "t3"]
    kept, _kept_raster = divide(seats_of={"C1": ["C1", "t4"]})
    assert [row["seat_id"] for row in kept["provinces"]] == ["C1", "t4"]
    gone, _gone_raster = divide(seats_of={"C1": ["C1", "s1"]})     # s1 is the other realm's
    assert [row["seat_id"] for row in gone["provinces"]] == ["C1", "t3"]
    assert provinces.saved_seats(kept) == {"C1": ["C1", "t4"]}


def test_a_provinces_name_and_description_follow_its_seat_through_a_rebuild(tmp_path):
    """Province and division edits are keyed by their seat (``province_t1``,
    ``d2_t2``). A rebuild that renumbers the towns re-keys them with the
    seat; one whose seat it did not find goes to the released review, and
    can be given to another town's province from there."""
    from tests.test_name_continuity import _sites
    from world.name_continuity import carry_author_data, write_released
    from world.name_reconciliation import released_entries
    crown = {"name": "The Crownlands"}
    shire = {"name": "Westshire", "description": "Sheep and slate."}
    hundred = {"name": "The Hundred"}
    lost = {"name": "The Lost March"}
    manor = {"name": "Old Hall"}
    path = tmp_path / "lore_overrides.json"
    path.write_text(json.dumps({"provinces": {"size": "more", "edits": {
        "province_C1": crown, "province_t1": shire, "d2_t2": hundred, "province_t3": lost, "d3_m7": manor}}}))
    before = _sites(cities=["C1", "t1", "t2", "t3"])
    report = carry_author_data(str(tmp_path), {"cities": {"C1": "C1", "t4": "t1", "t5": "t2"}}, before)
    saved = json.loads(path.read_text())["provinces"]
    assert saved["size"] == "more"
    assert saved["edits"] == {"province_C1": crown, "d3_m7": manor, "province_t4": shire, "d2_t5": hundred}
    write_released(str(tmp_path), report, {"cities": {"t4": "New One", "t5": "New Two"}})
    rows = [row for row in released_entries(str(tmp_path)) if row["section"] == "provinces.edits"]
    assert [(row["released_from"], row["prefix"], row["entry"], row["held_by"]) for row in rows] == [
        ("t3", "province_", lost, None)]
    # Given back under another seat, it reads as given to that town.
    saved["edits"]["province_t5"] = lost
    path.write_text(json.dumps({"provinces": saved}))
    assert released_entries(str(tmp_path))[0]["held_by"] == "t5"
