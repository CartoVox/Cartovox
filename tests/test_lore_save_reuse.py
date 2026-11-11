"""A lore save reuses what an edit did not change, and ends as a fresh save would."""
import copy
import json
import os
import shutil

from tests.professionalization_world import build_professionalization_world
from tests.test_markets import marketed
from world import codex, markets
from world.codex import build_codex_vault
from world.lore_override import _replace_text


def _tree(root):
    out = {}
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        out[rel + "/"] = None
        for name in files:
            with open(os.path.join(base, name), "rb") as handle:
                out[os.path.join(rel, name)] = handle.read()
    return out


def test_the_vault_is_drawn_over_in_place_and_ends_as_a_fresh_one(tmp_path):
    world = build_professionalization_world(tmp_path)
    lore = json.loads((world / "world_lore.json").read_text())
    stats = json.loads((world / "world_summary.json").read_text())
    build_codex_vault(str(world), copy.deepcopy(lore), stats)
    generated = world / "codex" / "_generated"
    stamps = {path: os.stat(path).st_mtime_ns for path in generated.rglob("*.md")}

    # Left by an earlier build: a page, and a folder of pages, it no longer draws.
    (generated / "realms" / "Gone Realm.md").write_text("old")
    (generated / "retired" / "deeper").mkdir(parents=True)
    (generated / "retired" / "deeper" / "Page.md").write_text("old")
    lore["author_notes"] = {"oaths": "A new account of the old oaths."}
    build_codex_vault(str(world), copy.deepcopy(lore), stats)
    assert not (generated / "realms" / "Gone Realm.md").exists()
    assert not (generated / "retired").exists()
    # Only pages whose text changed were written again.
    rewritten = [path for path, stamp in stamps.items() if os.stat(path).st_mtime_ns != stamp]
    assert rewritten and len(rewritten) < len(stamps) / 2
    assert any("A new account of the old oaths." in path.read_text() for path in rewritten)

    # The same pages, byte for byte, as a build into an emptied folder.
    fresh = tmp_path / "fresh"
    shutil.copytree(world, fresh)
    shutil.rmtree(fresh / "codex" / "_generated")
    build_codex_vault(str(fresh), copy.deepcopy(lore), stats)
    assert _tree(generated) == _tree(fresh / "codex" / "_generated")


def test_a_page_renamed_only_in_case_keeps_its_new_name(tmp_path):
    folder = tmp_path / "_generated"
    (folder / "realms").mkdir(parents=True)
    old = folder / "realms" / "aux.md"
    old.write_text("old")
    codex._build.written, codex._build.made = set(), set()
    try:
        codex._folder(str(folder / "realms"))
        with codex._page(str(folder / "realms" / "Aux.md")) as handle:
            handle.write("new")
        codex._take_away_unwritten(str(folder))
    finally:
        codex._build.written = codex._build.made = None
    assert sorted(os.listdir(folder / "realms")) == ["Aux.md"]
    assert (folder / "realms" / "Aux.md").read_text() == "new"


def test_markets_priced_again_from_the_same_goods_come_out_the_same_and_apart():
    summary, lore = marketed()
    first = copy.deepcopy(lore)
    markets.apply(first, {}, summary["names"])
    second = copy.deepcopy(lore)
    markets.apply(second, {}, summary["names"])
    assert first["markets"] == second["markets"]
    # A copy, not the kept reckoning: changing one leaves the next alone.
    second["markets"][0]["prices"].clear()
    third = copy.deepcopy(lore)
    markets.apply(third, {}, summary["names"])
    assert third["markets"] == first["markets"]
    # Other goods, other prices.
    edited = copy.deepcopy(lore)
    markets.apply(edited, {"edits": {"market_C1": {"added": ["spices"]}}}, summary["names"])
    assert edited["markets"] != first["markets"]


def test_a_rename_leaves_text_without_the_old_name_as_it_was():
    subs = {"Aster": "Aster Bay", "Hollow": "Deep Hollow"}
    assert _replace_text("Nothing to see here.", subs) == "Nothing to see here."
    assert _replace_text("From Aster to Hollow.", subs) == "From Aster Bay to Deep Hollow."
    # Saving again leaves the final names alone.
    assert _replace_text("From Aster Bay to Deep Hollow.", subs) == "From Aster Bay to Deep Hollow."
