"""An inn's card (world/town_services.py inn_card): what it serves and costs
in the realm's coins, who is in it, its house rule and the talk at the bar."""
import pytest

from tests.test_town_services import world  # noqa: F401  (the fixture)
from world import town_services


def test_the_card_serves_the_towns_own_goods_in_the_realms_coins(world):  # noqa: F811
    sheet = town_services.sheet(world, "C1")
    card = town_services.inn_card(world, "C1", 0)
    assert card["name"] == sheet["inns"][0]["name"] and card["place"]["name"] == sheet["name"]
    goods = {row["id"] for row in sheet["goods"]}
    poured = {row["what"] for row in card["drinks"]}
    for keys, name, _factor in town_services.DRINKS:
        if goods & set(keys):
            assert name in poured or len(poured) == 3
    assert card["fare"][0]["what"] == "the pot of the day"
    coins = {coin["name"] for coin in card["coins"]}
    assert coins and card["realm"]
    # Every price is said in the realm's own coins.
    for row in card["fare"] + card["drinks"] + card["rooms"]:
        assert row["price"] and any(name in row["price"] for name in coins)
    assert {str(row["what"]) for row in card["rooms"]} >= {"a bed in the common room"}


def test_the_innkeeper_is_the_towns_and_three_regulars_are_named_in_its_tongue(world):  # noqa: F811
    sheet = town_services.sheet(world, "C1")
    card = town_services.inn_card(world, "C1", 0)
    keeper = next(row for row in sheet["notables"] if row["role"] == "innkeeper")
    assert card["innkeeper"]["name"] == keeper["name"]
    assert len(card["regulars"]) == town_services.REGULARS
    assert all(row["name"] and row["trait"] for row in card["regulars"])
    other = town_services.inn_card(world, "C1", 1)
    assert other["innkeeper"]["role"] == "innkeeper" and other["innkeeper"]["name"] != keeper["name"]
    assert card["house_rule"] in town_services.HOUSE_RULES
    assert len(card["rumours"]) == 2 and all(card["rumours"])


def test_each_inn_is_the_same_every_time_and_an_unknown_inn_is_refused(world):  # noqa: F811
    assert town_services.inn_card(world, "C1", 0) == town_services.inn_card(world, "C1", 0)
    with pytest.raises(LookupError):
        town_services.inn_card(world, "C1", 99)


def test_the_card_downloads_as_markdown_and_is_said_in_the_readers_language(world):  # noqa: F811
    from tests.test_server_text_languages import catalog
    from world.ui_text import keys, sidecars
    card = town_services.inn_card(world, "C1", 0)
    text = town_services.inn_markdown(card)
    assert text.startswith(f"# {card['name']}")
    for heading in ("## Bill of fare", "## Rooms", "## Who is here", "## House rule", "## Rumours"):
        assert heading in text
    assert f"**{card['innkeeper']['name']}**, innkeeper" in text
    assert keys(sidecars(card)) <= catalog()


def test_city_signs_and_keepers_come_from_the_same_cards(world):  # noqa: F811
    signs = town_services.city_roster(world, 'C1')['inns']
    assert signs
    for i, sign in enumerate(signs):
        card = town_services.inn_card(world, 'C1', i)
        assert (sign['name'], sign['keeper']) == (card['name'], card['innkeeper']['name'])
