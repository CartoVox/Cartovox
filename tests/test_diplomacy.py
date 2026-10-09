"""Relations between realms (F-3 diplomacy): a stance for every pair, vassalage, and what follows it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import diplomacy


def realms():
    return [
        {"id": "realm_1", "name": "Grimvhorzad", "culture_id": "c1", "rivals": ["Herewald"], "allies": []},
        {"id": "realm_2", "name": "Herewald", "culture_id": "c2", "rivals": ["Grimvhorzad"], "allies": ["Daitanbo"]},
        {"id": "realm_3", "name": "Daitanbo", "culture_id": "c3", "rivals": [], "allies": ["Herewald"]},
        {"id": "realm_4", "name": "Burgzad", "culture_id": "c1", "rivals": [], "allies": []},
    ]


def stance(lore, a, b):
    return next(row["stance"] for row in lore["diplomacy"]["pairs"] if {row["a"], row["b"]} == {a, b})


def test_the_worlds_own_relations_come_from_borders_alliances_and_peoples():
    table = diplomacy.generated(realms())
    assert table["realm_1|realm_2"] == "rivalry"           # a shared border
    assert table["realm_2|realm_3"] == "alliance"
    assert table["realm_1|realm_4"] == "friendly"          # one people
    assert table["realm_3|realm_4"] == "neutral"
    assert len(table) == 6


def test_an_authors_stances_win_and_every_list_follows_the_table():
    lore = {"realms": realms()}
    diplomacy.apply(lore, {"pairs": {"realm_2|realm_1": "war", "realm_3|realm_4": "suspicious",
                                     "realm_1|realm_9": "war", "realm_1|realm_1": "war", "realm_2|realm_4": "cordial"}})
    assert stance(lore, "realm_1", "realm_2") == "war" and stance(lore, "realm_3", "realm_4") == "suspicious"
    grim, here = lore["realms"][0], lore["realms"][1]
    assert grim["at_war"] == ["Herewald"] and grim["rivals"] == ["Herewald"]
    assert here["allies"] == ["Daitanbo"]
    assert [row["stance"] for row in grim["relations"]] == ["friendly", "neutral", "war"]
    assert next(row for row in grim["relations"] if row["id"] == "realm_2")["authored"] is True
    assert next(row for row in grim["relations"] if row["id"] == "realm_4")["authored"] is False
    # A pair with an unknown realm, a realm with itself, or a stance that is not one: left out.
    assert len(lore["diplomacy"]["pairs"]) == 6


def test_vassals_have_one_overlord_and_no_realm_is_its_own():
    lore = {"realms": realms()}
    diplomacy.apply(lore, {"vassals": {"realm_3": "realm_2", "realm_4": "realm_3", "realm_2": "realm_4",
                                       "realm_1": "realm_1"}})
    # (realm 1 as its own overlord is dropped on its own.)
    by_id = {row["id"]: row for row in lore["realms"]}
    # The chain 2 -> 4 -> 3 -> 2 closes a loop: none of it stands.
    assert all(by_id[key]["overlord"] is None for key in by_id)
    lore = {"realms": realms()}
    diplomacy.apply(lore, {"vassals": {"realm_3": "realm_2", "realm_4": "realm_2"}})
    by_id = {row["id"]: row for row in lore["realms"]}
    assert by_id["realm_3"]["overlord"] == "Herewald" and by_id["realm_2"]["vassals"] == ["Burgzad", "Daitanbo"]


def test_stances_ride_the_lore_overrides_and_follow_a_rename():
    from world.lore_override import apply_lore_overrides
    lore = {"realms": realms(), "cultures": [{"id": "c1", "name": "A"}, {"id": "c2", "name": "B"}, {"id": "c3", "name": "C"}]}
    out = apply_lore_overrides(lore, {"diplomacy": {"pairs": {"realm_1|realm_3": "war"}},
                                      "renames": {"realms": {"realm_3": "Daitanbo Reborn"}}})
    grim = out["realms"][0]
    assert grim["at_war"] == ["Daitanbo Reborn"]
    assert out["diplomacy"]["pairs"][1] == {"a": "realm_1", "b": "realm_3", "stance": "war", "authored": True}


def test_the_codex_and_the_dossier_say_the_same(tmp_path):
    from world.codex import _write_diplomacy, _write_realm_file
    from world.gazetteer import _relations_section
    lore = {"realms": realms()}
    diplomacy.apply(lore, {"pairs": {"realm_1|realm_3": "war"}, "vassals": {"realm_4": "realm_1"}})
    _write_diplomacy(str(tmp_path), "Ardent", lore)
    page = (tmp_path / "Diplomacy.md").read_text()
    assert "- [[Burgzad]] is a vassal of [[Grimvhorzad]]" in page
    assert "## At war\n\n- [[Grimvhorzad]] and [[Daitanbo]] *(author)*" in page
    assert "2 further pairs are neutral." in page
    realm_dir = tmp_path / "realms"
    realm_dir.mkdir()
    _write_realm_file(str(realm_dir), {**lore["realms"][0], "capital": "Z", "culture_name": "A"}, lore, {"by_id": {}})
    realm_page = next(realm_dir.iterdir()).read_text()
    assert "- **Vassals**: [[Burgzad]]" in realm_page and "- **At war**: [[Daitanbo]]" in realm_page
    facts = {row["label"]: row for row in _relations_section(lore["realms"][0])["facts"]}
    assert facts["At war"]["value"] == "Daitanbo" and facts["At war"]["status"] == "authored"
    assert facts["Rivals"]["value"] == "Herewald" and facts["Rivals"]["status"] == "suggestion"


def test_the_editor_keeps_only_what_it_should():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "diplomacy-editor.js"
    script = f"""const d=require({json.dumps(str(module))});
