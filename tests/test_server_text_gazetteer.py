"""Place dossiers speak the interface language (world/gazetteer.py).

A dossier's section titles, fact labels, values, notes, seasons, prompts and
connections are ``Text``: the English the brief, the exports and the tests
read, with the message each came from. The dossier route attaches the
sidecars (world/ui_text.py ``sidecars``) and the panel says them
(web/gazetteer.js ``sayAll``), so every message a dossier can send must be a
catalogue message, and each sidecar must say exactly the English beside it.
"""
import ast
import csv
import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import gazetteer
from world.ui_text import english, keys, sidecars

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def _literal_keys():
    tree = ast.parse((ROOT / "world/gazetteer.py").read_text(encoding="utf-8"))
    return {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Text"
            and node.args and isinstance(node.args[0], ast.Constant)}


def _vocabulary():
    """The fixed tables whose words a dossier sends as messages."""
    from world.biomes import BIOME_NAMES
    from world.diplomacy import LABELS
    from world.lore import culture_words, government_types
    from world.markets import LISTED_GOODS
    from world.measurements import LAND_BASIS
    from world.political_presentation import NO_REALMS_YET
    from world.route_kinds import WALL_KIND_LABELS
    tiers = {"Capital", "Regional centre", "Town", "City", "Village"}
    words = {text for senses in gazetteer.BIOME_SENSES.values() for text in senses.values()}
    return (words | set(gazetteer.BIOME_LIVING.values()) | set(BIOME_NAMES)
            | {name.lower() for name in BIOME_NAMES} | tiers | {tier.lower() for tier in tiers}
            | set(gazetteer.KIND_LABELS.values()) | {gazetteer.LANDMARK_LABEL, LAND_BASIS, NO_REALMS_YET}
            | {gazetteer.KIND_LABELS[kind].lower() for kind in ("oceans", "waters")}
            | set(LABELS.values()) | set(gazetteer.REGION_CLASS_LABELS.values())
            | {label.lower() for label in gazetteer.REGION_CLASS_LABELS.values()}
            | set(gazetteer.REGION_ROAD_LABELS.values()) | set(WALL_KIND_LABELS.values())
            | set(gazetteer._COMPASS) | set(gazetteer.SEASON_LABELS.values())
            | set(gazetteer.STATUS_LABELS.values()) | {"the town", "the city", "built ground"}
            | government_types() | culture_words() | {row[0] for row in LISTED_GOODS.values()})


def _said_fields(tree):
    """(sidecar message, the English beside it) for every sidecar in a tree."""
    if isinstance(tree, dict):
        for name, message in (tree.get("i18n") or {}).items():
            if isinstance(message, list):
                yield from ((part, tree[name][index]) for index, part in enumerate(message) if part)
            else:
                yield message, tree[name]
        for name, item in tree.items():
            if name != "i18n":
                yield from _said_fields(item)
    elif isinstance(tree, list):
        for item in tree:
            yield from _said_fields(item)


def test_every_dossier_message_is_a_catalog_message():
    literal = _literal_keys()
    assert len(literal) > 500
    assert sorted((literal | _vocabulary()) - catalog()) == []


