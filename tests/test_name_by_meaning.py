"""A name asked for by what it should mean (world/name_by_meaning.py)."""
import json
import shutil
import subprocess

import pytest

from world.name_by_meaning import generated_suggestions, meaning_words, roots_for, suggest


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


def test_generated_names_are_stable_distinct_and_read_only(tmp_path):
    from pathlib import Path
    from world.naming import similar_at_least

    world = _world(tmp_path, [_record("cities:C1", "Ulfheim", "vahlen")])
    first = generated_suggestions(world, "cities:C1")
    assert len(first["candidates"]) == 12
    # A local name encountered late in the registry still excludes a candidate.
    taken = first["candidates"][0]
    registry = Path(world) / "name_registry.json"
    registry.write_text(json.dumps({"records": [_record("cities:C1", "Ulfheim", "vahlen"),
        _record("cities:t9", taken["name"], "vahlen", taken["stem"])]}))
    before = {path.name: path.read_bytes() for path in Path(world).iterdir()}
    result = generated_suggestions(world, "cities:C1")
    assert result == generated_suggestions(world, "cities:C1")
    assert result != generated_suggestions(world, "cities:C1", seed=1)
    assert taken["name"] not in [row["name"] for row in result["candidates"]]
    for row in result["candidates"]:
        assert row["say"] and row["ipa"] and row["meaning"]
        assert not similar_at_least(row["stem"], taken["stem"], 0.78)
        assert row["meaning"] == " + ".join(root["meaning"] for root in row["roots"])
    assert {path.name: path.read_bytes() for path in Path(world).iterdir()} == before
    short = generated_suggestions(world, "cities:C1", style="short")
    assert short["candidates"]
    assert all(len(row["stem"]) <= 9 for row in short["candidates"])


def test_generated_names_preserve_the_kind_and_custom_tongue(tmp_path):
    brief = {"naming": {"tongues": [{"id": "hill-speech", "name": "Hill speech", "flavours": {"norse": 1}}]}}
    world = _world(tmp_path, [_record("waters:W1", "The Reach of Ormoy", "tongue:hill-speech", "Ormoy")], brief=brief,
        etymology={"waters": {"W1": {"kind": "sea"}}})
    result = generated_suggestions(world, "waters:W1")
    assert result["tongue"] == "Hill speech" and result["kind"] == "sea"
    assert result["candidates"]
    assert all(row["name"] == "The Reach of " + row["stem"] for row in result["candidates"])


def test_generated_names_validate_options_and_do_not_invent_a_tongue(tmp_path):
    world = _world(tmp_path, [_record("cities:C1", "Town", None)])
    for kwargs in ({}, {"style": "invalid"}, {"seed": -1}, {"seed": "nan"}, {"seed": 2 ** 32}):
        with pytest.raises(ValueError):
            generated_suggestions(world, "cities:C1", **kwargs)


def test_suggestion_route_reads_generated_names_and_reports_bad_options(tmp_path):
    from studio_routes.world_reference_reads import get_names_by_meaning
    world = _world(tmp_path, [_record("cities:C1", "Ulfheim", "vahlen")])
    query = {"entity": ["cities:C1"], "mode": ["generated"], "seed": ["4"], "style": ["short"]}
    response = get_names_by_meaning("w", world, query, {})
    assert response.status == 200 and response.body["candidates"]
    assert response.body == generated_suggestions(world, "cities:C1", seed=4, style="short")
    query["seed"] = ["broken"]
    assert get_names_by_meaning("w", world, query, {}).status == 400


def test_generated_names_support_saved_natural_regions(tmp_path):
    from pathlib import Path
    world = _world(tmp_path, [], etymology={"physiography": {"phys_1": {
        "name": "The Mountains of Ormoy", "stem": "Ormoy", "lang": "vahlen"}}})
    (Path(world) / "physiography.json").write_text(json.dumps({"regions": [
        {"id": "phys_1", "name": "The Mountains of Ormoy", "naming_kind": "range"}]}))
    result = generated_suggestions(world, "regions:phys_1")
    assert result["language"] == "vahlen" and result["kind"] == "range"
    assert result["candidates"]
    assert all(row["name"].startswith("The Mountains of ") for row in result["candidates"])


def test_generation_redraws_compounds_that_repeat_a_meaning(monkeypatch):
    import numpy as np
    from world.names import Language

    language = Language("vahlen", 1)
    runs = iter([
        [{"form": "ulf", "meaning": "wolf"}, {"form": "varg", "meaning": "wolf"}],
        [{"form": "ulf", "meaning": "wolf", "tags": ("blood",)}, {"form": "heim", "meaning": "home", "tags": ("land",)}],
    ])
    monkeypatch.setattr(language, "_assemble", lambda *_args: next(runs))
    name, roots = language.stem(np.random.default_rng(1), "city", tries=2)
    assert name and [root["meaning"] for root in roots] == ["wolf", "home"]


