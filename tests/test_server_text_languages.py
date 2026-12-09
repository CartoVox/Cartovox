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


@pytest.mark.parametrize("name", ["campaign-battle.js", "campaign-board.js", "campaign-table.js", "campaign.js",
                                  "editor.js", "sculpt-river-lines.js", "world-dashboard.js",
                                  "world-exploration.js"])
def test_the_surfaces_say_the_server_text_from_its_message(name):
    source = (ROOT / "web" / name).read_text(encoding="utf-8")
    # An optional call (?.say?.(…)) says the same message; both forms count.
    assert ("AtlasInterfaceLanguage?.say(" in source
            or "AtlasInterfaceLanguage?.say?.(" in source)


def test_a_saved_force_quality_says_its_reading_from_catalog_messages():
    from tests.test_force_quality import LORE, force, run, war
    from world import force_quality
    longer = run(war(1280, 1280))
    longer["realms"][1]["name"] = "Empire of Varn"
    readings = [
        force_quality.derive(force(LORE, "foot"), LORE, None, force_quality.current_run("/nonexistent")["note"]),
        force_quality.derive(force(LORE, "fleet"), LORE, run()),
        force_quality.derive(force(LORE, "foot"), LORE, run(war(1280, 1284))),
        force_quality.derive(force(LORE, "foot"), LORE, run(war(1280, 1284, "realm_1", "realm_0"))),
        force_quality.derive(force(LORE, "foot"), LORE, longer),
        force_quality.derive(force(LORE, "guard"), LORE, run({"year": 1295, "kind": "famine", "realms": ["realm_0"]},
                                                            technology=[0, 3, 2])),
    ]
    said = set()
    for reading in json.loads(json.dumps(readings)):
        sidecar = reading["i18n"]
        assert english(sidecar["text"]) == reading["text"] and english(sidecar["label"]) == reading["label"]
        assert english(sidecar.get("note")) == reading["note"]
        said |= keys(sidecar)
    assert readings[2]["text"] == "Veterans (fought in the Varn war, 1280–1284)"
    assert sorted(said - catalog()) == []


def test_a_route_error_carries_the_message_it_was_raised_with():
    from world import campaign_battles
    from world.ui_text import error_body
    raised = ValueError(Text("A battle has at most {count} sides.", count=4))
    assert error_body(raised, str(raised)) == {
        "error": "A battle has at most 4 sides.",
        "i18n": {"error": {"key": "A battle has at most {count} sides.", "values": {"count": 4}}}}
    assert error_body(ValueError("plain"), "plain") == {"error": "plain"}
    for setup in ({"sides": []}, {"sides": [{"name": "Red", "contingents": []}, {"contingents": []}]}):
        with pytest.raises(ValueError) as caught:
            campaign_battles.setup_sides(setup, [], {})
        assert caught.value.args[0].key in catalog()


def test_the_dry_channel_check_says_its_finding_from_catalog_messages():
    import numpy as np
    from world.channel_validation import channel_height_check
    land, dry = np.ones((2, 3), dtype=bool), np.zeros((2, 3), dtype=bool)
    climbing = channel_height_check(np.array([[0., 5., 9.], [0., 0., 0.]]), land, dry, [{"id": 1, "path": [0, 1, 2]}])
    level = channel_height_check(np.array([[9., 5., 0.], [0., 0., 0.]]), land, dry, [{"id": 1, "path": [0, 1, 2]}])
    missing = channel_height_check(None, None, None, [])
    assert climbing.message == "2 dry river edges climb the delivered terrain"
    assert {result.message.key for result in (climbing, level, missing)} <= catalog()


def test_a_river_line_check_says_its_basins_and_divide_from_catalog_messages():
    from world.river_lines import _basin_label, _crossing_message
    labels = [_basin_label("The Ashwater", "the sea", False), _basin_label(None, "the sea", False),
              _basin_label(None, "a lake with no outlet", True)]
    line = _crossing_message(labels)
    assert line == ("This line crosses from the Ashwater basin into an unnamed basin draining to the sea and "
                    "another unnamed basin draining to a lake with no outlet; water can't flow uphill over the "
                    "divide, so part of it may stay dry.")
    assert english(line.message()) == line and sorted(keys(line.message()) - catalog()) == []


def test_the_sculptor_prose_names_its_buttons_as_they_read():
    """"Review & re-simulate" and "Quick look" are the buttons' own messages;
    a sentence naming them fills in the label the reader sees on them."""
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        rows = {row[0]: row for row in csv.reader(source, delimiter="\t")}
    assert [key for key in rows if "Review & re-simulate" in key] == ["Review & re-simulate"]
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert 'data-i18n="Review &amp; re-simulate">Review &amp; re-simulate</button>' in html
    assert 'data-i18n="Quick look: rain, rivers and biomes"' in html
    editor = (ROOT / "web/editor.js").read_text(encoding="utf-8")
    assert "review: editorText('Review & re-simulate'), look: editorText('Quick look')" in editor
    naming = [key for key in rows if "{review}" in key or "{look}" in key]
    assert len(naming) >= 5
    for column in range(1, 6):
        review, look = rows["Review & re-simulate"][column], rows["Quick look"][column]
        assert rows["Quick look: rain, rivers and biomes"][column].startswith(look)
        for key in naming:
            said = rows[key][column].replace("{review}", review).replace("{look}", look)
            assert ("{review}" not in key or review in said) and ("{look}" not in key or look in said)


