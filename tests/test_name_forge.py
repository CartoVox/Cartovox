"""The name forge: names in a world's own tongues, the same every time."""
import json

import pytest

from world import name_forge


def small_world(tmp_path, **names):
    summary = {"seed": 77, "names": {
        "languages": {"C1": "vahlen", "C2": "motu"},
        "tongues": {"vahlen": {"label": "Vahlen"}, "motu": {"label": "Motu"}},
        "cities": {"C1": "Nattoheimr"},
        "etymology": {"realms": {"C2": {"stem": "Maraariki", "lang": "motu"}}},
        **names}}
    lore = {"realms": [{"id": "realm_1", "name": "Hold of Mearhawald", "provenance": {"realm_owner_id": 0}},
                       {"id": "realm_2", "name": "Confederacy of Maraariki", "provenance": {"realm_owner_id": 1}}]}
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 77}))
    return str(tmp_path)


def test_the_world_speaks_its_tongues_with_their_realms(tmp_path):
    world = small_world(tmp_path)
    tongues = name_forge.world_tongues(world)
    assert [row["id"] for row in tongues] == ["vahlen", "motu"]
    assert tongues[1]["realms"] == [{"id": "realm_2", "name": "Confederacy of Maraariki"}]


@pytest.mark.parametrize("kind", list(name_forge.KINDS))
def test_every_kind_gives_a_full_batch_with_meanings_and_the_same_one_again(tmp_path, kind):
    world = small_world(tmp_path)
    first = name_forge.forge(world, tongue="vahlen", kind=kind, count=12)
    assert len(first["names"]) == 12 and not first["short"]
    assert all(row["name"] and row["say"] for row in first["names"])
    assert all(row["meaning"] for row in first["names"])
    assert name_forge.forge(world, tongue="vahlen", kind=kind, count=12) == first
    again = name_forge.forge(world, tongue="vahlen", kind=kind, count=12, batch=1)
    assert {row["name"] for row in again["names"]} != {row["name"] for row in first["names"]}


def test_an_inn_has_an_english_sign_and_its_tongue_word_and_a_house_is_styled(tmp_path):
    world = small_world(tmp_path)
    inns = name_forge.forge(world, tongue="vahlen", kind="inn", count=10)["names"]
    assert all(row["name"].startswith("The ") and row["native"] for row in inns)
    houses = name_forge.forge(world, tongue="vahlen", kind="family", count=5)["names"]
    assert all(row["house"] == f"House {row['stem']}" for row in houses)


def test_a_realm_gives_its_tongue_and_names_the_world_holds_are_passed_over(tmp_path):
    world = small_world(tmp_path)
    result = name_forge.forge(world, realm="realm_2", kind="person", count=40, starts="ma")
    assert result["tongue"] == "motu"
    names = {row["stem"].casefold() for row in result["names"]}
    assert "maraariki" not in names
    assert all(name.startswith("ma") for name in names)
    kept = result["names"][0]["name"]
    assert kept not in [row["name"] for row in name_forge.forge(
        world, realm="realm_2", kind="person", count=40, starts="ma", exclude=[kept])["names"]]


def test_filters_on_length_and_meaning_and_an_impossible_filter_says_it_is_short(tmp_path):
    world = small_world(tmp_path)
    short = name_forge.forge(world, tongue="motu", kind="person", count=8, max_letters=7)["names"]
    assert short and all(len(row["stem"]) <= 7 for row in short)
    word = short[0]["meaning"].split()[-1]
    meant = name_forge.forge(world, tongue="motu", kind="person", count=5, meaning=word)["names"]
    assert meant and all(word in row["meaning"] for row in meant)
    assert name_forge.forge(world, tongue="motu", kind="person", count=5, starts="zzq")["short"]


def test_unknown_kinds_and_tongues_are_refused_and_the_csv_has_every_name(tmp_path):
    world = small_world(tmp_path)
    with pytest.raises(ValueError):
        name_forge.forge(world, kind="dragon")
    with pytest.raises(LookupError):
        name_forge.forge(world, tongue="klingon")
    batch = name_forge.forge(world, tongue="vahlen", kind="ship", count=4)
    lines = name_forge.names_csv(batch).strip().splitlines()
    assert lines[0].startswith("name,native,say") and len(lines) == 5


def test_every_builtin_root_has_both_grammatical_forms():
    from world.names import FAMILIES, _first_sense, _strip_grammar
    from world.ui_text import catalog
    senses = {_strip_grammar(_first_sense(root["meaning"])) for family in FAMILIES.values()
              for bank in ("prefixes", "stems", "suffixes") for root in family[bank]}
    record = {"gloss": "realm of the wyrm", "roots": [{"meaning": "wyrm"}, {"meaning": "realm"}]}
    assert name_forge._localized_gloss(record, {}) == record["gloss"]
    for lang, expected in (("de", "Reich des Lindwurms"), ("fr", "royaume du dragon-serpent"),
                           ("es", "reino del dragón serpentino"), ("pt", "reino do dragão-serpente"),
                           ("pl", "królestwo żmija")):
        words = catalog(lang)
        assert all(sense + suffix in words for sense in senses
                   for suffix in ("|forge-root", "|forge-modifier"))
        assert name_forge._localized_gloss(record, words) == expected


def test_language_changes_meanings_and_filters_without_changing_names(tmp_path):
    world = small_world(tmp_path)
    def batch(**kwargs):
        return name_forge.forge(world, tongue="motu", kind="town", count=8, **kwargs)["names"]
    english, german = batch(), batch(language="de")
    assert [row["name"] for row in english] == [row["name"] for row in german]
    assert german[0]["meaning"] != english[0]["meaning"]
    matches = batch(language="de", meaning=german[0]["meaning"])
    assert matches and all(german[0]["meaning"] in row["meaning"] for row in matches)
