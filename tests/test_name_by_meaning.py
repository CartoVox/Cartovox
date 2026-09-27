"""A name asked for by what it should mean (world/name_by_meaning.py)."""
import json
import shutil
import subprocess

import pytest

from world.name_by_meaning import meaning_words, roots_for, suggest


def _world(tmp_path, records, etymology=None, languages=None, brief=None):
    world = tmp_path / "w"
    world.mkdir()
    (world / "name_registry.json").write_text(json.dumps({"records": records}))
    (world / "world_summary.json").write_text(json.dumps({"names": {
        "etymology": etymology or {}, "languages": languages or {}}}))
    if brief is not None:
        (world / "world_brief.json").write_text(json.dumps(brief))
    return str(world)


def _record(entity, name, language, stem=None, generated=None):
    bucket, key = entity.split(":")
    return {"id": entity, "type": bucket, "feature_id": key, "canonical": name,
            "generated": generated or name, "stem": stem or name, "language": language}


def test_meaning_words_keep_order_and_drop_grammar():
    assert meaning_words("The Wolf of the open Sea") == (["wolf", "open", "sea"], [])
    assert meaning_words("black, black harbour of kings and old iron") == (
        ["black", "harbour", "kings"], ["old", "iron"])
    assert meaning_words("of the") == ([], [])


def test_each_word_is_a_root_that_means_it_and_the_map_wording_is_kept(tmp_path):
    world = _world(tmp_path, [
        _record("waters:W1", "The Reach of Ormoy", "vahlen", stem="Ormoy"),
        _record("waters:W2", "The Reach of Vargohav", "vahlen", stem="Vargohav"),
    ], etymology={"waters": {"W1": {"kind": "sea", "lang": "vahlen"}}})
    result = suggest(world, "waters:W1", "the wolf sea")
    assert result["tongue"] and result["language"] == "vahlen" and result["kind"] == "sea"
    assert [row["word"] for row in result["read"]] == ["wolf", "sea"]
    assert all(row["match"] == "exact" for row in result["read"])
    first = result["candidates"][0]
    # The sea keeps how the map prints it; only the word changes.
    assert first["name"].startswith("The Reach of ") and first["name"].endswith(first["stem"])
    assert [root["word"] for root in first["roots"]] == ["wolf", "sea"]
    assert first["roots"][0]["meaning"] == "wolf"
    assert first["meaning"] == " + ".join(root["meaning"] for root in first["roots"])
    assert first["say"] and first["ipa"].startswith("/")
    # A name another place already carries is said to be taken.
    taken = {row["name"]: row["taken"] for row in result["candidates"]}
    assert taken["The Reach of Vargohav"] == "The Reach of Vargohav"
    assert all(value == "" for name, value in taken.items() if name != "The Reach of Vargohav")


def test_a_sense_that_is_not_the_first_is_the_one_said(tmp_path):
    # Shen's shiro means "castle, white": asked for white, the name means white.
    world = _world(tmp_path, [_record("ranges:M1", "Shirothol", "shen")])
    result = suggest(world, "ranges:M1", "white")
    assert result["read"][0]["roots"][0]["meaning"] == "white"
    assert all(root["meaning"] != "castle" for row in result["candidates"] for root in row["roots"]
               if root["word"] == "white")


def test_nearest_roots_are_said_to_be_nearest_and_the_unknown_is_reported(tmp_path):
    world = _world(tmp_path, [_record("cities:C1", "Zothfelak", "khorash")])
    result = suggest(world, "cities:C1", "harbour north")
    assert result["unread"] == ["north"]
    assert result["read"][0]["word"] == "harbour" and result["read"][0]["match"] == "near"
    assert result["candidates"]
    # One word asked for: the name is that root, or it joined to a root for the
    # kind of place, which says it was added.
    kinds = {tuple(root["match"] for root in row["roots"]) for row in result["candidates"]}
    assert ("near",) in kinds and ("near", "added") in kinds
    nothing = suggest(world, "cities:C1", "xyzzy")
    assert nothing["candidates"] == [] and nothing["unread"] == ["xyzzy"]


def test_a_people_is_named_by_its_demonym(tmp_path):
    world = _world(tmp_path, [{"id": "cultures:C2", "type": "cultures", "feature_id": "C2",
                               "canonical": "The Heimish", "generated": "The Heimish", "stem": "Heimish"}],
                   languages={"C2": "vahlen"})
    result = suggest(world, "cultures:C2", "wolf kin")
    assert result["language"] == "vahlen"
    names = [row["name"] for row in result["candidates"]]
    assert names and all(name.startswith("The ") for name in names)
    assert len(names) == len(set(names))


def test_an_authors_tongue_is_read_from_the_world_brief(tmp_path):
    brief = {"naming": {"tongues": [{"id": "hill-speech", "name": "Hill speech", "flavours": {"norse": 1}}]}}
    world = _world(tmp_path, [_record("cities:C1", "Ulfheim", "tongue:hill-speech")], brief=brief)
    result = suggest(world, "cities:C1", "wolf")
    assert result["tongue"] == "Hill speech"
    assert result["candidates"]


def test_bad_asks_are_refused(tmp_path):
    world = _world(tmp_path, [_record("cities:C1", "Zothfelak", None)])
    with pytest.raises(KeyError):
        suggest(world, "cities:C9", "wolf")
    with pytest.raises(ValueError):
        suggest(world, "cities:C1", "of the")
    with pytest.raises(ValueError):
        suggest(world, "cities:C1", "wolf")


def test_roots_for_prefers_a_sense_that_is_the_word():
    roots = [{"form": "a", "tags": ("water",), "bank": "stems", "senses": [("black milk", ["black", "milk"])]},
             {"form": "b", "tags": ("dark",), "bank": "stems", "senses": [("night", ["night"]), ("black", ["black"])]}]
    assert [row["form"] for row in roots_for("black", roots)] == ["b", "a"]
    assert roots_for("black", roots)[0]["sense"] == "black"
    assert roots_for("tide", roots)[0]["match"] == "near"


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_dialog_says_which_root_carries_which_word():
    script = """
      const api = require('./web/name-by-meaning.js');
      const line = api.rootsLine({roots: [
        {form: 'Varg', meaning: 'wolf', word: 'wolf', match: 'exact'},
        {form: 'Lun', meaning: 'drowned water', word: 'harbour', match: 'near'},
        {form: 'Stad', meaning: 'stead', word: '', match: 'added'}]});
      const notes = api.notes({tongue: 'Vahlen', read: [{word: 'harbour', match: 'near'}], unread: ['north'], dropped: ['old']});
      console.log(JSON.stringify({line, notes}));
    """
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["line"] == ("Varg ‘wolf’ for “wolf” · Lun ‘drowned water’, the nearest to “harbour” · "
                           "Stad ‘stead’, for the kind of place")
    assert len(out["notes"]) == 3
    assert "no root that means “harbour”" in out["notes"][0]
    assert "“north”" in out["notes"][1] and "“old”" in out["notes"][2]