def _journeys():
    """Day-by-day journals over every ground, road kind, climb, ford and border."""
    import numpy as np
    from world.biomes import BIOME_NAMES
    from world.route_kinds import ROAD_KIND_PRIORITY
    from world.sphere import Grid
    from world.travel_reading import _journal

    grid, shape = Grid(64, 32, 6371.0), (32, 64)
    rng = np.random.default_rng(7)
    for trial in range(2 * len(BIOME_NAMES)):
        biome = np.full(shape, trial % len(BIOME_NAMES), dtype=np.int16)
        biome[:, 40:] = rng.integers(0, len(BIOME_NAMES), (32, 24))
        roads = np.zeros(shape, bool)
        roads[:, 2 + trial % 30:] = trial % 3 != 0
        road_code = np.full(shape, trial % len(ROAD_KIND_PRIORITY), dtype=np.int16) if trial % 4 else None
        rail_code = np.where(rng.random(shape) > (0.1 if trial % 5 == 0 else 0.9), 0, -1) if trial % 2 else None
        row = int(rng.integers(0, 32))
        yield _journal([(row, col) for col in range(2, 60)], grid, mode="ship" if trial % 7 == 0 else "foot",
                       days=float(rng.integers(1, 60)), biome=biome, elevation=rng.random(shape) * 4000,
                       rivers=rng.random(shape) > 0.7, realm=rng.integers(-1, 4, shape).astype(np.int16),
                       roads=roads, runoff=rng.random(shape) * 300, land=rng.random(shape) > 0.1,
                       places=[{"name": "Arn", "row": row, "col": 20}, {"row": row, "col": 30}], factor=1,
                       realm_name=lambda value: f"Realm {value + 1}", road_code=road_code, rail_code=rail_code)


def test_every_message_the_travel_journal_can_send_is_a_catalog_message():
    from world.biomes import BIOME_NAMES
    from world.travel_reading import ROAD_KIND_WORDS
    said = set()
    for entries in _journeys():
        for entry in json.loads(json.dumps(entries)):
            # The English stays exactly what the journal always wrote.
            assert english(entry["i18n"]["title"]) == entry["title"]
            assert english(entry["i18n"]["text"]) == entry["text"]
            said |= keys(entry["i18n"])
        assert entries[-1]["text"].endswith("; journey's end.")
    assert len(said) > 40
    every = ({"Through " + name.lower() for name in BIOME_NAMES + ["open country"]}
             | {f"on {words}" for words in ROAD_KIND_WORDS.values()}
             | {f"part of the way on {words}" for words in ROAD_KIND_WORDS.values()})
    assert sorted((said | every) - catalog()) == []


def test_the_rebuild_review_says_its_reasons_and_statements_from_catalog_messages():
    import ast
    from world import local_regeneration
    from world.gallery import EDIT_KINDS
    known = catalog()
    titles = set(local_regeneration.FULL_REBUILD_TITLES.values())
    # Each reason world/edit_influence.py gives reads as the review's sentence.
    tree = ast.parse((ROOT / "world/edit_influence.py").read_text(encoding="utf-8"))
    reasons = {node.args[0].value for node in ast.walk(tree)
               if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Text"
               and isinstance(node.args[0], ast.Constant)}
    sentences = {local_regeneration._sentence(Text(reason)).key for reason in reasons}
    assert len(reasons) >= 13 and all(key[0].isupper() and key.endswith(".") for key in sentences)
    assert sorted((titles | sentences | set(EDIT_KINDS.values())) - known) == []
    keep = local_regeneration._keeps({"feature_removals": [
        {"action": "keep", "feature_type": "settlement"}, {"action": "keep", "feature_type": "road"},
        {"action": "keep", "feature_type": "road"}, {"action": "keep", "feature_type": "lake"}]})
    assert keep["statement"].startswith("This world keeps 1 town, 2 roads, 1 lake basin. To hold a place")
    assert english(keep["i18n"]["statement"]) == keep["statement"]
    assert sorted(keys(keep["i18n"]) - known) == []
    reason = local_regeneration._full_rebuild_reasons(
        {"blockers": [{"code": "too_large", "reason": Text("the edit reaches {share} of the land, more than {limit}",
                                                           share="31%", limit="15%")}]}, "")[0]
    assert reason["detail"] == "The edit reaches 31% of the land, more than 15%."
    assert english(reason["i18n"]["detail"]) == reason["detail"] and sorted(keys(reason["i18n"]) - known) == []


def test_the_area_preview_narrative_is_said_from_catalog_messages():
    from world.regions import _regional_narrative
    biome = BIOMES[3][1]
    said, lines = set(), []
    for share in (.1, .5, .9):
        lines = _regional_narrative({"land_share": share, "dominant_biome": biome,
                                     "mean_rainfall_mm": 1240, "dominant_realm": "Vel Aran"},
                                    [{"name": "Ashford"}, {"name": "Brennmoor"}])
        for line in lines:
            assert english(line.message()) == line
            said |= keys(line.message())
    # The English is what the preview always wrote.
    assert lines == ["A predominantly overland region", f"{biome} is the most common mapped ecology",
                     "Mean land rainfall is about 1,240 mm per year", "Vel Aran occupies the largest mapped share",
                     "2 named or authored features lie inside the lens"]
    assert len(said) == 8 and sorted(said - catalog()) == []
    script = f"""
      const fs=require('fs'),ui=require('./web/interface-language.js');
      const de=JSON.parse(fs.readFileSync('./web/locales/de.json','utf8')).messages;
      globalThis.__atlasInterfaceLanguage={{t:(key,values)=>ui.message(de,key,values),language:()=>'de'}};
      process.stdout.write(JSON.stringify({json.dumps([line.message() for line in lines])}
        .map(message=>ui.say(message,'unused'))));
    """
    german = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                       check=True).stdout)
    assert german[0] == "Eine überwiegend festländische Region"
    assert german[2].startswith("Der mittlere Niederschlag an Land beträgt etwa 1")
    assert german[4] == "In diesem Gebiet liegen 2 benannte oder eigene Merkmale"