def test_a_suggested_realm_rename_uses_its_registry_identity():
    from world.lore_override import _apply_renames
    lore = {"realms": [{"id": "realm_0", "name": "Oldrealm"}, {"id": "realm_1", "name": "Otherrealm"}]}
    names = {"realms": {"C1": "Oldrealm", "C2": "Otherrealm"}}
    substitutions = _apply_renames(lore, names, {"realms": {"C1": "Newrealm"}})
    assert substitutions == {"Oldrealm": "Newrealm"}
    assert names["realms"] == {"C1": "Newrealm", "C2": "Otherrealm"}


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


def test_draft_suggestions_use_an_explicit_family_and_leave_world_files_untouched(tmp_path):
    from pathlib import Path
    brief = {"naming": {"tongues": [{"id": "hill-speech", "name": "Hill speech", "flavours": {"norse": 1}}]}}
    world = _world(tmp_path, [_record("cities:C1", "Oldtown", "vahlen")], brief=brief)
    before = {path.name: path.read_bytes() for path in Path(world).iterdir()}
    draft = {"name": "My faith", "language": "tongue:hill-speech", "kind": "city"}
    result = generated_suggestions(world, "draft:name", draft=draft)
    assert result["candidates"] and result["tongue"] == "Hill speech"
    assert {row["id"] for row in result["languages"]} >= {"vahlen", "shen", "tongue:hill-speech"}
    meaning = suggest(world, "draft:name", "wolf", draft=draft)
    assert meaning["candidates"] and meaning["language"] == draft["language"]
    assert generated_suggestions(world, "draft:name", draft={})["language"] == "vahlen"
    assert {path.name: path.read_bytes() for path in Path(world).iterdir()} == before
    with pytest.raises(ValueError, match="available language"):
        generated_suggestions(world, "draft:name", draft={"language": "missing"})
    with pytest.raises(ValueError, match="supported kind"):
        generated_suggestions(world, "draft:name", draft={"kind": "unknown"})


def test_starting_sounds_and_length_filter_generated_and_meaning_names(tmp_path):
    world = _world(tmp_path, [_record("cities:C1", "Oldtown", "vahlen")])
    result = generated_suggestions(world, "cities:C1", style="short", starts="va")
    assert result["candidates"]
    assert all(row["stem"].lower().startswith("va") and len(row["stem"]) <= 9 for row in result["candidates"])
    meaning = suggest(world, "cities:C1", "wolf", style="short", starts="va")
    assert meaning["candidates"]
    assert all(row["stem"].lower().startswith("va") and len(row["stem"]) <= 9 for row in meaning["candidates"])
    assert generated_suggestions(world, "cities:C1", starts="zzzzzzzzzzzz")["candidates"] == []
    for starts in ("a b", "1", "x" * 13):
        with pytest.raises(ValueError, match="Starting sounds"):
            generated_suggestions(world, "cities:C1", starts=starts)


def test_draft_route_validates_preferences_and_supports_meaning_lookup(tmp_path):
    from studio_routes.world_reference_reads import get_names_by_meaning
    world = _world(tmp_path, [])
    query = {"entity": ["draft:name"], "draft": ["1"], "name": ["My world"],
             "kind": ["continent"], "language": ["vahlen"], "meaning": ["wolf"], "starts": ["Va"]}
    result = get_names_by_meaning("w", world, query, {})
    assert result.status == 200 and result.body["candidates"]
    assert result.body["name"] == "My world" and result.body["kind"] == "continent"
    query["language"] = ["invalid"]
    assert get_names_by_meaning("w", world, query, {}).status == 400


def test_a_saved_place_can_be_named_in_another_of_the_worlds_tongues(tmp_path):
    """A language made for the world could name no place already on its map:
    the names offered were always in the tongue the place was built with."""
    world = _world(tmp_path, [_record("cities:C1", "Varghavn", "vahlen")],
                   brief={"naming": {"tongues": [{"name": "Hill Speech", "flavours": {"welsh": 2}}]}})
    own = suggest(world, "cities:C1", "wolf")
    assert own["language"] == "vahlen"
    assert {row["id"] for row in own["languages"]} >= {"vahlen", "tongue:hill-speech"}
    asked = generated_suggestions(world, "cities:C1", tongue="tongue:hill-speech")
    assert asked["language"] == "tongue:hill-speech" and asked["candidates"]
    assert suggest(world, "cities:C1", "stone", tongue="tongue:hill-speech")["language"] == "tongue:hill-speech"
    with pytest.raises(ValueError, match="available language"):
        generated_suggestions(world, "cities:C1", tongue="missing")


def test_a_root_that_means_the_whole_phrase_is_offered_first(tmp_path):
    """"river crossing" with Morra ‘river crossing’ in the Lexicon gave only
    Nahramorra, "river + river crossing"."""
    from world import lexicon
    world = _world(tmp_path, [_record("cities:C1", "Varghavn", "vahlen")])
    lexicon.edit(world, {"action": "add", "family": "vahlen", "form": "morra",
                         "meaning": "river crossing", "role": "stem"})
    first = suggest(world, "cities:C1", "river crossing")["candidates"][0]
    assert first["name"] == "Morra" and first["meaning"] == "river crossing"