def test_each_dossier_says_its_english_from_catalog_messages(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    from test_gazetteer import WORLD_ID, build_world
    index = gazetteer.build_gazetteer_index(str(build_world(tmp_path)))
    known, said, count = catalog(), set(), 0
    for entry in index["entries"]:
        response = dispatch_world_read_route(f"/api/worlds/{WORLD_ID}/gazetteer/entry",
                                             query={"id": [entry["id"]]}, worlds_root=str(tmp_path))
        assert response.status == 200
        dossier = json.loads(json.dumps(response.body))
        for message, field in _said_fields(dossier):
            assert english(message) == field
            said |= keys(message)
            count += 1
    assert count > 300 and len(said) > 150
    assert sorted(said - known) == []


def test_the_index_says_each_town_and_realm_line_from_catalog_messages(tmp_path):
    """A town's tier and biome and a realm's government are said in the
    reader's language in the index; the English beside them is unchanged."""
    from test_gazetteer import build_world
    index = gazetteer.build_gazetteer_index(str(build_world(tmp_path)))
    known, said = catalog(), set()
    lines = [entry for entry in index["entries"] if entry["kind"] in ("cities", "realms")]
    assert lines
    for entry in lines:
        message = entry["i18n"]["subtitle"]
        assert english(message) == entry["subtitle"]
        said |= keys(message)
    assert sorted(said - known) == []
    assert said & {"Capital", "Town", "City", "Village", "Regional centre"}


def test_a_generated_government_is_a_message_and_an_authored_one_is_not():
    assert gazetteer._government("Pass Confederacy").key == "Pass Confederacy"
    assert not hasattr(gazetteer._government("The Grey Synod"), "key")


def test_every_government_a_pressure_offers_is_listed():
    """The interpretations name their governments inline (world/lore.py);
    the list the interface translates holds each of them."""
    import re
    from world.lore import PRESSURE_GOVERNMENTS
    source = (ROOT / "world/lore.py").read_text(encoding="utf-8")
    assert set(re.findall(r'_type, \w+_title = "([^"]+)"', source)) == set(PRESSURE_GOVERNMENTS)


def test_drains_say_one_sentence_per_clause_whatever_the_town():
    world = SimpleNamespace(names={"rivers": {"R1": "varn", "R2": "Osk"}})
    known = catalog()
    for place in ("the town", "the city", "built ground", "Varnholm"):
        for area in ({"rivers": ["R1", "R2"], "culvert_km": 3, "overflow_seasons": ["spring", "autumn"],
                      "overflow_m3s": 4},
                     {"drained_rivers": ["R2"], "mean_load_m3s": 9, "wettest_season": "annual"},
                     {"culverts": True, "overflow_seasons": ["annual"], "overflow_m3s": 1}, {}):
            text = gazetteer._drains_text(world, area, -20.0, place, coastal=True)
            message = sidecars({"value": text})["i18n"]["value"]
            assert english(message) == text and text[:1].isupper()
            assert sorted(keys(message) - known) == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_panel_says_a_dossier_in_german():
    """web/gazetteer.js draws the dossier the route sent in the reader's language."""
    dossier = sidecars({
        "id": "cities:C1", "kind": "cities", "name": "Westhaven", "kind_label": gazetteer._said("Settlement"),
        "subtitle": "", "statuses": gazetteer.STATUS_LABELS,
        "sections": [gazetteer._section("place", gazetteer.Text("The place"), [
            gazetteer._fact(gazetteer.Text("Harbour"), gazetteer.Text("a working port; ships call here"))])],
        "senses": {"sight": [gazetteer.Text(gazetteer.BIOME_SENSES["Boreal forest"]["sight"])]},
    })
    script = textwrap.dedent("""
      const fs = require('fs');
      const root = process.argv[1];
      const languageModule = require(root + '/web/interface-language.js');
      const messages = JSON.parse(fs.readFileSync(root + '/web/locales/de.json')).messages;
      globalThis.__atlasInterfaceLanguage = {
        t: (key, values) => languageModule.message(messages, key, values), language: () => 'de' };
      globalThis.AtlasInterfaceLanguage = languageModule;
      const kit = require(root + '/web/gazetteer.js').renderers({});
      const dossier = JSON.parse(process.argv[2]);
      process.stdout.write(JSON.stringify({ html: kit.dossierHtml(dossier), header: kit.headerHtml(dossier),
        messages: { place: messages['The place'], port: messages['a working port; ships call here'] } }));
    """)
    result = json.loads(subprocess.run([NODE, "-e", script, str(ROOT), json.dumps(dossier)], check=True,
                                       capture_output=True, text=True).stdout)
    assert result["messages"]["place"] in result["html"] and result["messages"]["port"] in result["html"]
    assert "The place" not in result["html"] and "a working port" not in result["html"]
    assert "Siedlung" in result["header"] or "Settlement" not in result["header"]


def test_a_cultures_generated_words_and_a_goods_name_are_messages():
    # Saved lore keeps the English; the panel says these from their message.
    from world.lore import culture_way
    from world.markets import good_word
    from world.ui_text import english
    upland = culture_way("upland rain-fed farmers")
    assert upland.message() == {"key": "upland rain-fed farmers", "values": {}}
    forest = culture_way("boreal forest rain-fed farmers")
    assert english(forest.message()) == "boreal forest rain-fed farmers"
    assert forest.message()["values"]["biome"]["key"] == "boreal forest"
    assert culture_way("highland clans", "author") == "highland clans"
    assert not hasattr(culture_way("highland clans", "author"), "message")
    assert culture_way("Folk of the reed") == "Folk of the reed"
    cloth = good_word("dyed_cloth")
    assert cloth == "dyed cloth" and cloth.message()["key"] == "dyed cloth"


def test_an_authored_design_government_is_composed_from_messages():
    # "Clan and Temple Council" in English, each part a message another
    # language orders its own way; a renamed government stays as written.
    from world.government import design, design_label
    from world.ui_text import english, keys
    known = catalog()
    inputs = {"pillars": ["clan_houses", "clergy"], "authority": "council"}
    label = design(inputs)["government_type"]
    assert label == "Clan and Temple Council"
    assert english(label.message()) == label
    assert keys(label.message()) <= known
    realm = {"government": inputs, "government_type": "Clan and Temple Council"}
    assert design_label(realm).message() == label.message()
    assert gazetteer._government(realm["government_type"], realm).message() == label.message()
    renamed = {**realm, "government_type": "The Old Moot"}
    assert design_label(renamed) is None
    assert gazetteer._government("The Old Moot", renamed) == "The Old Moot"
