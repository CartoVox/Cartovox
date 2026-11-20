"""Goods and markets (F-3): what each place makes, where it is sold, and what it costs elsewhere."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import markets, provinces
from tests.test_provinces import world as province_world


def marketed(**extra_towns):
    realm, elevation, summary, lore = province_world()
    for row in summary["towns"] + summary["cradles"] + summary["secondary_centres"]:
        row.update({"biome": "Temperate grassland", "kind": "rain-fed agrarian heartland"})
    summary["secondary_centres"].append({**summary["towns"][2]})              # Dunmere becomes a regional centre too
    summary["names"]["cities"]["s2"] = "Dunmere Market"
    summary["cradles"][0].update({"port": True, "biome": "Mediterranean woodland"})
    summary["secondary_centres"][0].update({"port": True, "kind": "maritime / archipelagic"})
    summary["towns"][4].update({"primary_resource_id": 6, "resource_prospectivity": 0.8})   # Farrow: precious metal
    geometry, _raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7)
    lore["provinces"] = json.loads(json.dumps(geometry["provinces"]))
    # A small planet, so the three markets are within a caravan's reach of one another.
    lore["markets"] = markets.generated(lore, summary, geometry["realms"], summary["names"], radius_km=2000.0)
    return summary, lore


def test_a_place_makes_the_goods_of_its_ground_its_people_its_rock_and_its_harbour():
    assert markets.made_at({"biome": "Mediterranean woodland", "kind": "steppe margin / pastoral", "port": True}) == [
        "wine", "oil", "fruit", "horses", "wool", "hides", "dairy", "fish"]
    assert "bullion" in markets.made_at({"primary_resource_id": 6, "resource_prospectivity": 0.5})
    assert "bullion" not in markets.made_at({"primary_resource_id": 6, "resource_prospectivity": 0.1})
    assert markets.made_at({}) == []


def test_a_town_too_cold_to_ripen_a_crop_is_credited_no_field_crops():
    """On a Dim Star world 3 of 69 cold-margin towns sold grain: barley grew
    on a cell 26-36 km away a few tenths of a degree warmer than the town.
    Potatoes, barley beer and hives came the same way to cold harbours and
    cold herding plains."""
    from world.civilization import COLD_MARGIN
    evidence = {"species": {"barley": 0.8, "potato": 0.7, "honeybee": 0.6, "apple": 0.6,
                            "reindeer": 0.9, "sheep": 0.8, "wolf": 0.9, "berries": 0.9},
                "sea": {}, "minerals": [], "site": {"temp": 1.0, "warmest": 9.5}}
    warm = {"biome": "Boreal forest", "kind": "rain-fed agrarian heartland", "temp_warmest_c": 14.0}
    made, _why = markets.goods_at(warm, dict(evidence, site={"temp": 4.0, "warmest": 14.0}))
    assert {"grain", "beer", "spirits"} <= set(made)
    for place in ({"biome": "Tundra", "kind": COLD_MARGIN, "temp_warmest_c": 9.5},
                  {"biome": "Tundra", "kind": "maritime / archipelagic", "temp_warmest_c": 9.5},
                  # drawn as tundra by the biome map's smoothing, 10.6 °C itself
                  {"biome": "Tundra", "kind": "steppe margin / pastoral", "temp_warmest_c": 10.6},
                  {"biome": "Boreal forest", "kind": "highland basin", "temp_warmest_c": 9.96},
                  # past the line, but its only wet seasons are under 10 °C: the
                  # verdict its kind was chosen on (Dim Star t337 sold grain)
                  {"biome": "Temperate broadleaf forest", "kind": "maritime / archipelagic",
                   "temp_warmest_c": 13.3, "too_cold_to_farm": True}):
        made, why = markets.goods_at(place, evidence)
        assert not {"grain", "beer", "spirits", "cider", "mead", "honey"} & set(made), place
        assert why["fruit"]["species"] == "berries"             # gathered, not grown
        assert {"wool", "furs", "livestock"} <= set(made)       # herds and the hunt stay
    assert "grain" not in markets.made_at({"biome": "Temperate grassland", "kind": COLD_MARGIN})
    assert "grain" in markets.made_at({"biome": "Temperate grassland", "kind": "steppe margin / pastoral"})


def test_a_town_too_dry_to_farm_is_credited_no_crop_and_a_watered_one_keeps_its_paddy():
    """A dry town the Agricultural calendar gives no window, with no river or
    lake within reach to water its fields (its record's too_dry_to_farm),
    credits no crop; its herds stay. A desert town on a great river (compact
    60613 t343) is watered, and keeps the rice and fruit the species ranges
    grow beside the river."""
    evidence = {"species": {"rice": 0.9, "citrus": 0.8, "date_palm": 0.9, "honeybee": 0.6,
                            "camel": 0.9, "goat": 0.8},
                "sea": {}, "minerals": [], "site": {"temp": 24.0, "warmest": 31.0, "water": True}}
    watered = {"biome": "Subtropical desert", "kind": "steppe margin / pastoral",
               "temp_warmest_c": 31.0, "too_cold_to_farm": False, "too_dry_to_farm": False}
    made, _why = markets.goods_at(watered, evidence)
    assert {"rice", "fruit"} <= set(made)
    made, _why = markets.goods_at({**watered, "too_dry_to_farm": True}, evidence)
    assert not {"rice", "fruit", "dates", "honey", "mead"} & set(made)
    assert {"livestock", "hides"} & set(made)
    assert "dates" not in markets.made_at({**watered, "too_dry_to_farm": True})
    assert "dates" in markets.made_at(watered)


@pytest.mark.parametrize("site,port,expect", [
    ({"elevation": 120.0}, False, {"cinnamon": "in the wet forests", "cardamom": "shade of the forest",
                                    "ivory": "herds of the plains", "tobacco": "barns of the plain"}),
    ({"elevation": 1400.0}, True, {"cinnamon": "on the wet coast", "cardamom": "forested hills",
                                    "ivory": "herds of the uplands", "tobacco": "barns of the hill farms"})])
def test_a_specialty_line_says_only_what_its_site_is(site, port, expect):
    """Cinnamon "on the wet coast" a hundred kilometres inland, cardamom from
    "monsoon hills" where there was no monsoon, ivory "of the plains" at
    1,400 m."""
    for good, words in expect.items():
        line = markets._description("t1", good, {"port": port}, site, {})[2]
        assert words in line and "monsoon" not in line
    coffee = markets._description("t1", "coffee", {}, dict(site, bedrock="volcanic_arc"), {})[2]
    assert ("highlands" in coffee) == (site["elevation"] >= 700)


def test_a_specialty_named_in_the_towns_tongue_reads_as_one_name_in_a_list():
    """"Skjoldeford, the cacao of Skjoldanes": joined into the dossier's
    comma-separated lists of specialties, it read as "Skjoldeford," naming
    nothing and "the cacao of Skjoldanes" apart."""
    native = {"good": "cacao", "noun": "cacao", "form": "town", "native": {"word": "Skjoldeford", "meaning": "x"}}
    assert markets.specialty_name(native, "Skjoldanes") == "Skjoldeford (the cacao of Skjoldanes)"
    wine = dict(native, good="wine", noun="white", native={"word": "Seshenimurr"})
    assert markets.specialty_name(wine, "Darid") == "Seshenimurr (the white wine of Darid)"
    for form, name in ((None, "Darid white"), ("of_town", "the white of Darid"), ("of_hills", "the white of the Darid hills")):
        assert markets.specialty_name(dict(wine, native=None, form=form), "Darid") == name
    listed = ", ".join(markets.specialty_name(item, "Skjoldanes") for item in (native, dict(native, native=None)))
    assert [part.strip() for part in listed.split(",")] == ["Skjoldeford (the cacao of Skjoldanes)", "Skjoldanes cacao"]


def test_towns_bring_their_goods_to_their_own_realms_market_and_distance_sets_the_price():
    summary, lore = marketed()
    markets.apply(lore, {}, summary["names"])
    by_id = {row["id"]: row for row in lore["markets"]}
    assert set(by_id) == {"market_C1", "market_s1", "market_s2"}
    capital, east, dunmere = by_id["market_C1"], by_id["market_s1"], by_id["market_s2"]
    assert capital["realm_id"] == dunmere["realm_id"] == "realm_a" and east["realm_id"] == "realm_b"
    assert capital["tier"] == "great market" and east["tier"] == "market"
    # Every western town trades inside its realm; the east has only its own market.
    assert sorted(capital["towns"] + dunmere["towns"]) == ["t1", "t2", "t3", "t4", "t5"] and east["towns"] == []
    assert "bullion" in dunmere["supply"] and "bullion" not in capital["supply"]
    assert capital["prices"]["wine"]["word"] == "cheap" and dunmere["prices"]["wine"]["word"] != "cheap"
    assert capital["prices"]["bullion"]["from"] == "market_s2"
    assert dunmere["famous_for"] == "silver and gold"
    assert any(item["good"] == "wine" for item in east["buys"]) or east["prices"]["wine"]["word"] in ("cheap", "fair")
    trade = markets.realm_trade(lore, "realm_a")
    assert "silver and gold" in trade["exports"]


def test_a_good_an_author_adds_is_cheaper_at_the_neighbours_too():
    summary, lore = marketed()
    markets.apply(lore, {}, summary["names"])
    before = next(row for row in lore["markets"] if row["id"] == "market_s1")["prices"].get("spices")
    assert before is None                                   # nobody makes spices
    markets.apply(lore, {"edits": {"market_C1": {"added": ["spices", "bogus"], "removed": ["wine"],
                                                  "famous_for": "  Saffron  fairs ", "notes": "The spice fair."}}},
                  {"cities": {"C1": "Newhaven"}})
    by_id = {row["id"]: row for row in lore["markets"]}
    capital, east = by_id["market_C1"], by_id["market_s1"]
    assert "spices" in capital["supply"] and "wine" not in capital["supply"] and capital["authored"]
    assert capital["name"] == "Newhaven" and capital["famous_for"] == "Saffron fairs"
    assert east["prices"]["spices"]["from"] == "market_C1"
    assert capital["added"] == ["spices"] and capital["removed"] == ["wine"]
    markets.apply(lore, {}, {"cities": {}})                  # taking the edit away restores the world's goods
    assert "wine" in next(row for row in lore["markets"] if row["id"] == "market_C1")["supply"]


def test_the_codex_the_dossiers_and_the_map_carry_the_markets(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.lore_map import build_lore_overlay
    from world.lore_override import reapply_to_world, save_lore_overrides

    world_dir = build_professionalization_world(tmp_path)
    summary_path = world_dir / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["towns"] = [{"row": 7, "col": 6, "lat": 90.0 - 7.5 * 7.5, "lon": -180.0 + 6.5 * 7.5, "suitability": 0.6,
                         "kind": "steppe margin / pastoral", "biome": "Temperate grassland"}]
    summary["cradles"][0]["biome"] = "Mediterranean woodland"
    summary["names"]["cities"]["t1"] = "Northwick"
    summary_path.write_text(json.dumps(summary))
    save_lore_overrides(str(world_dir), {"markets": {"edits": {"market_C1": {"famous_for": "Harbour wine",
                                                                             "notes": "Tariffs at the quay."}}}})
    reapply_to_world(str(world_dir))
    lore = json.loads((world_dir / "world_lore.json").read_text())
    assert [row["id"] for row in lore["markets"]] == ["market_C1", "market_s1"]
    page = (world_dir / "codex" / "_generated" / "Trade_and_Economy.md").read_text()
    assert "## Markets" in page and "- **[[Westhaven]]** (great market) — potential goods: " in page and "Harbour wine" in page
    city = build_gazetteer_entry(str(world_dir), "cities:C1")
    market = {row["label"]: row for row in next(part for part in city["sections"] if part["id"] == "market")["facts"]}
    assert market["Famous for"]["value"] == "Harbour wine" and market["Famous for"]["note"] == "Tariffs at the quay."
    assert "wine" in market["Potential goods"]["value"]
    assert market["Potential goods"]["status"] == "modelled"
    assert market["Famous for"]["status"] == "authored"
    assert "Legacy access estimate" in page
    town = build_gazetteer_entry(str(world_dir), "cities:t1")
    trades = next(part for part in town["sections"] if part["id"] == "market")["facts"][0]
    assert trades["value"] == "Westhaven" and trades["status"] == "modelled"
    # This world saved no routes, and the town's dossier says how it was placed.
    assert "straight line" in trades["note"] and "unverified" in trades["note"]
    realm = build_gazetteer_entry(str(world_dir), "realms:C1")
    assert any(part["id"] == "trade" for part in realm["sections"])
    overlay = build_lore_overlay(str(world_dir))
    names = {row["name"]: row for row in overlay["features"] if row["category"] == "markets"}
    assert names["Market of Westhaven"]["icon"] == "market" and "Harbour wine" in names["Market of Westhaven"]["summary"]


@pytest.mark.parametrize("way,words", [
    ({"basis": "recorded_route", "cost_km": 1234.4, "distance_km": 1800.0}, ("most cheaply", "1,234 road-equivalent km")),
    ({"basis": "recorded_route_other_realm", "cost_km": 900.0, "distance_km": 900.0}, ("no market of its own realm",)),
    ({"basis": "no_recorded_route", "cost_km": None, "straight_line_km": 2140.2}, ("no recorded route", "2,140 km", "not priced")),
])
def test_a_towns_dossier_says_how_its_goods_reach_its_market(way, words):
    from world.gazetteer import _collection_note
    note = _collection_note(way)
    assert all(word in note for word in words), note


def test_a_coastal_towns_dossier_says_where_its_catch_is_landed_when_its_market_lies_inland():
    """An inland market collects nothing from the sea: the dossiers say
    where its coastal towns' catch goes, and the coastal market's says whose
    catch it lands."""
    from types import SimpleNamespace
    from tests.test_economic_facts import edge, routed
    from world.gazetteer import _market_section
    ground = {"species_known": True, "sea_known": True, "deposits_known": False, "places": {
        "t1": {"sea": {"pearl_oyster": 0.9}}, "t2": {"sea": {"murex": 0.9}}, "t3": {"sea": {"coral": 0.9}}}}
    port = {"port": True, "kind": "maritime / archipelagic"}
    by_id = routed({"C1": (0., {}), "C2": (30., {"port": True}), "t1": (12., port), "t2": (-25., port),
                    "t3": (-5., port)},
                   {"a": ("C1", "t1", "t2", "t3"), "b": ("C2",)},
                   [edge("road_1", "C1", "t1", 2000.), edge("sea_lane_1", "t1", "C2", 1000., "sea_lane"),
                    edge("road_2", "C1", "t2", 3000.)], ground)
    world = SimpleNamespace(lore={"markets": list(by_id.values())},
                            names={"cities": {"C1": "Inholm", "C2": "Seagate", "t1": "Pearlhithe", "t2": "Murexby",
                                              "t3": "Coralwick"}})

    def facts(fid):
        return {row["label"]: row for row in _market_section(world, fid)["facts"]}
    landed = facts("t1")
    assert landed["Local collection market"]["value"] == "C1"
    assert landed["Sea catch landed at"]["value"] == "C2"
    note = landed["Sea catch landed at"]["note"]
    assert "C1, its own market, lies inland and collects nothing from the sea" in note and "500 road-equivalent km" in note
    assert "from the market of C2, where it is landed" in landed["Suggested specialty"]["note"]
    # No coastal market is within reach of t2: its catch is landed there
    # and carried inland, along the road its goods take to C1.
    carried = facts("t2")
    assert carried["Sea catch landed at"]["value"] == "here, and carried inland"
    note = carried["Sea catch landed at"]["note"]
    assert "murex purple and shells and shell goods are landed here and carried inland, bought by C1" in note
    assert "3,000 road-equivalent km" in note and "collected at none" in note
    note = carried["Suggested specialty"]["note"]
    assert "landed here and carried inland" in note and "remove its good" not in note
    # No market at all reaches t3 by recorded route: its catch is not traded.
    stranded = facts("t3")
    assert stranded["Sea catch landed at"]["value"] == "no market"
    note = stranded["Sea catch landed at"]["note"]
    assert "no market is within reach of this town by recorded route" in note and "red coral are not traded" in note
    # Its specialty is that catch: no market holds it to strike it from.
    note = stranded["Suggested specialty"]["note"]
    assert "landed at no market" in note and "not traded" in note and "remove its good" not in note
    seat = facts("C1")
    assert seat["Its towns' specialties"]["note"] == (
        "proposed drinks or luxuries, not established production; 1 is a sea catch landed at a coastal market, "
        "not collected here; 1 is a sea catch landed at its own town and carried inland, not collected here; "
        "1 is a sea catch of a town no market is within reach of by recorded route, not traded")
    assert ("1 of its coastal towns lands its catch at home, whence it is carried inland" in seat["Market"]["note"]
            and "no market is within reach of 1 of its coastal towns" in seat["Market"]["note"])
    assert "lands its catch at C2" in seat["Possible outside suppliers"]["value"]
    assert "from Murexby, landed there and carried inland" in seat["Possible outside suppliers"]["value"]
    assert "lands the sea catch of 1 coastal town" in facts("C2")["Market"]["note"]
    # A town whose catch reaches no market, or only by being carried
    # inland, says so whatever its specialty.
    inland = dict(by_id["market_C1"], specialties=[item for item in by_id["market_C1"]["specialties"]
                                                   if item["settlement"] not in ("t2", "t3")])
    world.lore = {"markets": [inland, by_id["market_C2"]]}
    assert facts("t3")["Sea catch landed at"]["value"] == "no market" and "Suggested specialty" not in facts("t3")
    assert facts("t2")["Sea catch landed at"]["value"] == "here, and carried inland"
    assert "Suggested specialty" not in facts("t2")


def test_every_output_says_whether_a_coastal_towns_catch_is_traded(tmp_path):
    """A catch no coastal market is within reach to land was traded nowhere
    (9 towns of the compact test world, 4 of the default one), though its
    town's own market reached it by road: it is now landed at the town and
    carried inland, and only a town no market reaches trades none of it.
    The codex, the realm's trade, the market editor and the dossiers say
    alike where each catch goes."""
    from types import SimpleNamespace
    from tests.test_economic_facts import edge, routed
    from world.codex import _write_trade
    from world.gazetteer import _trade_section
    ground = {"species_known": True, "sea_known": True, "deposits_known": False, "places": {
        "t1": {"sea": {"pearl_oyster": 0.9}}, "t2": {"sea": {"murex": 0.9}}, "t3": {"sea": {"coral": 0.9}}}}
    port = {"port": True, "kind": "maritime / archipelagic"}
    by_id = routed({"C1": (0., {}), "C2": (30., {"port": True}), "t1": (12., port), "t2": (-25., port),
                    "t3": (-5., port)},
                   {"a": ("C1", "t1", "t2", "t3"), "b": ("C2",)},
                   [edge("road_1", "C1", "t1", 2000.), edge("sea_lane_1", "t1", "C2", 1000., "sea_lane"),
                    edge("road_2", "C1", "t2", 3000.)], ground)
    rows = list(by_id.values())
    names = {item["settlement"]: item["name"] for item in by_id["market_C1"]["specialties"]}
    _write_trade(str(tmp_path), "W", {}, rows, {"C1": "C1", "C2": "C2", "t1": "t1", "t2": "t2", "t3": "t3"})
    page = (tmp_path / "Trade_and_Economy.md").read_text(encoding="utf-8")
    assert f"  - Suggested: **{names['t1']}** (t1; landed at [[C2]])" in page
    assert f"  - Suggested: **{names['t2']}** (t2; landed at t2 and carried inland)" in page
    assert f"  - Suggested: **{names['t3']}** (t3; {markets.NOT_TRADED})" in page
    assert "murex purple (from t2, landed there and carried inland)" in page
    world = SimpleNamespace(lore={"markets": rows, "realms": [{"id": "a", "name": "a"}]}, names={"cities": {}})
    note = next(row["note"] for row in _trade_section(world, {"id": "a"})["facts"] if row["label"] == "Suggested specialties")
    assert note.endswith(f"; {names['t3']} is a sea catch whose town no market is within reach of by recorded "
                         "route, so it is not traded")
    # The market editor names them in the same words.
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "market-editor.js"
    script = (f"const m=require({json.dumps(str(module))});const rows={json.dumps(rows)};"
              "process.stdout.write(JSON.stringify(rows[0].specialties.map(item => m.catchNote(item, rows))));")
    shown = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert shown == [markets.catch_note({"markets": rows}, item) for item in by_id["market_C1"]["specialties"]]
    assert sorted(shown) == sorted(["landed at C2", "landed at t2 and carried inland", markets.NOT_TRADED])


@pytest.mark.parametrize("way,words", [
    ({"basis": "recorded_route", "cost_km": 500.0, "distance_km": 1000.0}, ("most cheaply", "500 road-equivalent km")),
    ({"basis": "recorded_route_other_realm", "cost_km": 900.0, "distance_km": 900.0}, ("no coastal market of its own realm",)),
    ({"basis": "straight_line_proxy", "cost_km": 300.0, "distance_km": 600.0}, ("straight line", "unverified")),
])
def test_a_coastal_towns_dossier_says_how_its_catch_reaches_the_coast(way, words):
    from world.gazetteer import _landing_note
    note = _landing_note(way, "Inholm")
    assert note.startswith("Inholm, its own market, lies inland") and all(word in note for word in words), note


@pytest.mark.parametrize("way,words", [
    ({"basis": "recorded_route", "cost_km": 1196.6, "distance_km": 1400.0},
     ("no coastal market is within 5,000 road-equivalent km", "1,197 road-equivalent km", "1,400 km of road")),
    ({"basis": "straight_line_proxy", "cost_km": 300.0, "distance_km": 300.0},
     ("no market of this world lies on the coast", "straight line", "unverified")),
])
def test_a_coastal_towns_dossier_says_why_its_catch_is_carried_inland(way, words):
    from world.gazetteer import _carried_note
    note = _carried_note(way, "Inholm", ["pearls", "shells"])
    assert note.startswith("Inholm, its own market, lies inland and collects nothing from the sea, and ")
    assert "its pearls and shells and shell goods are landed here and carried inland, bought by Inholm" in note
    assert "any other market within reach of this town; collected at none" in note
    assert all(word in note for word in words), note


def test_the_browser_knows_the_same_goods_and_keeps_only_the_authors_changes():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "market-editor.js"
    script = f"""const m=require({json.dumps(str(module))});
const after=m.nextOverrides({{edits:{{market_s9:{{notes:'x'}}}}}},[
  {{id:'market_C1',world:['wine','oil'],goods:['wine','spices'],famous:'wine',generatedFamous:'wine',notes:''}},
  {{id:'market_s1',world:['fish'],goods:['fish'],famous:'Salt fish of the quay',generatedFamous:'salt fish',notes:' n '}},
  {{id:'market_s2',world:['grain'],goods:['grain'],famous:'grain',generatedFamous:'grain',notes:''}}]);
process.stdout.write(JSON.stringify([m.GOODS,after,m.withoutMarkets(after,['market_C1']),m.CATEGORIES]));"""
    goods, after, back, groups = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True,
                                                           check=True).stdout)
    assert goods == [[key, value[0], value[1]] for key, value in markets.GOODS.items()]
    assert groups == [list(row) for row in markets.CATEGORIES]
    assert after == {"edits": {"market_s9": {"notes": "x"}, "market_C1": {"added": ["spices"], "removed": ["oil"]},
                               "market_s1": {"famous_for": "Salt fish of the quay", "notes": "n"}}}
    assert back == {"edits": {"market_s9": {"notes": "x"}, "market_s1": {"famous_for": "Salt fish of the quay", "notes": "n"}}}


def test_potential_goods_list_what_sets_a_market_apart_and_summarise_the_common_staples():
    """"Potential goods" was the ten goods of largest supply: four markets in
    five showed the same seven staples, and a third none of the drink or
    luxury they were famous for."""
    staples = {"grain": 20, "timber": 18, "livestock": 16, "hides": 15, "wool": 14}
    rows = [{"id": f"market_C{i}", "settlement": f"C{i}", "name": f"Town {i}", "radius_km": 6100., "lat": 0.,
             "lon": 0., "port": False, "towns": [], "market_connections": {}, "raw_supply": dict(staples),
             "supply": dict(staples), "specialties": []} for i in range(1, 7)]
    rows[0]["raw_supply"].update(pearls=1, wine=2, silk=1)
    rows[0]["specialties"] = [{"settlement": "C1", "good": "wine", "name": "Town 1 red"}]
    rows[1]["raw_supply"].update(silk=1)
    lore = {"markets": rows}
    markets.apply(lore, {})
    first = lore["markets"][0]
    # Famous for wine, so wine leads; then what fewest markets hold, dearer first.
    assert [item["good"] for item in first["sells"]] == ["wine", "pearls", "silk"]
    assert [item["markets"] for item in first["sells"]] == [1, 1, 2]
    # The staples every market holds are listed apart, most widely held first.
    assert [item["good"] for item in first["staples"]] == ["grain", "timber", "livestock", "hides", "wool",
                                                          "charcoal", "lumber", "textiles"]
    assert markets.goods_line(first) == "wine, pearls, silk; common staples: grain, timber, livestock and 5 more"
    # A market of staples alone is famous for its dearest, which it lists.
    last = lore["markets"][5]
    assert last["famous_for"] == "woven cloth"
    assert last["sells"] == [{"good": "textiles", "label": "woven cloth", "supply": 3, "markets": 6}]
    assert markets.goods_line({"staples": first["staples"][:2]}) == "common staples: grain and timber"
    assert markets.goods_line({}) == ""


def test_catch_notes_for_many_specialties_say_what_each_lookup_says():
    """``CatchNotes`` looks through the markets once; a town named by two
    markets takes the first, as the lookups one by one do."""
    rows = [
        {"name": "Inland", "settlement": "C1", "landing_paths": {"t1": {"via": "road"}},
         "carried_inland": {"t2": ["murex"]}, "unlanded_catch": {"t3": ["coral"]}},
        {"name": "Seagate", "settlement": "C2",
         "goods_evidence": {"pearl_oyster": [{"settlement": "t1"}], "cod": [{"settlement": "t4"}]},
         "landing_paths": {"t1": {"via": "lane"}, "t4": {"via": "lane"}},
         "carried_inland": {"t2": ["pearl_oyster"]}, "unlanded_catch": {"t3": ["murex"]}},
        "not a market",
    ]
    rows[0]["goods_evidence"] = {"pearl_oyster": [{"settlement": "t1"}]}
    items = [{"settlement": town, "settlement_name": town.upper(), "good": good}
             for town in ("t1", "t2", "t3", "t4", "t5", "")
             for good in ("pearl_oyster", "murex", "coral", "cod", None)]
    notes = markets.CatchNotes({"markets": rows})
    link = lambda name: f"[[{name}]]"
    for item in items:
        one_by_one = (markets.NOT_TRADED if item["good"] in markets.unlanded_catch({"markets": rows}, item["settlement"])
                      else None)
        assert notes.note(item, link) == markets.catch_note({"markets": rows}, item, link)
        if one_by_one:
            assert notes.note(item, link) == one_by_one
    assert notes.note({"settlement": "t1", "good": "pearl_oyster"}, link) == "landed at [[Inland]]"
    # A market whose record is not a mapping is read the slow way, the same.
    odd = markets.CatchNotes({"markets": rows + [{"name": "Odd", "landing_paths": ["t9"]}]})
    assert not odd.indexed
    assert [odd.note(item) for item in items] == [notes.note(item) for item in items]


def test_foreign_craft_routes_reuse_unchanged_producers_after_saved_reload(monkeypatch):
    def path(edge, km):
        return {"path_ids": [edge], "cost_km": km, "distance_km": km}

    def market(key, supply, **fields):
        return {"id": key, "name": key, "settlement": key, "supply": supply,
                "maker_paths": {}, "market_connections": {}, **fields}

    buyer_paths = {"item82-fleece": path("wool-first", 100),
                   "item82-lumber": path("timber-first", 200)}
    buyer = market("item82-buyer", {})
    buyer["maker_paths"] = buyer_paths
    wool = market("item82-wool", {"wool": 12, "textiles": 1},
                  goods_evidence={"wool": [{"settlement": "item82-fleece", "weight": 12}]},
                  collection_paths={"item82-fleece": path("wool-local", 50)})
    timber = market("item82-timber", {"timber": 1, "lumber": 1},
                    goods_evidence={"timber": [{"settlement": "item82-lumber", "weight": 1}]},
                    collection_paths={"item82-lumber": path("timber-local", 80)})

    rows = [buyer, wool, timber]
    calls = []
    real = markets._local_ways

    def observe(row, all_rows, radius, leg=None, *, crafts_only=False):
        if crafts_only:
            calls.append(row["id"])
        return real(row, all_rows, radius, leg, crafts_only=crafts_only)

    monkeypatch.setattr(markets, "_local_ways", observe)
    cold = json.loads(json.dumps(rows))
    markets._reckon(cold, 6100.0, None)
    assert cold[0]["prices"]["textiles"]["path_ids"] == ["wool-first"]
    assert cold[0]["prices"]["lumber"]["path_ids"] == ["timber-first"]

    # Moving one producer to another supplier leaves the other quote reusable.
    calls.clear()
    changed = json.loads(json.dumps(rows))
    changed[1]["goods_evidence"]["wool"][0]["settlement"] = "item82-lumber"
    changed[1]["collection_paths"]["item82-lumber"] = path("wool-moved", 70)
    fresh = json.loads(json.dumps(changed))
    markets._reckon(changed, 6100.0, None)
    assert "item82-wool" in calls
    assert "item82-timber" not in calls
    assert changed[0]["prices"]["textiles"]["path_ids"] == ["timber-first"]
    assert changed[0]["prices"]["lumber"] == cold[0]["prices"]["lumber"]

    rerouted = json.loads(json.dumps(fresh))
    rerouted[0]["maker_paths"]["item82-lumber"] = path("timber-rerouted", 175)
    fresh_rerouted = json.loads(json.dumps(rerouted))
    calls.clear()
    markets._reckon(rerouted, 6100.0, None)
    assert set(calls) == {"item82-wool", "item82-timber"}
    assert rerouted[0]["prices"]["textiles"]["path_ids"] == ["timber-rerouted"]
    assert rerouted[0]["prices"]["lumber"]["path_ids"] == ["timber-rerouted"]

    # Compare actual saved order as well as all values to an independent
    # reckoning using the complete original per-pair route calculation.
    monkeypatch.setattr(markets, "_foreign_crafts",
                        lambda row, rows, radius, reach, *_stamps: real(row, rows, radius, reach))
    markets._reckon(fresh, 6100.0, None)
    assert json.dumps(changed) == json.dumps(fresh)
    markets._reckon(fresh_rerouted, 6100.0, None)
    assert json.dumps(rerouted) == json.dumps(fresh_rerouted)
