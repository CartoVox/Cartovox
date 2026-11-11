"""The Lexicon: a world's roots, their meanings, and the names built on them.

A tester: "A lexicon in the Writing section would be a great addition, so we
can see what roots mean what and change them there." world/lexicon.py keeps
the author's changes per world (lexicon.json), installs them with the
world's tongues so every build speaks them, and respells names through the
same locked name choice Rename everything uses.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import lexicon
from world.config import CONFIG


# ---------------------------------------------------------------------------
# The dictionary itself, without a world
# ---------------------------------------------------------------------------

def test_respelling_finds_a_root_the_glue_wore_down():
    roots = [{"form": "Kohu"}, {"form": "One"}]
    # kohu + one glued as Kohone: the u went where two vowels met.
    assert lexicon.respelled_stem("Kohone", roots, 0, "kaha") == "Kahone"
    assert lexicon.respelled_stem("Kohone", roots, 1, "ona") == "Kohona"
    assert lexicon.respelled_stem("Manupara", [{"form": "Manu"}, {"form": "Para"}], 1, "pari") == "Manupari"
    # A linking vowel between two roots is stepped over.
    assert lexicon.respelled_stem("Steinafjall", [{"form": "stein"}, {"form": "fjall"}], 1, "fell") == "Steinafell"
    assert lexicon.respelled_stem("Skogvik", [{"form": "tor"}, {"form": "vik"}], 0, "tur") is None


def test_the_overlay_respells_reglosses_locks_and_adds():
    spec = {"prefixes": [{"form": "manu", "meaning": "bird", "tags": ("sky",)}],
            "stems": [{"form": "para", "meaning": "dry flat", "tags": ("dry",)}],
            "suffixes": [{"form": "roa", "meaning": "long reach", "tags": ("land",)}]}
    out = lexicon.overlay_spec(spec, {
        "manu": {"form": "mana"}, "para": {"meaning": "the salt flat", "locked": True},
        "vara": {"added": True, "form": "vara", "meaning": "river crossing", "role": "suffix",
                 "tags": ["water"]}})
    assert out["prefixes"][0]["form"] == "mana" and out["prefixes"][0]["meaning"] == "bird"
    assert out["stems"][0] == {"form": "para", "meaning": "the salt flat", "tags": ("dry",), "locked": True}
    assert [row["form"] for row in out["suffixes"]] == ["roa", "vara"]
    assert out["suffixes"][1]["added"] and out["suffixes"][1]["tags"] == ("water",)
    # The generator's own table is untouched.
    assert spec["prefixes"][0]["form"] == "manu"


def test_an_added_root_leaves_a_dialect_as_it_was_and_a_locked_one_is_always_in_it():
    from world.names import FAMILIES, Language, installed_tongues
    from world.tongues import WorldTongues
    plain = Language("motu", 5)
    added = WorldTongues()
    added.lexicon = {"motu": {"vara": {"added": True, "form": "vara", "meaning": "crossing",
                                       "role": "stem", "tags": ["water"]}}}
    with installed_tongues(added):
        grown = Language("motu", 5)
    assert [r["form"] for r in grown.stems[:-1]] == [r["form"] for r in plain.stems]
    assert grown.stems[-1]["form"] == "vara"
    kept = {r["form"] for r in plain.stems}
    missing = next(r["form"] for r in FAMILIES["motu"]["stems"] if r["form"] not in kept)
    locked = WorldTongues()
    locked.lexicon = {"motu": {missing: {"locked": True}}}
    with installed_tongues(locked):
        assert missing in {r["form"] for r in Language("motu", 5).stems}


# ---------------------------------------------------------------------------
# A real world
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("lexicon")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=19, width=96, height=48, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40,
            name_allowed_families=("motu",)), atlas_enabled=False)
        yield SimpleNamespace(root=root, built=built)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _copy(world, name):
    target = world.root / name
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(world.built, target)
    return target


def _root(view, family, key):
    tongue = next(row for row in view["families"] if row["id"] == family)
    return next(row for row in tongue["roots"] if row["key"] == key)


def _busiest(view):
    tongue = view["families"][0]
    return tongue["id"], tongue["roots"][0]


def test_the_view_lists_each_tongue_its_roots_and_every_name_on_them(world):
    view = lexicon.lexicon_view(str(world.built))
    assert [row["id"] for row in view["families"]] == ["motu"]
    tongue = view["families"][0]
    records = lexicon.name_records(str(world.built))
    assert tongue["counts"]["names"] == len(records) > 100
    used = sum(len(row["uses"]) for row in tongue["roots"])
    assert used >= len(records)          # every name uses at least one root
    root = tongue["roots"][0]
    assert root["uses"] and all(use["id"].split(":")[0] in (
        "cities", "realms", "rivers", "lakes", "ranges", "deserts", "waters", "oceans",
        "continents", "powers", "lands", "peaks", "world") for use in root["uses"])
    assert view["rules"]["allowed"] == ["motu"]


def test_meaning_lock_add_and_remove(world):
    path = str(_copy(world, "edits"))
    family, root = _busiest(lexicon.lexicon_view(path))
    lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"], "meaning": "grey sand"})
    view = lexicon.lexicon_view(path)
    assert _root(view, family, root["key"])["meaning"] == "grey sand"
    assert _root(view, family, root["key"])["reglossed"]
    # The tongue says it from now on: a name asked for by meaning reads it.
    from world.names import family_specs, installed_tongues
    from world.tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(path)):
        forms = {row["form"]: row["meaning"] for bank in ("prefixes", "stems", "suffixes")
                 for row in family_specs()[family][bank]}
    assert forms[root["key"]] == "grey sand"
    lexicon.edit(path, {"action": "lock", "family": family, "root": root["key"]})
    with pytest.raises(ValueError, match="locked"):
        lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"], "meaning": "x"})
    with pytest.raises(ValueError, match="locked"):
        lexicon.respell_plan(path, family, root["key"], "zzq")
    lexicon.edit(path, {"action": "unlock", "family": family, "root": root["key"]})
    lexicon.edit(path, {"action": "restore", "family": family, "root": root["key"]})
    assert not _root(lexicon.lexicon_view(path), family, root["key"])["reglossed"]
    lexicon.edit(path, {"action": "add", "family": family, "form": "Vara", "meaning": "river crossing",
                        "role": "suffix"})
    added = _root(lexicon.lexicon_view(path), family, "vara")
    assert added["added"] and added["roles"] == ["suffix"] and "water" in added["tags"]
    with pytest.raises(ValueError, match="already"):
        lexicon.edit(path, {"action": "add", "family": family, "form": "vara", "meaning": "again"})
    with pytest.raises(ValueError, match="Only a root you added"):
        lexicon.edit(path, {"action": "remove", "family": family, "root": root["key"]})
    lexicon.edit(path, {"action": "remove", "family": family, "root": "vara"})
    assert "vara" not in {row["key"] for row in lexicon.lexicon_view(path)["families"][0]["roots"]}
    with pytest.raises(ValueError):
        lexicon.edit(path, {"action": "add", "family": family, "form": "a1", "meaning": "x"})
    with pytest.raises(KeyError):
        lexicon.edit(path, {"action": "lock", "family": "klingon", "root": "x"})


def _respell_through_the_route(path, family, key, form):
    from studio_routes.world_mutations import dispatch_world_mutation_route
    world_id = os.path.basename(path)
    call = lambda body: dispatch_world_mutation_route(  # noqa: E731
        "PATCH", f"/api/worlds/{world_id}/lexicon", body=body,
        worlds_root=os.path.dirname(path))
    preview = call({"action": "respell", "preview": True, "family": family, "root": key, "form": form})
    assert preview.status == 200, preview.body
    applied = call({"action": "respell", "family": family, "root": key, "form": form})
    assert applied.status == 200, applied.body
    return preview.body["plan"], applied.body


def test_respelling_previews_then_renames_every_name_on_the_root(world):
    path = str(_copy(world, "respell"))
    family, root = _busiest(lexicon.lexicon_view(path))
    new_form = root["key"][:-1] + ("a" if not root["key"].endswith("a") else "o")
    registry_before = {row["id"]: row for row in
                       json.loads((Path(path) / "name_registry.json").read_text())["records"]}
    plan, applied = _respell_through_the_route(path, family, root["key"], new_form)
    ok = [row for row in plan["renames"] if row["status"] == "ok"]
    assert ok and applied["renamed"] == len(ok)
    # The preview wrote nothing and the apply wrote what it showed.
    registry = {row["id"]: row for row in
                json.loads((Path(path) / "name_registry.json").read_text())["records"]}
    checked = 0
    for row in ok:
        if row["bucket"] == "physiography":
            continue
        assert registry[row["id"]]["canonical"] == row["to"]
        assert registry_before[row["id"]]["canonical"] == row["name"]
        # The name keeps what it meant.
        assert registry[row["id"]]["gloss"] == row["gloss"]
        checked += 1
    assert checked
    regions = [row for row in ok if row["bucket"] == "physiography"]
    if regions:
        report = json.loads((Path(path) / "physiography.json").read_text())
        names = {row["id"]: row["name"] for row in report["regions"]}
        assert all(names[row["key"]] == row["to"] for row in regions)
    view = lexicon.lexicon_view(path)
    after = _root(view, family, root["key"])
    assert after["form"] == new_form and after["respelled"]
    assert len(after["uses"]) == len(root["uses"])
    # A second respelling of the same root finds the names the first wrote:
    # none of them reads as a name the author chose.
    again = lexicon.respell_plan(path, family, root["key"], root["key"])
    back = {row["id"]: row for row in again["renames"]}
    assert all(back[row["id"]]["status"] in ("ok", "same") for row in ok)
    restored = sum(1 for row in ok if back[row["id"]]["to"] == row["name"])
    assert restored >= len(ok) * 0.8, (restored, len(ok))


def test_a_name_the_author_chose_is_left_as_it_is(world):
    path = str(_copy(world, "yours"))
    family, root = _busiest(lexicon.lexicon_view(path))
    target = next(use for use in root["uses"] if use["bucket"] == "cities")
    from studio_routes.world_mutations import lock_names
    lock_names(path, [{"entity_id": target["id"], "selected": "Authorsholm"}])
    plan = lexicon.respell_plan(path, family, root["key"], root["key"] + "e")
    row = next(item for item in plan["renames"] if item["id"] == target["id"])
    assert row["status"] == "yours"


def test_the_lexicon_survives_a_names_rebuild_which_speaks_the_new_spelling(world):
    from world.override import resimulate_with_overrides
    live = world.root / "live"
    shutil.rmtree(live, ignore_errors=True)
    shutil.copytree(world.built, live)
    seed = json.loads((live / "world_config.json").read_text())["seed"]
    rebuild = lambda keep_names: resimulate_with_overrides(  # noqa: E731
        "probe", int(seed), "balanced", {}, output_dir=str(live), register=False,
        name_continuity=keep_names, log_callback=log.append)
    log: list = []
    rebuild(True)                      # the checkpoint for this folder
    family, root = _busiest(lexicon.lexicon_view(str(live)))
    new_form = root["key"] + "h"
    plan, _applied = _respell_through_the_route(str(live), family, root["key"], new_form)
    stored = (live / lexicon.LEXICON_FILE).read_text()
    log.clear()
    rebuild(True)
    assert "starts at the names" in "\n".join(log)
    assert (live / lexicon.LEXICON_FILE).read_text() == stored
    registry = {row["id"]: row for row in
                json.loads((live / "name_registry.json").read_text())["records"]}
    for row in plan["renames"]:
        if row["status"] == "ok" and row["bucket"] not in ("physiography", "world"):
            assert registry[row["id"]]["canonical"] == row["to"], row
    # Drawn afresh, every name is built from the author's spelling.
    log.clear()
    rebuild(False)
    generated = json.loads((live / "world_names.generated.json").read_text())
    forms = [part["form"].lower() for records in generated["etymology"].values()
             if isinstance(records, dict) for record in records.values() if isinstance(record, dict)
             for part in record.get("roots") or []]
    assert new_form in forms and root["key"] not in forms


def test_the_lexicon_exports_as_csv_and_markdown(world):
    path = str(_copy(world, "export"))
    family, root = _busiest(lexicon.lexicon_view(path))
    lexicon.edit(path, {"action": "lock", "family": family, "root": root["key"]})
    text, extension = lexicon.export(path, "csv")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert extension == "csv" and rows
    row = next(item for item in rows if item["root"] == root["form"])
    assert row["locked"] == "yes" and int(row["names"]) == len(root["uses"])
    markdown, extension = lexicon.export(path, "md")
    assert extension == "md" and markdown.startswith("# Lexicon")
    assert f"| {root['form'].title()} |" in markdown and "locked" in markdown
    from studio_routes.world_exports import get_lexicon_export
    response = get_lexicon_export("export", path, {"format": ["md"]}, {})
    assert getattr(response, "download_name", "").endswith("_lexicon.md")
    # Every root is said and given a part of speech, in the sheet and the table.
    assert row["said"] and row["ipa"].startswith("/") and row["part_of_speech"] in ("noun", "adjective", "ending")
    assert "| Root | Said | Part |" in markdown


def test_the_dictionary_lists_every_root_alphabetically_with_an_index(world):
    path = str(_copy(world, "dictionary"))
    view = lexicon.lexicon_view(path)
    text, extension = lexicon.export(path, "dictionary")
    assert extension == "md" and text.startswith("# Dictionary")
    family = view["families"][0]
    entries = [line for line in text.split(f"## {family['label']}\n", 1)[1].split("\n## ")[0].splitlines()
               if line.startswith("- **")]
    forms = [line.split("**")[1] for line in entries]
    head = forms[:len(family["roots"])]
    assert head == sorted(head, key=str.lower) and len(head) == len(family["roots"])
    assert f"### {family['label']} by meaning" in text
    assert f"### Phrases in {family['label']}" in text
    from studio_routes.world_exports import get_lexicon_export
    response = get_lexicon_export("dictionary", path, {"format": ["dictionary"]}, {})
    assert getattr(response, "download_name", "").endswith("_dictionary.md")


def test_a_roots_part_of_speech_is_read_off_its_gloss_and_place():
    assert lexicon.part_of_speech("high", ["prefix"]) == "adjective"
    assert lexicon.part_of_speech("northern", ["prefix"]) == "adjective"
    assert lexicon.part_of_speech("the old one", ["stem"]) == "adjective"
    assert lexicon.part_of_speech("water", ["prefix"]) == "noun"
    assert lexicon.part_of_speech("river crossing", ["stem"]) == "noun"
    assert lexicon.part_of_speech("place", ["suffix"]) == "ending"
