"""Armies (F-3 regiments): each realm's regiments and fleets, suggested from its ground and made the author's."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import provinces, regiments
from tests.test_provinces import world as province_world


def divided(ports=()):
    realm, elevation, summary, lore = province_world()
    for key, index in ports:
        summary[key][index]["port"] = True
    geometry, _raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7)
    lore["provinces"] = json.loads(json.dumps(geometry["provinces"]))
    return summary, lore, geometry


def test_the_ground_and_the_culture_decide_what_an_army_is_made_of():
    plain = regiments.composition([{"biome": "Temperate grassland", "share_pct": 80}])
    wood = regiments.composition([{"biome": "Boreal forest (taiga)", "share_pct": 80}])
    assert plain["cavalry"] > 2 * wood["cavalry"] and wood["archers"] > plain["archers"]
    riders = regiments.composition([], "Horse archers raised from every clan")
    assert riders["cavalry"] > regiments.composition([])["cavalry"]
    assert abs(sum(plain.values()) - 1.0) < 1e-9
    assert regiments.martial_factor("Warlord Horde") == 1.6
    assert regiments.martial_factor("Merchant Republic") == 0.7
    assert regiments.martial_factor("Kingdom") == 1.0


def test_a_realm_keeps_regiments_at_its_capital_and_seats_and_a_fleet_at_its_port():
    summary, lore, geometry = divided(ports=[("towns", 2)])      # Dunmere, a provincial seat
    rows = regiments.generated(lore, summary, geometry["realms"], summary["names"])
    west = [row for row in rows if row["realm_id"] == "realm_a"]
    assert [(row["kind"], row["station"]) for row in west] == [("army", "C1"), ("army", "t3"), ("fleet", "t3")]
    guard, seat, fleet = west
    assert guard["name"] == "Aldhaven Guard" and guard["id"] == "regiment_realm_a_C1"
    assert seat["name"].startswith("Dunmere ") and fleet["name"] == "Dunmere Fleet"
    for row in west:
        assert row["total"] == regiments.total(row["kind"], row["units"]) > 0
    assert set(guard["units"]) == set(regiments.ARMS) and set(fleet["units"]) == set(regiments.NAVAL)
    assert guard["total"] > seat["total"]                  # the capital's guard is the larger
    east = [row for row in rows if row["realm_id"] == "realm_b"]
    assert [row["station"] for row in east] == ["s1"]      # one town, one regiment
    assert regiments.generated(lore, summary, geometry["realms"], summary["names"]) == rows
    assert regiments.describe(fleet).endswith(" marines")


def test_an_authors_armies_are_theirs_and_follow_every_rename():
    summary, lore, geometry = divided()
    lore["regiments"] = regiments.generated(lore, summary, geometry["realms"], summary["names"])
    lore["realm_settlements"] = regiments.stations(geometry["realms"], summary, summary["names"])
    lore["realms"] = [dict(row) for row in lore["realms"]]
    regiments.apply(lore, {
        "edits": {"regiment_realm_a_t3": {"name": "The Ridge Watch", "station": "t1", "units": {"cavalry": 999, "warships": 4}},
                  "regiment_realm_a_C1": {"notes": "Crimson cloaks."}},
        "removed": ["regiment_realm_b_s1"],
        "added": [{"id": "regiment_author_x1", "realm_id": "realm_b", "kind": "fleet", "name": "Free Sails",
                   "station": "s1", "units": {"warships": 3, "infantry": 50}},
                  {"id": "bad id", "realm_id": "realm_b", "name": "Nope"},
                  {"id": "regiment_author_x2", "realm_id": "realm_z", "name": "Nobody's"}]},
        names={"cities": {"C1": "Newhaven", "t1": "Brackwater"}})
    by_id = {row["id"]: row for row in lore["regiments"]}
    assert set(by_id) == {"regiment_realm_a_C1", "regiment_realm_a_t3", "regiment_author_x1"}
    guard, watch, sails = by_id["regiment_realm_a_C1"], by_id["regiment_realm_a_t3"], by_id["regiment_author_x1"]
    assert guard["name"] == "Newhaven Guard" and guard["notes"] == "Crimson cloaks." and guard["authored"]
    assert watch["name"] == "The Ridge Watch" and watch["station"] == "t1" and watch["station_name"] == "Brackwater"
    assert watch["units"]["cavalry"] == 999 and "warships" not in watch["units"]
    assert watch["total"] == sum(watch["units"][arm] for arm in regiments.ARMS)
    assert sails["units"] == {"warships": 3} and sails["total"] == 0 and sails["station_name"] == "Eastfold"
    places = {row["id"]: row["name"] for row in lore["realm_settlements"]["realm_a"]}
    assert places["C1"] == "Newhaven" and places["t3"] == "Dunmere"
    cleaned = regiments.clean_overrides({"edits": {"fleet_realm_a_t3": {"units": {"warships": -5, "cavalry": 3}}}})
    assert cleaned["edits"]["fleet_realm_a_t3"] == {"units": {"warships": 0}}


def test_the_codex_the_dossiers_and_the_map_carry_the_armies(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.lore_map import build_lore_overlay
    from world.lore_override import reapply_to_world, save_lore_overrides

    world_dir = build_professionalization_world(tmp_path)
    summary_path = world_dir / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["towns"] = [{"row": row, "col": col, "lat": 90.0 - (row + 0.5) * 7.5, "lon": -180.0 + (col + 0.5) * 7.5,
                         "suitability": score, "kind": "market town"}
                        for row, col, score in ((7, 6, 0.6), (17, 6, 0.5), (7, 16, 0.9), (17, 16, 0.4), (12, 14, 0.3))]
    summary["names"]["cities"].update({"t1": "Northwick", "t2": "Southwick", "t3": "Highcross", "t4": "Lowcross",
                                       "t5": "Midden"})
    summary_path.write_text(json.dumps(summary))
    save_lore_overrides(str(world_dir), {"regiments": {"edits": {
        "regiment_realm_0_C1": {"name": "The Harbour Watch", "notes": "Sworn on the charter."}}}})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    ids = [row["id"] for row in lore["regiments"]]
    # Westhaven is a port: a guard and a fleet there, a regiment at the other seat;
    # Eastmere is Eastmark's port and its only town.
    assert ids == ["regiment_realm_0_C1", "regiment_realm_0_t3", "fleet_realm_0_C1", "regiment_realm_1_s1",
                   "fleet_realm_1_s1"]
    realm_page = next((world_dir / "codex" / "_generated" / "realms").glob("Westreach*.md")).read_text()
    assert "## Armies & Fleets" in realm_page and "- **The Harbour Watch** — " in realm_page
    dossier = build_gazetteer_entry(str(world_dir), "realms:C1")
    section = next(row for row in dossier["sections"] if row["id"] == "armies")
    assert section["facts"][0]["label"] == "Under arms" and section["facts"][0]["status"] == "authored"
    watch = next(row for row in section["facts"] if row["label"] == "The Harbour Watch")
    assert watch["note"] == "Sworn on the charter." and "charter" not in watch["value"]
    city = build_gazetteer_entry(str(world_dir), "cities:C1")
    garrison = {row["label"]: row for row in next(part for part in city["sections"] if part["id"] == "armies")["facts"]}
    assert garrison["Garrison"]["value"].startswith("The Harbour Watch: ") and "Fleet" in garrison
    # What a realm has under arms is the GM's: the player vault leaves it out.
    from world.player_vault import page as vault_page
    assert "Harbour Watch" not in vault_page(dossier, {}, set()) + vault_page(city, {}, set())
    assert "## Provinces" in vault_page(dossier, {}, set())
    overlay = build_lore_overlay(str(world_dir))
    markers = {row["name"]: row for row in overlay["features"] if row["category"] == "regiments"}
    assert markers["The Harbour Watch"]["icon"] == "regiment" and markers["Westhaven Fleet"]["icon"] == "fleet"
    assert next(row for row in overlay["categories"] if row["id"] == "regiments")["count"] == 5


def test_the_editor_keeps_only_what_is_the_authors():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "regiment-editor.js"
    script = f"""const r=require({json.dumps(str(module))});
