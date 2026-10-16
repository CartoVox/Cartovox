"""Text the server writes follows the interface language (world/ui_text.py).

The battle simulator's account and modifiers, the board's first lanes and
the Simulation health checks are written in Python. Each sentence is a
``Text``: the English as before, for exports, saved files and tests, with
the message it came from carried beside it so the client says it in the
reader's language. A message the catalog lacks would stay English, so
every key the server can send must be a catalog message.
"""
import csv
import json
from pathlib import Path
import subprocess

import pytest

from world import battle_sim, campaign_board
from world.biomes import BIOMES
from world.ui_text import Joined, Text, and_list, english, kept, keys, messages

ROOT = Path(__file__).resolve().parents[1]


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t")}


def test_text_is_its_english_and_remembers_its_message():
    place = Text("by {place}", place="Westhaven")
    line = Text("{sides} met {enemy} {place}.", sides=and_list(["Red", "Green"]), enemy="Blue", place=place)
    assert line == "Red and Green met Blue by Westhaven." and isinstance(line, str)
    assert json.dumps({"narrative": line}) == '{"narrative": "Red and Green met Blue by Westhaven."}'
    message = line.message()
    assert message["key"] == "{sides} met {enemy} {place}."
    assert message["values"]["place"] == {"key": "by {place}", "values": {"place": "Westhaven"}}
    assert message["values"]["sides"]["key"] == "{first} and {second}"
    both = Joined([line, Text("They fled.")], " ")
    assert both == "Red and Green met Blue by Westhaven. They fled."
    record = {"text": both, "plain": "as it is"}
    sidecar = messages(record, ("text", "plain"))
    assert set(sidecar) == {"text"} and english(sidecar["text"]) == both
    assert messages({"plain": "x"}, ("plain",)) is None
    assert keys(sidecar) == {"{sides} met {enemy} {place}.", "{first} and {second}", "by {place}", "They fled."}


def test_a_saved_sidecar_is_kept_only_while_its_field_still_says_it():
    lane = {"title": Text("Ideas")}
    lane["i18n"] = messages(lane, ("title",))
    saved = json.loads(json.dumps(lane))
    assert kept(saved, ("title",)) == {"title": {"key": "Ideas", "values": {}}}
    assert kept({**saved, "title": "Rumours"}, ("title",)) is None
    board = campaign_board.clean({"lanes": [{**saved, "id": "lane_ideas"}, {"id": "x", "title": "Mine"}], "cards": []})
    assert board["lanes"][0]["i18n"]["title"]["key"] == "Ideas" and "i18n" not in board["lanes"][1]
    renamed = campaign_board.clean({"lanes": [{**saved, "id": "lane_ideas", "title": "Rumours"}], "cards": []})
    assert "i18n" not in renamed["lanes"][0]
    fresh = campaign_board.empty()["lanes"]
    assert [english(lane["i18n"]["title"]) for lane in fresh] == [lane["title"] for lane in fresh]


def _army(name, role="attack", quality="regular", **units):
    return {"id": name.lower(), "name": name, "role": role,
            "contingents": [{"id": f"{name}-k", "quality": quality,
                             "units": {key: units.get(key, 0) for key in battle_sim.ARMY_UNITS}}]}


def _fleet(name, role="attack", **units):
    return {"id": name.lower(), "name": name, "role": role,
            "contingents": [{"id": f"{name}-k", "quality": "veteran",
                             "units": {key: units.get(key, 0) for key in battle_sim.FLEET_UNITS}}]}


OPEN = {"at_sea": False, "ground": "flat", "cover": "open", "river": None, "label": "open ground"}
LAND = [_army("Red", quality="raw", infantry=1500, archers=400, cavalry=300, siege=30),
        _army("Blue", role="defend", quality="elite", infantry=800, archers=200, cavalry=100)]
SEA = [_fleet("Gulls", warships=12, transports=4, crew=900, marines=300),
       _fleet("Kraken", role="defend", warships=9, crew=700, marines=200)]


def _said(value):
    found = set()
    if isinstance(value, dict):
        if isinstance(value.get("i18n"), dict):
            found |= keys(value["i18n"])
        for item in value.values():
            found |= _said(item)
    elif isinstance(value, list):
        for item in value:
            found |= _said(item)
    return found