const after=d.nextOverrides({{pairs:{{'realm_2|realm_3':'war'}},vassals:{{}}}},'realm_1',{{realm_2:'alliance'}},'realm_3');
const cleared=d.withoutRealm({{pairs:{{'realm_1|realm_2':'war','realm_2|realm_3':'war'}},vassals:{{realm_1:'realm_3',realm_4:'realm_1',realm_5:'realm_2'}}}},'realm_1');
process.stdout.write(JSON.stringify([after,cleared]));"""
    after, cleared = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert after == {"pairs": {"realm_2|realm_3": "war", "realm_1|realm_2": "alliance"}, "vassals": {"realm_1": "realm_3"}}
    assert cleared == {"pairs": {"realm_2|realm_3": "war"}, "vassals": {"realm_5": "realm_2"}}


def test_authored_stance_never_promotes_other_suggestions_in_the_same_group():
    from world.gazetteer import _relations_section
    lore = {"realms": realms()}
    diplomacy.apply(lore, {"pairs": {"realm_1|realm_3": "rivalry"}})
    own = lore["realms"][0]
    facts = {row["label"]: row for row in _relations_section(own)["facts"]}
    assert facts["Rivals"]["value"] == "Daitanbo"
    assert facts["Rivals"]["status"] == "authored"
    assert facts["Rivals (suggested)"]["value"] == "Herewald"
    assert facts["Rivals (suggested)"]["status"] == "suggestion"
    assert own["field_status"]["rivals"] == "mixed"


def test_authored_legacy_lists_remain_authored_after_pair_normalization():
    from world.lore_override import apply_lore_overrides
    out = apply_lore_overrides({"realms": realms()}, {
        "realms": {"realm_1": {"allies": ["Daitanbo"]}}})
    relation = next(row for row in out["realms"][0]["relations"] if row["id"] == "realm_3")
    assert relation["stance"] == "alliance" and relation["authored"]


def test_no_lore_mode_does_not_reinvent_cultural_friendships():
    lore = {"generated_lore": "none", "realms": realms()}
    diplomacy.apply(lore, {"pairs": {"realm_1|realm_3": "war"}})
    assert all(row["stance"] == "neutral" for row in lore["diplomacy"]["pairs"] if not row["authored"])
    assert stance(lore, "realm_1", "realm_3") == "war"
