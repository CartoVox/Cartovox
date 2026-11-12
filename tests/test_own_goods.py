"""Market goods of the author's own (world/deposit_edits.py goods, world/markets.py).

The markets' goods were a fixed list, so a deposit kind of the author's own
("dragonglass") could sell only as a good already in it. An author now keeps
goods of their own -- a name, a market group, a unit, a base price and the
deposit kinds and species that yield them -- and the markets carry and price
them like any other, for the world they belong to and no other.
"""
from __future__ import annotations

import json

import pytest

from test_deposit_edits import _change, _fresh
from test_deposits import _world
from world import deposit_edits, goods, markets


GLASS = {"name": "Dragonglass blades", "group": "luxuries", "unit": "blade", "price": 14.0}


def test_goods_holds_the_listed_goods_until_a_world_installs_its_own():
    assert list(markets.GOODS) == list(markets.LISTED_GOODS)
    assert "own_glass" not in markets.GOODS and markets.GOODS.get("own_glass") is None
    row = {"id": "own_glass", "name": "glass blades", "group": "luxuries", "price": 14.0, "unit": "blade"}
    with markets.installed_goods([row]):
        assert markets.GOODS["own_glass"] == ("glass blades", "luxuries", 14.0)
        assert list(markets.GOODS)[-1] == "own_glass" and len(markets.GOODS) == len(markets.LISTED_GOODS) + 1
        assert markets.label("own_glass") == "glass blades" and markets.unit_of("own_glass") == "blade"
        assert {"id": "own_glass", "label": "glass blades", "category": "luxuries",
                "category_label": "Luxuries"} in markets.options()
        # A world with none installed inside it sees the listed goods alone.
        with markets.installed_goods(None):
            assert "own_glass" not in markets.GOODS
    assert "own_glass" not in markets.GOODS


def test_a_good_is_checked_and_kept_with_its_yields(tmp_path):
    world = _world(tmp_path)
    kind = _change(world, action="kind", kind={"name": "Dragonglass", "group": "gems", "shape": "star"})["kind"]
    good = _change(world, action="good", good={**GLASS, "deposits": [kind["id"], "obsidian"],
                                                "species": ["oak"]})["good"]
    assert good == {"id": "own_dragonglass_blades", "name": "Dragonglass blades", "group": "luxuries",
                    "price": 14.0, "unit": "blade", "deposits": ["custom_dragonglass", "obsidian"],
                    "species": ["oak"]}
    # The kind may now sell as it; and neither may be dropped while the other names it.
    _change(world, action="kind", kind={**kind, "good": good["id"]})
    with pytest.raises(ValueError):
        _change(world, action="good", id=good["id"], good=None)
    with pytest.raises(ValueError):
        _change(world, action="kind", id=kind["id"], kind=None)
    for wrong in ({**GLASS, "name": "silver"}, {**GLASS, "group": "weapons"}, {**GLASS, "price": 0},
                  {**GLASS, "species": ["basilisk"]}, {**GLASS, "deposits": ["custom_nothing"]}):
        with pytest.raises(ValueError):
            _change(world, action="good", good=wrong)
    held = deposit_edits.read(str(world))
    assert [row["id"] for row in held["goods"]] == [good["id"]]
    assert deposit_edits.own_goods(str(world)) == held["goods"]


def test_an_own_kind_yields_its_own_good_in_the_town_market(tmp_path):
    world = _world(tmp_path)
    good = _change(world, action="good", good=GLASS)["good"]
    kind = _change(world, action="kind", kind={"name": "Dragonglass", "group": "gems", "shape": "star",
                                               "good": good["id"]})["kind"]
    town = json.loads((world / "world_summary.json").read_text())["cradles"][0]
    _change(world, action="add", deposit={"mineral": kind["id"], "lat": town["lat"],
                                          "lon": town["lon"] + 0.5, "status": "worked"})
    _fresh(world)
    goods._MINERALS.clear()
    held = goods._minerals(str(world))["C1"]
    place = {"biome": "Temperate grassland", "kind": "river valley"}
    with markets.world_goods(str(world)):
        made, why = markets.goods_at(place, {"minerals": held})
        assert good["id"] in made and why[good["id"]]["deposit"]["mineral_name"] == "Dragonglass"
    # Read without the world's goods, the good is no good at all.
    made, _why = markets.goods_at(place, {"minerals": held})
    assert good["id"] not in made


