"""Economic facts agree across sources, authored edits and written views."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import markets
from world.economic_facts import sync
from world.economic_validation import check_saved_economy
from world.market_transport import connections
from world.sphere import Grid
from world.transport_facts import transport_records, write_transport_source


def edge(fid, left, right, length, kind="road"):
    return {"id": fid, "endpoints": [left, right], "length_km": length,
            "kind": kind, "source_fingerprint": fid, "connection_known": True}


def test_older_mineral_access_is_explicitly_unverified_until_recomputed(tmp_path):
    from world.deposits import RULES_VERSION
    old = {'economic_evidence_version': 1, 'markets': [{'provenance': {
        'version': markets.MARKET_RULES_VERSION, 'deposits_known': True,
        'ground_evidence': {'deposit_rules_version': RULES_VERSION - 1}}}]}
    path = tmp_path / 'world_lore.json'
    path.write_text(json.dumps(old))
    result = check_saved_economy(tmp_path)
    assert result.status == 'warning'
    assert 'earlier mineral access rules' in result.message
    assert result.evidence['current_deposit_rules'] == RULES_VERSION
    assert json.loads(path.read_text()) == old


def market(sid, raw, paths=None):
    return {"id": f"market_{sid}", "settlement": sid, "name": sid, "realm_id": sid,
            "raw_supply": raw, "supply": dict(raw), "lat": 0., "lon": 0., "port": True,
            "market_connections": paths, "towns": [], "radius_km": 3200.}


def test_access_uses_intermediate_nodes_and_keeps_physical_length_separate_from_cost():
    rows = [edge("road_1", "C1", "t1", 100), edge("sea_lane_1", "t1", "C2", 800, "sea_lane"),
            edge("railway_1", "C1", "C2", 550, "railway")]
    result = connections(rows, ["C1", "C2", "C3"], 1000)
    path = result["connections"]["C1"]["C2"]
    assert path == {"cost_km": 500., "distance_km": 900., "path_ids": ["road_1", "sea_lane_1"]}
    assert "C3" not in result["connections"]["C1"]
    assert connections(list(reversed(rows)), ["C2", "C1", "C3"], 1000) == result
    lore = {"markets": [market("C1", {}, result["connections"]["C1"]),
                        market("C2", {"tin": 2}, result["connections"]["C2"])]}
    markets.apply(lore, {})
    price = lore["markets"][0]["prices"]["tin"]
    assert price["distance_km"] == 900. and price["cost_km"] == 500.
    assert price["method"] == "mapped_path_cost" and price["path_ids"] == path["path_ids"]


def test_nearby_disconnected_ports_do_not_establish_imports_bronze_or_export_demand():
    lore = {"markets": [market("C1", {"copper": 3}, {}), market("C2", {"tin": 3}, {})]}
    markets.apply(lore, {})
    for row in lore["markets"]:
        assert "bronze" not in row["supply"]
        assert row["buys"] == []
        assert len(row["prices"]) == 1
        assert markets.realm_trade(lore, row["realm_id"])["exports"] == []


def test_craft_inputs_and_author_exceptions_recompute_and_undo_without_promoting_notes():
    row = market("C1", {"iron": 3, "coal": 1, "copper": 1, "tin": 1}, {})
    lore = {"markets": [row]}
    markets.apply(lore, {})
    assert {"steel", "bronze"} <= row["supply"].keys()
    markets.apply(lore, {"edits": {row["id"]: {"removed": ["iron", "tin"], "notes": "A fair"}}})
    assert not {"steel", "bronze", "iron", "tin"} & row["supply"].keys()
    assert row["field_status"]["famous_for"] == "generated_suggestion"
    markets.apply(lore, {"edits": {row["id"]: {"removed": ["iron"], "added": ["steel"]}}})
    assert "steel" in row["supply"] and "iron" not in row["supply"]
    resource = lore["trade"]["resources"][0]
    assert next(good for good in resource["goods"] if good["id"] == "steel")["status"] == "author"
    markets.apply(lore, {})
    assert {"steel", "bronze", "iron", "tin"} <= row["supply"].keys()
    empty = {"markets": [market("C1", {}, {})]}
    markets.apply(empty, {})
    markets.apply(empty, {"edits": {"market_C1": {"added": ["gold"]}}})
    markets.apply(empty, {})
    assert empty["markets"][0]["supply"] == {}


def test_town_seated_realm_keeps_its_own_local_goods():
    summary = {"cradles": [{"row": 1, "col": 1, "lat": 0, "lon": 0}],
               "towns": [{"row": 1, "col": 2, "lat": 0, "lon": 1, "biome": "Mediterranean woodland"},
                         {"row": 1, "col": 3, "lat": 0, "lon": 2, "kind": "steppe margin / pastoral"}],
               "names": {"cities": {"C1": "Capital", "t1": "Small Seat", "t2": "Village"}}}
    lore = {"realms": [{"id": "a", "name": "A", "capital": "Capital"},
                       {"id": "b", "name": "B", "capital": "Small Seat"}]}
    rows = markets.generated(lore, summary, {"a": ["C1"], "b": ["t1", "t2"]}, transport=[])
    own = next(row for row in rows if row["realm_id"] == "b")
    assert own["settlement"] == "t1" and own["towns"] == ["t2"]
    assert {"wine", "horses"} <= own["supply"].keys()
    assert rows[0]["towns"] == []


def routed(places, realms, roads, ground=None):
    """Markets of a small world: ``places`` id -> (lon, extra summary words),
    every one on the equator (1 degree = 106 km), joined only by ``roads``."""
    summary = {"cradles": [], "towns": [], "names": {"cities": {}}}
    for key, (lon, extra) in places.items():
        summary["cradles" if key.startswith("C") else "towns"].append({"row": 1, "col": 1, "lat": 0., "lon": lon, **extra})
        summary["names"]["cities"][key] = key
    lore = {"realms": [{"id": realm, "name": realm, "capital": seat} for realm, (seat, *_towns) in realms.items()]}
    lore["markets"] = markets.generated(lore, summary, {realm: list(keys) for realm, keys in realms.items()},
                                        summary["names"], transport=roads, ground=ground)
    markets.apply(lore, {}, summary["names"])
    return {row["id"]: row for row in lore["markets"]}


def test_towns_join_the_market_their_roads_reach_and_its_goods_are_priced_from_their_makers():
    """Towns joined their realm's nearest market by straight line and its
    goods sold at the gate: a vineyard across a strait with no lane read
    "cheap, local" at a market it had no way to reach."""
    wine = {"biome": "Mediterranean woodland"}
    by_id = routed(
        {"C1": (0., {}), "C2": (30., {}), "t1": (3., wine), "t2": (2., {"biome": "Tundra"}),
         "t3": (4., {"biome": "Cold desert"}), "t4": (25., {"biome": "Subtropical desert"})},
        {"a": ("C1", "t1", "t2", "t4"), "b": ("C2",)},
        # t1 is 320 km from its capital as the crow flies but 2,000 road-km by
        # the hill road (C2's road to it is shorter); t2 has no road at all;
        # t3, of no realm, has a road to C2 only; t4's own capital lies 5,100
        # road-km off by way of C2, beyond any market's reach.
        [edge("road_1", "C1", "t1", 2000.), edge("road_2", "C2", "t1", 1500.),
         edge("road_3", "C2", "t3", 900.), edge("road_4", "C2", "t4", 1600.)])
    capital, other = by_id["market_C1"], by_id["market_C2"]
    # Its own realm's market first, by road even where the road is long.
    assert capital["towns"] == ["t1", "t2"] and other["towns"] == ["t3", "t4"]
    ways = {**capital["collection_paths"], **other["collection_paths"]}
    assert ways["t1"] == {"cost_km": 2000., "distance_km": 2000., "path_ids": ["road_1"], "basis": "recorded_route"}
    assert ways["t2"]["basis"] == "no_recorded_route" and ways["t2"]["cost_km"] is None
    assert ways["t2"]["straight_line_km"] == pytest.approx(212.9, abs=0.1)
    assert ways["t3"]["basis"] == "recorded_route"
    assert ways["t4"]["basis"] == "recorded_route_other_realm" and ways["t4"]["cost_km"] == 1600.
    # A town's good costs its road to the seat, not nothing.
    price = capital["prices"]["wine"]
    assert (price["word"], price["method"], price["origin"], price["cost_km"]) == ("dear", "collection_path_cost", "t1", 2000.)
    assert price["path_ids"] == ["road_1"] and price["price"] > markets.GOODS["wine"][2]
    # A good whose only maker came by no route is listed, but never local.
    assert "furs" in capital["supply"]
    furs = capital["prices"]["furs"]
    assert (furs["word"], furs["method"], furs["price"], furs["origin"]) == ("unknown", "no_recorded_route", None, "t2")
    assert "furs" not in other["prices"]
    # Another market's good costs the seat's own route to its maker (here
    # through that market's seat, the only way there).
    wool = capital["prices"]["wool"]
    assert (wool["from"], wool["origin"], wool["method"], wool["word"]) == ("market_C2", "t3", "maker_path_cost", "rare")
    assert wool["path_ids"] == ["road_1", "road_2", "road_3"] and wool["cost_km"] == 4400.
    # Only the seat's own goods are local.
    assert all((price["method"] == "local") == (price["origin"] == row["settlement"])
               for row in by_id.values() for price in row["prices"].values())


def test_a_good_of_another_market_is_priced_straight_to_its_maker_not_by_way_of_that_markets_seat():
    """A good bought through another market was priced to that market's seat
    and back out to its maker: wool from a town on the road between two seats
    cost the whole road to that seat and back again: 5,000 road-km for a
    town 1,000 off."""
    by_id = routed({"C1": (0., {}), "C2": (30., {}), "t1": (10., {"biome": "Cold desert"})},
                   {"a": ("C1",), "b": ("C2", "t1")},
                   [edge("road_1", "C1", "t1", 1000.), edge("road_2", "t1", "C2", 2000.)])
    capital, other = by_id["market_C1"], by_id["market_C2"]
    assert other["towns"] == ["t1"] and capital["maker_paths"]["t1"]["path_ids"] == ["road_1"]
    assert "t1" not in other["maker_paths"] and "C1" in other["maker_paths"]
    wool = capital["prices"]["wool"]
    # From the market its maker trades at, along the road a buyer would walk.
    assert (wool["from"], wool["origin"], wool["method"]) == ("market_C2", "t1", "maker_path_cost")
    assert (wool["cost_km"], wool["distance_km"], wool["path_ids"], wool["word"]) == (1000., 1000., ["road_1"], "fair")
    # Never dearer than by way of the seat (3,000 + 2,000 road-km, "rare").
    via = capital["market_connections"]["C2"]["cost_km"] + other["collection_paths"]["t1"]["cost_km"]
    assert wool["cost_km"] < via == 5000.
    # A world saved without routes keeps the seat-to-seat proxy.
    capital["maker_paths"] = None
    markets.reckon(list(by_id.values()), 6100.)
    assert capital["prices"]["wool"]["method"] == "mapped_path_cost"


def test_a_markets_rows_say_what_its_seat_makes_and_its_realm_exports_only_its_own_ground():
    """"Local goods potential" carried the seat's name but listed the whole
    collection area, sea goods at an inland seat among them; and a realm
    listed as its "Possible exports" pearls and murex that only a port of no
    realm on another landmass brought to its market."""
    places = {"C1": (0., {"biome": "Cold desert"}), "C2": (30., {}),
              "t1": (3., {"kind": "maritime / archipelagic", "port": True, "biome": "Cold steppe"}),
              "t2": (2., {"biome": "Mediterranean woodland"})}
    summary = {"cradles": [], "towns": [], "names": {"cities": {}}}
    for key, (lon, extra) in places.items():
        summary["cradles" if key.startswith("C") else "towns"].append({"row": 1, "col": 1, "lat": 0., "lon": lon, **extra})
        summary["names"]["cities"][key] = key
    realms = {"a": ["C1", "t2"], "b": ["C2"]}
    lore = {"realms": [{"id": "a", "name": "Arden", "capital": "C1"}, {"id": "b", "name": "Brisk", "capital": "C2"}],
            "realm_settlements": {realm: [{"id": key} for key in keys] for realm, keys in realms.items()}}
    # t1, a port of no realm, reaches C1's market by the shore road.
    lore["markets"] = markets.generated(lore, summary, realms, summary["names"], transport=[
        edge("road_1", "C1", "t1", 300.), edge("road_2", "C1", "t2", 200.), edge("road_3", "C1", "C2", 3000.)])
    markets.apply(lore, {}, summary["names"])
    capital = lore["markets"][0]
    assert capital["towns"] == ["t1", "t2"] and {"horses", "wine"} <= capital["supply"].keys()
    # An inland market collects nothing from the sea, and C2, no port, can
    # land none of it: the shore town's catch is in no market's goods.
    assert not {"fish", "shells", "salt"} & capital["supply"].keys()
    assert not any("fish" in row["supply"] or row["landing_paths"] for row in lore["markets"])
    row = next(item for item in lore["trade"]["resources"] if item["market_id"] == "market_C1")
    assert row["category"] == "Market goods" and row["location"] == "C1"
    assert row["seat_goods"] == ["wool"] and row["crafts"] == ["textiles"]
    # No coastal market lands it, so it is landed at the shore town and
    # carried inland along the shore road; the market records it, never
    # collects it, and its row says so.
    assert capital["carried_inland"] == {"t1": ["fish", "salt", "shells"]} and capital["unlanded_catch"] == {}
    assert row["scope"] == {"seat": "C1", "towns": 2, "outside_realm": ["t1"], "catch_carried_inland": ["t1"]}
    fish = capital["prices"]["fish"]
    assert (fish["from"], fish["origin"], fish["method"], fish["cost_km"], fish["carried_inland"]) == (
        "market_C1", "t1", "collection_path_cost", 300., True)
    made_by = {good["id"]: good["made_by"] for good in row["goods"]}
    assert (made_by["wool"], made_by["textiles"], made_by["horses"]) == ("seat", "craft", "towns")
    assert row["use"].startswith("Goods collected at the market of C1, from C1 itself and the 2 towns that bring "
                                 "their goods to it, 1 of them outside its realm. C1 itself makes wool; made at "
                                 "the market from what is brought: woven cloth. The sea catch of 1 of its coastal "
                                 "towns is not collected here but landed at the town itself and carried inland.")
    trade = markets.realm_trade(lore, "a")
    # Its own ground: the seat's wool and cloth, its own town's wine; the
    # port of no realm's catch, carried inland, is no realm's export.
    assert {"wool", "woven cloth", "wine"} <= set(trade["exports"])
    assert not {"salt fish", "shells and shell goods", "salt", "horses"} & set(trade["exports"])
    # What only the port of no realm brings is passed on, and says from where.
    assert {"horses", "hides and leather"} <= set(trade["passed_on"]) and trade["passed_on_from"] == ["t1"]
    assert markets.realm_trade(lore, "b")["passed_on"] == []


def test_an_inland_market_collects_nothing_from_the_sea_and_buys_its_ports_catch_where_it_is_landed():
    """Inland seats listed pearls, coral and murex as goods collected at
    their market (17 of 29 on the compact test world), brought by their
    ports. A coastal town of an inland market now lands its catch at the
    coastal market it reaches most cheaply, and the inland market buys it
    there, priced along its own route to the town that catches it; where no
    coastal market is within reach the catch is landed at the town and
    carried inland, and only a town no market reaches trades none of it."""
    ground = {"species_known": True, "sea_known": True, "deposits_known": False, "places": {
        "t1": {"sea": {"pearl_oyster": 0.9}}, "t2": {"sea": {"murex": 0.9}}, "t3": {"sea": {"coral": 0.9}}}}
    port = {"port": True, "kind": "maritime / archipelagic"}
    places = {"C1": (0., {}), "C2": (30., {"port": True}), "C3": (-40., {}),
              "t1": (12., port), "t2": (-25., port), "t3": (-5., port)}
    realms = {"a": ("C1", "t1", "t2", "t3"), "b": ("C2",), "c": ("C3",)}
    # t1 is 2,000 road-km from its own seat and half that by sea lane (500)
    # from C2's harbour; t2's roads go to its seat and to C3, another inland
    # seat, and no coastal market lies within reach of it (5,500
    # road-equivalent km to C2); t3 has no recorded route at all.
    roads = [edge("road_1", "C1", "t1", 2000.), edge("sea_lane_1", "t1", "C2", 1000., "sea_lane"),
             edge("road_2", "C1", "t2", 3000.), edge("road_3", "C3", "t2", 2000.)]
    by_id = routed(places, realms, roads, ground)
    inland, harbour, other = by_id["market_C1"], by_id["market_C2"], by_id["market_C3"]
    assert inland["towns"] == ["t1", "t2", "t3"] and harbour["towns"] == [] and other["towns"] == []
    assert inland["collection_paths"]["t3"]["basis"] == "no_recorded_route"
    sea = {good for good, value in markets.GOODS.items() if value[1] == "sea"}
    assert not sea & inland["supply"].keys() and not sea & inland["goods_evidence"].keys()
    assert not sea & other["supply"].keys()
    # t1's catch is landed at C2, the coastal market its own sea lane reaches.
    assert harbour["landing_paths"] == {"t1": {"cost_km": 500., "distance_km": 1000., "path_ids": ["sea_lane_1"],
                                               "basis": "recorded_route"}}
    assert {"pearls", "shells"} <= harbour["supply"].keys()
    assert [item["settlement"] for item in harbour["goods_evidence"]["pearls"]] == ["t1"]
    assert harbour["provenance"]["scope"] == {"settlements": ["C2"], "landed": ["t1"]}
    # Bought there, along the inland seat's own road to the town that dives
    # for them, and named so: the maker, then the market it lands them at.
    pearls = inland["prices"]["pearls"]
    assert (pearls["from"], pearls["origin"], pearls["method"], pearls["landed"]) == ("market_C2", "t1", "maker_path_cost", True)
    assert (pearls["cost_km"], pearls["path_ids"], pearls["word"]) == (2000., ["road_1"], "dear")
    assert "carried_inland" not in pearls
    assert "t1" in inland["maker_paths"] and "t2" not in inland["maker_paths"]
    item = next(item for item in inland["buys"] if item["good"] == "pearls")
    assert markets.supplier(item, {"t1": "Pearlhithe", "C2": "Harbour"}) == "from Pearlhithe, which lands its catch at C2"
    # t2's murex reaches no coastal market: it is landed at t2 and carried
    # inland, held in no market's goods, and bought by its own market along
    # the road its goods come by and by C3 along C3's own road to it.
    assert list(inland["carried_inland"]) == ["t2"] and "purple_dye" in inland["carried_inland"]["t2"]
    assert not any("purple_dye" in row["supply"] for row in by_id.values())
    dye = inland["prices"]["purple_dye"]
    assert (dye["from"], dye["origin"], dye["method"], dye["carried_inland"]) == (
        "market_C1", "t2", "collection_path_cost", True)
    assert (dye["cost_km"], dye["path_ids"], dye["word"]) == (3000., ["road_2"], "dear") and "landed" not in dye
    dye = other["prices"]["purple_dye"]
    assert (dye["from"], dye["origin"], dye["method"], dye["carried_inland"]) == (
        "market_C1", "t2", "maker_path_cost", True)
    assert (dye["cost_km"], dye["path_ids"]) == (2000., ["road_3"])
    assert "purple_dye" not in harbour["prices"]
    item = next(item for item in inland["buys"] if item["good"] == "purple_dye")
    assert markets.supplier(item, {"t2": "Murexby", "C1": "Inholm"}) == "from Murexby, landed there and carried inland"
    # t3, which no market reaches by recorded route, trades its coral
    # nowhere: no market holds or prices it.
    assert list(inland["unlanded_catch"]) == ["t3"] and "coral" in inland["unlanded_catch"]["t3"]
    assert not any("coral" in row["supply"] or "coral" in row["prices"] for row in by_id.values())
    assert harbour["unlanded_catch"] == {} == harbour["carried_inland"]
    # Every town keeps its name for its catch, among its own market's
    # towns', and no market is famous for a catch it does not hold.
    assert {item["settlement"] for item in inland["specialties"]} == {"t1", "t2", "t3"}
    assert inland["famous_for"] == "" and harbour["famous_for"] != ""
    assert other["famous_for"] not in {item["name"] for item in inland["specialties"]}
    # Every output names each specialty alike.
    lore = {"markets": list(by_id.values())}
    notes = {item["settlement"]: markets.catch_note(lore, item) for item in inland["specialties"]}
    assert notes == {"t1": "landed at C2", "t2": "landed at t2 and carried inland", "t3": markets.NOT_TRADED}
    trade = markets.realm_trade(lore, "a")
    assert trade["untraded_specialties"] == [item["name"] for item in inland["specialties"]
                                             if item["settlement"] == "t3"]
    # The carried catch is its realm's own ground, dear at C3: an export.
    assert markets.label("purple_dye") in trade["exports"] and markets.label("coral") not in trade["exports"]
    from world.economic_facts import resource_views
    use = next(row["use"] for row in resource_views(lore["markets"]) if row["market_id"] == "market_C1")
    assert ("The sea catch of 3 of its coastal towns is not collected here: 1 lands it at a coastal market; 1 lands "
            "it at home, whence it is carried inland; no market is within reach of the other 1 by recorded route, "
            "so its catch is not traded.") in use
    # Striking the pearls from the market that lands them takes t1's specialty.
    markets.apply(lore, {"edits": {"market_C2": {"removed": ["pearls"]}}})
    assert {item["settlement"] for item in lore["markets"][0]["specialties"]} == {"t2", "t3"}
    use = next(row["use"] for row in resource_views(lore["markets"]) if row["market_id"] == "market_C2")
    assert use.startswith("Goods collected at the market of C2, from C2 alone, and the sea catch of 1 coastal town "
                          "whose own market is inland.")
    # A world saved without routes lands it at the nearest coastal market
    # by straight line, and says so.
    summary = {"cradles": [], "towns": [], "names": {"cities": {}}}
    for key, (lon, extra) in places.items():
        summary["cradles" if key.startswith("C") else "towns"].append({"row": 1, "col": 1, "lat": 0., "lon": lon, **extra})
        summary["names"]["cities"][key] = key
    legacy = markets.generated({"realms": [{"id": realm, "name": realm, "capital": seat}
                                           for realm, (seat, *_towns) in realms.items()]},
                               summary, {realm: list(keys) for realm, keys in realms.items()}, summary["names"],
                               ground=ground)
    landed = next(row for row in legacy if row["id"] == "market_C2")["landing_paths"]
    assert sorted(landed) == ["t1", "t2", "t3"] and {way["basis"] for way in landed.values()} == {"straight_line_proxy"}
    # With no coastal market at all, it is carried inland by straight line:
    # its own market along the town's way in, another by way of its seat.
    summary["cradles"][1]["port"] = False
    lore = {"realms": [{"id": realm, "name": realm, "capital": seat} for realm, (seat, *_towns) in realms.items()]}
    lore["markets"] = markets.generated(lore, summary, {realm: list(keys) for realm, keys in realms.items()},
                                        summary["names"], ground=ground)
    markets.apply(lore, {}, summary["names"])
    legacy = {row["id"]: row for row in lore["markets"]}
    assert sorted(legacy["market_C1"]["carried_inland"]) == ["t1", "t2", "t3"]
    assert not any(row["landing_paths"] or row["unlanded_catch"] for row in legacy.values())
    coral = legacy["market_C1"]["prices"]["coral"]
    assert (coral["origin"], coral["method"], coral["carried_inland"]) == ("t3", "straight_line_proxy", True)
    coral = legacy["market_C3"]["prices"]["coral"]
    assert (coral["from"], coral["origin"], coral["method"], coral["carried_inland"]) == (
        "market_C1", "t3", "straight_line_proxy", True)


def test_bronze_is_cast_where_copper_and_tin_workings_meet_not_where_their_markets_do():
    """Copper and tin were tested market seat to market seat: two workings
    600 road-km apart made no bronze because their markets lay 3,200 apart."""
    ground = {"species_known": False, "deposits_known": True, "places": {
        "t1": {"minerals": [{"mineral": "copper", "name": "Red Hill"}]},
        "t2": {"minerals": [{"mineral": "tin", "name": "Grey Pit"}]}}}

    def world(between):
        return routed({"C1": (0., {}), "C2": (30., {}), "t1": (12., {}), "t2": (18., {})},
                      {"a": ("C1", "t1"), "b": ("C2", "t2")},
                      [edge("road_1", "C1", "t1", 1300.), edge("road_2", "t1", "t2", between),
                       edge("road_3", "t2", "C2", 1300.)], ground)

    by_id = world(600.)
    capital, other = by_id["market_C1"], by_id["market_C2"]
    assert capital["market_connections"]["C2"]["cost_km"] == 3200. > markets.BRONZE_REACH_KM
    assert capital["bronze_paths"] == other["bronze_paths"] == [
        {"copper": "t1", "tin": "t2", "cost_km": 600., "distance_km": 600., "path_ids": ["road_2"], "basis": "mapped_path_cost"}]
    assert "bronze" in capital["supply"] and "bronze" in other["supply"]
    # Cast at the market's own working with the other metal brought to it.
    assert (capital["prices"]["bronze"]["cost_km"], capital["prices"]["bronze"]["path_ids"]) == (1900., ["road_1", "road_2"])
    assert (other["prices"]["bronze"]["cost_km"], other["prices"]["bronze"]["path_ids"]) == (1900., ["road_3", "road_2"])
    by_id = world(1600.)
    assert not any("bronze" in row["supply"] or row["bronze_paths"] for row in by_id.values())


def test_a_craft_or_bronze_of_another_market_is_priced_straight_to_the_workings_that_make_it():
    """A craft or bronze bought from another market went to that market's
    seat and back out to the workings: sawn lumber from a forest town on the
    road between two seats cost the whole road to the far seat and back
    (4,000 road-km, "rare") for a town 2,000 off; bronze went by way of the
    seat that casts it."""
    forest = {"biome": "Temperate rainforest"}
    by_id = routed({"C1": (0., {}), "C2": (30., {}), "t1": (20., forest)},
                   {"a": ("C1",), "b": ("C2", "t1")},
                   [edge("road_1", "C1", "t1", 2000.), edge("road_2", "t1", "C2", 1000.)])
    capital, other = by_id["market_C1"], by_id["market_C2"]
    assert "lumber" in other["supply"] and "timber" not in capital["supply"]
    lumber = capital["prices"]["lumber"]
    # Along the road to the forest it is sawn from, not to C2 and back.
    assert (lumber["from"], lumber["origin"], lumber["method"]) == ("market_C2", "t1", "maker_path_cost")
    assert (lumber["cost_km"], lumber["path_ids"], lumber["word"]) == (2000., ["road_1"], "dear")
    via = capital["market_connections"]["C2"]["cost_km"] + other["collection_paths"]["t1"]["cost_km"]
    assert lumber["cost_km"] < via == 4000.
    # The dossier and the codex name the forest town, then its market.
    row = next(item for item in capital["buys"] if item["good"] == "lumber")
    assert markets.supplier(row, {"t1": "Fernholt", "C2": "Brisk"}) == "from Fernholt, which trades at C2"
    assert markets.supplier(row, {"t1": "Fernholt"}, lambda name: f"[[{name}]]") == "from Fernholt, which trades at [[C2]]"
    assert markets.supplier(dict(row, origin="C2"), {"C2": "C2"}) == "from C2"
    from world.economic_facts import resource_views
    use = next(item["use"] for item in resource_views(list(by_id.values())) if item["market_id"] == "market_C2")
    assert use.startswith("Goods collected at the market of C2, from C2 itself and the 1 town that brings its goods to it.")
    # A world saved without routes still goes by way of the seat.
    capital["maker_paths"] = None
    markets.reckon(list(by_id.values()), 6100.)
    assert capital["prices"]["lumber"]["method"] == "mapped_path_cost"
    assert capital["prices"]["lumber"]["path_ids"] == ["road_1", "road_2", "road_2"]

    # Bronze: C3, a seat 500 road-km from C2's tin working, buys the bronze
    # cast there with C1's copper hauled 600 road-km to it.
    ground = {"species_known": False, "deposits_known": True, "places": {
        "t1": {"minerals": [{"mineral": "copper", "name": "Red Hill"}]},
        "t2": {"minerals": [{"mineral": "tin", "name": "Grey Pit"}]}}}
    by_id = routed({"C1": (0., {}), "C2": (30., {}), "C3": (60., {}), "t1": (12., {}), "t2": (18., {})},
                   {"a": ("C1", "t1"), "b": ("C2", "t2"), "c": ("C3",)},
                   [edge("road_1", "C1", "t1", 1300.), edge("road_2", "t1", "t2", 600.),
                    edge("road_3", "t2", "C2", 1300.), edge("road_4", "C3", "t2", 500.)], ground)
    assert "bronze" not in by_id["market_C3"]["supply"]
    bronze = by_id["market_C3"]["prices"]["bronze"]
    assert (bronze["from"], bronze["origin"], bronze["method"]) == ("market_C2", "t2", "maker_path_cost")
    assert (bronze["cost_km"], bronze["path_ids"], bronze["word"]) == (1100., ["road_4", "road_2"], "fair")
    # By way of C2's seat it was 1,800 road-km there and 1,900 on.
    assert by_id["market_C3"]["market_connections"]["C2"]["cost_km"] == 1800.
    # The markets that cast it keep their own way to it.
    assert by_id["market_C1"]["prices"]["bronze"]["path_ids"] == ["road_1", "road_2"]


def test_resource_views_and_prompts_share_market_goods_and_keep_authored_replacements():
    lore = {"markets": [market("C1", {"iron": 2}, {})],
            "realms": [{"id": "C1", "name": "Realm", "capital": "C1"}],
            "author_questions": [{"id": "decision_C1_exchange", "realm_id": "C1"}]}
    markets.apply(lore, {})
    resource = lore["trade"]["resources"][0]
    assert [good["id"] for good in resource["goods"]] == ["iron"]
    question = lore["author_questions"][0]
    assert question["measured_evidence"] == [{"label": "Recorded capital", "value": "C1", "source": "realm.capital"}]
    assert question["modelled_context"][0]["value"] == resource["name"]
    assert all(item["status"] == "modelled" for option in lore["realms"][0]["government_alternatives"]
               for item in option["evidence"] if item["source"] == "trade.resources")
    authored = [{"realm_id": "C1", "name": "Moon-metal", "location": "C1"}]
    lore["trade"].update(resources=authored, field_status={"resources": "author"})
    lore["realms"][0].update(government_alternatives=[{"type": "My Council"}],
                              field_status={"government_alternatives": "author"})
    sync(lore)
    assert lore["trade"]["resources"] == authored
    assert lore["realms"][0]["government_alternatives"] == [{"type": "My Council"}]
    assert question["modelled_context"][0]["status"] == "author"


@pytest.fixture
def saved_economy(tmp_path):
    grid = Grid(8, 4, 3200.)
    source = SimpleNamespace(roads=[np.array([[1, 0], [1, 7]])], road_ends=[["C1", "C2"]])
    names = {"cities": {"C1": "C1", "C2": "C2"}}
    write_transport_source(tmp_path, source, grid, names)
    access = connections(transport_records(source, names, grid=grid), names["cities"], markets.REACH_KM)
    rows = [market("C1", {"iron": 2}, access["connections"]["C1"]),
            market("C2", {"coal": 1}, access["connections"]["C2"])]
    for row in rows:
        row["provenance"] = {"version": markets.MARKET_RULES_VERSION}
        row["transport_basis"] = {k: v for k, v in access.items() if k != "connections"}
        row["goods_evidence"] = {k: [{"settlement": row["settlement"], "weight": v}] for k, v in row["raw_supply"].items()}
    lore = {"markets": rows}
    markets.apply(lore, {})
    for file, value in {"world_lore.json": lore, "world_config.json": {"radius_km": 3200., "save_json": False}}.items():
        (tmp_path / file).write_text(json.dumps(value))
    assert check_saved_economy(tmp_path).status == "pass"
    return tmp_path


@pytest.mark.parametrize("corrupt", [
    lambda lore: lore["markets"][0]["raw_supply"].update(iron=900),
    lambda lore: lore["markets"][0]["prices"]["coal"].update(distance_km=3),
    lambda lore: lore["markets"][0]["market_connections"].clear(),
    lambda lore: lore["markets"][0]["supply"].update(steel=1),
    lambda lore: lore["markets"][0].update(added=["gold"]),
    lambda lore: lore["trade"]["resources"][0].update(name="Invented surplus"),
])
def test_saved_market_contradictions_fail_the_publication_check(saved_economy, corrupt):
    path = saved_economy / "world_lore.json"
    lore = json.loads(path.read_text())
    corrupt(lore)
    path.write_text(json.dumps(lore))
    result = check_saved_economy(saved_economy)
    assert result.status == "error", result



def test_local_market_validation_keeps_only_independently_checked_habitats(tmp_path, monkeypatch):
    from tests.professionalization_world import build_professionalization_world
    from world import economic_validation, goods, market_transport
    from world.lore_override import reapply_to_world
    from world.publication_cache import _receipt

    root = build_professionalization_world(tmp_path)
    habitats = root / "test-habitats.json"
    habitats.write_text(json.dumps({"C1": {"wheat": .8}, "s1": {"barley": .8}}))

    def read_ground(world_dir, places, **_kwargs):
        fields = json.loads(habitats.read_text())
        return {"species_known": True, "sea_known": True, "deposits_known": True,
                "places": {key: {"species": fields.get(key, {})} for key in places},
                "evidence": {"deposit_rules_version": markets_deposit_rules, "missing": []}}

    from world.deposits import RULES_VERSION as markets_deposit_rules
    monkeypatch.setattr(goods, "read", read_ground)
    monkeypatch.setattr(market_transport, "saved_records", lambda *_: [])
    monkeypatch.setattr(economic_validation, "saved_records", market_transport.saved_records)
    reapply_to_world(str(root))
    check = economic_validation.check_saved_economy
    expected = check(root).to_dict()
    assert expected["status"] == "pass", expected

    produce, calls = markets.goods_at, []

    def count(row, evidence, **flags):
        calls.append(evidence.get("species"))
        return produce(row, evidence, **flags)

    monkeypatch.setattr(markets, "goods_at", count)
    pending = []
    cache = root / ".stage-cache" / "check-market-habitats.json"
    assert check(root, prime=pending).to_dict() == expected
    cold = len(calls)
    assert cold >= 2 and not cache.exists()
    assert len(pending) == 1 and not pending[0].read
    pending[0].save()  # The publication seal performs this step.
    calls.clear()
    # First local check after a full output, without a prior local run.
    assert check(root, local=True).to_dict() == expected
    assert calls == []
    bytes_before = cache.read_bytes()
    pending.clear()
    assert check(root, prime=pending).to_dict() == expected
    assert len(calls) == cold and cache.read_bytes() == bytes_before
    assert not pending[0].old
    calls.clear()

    data = json.loads(cache.read_text())
    key, record = next(iter(data["entries"].items()))
    record["value"][0] = 27
    record["digest"] = _receipt(data["identity"], key, record["value"])
    cache.write_text(json.dumps(data))
    assert check(root, local=True).to_dict() == expected
    assert len(calls) == 1

    path = root / "world_lore.json"
    original = path.read_text()
    lore = json.loads(original)
    for rows in (list(reversed(lore["markets"])), lore["markets"][1:],
                 [{**lore["markets"][0], "added": ["iron"]}, *lore["markets"][1:]]):
        path.write_text(json.dumps({**lore, "markets": rows}))
        calls.clear()
        actual = check(root, local=True).to_dict()
        assert calls == []
        assert actual == check(root).to_dict()
        assert actual["status"] == "error"
    path.write_text(original)
    habitats.write_text(json.dumps({"C1": {"wheat": .8}, "s1": {"grape": .9}}))
    calls.clear()
    actual = check(root, local=True).to_dict()
    assert calls == [{"grape": .9}]
    assert actual == check(root).to_dict()
    assert actual["status"] == "error"
    assert "source settlements and ground" in str(actual)

def test_ground_evidence_ignores_folder_and_workers_but_not_planet_radius(saved_economy):
    lore_path = saved_economy / "world_lore.json"
    config_path = saved_economy / "world_config.json"
    lore = json.loads(lore_path.read_text())
    for row in lore["markets"]:
        row["provenance"]["ground_evidence"] = {"source_files": {}, "ground_settings": {"radius_km": 3200.}}
    lore_path.write_text(json.dumps(lore))
    assert check_saved_economy(saved_economy).status == "pass"
    config = json.loads(config_path.read_text())
    config.update(out_dir="/somewhere/else", climate_workers=4)
    config_path.write_text(json.dumps(config))
    assert check_saved_economy(saved_economy).status == "pass"
    config_path.write_text(json.dumps(dict(config, radius_km=6371.)))
    result = check_saved_economy(saved_economy)
    assert result.status == "error" and "planet radius" in json.dumps(result.evidence)


@pytest.mark.parametrize("version,status", [(1, "warning"), (None, "error"), (999, "error")])
def test_older_goods_rules_are_explicitly_unverified_and_unknown_rules_rejected(saved_economy, version, status):
    path = saved_economy / "world_lore.json"
    lore = json.loads(path.read_text())
    for row in lore["markets"]:
        row["provenance"]["version"] = version
    path.write_text(json.dumps(lore))
    result = check_saved_economy(saved_economy)
    assert result.status == status
    if status == "warning":
        assert "earlier goods rules" in result.message


def test_missing_habitat_evidence_is_explicit_for_legacy_and_fatal_for_fresh_publication(tmp_path):
    from world.goods import read
    from world.override import _reckon_goods
    np.savez(tmp_path / "world_data.npz", elevation=np.zeros((4, 8)))
    places = {"C1": {"row": 1, "col": 0, "lat": 22.5, "lon": -157.5}}
    result = read(str(tmp_path), places)
    assert not result["species_known"] and result["evidence"]["missing"]
    summary = {"cradles": list(places.values()), "names": {"cities": {"C1": "Ash"}}}
    with pytest.raises(ValueError, match="species evidence"):
        _reckon_goods(str(tmp_path), {}, summary, {"a": ["C1"]}, summary["names"], {}, 3200.)