const was={{station:'C1',units:{{infantry:100,archers:50,cavalry:20,siege:0}}}};
const rows=[
  {{id:'regiment_realm_a_C1',realm_id:'realm_a',kind:'army',added:false,removed:false,generated:'Ash Guard',name:'Ash Guard',
    station:'C1',notes:'',units:{{infantry:100,archers:80,cavalry:20,siege:0}},was}},
  {{id:'regiment_realm_a_t3',realm_id:'realm_a',kind:'army',added:false,removed:true,generated:'Dun Foot',name:'Dun Foot',
    station:'t3',notes:'',units:{{}},was:{{station:'t3',units:{{}}}}}},
  {{id:'regiment_author_q',realm_id:'realm_a',kind:'fleet',added:true,removed:false,generated:'',name:' Sails ',
    station:'C1',notes:'',units:{{warships:3,transports:1,marines:90}},was:{{station:'C1',units:{{}}}}}}];
const after=r.nextOverrides({{edits:{{regiment_realm_a_t3:{{name:'x'}}}},added:[],removed:[]}},rows);
const back=r.withoutRealm(after,'realm_a',['regiment_realm_a_C1','regiment_realm_a_t3']);
process.stdout.write(JSON.stringify([after,back]));"""
    after, back = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert after["edits"] == {"regiment_realm_a_C1": {"units": {"archers": 80}}}
    assert after["removed"] == ["regiment_realm_a_t3"]
    assert after["added"] == [{"id": "regiment_author_q", "realm_id": "realm_a", "kind": "fleet", "name": "Sails",
                               "station": "C1", "units": {"warships": 3, "transports": 1, "marines": 90}, "notes": ""}]
    assert back == {"edits": {}, "added": [], "removed": []}