def test_listed_kinds_and_species_yield_an_own_good():
    row = {"id": "own_acorn_flour", "name": "acorn flour", "group": "staples", "price": 1.4,
           "deposits": ["silver"], "species": ["oak", "cod"]}
    place = {"biome": "Temperate grassland", "kind": "river valley", "port": True}
    with markets.installed_goods([row]):
        made, why = markets.goods_at(place, {"species": {"oak": 0.8}})
        assert "own_acorn_flour" in made and why["own_acorn_flour"]["species"] == "oak"
        made, why = markets.goods_at(place, {"species": {}, "sea": {"cod": 0.9}})
        assert "own_acorn_flour" in made and why["own_acorn_flour"]["sea"]
        made, why = markets.goods_at(place, {"species": {}, "minerals": [
            {"mineral": "silver", "grade": "rich", "name": "The Seam"}]})
        assert {"silver", "own_acorn_flour"} <= set(made)
        assert why["own_acorn_flour"]["deposit"]["name"] == "The Seam"
        # A species that does not grow there yields nothing.
        made, _why = markets.goods_at(place, {"species": {"oak": 0.2}})
        assert "own_acorn_flour" not in made


def test_an_own_good_is_priced_by_its_unit():
    row = {"id": "own_glass", "name": "glass blades", "group": "luxuries", "price": 14.0, "unit": "blade"}
    with markets.installed_goods([row]):
        rows = [{"prices": {"own_glass": {"price": 14.0, "word": "fair"}, "grain": {"price": 1.0}}}]
        markets.present_prices(rows, {"name": "crowns", "per_index": 2})
        own, grain = rows[0]["prices"]["own_glass"], rows[0]["prices"]["grain"]
        assert own["suggested_currency"]["amount"] == 28.0 and own["suggested_currency"]["basis"] == "1 blade"
        # A listed good still waits for its lot.
        assert grain["suggested_currency"]["amount"] is None
        assert markets.price_line("own_glass", {"price": 14.0, "word": "fair"}) == \
            "glass blades: 14 relative index per blade (fair)"
        assert markets.clean_overrides({"edits": {"m1": {"added": ["own_glass", "own_other"]}}})[
            "edits"]["m1"]["added"] == ["own_glass"]


def test_apply_reads_the_goods_the_lore_keeps():
    row = {"id": "own_glass", "name": "glass blades", "group": "luxuries", "price": 14.0}
    lore = {"own_goods": [row], "markets": [{"id": "m1", "settlement": "C1", "supply": {"own_glass": 3}}]}
    rows = markets.apply(lore, {"edits": {"m1": {"added": ["own_glass"]}}})
    assert rows[0]["added"] == ["own_glass"] and "own_glass" in rows[0]["supply"]
    assert "own_glass" not in markets.GOODS


def test_the_route_keeps_a_good_and_offers_it_to_kinds(tmp_path):
    from studio_routes.world_actions import post_deposits
    world = _world(tmp_path)
    response = post_deposits("synthetic", str(world), {"revision": 0, "action": "good", "good": GLASS}, {})
    assert response.status == 200, response.body
    assert response.body["good"]["id"] == "own_dragonglass_blades"
    edits = response.body["deposits"]["edits"]
    assert [row["id"] for row in edits["goods"]] == ["own_dragonglass_blades"]
    assert edits["market_goods"][-1] == {"id": "own_dragonglass_blades", "label": "Dragonglass blades",
                                         "category": "luxuries", "own": True}
    assert {"id": "luxuries", "label": "Luxuries"} in edits["market_groups"]
    assert any(row["id"] == "oak" for row in edits["species"])
    undo = post_deposits("synthetic", str(world), {**response.body["undo"], "revision": 1}, {})
    assert undo.status == 200 and undo.body["deposits"]["edits"]["goods"] == []
