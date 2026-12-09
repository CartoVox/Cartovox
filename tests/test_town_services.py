"""A town's services and townsfolk: rules of thumb read off the world's own town."""
import json

import pytest

from tests.test_markets import marketed
from world import town_services


@pytest.fixture
def world(tmp_path):
    summary, lore = marketed()
    lore["realm_settlements"] = {"realm_a": [{"id": "C1", "name": "Aldhaven"}, {"id": "t1", "name": "Brack"},
                                             {"id": "t2", "name": "Cole"}],
                                 "realm_b": [{"id": "s2", "name": "Dunmere Market"}]}
    lore["realms"][0]["provenance"] = {"realm_owner_id": 0}
    lore["religions"] = [{"id": "religion_1", "name": "The Lamp of Westmark", "clergy_title": "Lamplighter",
                          "followers": ["Westmark"]}]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    return str(tmp_path)


def _count(sheet, kind):
    return sum(row["count"] for row in sheet["services"] if row["kind"] == kind)


def test_a_market_seat_has_more_of_everything_than_a_village_and_says_why(world):
    seat = town_services.services(world, "C1")
    village = town_services.services(world, "t1")
    assert seat["capital"] and seat["market"]["seat"]
    assert _count(seat, "inns") > _count(village, "inns") >= 1
    assert _count(seat, "smiths") >= _count(village, "smiths")
    assert all(row["why"] for row in seat["services"])
    assert seat["size"] in ("town", "city") and village["size"] in ("village", "small town", "hamlet")
    assert village["market"] == {"id": "market_C1", "name": "Aldhaven", "seat": False}
    assert "Rules of thumb" in seat["caveat"]


def test_the_temples_bear_the_realms_written_faith_and_its_clergy_lead_them(world):
    sheet = town_services.sheet(world, "C1")
    assert any("The Lamp of Westmark" in row["what"] for row in sheet["services"] if row["kind"] == "temples")
    assert any(person["role"] == "Lamplighter" for person in sheet["notables"])
    assert all(person["faith"] == "The Lamp of Westmark" for person in sheet["notables"])


def test_guilds_follow_the_goods_the_town_makes(world):
    sheet = town_services.services(world, "C1")
    goods = {row["id"] for row in sheet["goods"]}
    assert sheet["guilds"] and {row["good"] for row in sheet["guilds"]} <= goods


def test_names_come_from_the_town_tongue_the_same_each_time_and_a_roll_draws_new_folk(world):
    first = town_services.sheet(world, "C1")
    assert first["tongue"] == "vahlen"
    assert first["inns"] and all(inn["name"].startswith("The ") for inn in first["inns"])
    assert first["smithies"] and all(name.endswith("'s Forge") for name in first["smithies"])
    assert len(first["townsfolk"]) == town_services.TOWNSFOLK
    assert town_services.sheet(world, "C1") == first
    again = town_services.sheet(world, "C1", roll=1)
    assert again["notables"] == first["notables"]
    assert {row["name"] for row in again["townsfolk"]} != {row["name"] for row in first["townsfolk"]}
    everyone = [row["name"] for row in first["notables"] + first["townsfolk"]]
    assert len(set(everyone)) == len(everyone)


def test_an_unknown_place_is_refused_and_the_markdown_carries_the_sheet(world):
    with pytest.raises(LookupError):
        town_services.services(world, "t999")
    sheet = town_services.sheet(world, "t1")
    text = town_services.sheet_markdown(sheet)
    assert text.startswith(f"# {sheet['name']}") and "## Notable people" in text and "not a census" in text


def test_the_sheet_is_said_in_the_readers_language(world):
    from world.ui_text import keys, say, sidecars
    from tests.test_server_text_languages import catalog
    seat = town_services.services(world, "C1")
    answer = sidecars(seat)
    # English as before for the download; every line carries its message.
    assert all(row["i18n"]["what"] and row["i18n"]["why"] for row in answer["services"])
    assert keys(answer) <= catalog()
    inns = next(row for row in seat["services"] if row["kind"] == "inns")
    assert say(inns["what"], "de") == "Gasthäuser und Schenken"
    assert say(seat["caveat"], "fr").startswith("Des ordres de grandeur pour l’auteur")


def test_kept_roll_is_settlement_canon_and_a_preview_does_not_replace_it(world):
    from pathlib import Path
    from world.lore_override import apply_lore_overrides, save_lore_overrides, get_lore_overrides
    from world.ui_text import sidecars
    sheet = sidecars(town_services.sheet(world, 'C1', roll=3))
    keys = ('services', 'inns', 'smithies', 'guilds', 'notables', 'townsfolk', 'roll')
    roster = {key: sheet[key] for key in keys}
    roster['inns'][0]['name'] = 'The Grey Sails'
    roster['townsfolk'][0]['name'] = 'Linn Harbour'
    root = Path(world)
    lore = json.loads((root / 'world_lore.json').read_text())
    names = json.loads((root / 'world_summary.json').read_text())['names']
    save_lore_overrides(world, {'settlements': {'C1': {'town_roster': roster}}})
    applied = apply_lore_overrides(lore, get_lore_overrides(world), names)
    (root / 'world_lore.json').write_text(json.dumps(applied))
    kept = town_services.sheet(world, 'C1')
    from world.gazetteer import build_gazetteer_entry
    page = build_gazetteer_entry(world, 'cities:C1')
    assert 'The Grey Sails' in page['brief_markdown'] and 'Linn Harbour' in page['brief_markdown']
    assert kept['saved'] and kept['roll'] == 3
    assert kept['townsfolk'][0]['name'] == 'Linn Harbour'
    assert kept['services'] == sheet['services']
    assert town_services.inn_card(world, 'C1')['name'] == 'The Grey Sails'
    preview = town_services.sheet(world, 'C1', roll=4)
    assert not preview['saved'] and preview['townsfolk'] != kept['townsfolk']
    assert town_services.sheet(world, 'C1') == kept
    assert not town_services.sheet(world, 't1').get('saved')
    with pytest.raises(ValueError):
        town_services.clean_roster({**roster, 'services': [{'count': -1}]})
