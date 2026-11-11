"""Coins per realm and price lists per market: an authoring scale over the markets model."""
import json

import pytest

from tests.test_markets import marketed
from world import coinage, markets


@pytest.fixture
def world(tmp_path):
    summary, lore = marketed()
    markets.apply(lore, {})
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    return str(tmp_path), lore


def test_a_realm_strikes_its_own_metals_and_buys_in_the_rest(world):
    folder, lore = world
    for realm in lore["realms"]:
        purse = coinage.coinage(folder, realm["id"])
        coins = purse["coins"]
        assert 3 <= len(coins) <= 4
        worths = [coin["worth"] for coin in coins]
        assert worths == sorted(worths, reverse=True) and worths[-1] == 1
        worked = set().union(*(set(m["supply"]) for m in lore["markets"] if m["realm_id"] == realm["id"]))
        for coin in coins:
            if not coin["bought"] and coin["rank"] != "fraction":
                assert {"gold": {"gold", "bullion"}, "silver": {"silver", "bullion"}}.get(
                    coin["metal"], {coin["metal"]}) & worked
        assert all(coin["name"] and len(coin["name"]) <= 8 for coin in coins)
        assert coinage.coinage(folder, realm["id"]) == purse


def test_amounts_are_said_in_the_largest_coins(world):
    coins = [{"name": "crown", "worth": 240, "rank": "high"}, {"name": "penny", "worth": 12, "rank": "middle"},
             {"name": "bit", "worth": 1, "rank": "low"}]
    assert coinage.in_coins(253, coins) == "1 crown, 1 penny"
    assert coinage.in_coins(5, coins) == "5 bit"
    assert coinage.in_coins(0.2, coins).startswith("less than one")


def test_a_price_list_prices_every_priced_good_and_a_travellers_costs(world):
    folder, lore = world
    market = lore["markets"][0]
    sheet = coinage.price_list(folder, market["id"])
    priced = {good for good, price in market["prices"].items() if price.get("price") is not None}
    assert {row["id"] for row in sheet["goods"]} == priced
    grain = next(row for row in sheet["goods"] if row["id"] == "grain")
    dearest = max(sheet["goods"], key=lambda row: row["index"])
    assert dearest["amount"] >= grain["amount"]
    assert {"meal", "bed", "room", "wage"} <= {row["id"] for row in sheet["costs"]}
    assert "authoring scale" in sheet["caveat"]
    text = coinage.price_list_markdown(sheet)
    assert "## Goods, by the cartload" in text and "## A traveller pays" in text
    assert coinage.price_list_csv(sheet).splitlines()[0].startswith("kind,item,price")
    with pytest.raises(LookupError):
        coinage.price_list(folder, "market_nowhere")


def test_coins_and_a_travellers_costs_are_said_in_the_readers_language(world):
    from tests.test_server_text_languages import catalog
    from world.ui_text import keys, say, sidecars
    folder, lore = world
    sheet = coinage.price_list(folder, lore["markets"][0]["id"])
    answer = sidecars(sheet)
    assert all(coin["i18n"]["describe"] for coin in answer["coinage"]["coins"])
    assert keys(answer) <= catalog()
    assert all(row["i18n"]["what"] for row in answer["costs"])
    meal = next(row for row in sheet["costs"] if row["id"] == "meal")
    assert meal["what"] == "a hot meal at an inn" and say(meal["what"], "de") == "eine warme Mahlzeit im Gasthaus"
    assert say(sheet["caveat"], "es").startswith("Una escala para escribir")