BATTLES = [
    (LAND, OPEN, {"condition": "clear"}, {}),
    (LAND, {**OPEN, "cover": "forest"}, {"condition": "rain"}, {"ambush": "red", "night": True}),
    (LAND, {**OPEN, "cover": "marsh", "settlement": {"name": "Westhaven"}}, {"condition": "storm"}, {"ford": True}),
    (LAND, {**OPEN, "ground": "steep"}, {"condition": "snow"}, {"fortification": "castle"}),
    (LAND, {**OPEN, "ground": "hills", "river": {"drainage_km2": 9000}}, {"condition": "fog"},
     {"ford": True, "night": True}),
    (LAND, {**OPEN, "cover": "ice"}, {"condition": "heat", "wind_ms": 15.0}, {"fortification": "field", "night": True}),
    (LAND, OPEN, {"condition": "clear", "wind_ms": 14.0}, {"fortification": "town"}),
    (SEA, {"at_sea": True, "water": "sea"}, {"condition": "clear", "sea_state": "calm"}, {}),
    (SEA, {"at_sea": True, "water": "lake"}, {"condition": "fog", "sea_state": "rough"}, {"night": True}),
    (SEA, {"at_sea": True, "water": "sea"}, {"condition": "storm", "sea_state": "gale"}, {"ambush": "gulls"}),
]


def test_every_message_a_battle_can_send_is_a_catalog_message():
    messages_known = catalog()
    said = set()
    for index, (sides, place, weather, options) in enumerate(BATTLES):
        for seed in range(1, 9):
            result = battle_sim.resolve(sides, place, weather, options, seed + 31 * index)
            assert english(result["i18n"]["narrative"]) == result["narrative"]
            for row in result["modifiers"]:
                assert english(row["i18n"]["text"]) == row["text"] and english(row["i18n"]["why"]) == row["why"]
            summary = battle_sim.player_summary(result, place, "Day 3" if seed % 2 else "")
            said |= _said(result) | keys(summary.message())
    assert len(said) > 120
    # Names the simulator reads from tables say themselves too.
    said |= {name for _key, name, *_rest in BIOMES} | {row["label"] for row in battle_sim.QUALITY.values()}
    assert sorted(said - messages_known) == []


def test_the_client_says_a_message_in_the_reader_language_or_its_english():
    line = Text("Losses: {list}.", list=Joined([Text("{side} {losses} ({severity})", side="Red", losses="1,200",
                                                     severity=Text("heavy"))], "; "))
    script = f"""
      const fs=require('fs'),ui=require('./web/interface-language.js');
      const sidecar={json.dumps(line.message())};
      const english=ui.say(sidecar,'unused');
      const de=JSON.parse(fs.readFileSync('./web/locales/de.json','utf8')).messages;
      globalThis.__atlasInterfaceLanguage={{t:(key,values)=>ui.message(de,key,values)}};
      process.stdout.write(JSON.stringify([english,ui.say(sidecar,'unused'),ui.say(undefined,'As written'),
        ui.say({{join:['a',{{key:'heavy',values:{{}}}}],separator:' / '}})]));
    """
    result = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                       check=True).stdout)
    assert result == [str(line), "Verluste: Red 1,200 (schwer).", "As written", "a / schwer"]


def test_a_health_report_says_every_check_from_catalog_messages(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.health import build_saved_simulation_health
    report = json.loads(json.dumps(build_saved_simulation_health(str(build_professionalization_world(tmp_path)))))
    assert english(report["i18n"]["summary"]) == report["summary"]
    said = keys(report["i18n"])
    for check in report["checks"]:
        for field, message in (check.get("i18n") or {}).items():
            assert english(message) == check[field], (check["id"], field)
        said |= _said(check)
    assert sum(bool(check.get("i18n")) for check in report["checks"]) >= 0.9 * len(report["checks"])
    assert sorted(said - catalog()) == []


@pytest.mark.parametrize("name", ["campaign-battle.js", "campaign-board.js", "world-dashboard.js"])
def test_the_surfaces_say_the_server_text_from_its_message(name):
    source = (ROOT / "web" / name).read_text(encoding="utf-8")
    assert "AtlasInterfaceLanguage?.say(" in source
