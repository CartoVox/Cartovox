"""Secrets inside a lore page, pages shared with the players, and a page's
backlinks from play and its roll tables (world/lore_scope.py,
world/player_vault.py, world/gazetteer.py).

A game master writes one page for a town with what everybody knows and what
only they know. The secret block stays theirs: the Compendium shows it apart,
and a shared page reaches the players' vault without it. The town's page
also lists the sessions and quests that name it and the tables to roll there.
"""
import io
import json
import zipfile

import pytest

from professionalization_world import build_professionalization_world
from world import lore_import as li, lore_records as lrec, lore_scope as ls
from world.lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
from test_lore_import import source

PAGE = ("# The Salt Guild\n\nThe guild weighs every cart that enters the town.\n\n"
        "> [!secret] What they hide\n> The guildmaster sells the short weights\n> to the realm's enemies.\n\n"
        "Its hall has a copper roof.\n")


@pytest.fixture()
def world(tmp_path):
    return build_professionalization_world(tmp_path)


def by_title(world, title):
    return next(row for row in ls.catalog(str(world), text=True)["entries"] if row["title"] == title)


def write_note(world, slug, text, meta=None):
    overrides = get_lore_overrides(str(world))
    overrides["notes"] = {**(overrides.get("notes") or {}), slug: text}
    if meta is not None:
        overrides["note_meta"] = {**(overrides.get("note_meta") or {}), slug: meta}
    save_lore_overrides(str(world), overrides)
    return reapply_to_world(str(world))


def test_a_secret_block_is_read_apart_from_the_page():
    public, secrets = ls.split_secrets(PAGE)
    assert secrets == ["What they hide The guildmaster sells the short weights to the realm's enemies."]
    assert "guildmaster" not in public and "[!secret]" not in public
    assert "weighs every cart" in public and "copper roof" in public
    # Any quote that is not a secret is the page's own.
    quote = "# Q\n\n> An old saying.\n"
    assert ls.split_secrets(quote) == (quote, [])
    # Obsidian's fold marks and capitals are the same callout.
    assert ls.split_secrets("> [!SECRET]-\n> hidden")[1] == ["hidden"]


def test_the_compendium_shows_a_secret_apart_and_never_in_an_excerpt(world):
    write_note(world, "guild", PAGE, {"category": "faction"})
    row = by_title(world, "The Salt Guild")
    assert row["secrets"] == 1 and row["players"] is False
    assert "guildmaster" not in ls.catalog(str(world))["entries"][0]["excerpt"]
    page = ls.dossier(str(world), row["id"])
    words = next(section for section in page["sections"] if section["id"] == "lore-text")
    assert not any("guildmaster" in text for text in words["paragraphs"])
    secrets = next(section for section in page["sections"] if section["id"] == "secrets")
    assert secrets["paragraphs"][0].startswith("What they hide The guildmaster")
    assert "guildmaster" not in page["brief_markdown"]


def test_a_mention_inside_a_secret_says_so(world):
    from world.gazetteer import build_gazetteer_entry
    realm = build_gazetteer_entry(str(world), "realms:C1")["name"]
    write_note(world, "plot", f"# The plot\n\nNobody knows.\n\n> [!secret]\n> The spies report to {realm}.\n")
    section = next(row for row in build_gazetteer_entry(str(world), "realms:C1")["sections"]
                   if row["id"] == "mentioned")
    said = section["items"][0]["text"]
    assert str(said).startswith("In a secret:") and realm in str(said)


def test_a_shared_page_reaches_the_player_vault_without_its_secrets(world):
    from world import player_vault
    from world.gazetteer import build_gazetteer_entry
    stranger = "Ostric the Pale"
    (world / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "name": "Table", "visible_lore_categories": ["capitals"]}]}), encoding="utf-8")
    realm = build_gazetteer_entry(str(world), "realms:C1")["name"]
    text = PAGE + f"\nIts friends are in [[{realm}]] and [[Nowhere Hall]].\n\nOnly {stranger} knows the vault.\n"
    write_note(world, "guild", text, {"category": "faction", "players": True})
    write_note(world, "kept", "# Kept back\n\nThe players never see this page.\n")
    applied = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    assert applied["author_note_meta"]["guild"] == {"category": "faction", "players": True}
    assert by_title(world, "The Salt Guild")["players"] is True

    hidden = {stranger}
    shared = player_vault.shared_page(by_title(world, "The Salt Guild"), {"realms:C1": realm}, hidden)
    assert "weighs every cart" in shared and "copper roof" in shared
    assert "guildmaster" not in shared and "[!secret]" not in shared
    assert stranger not in shared
    # A link to a page the vault has stays one; any other reads as words.
    assert f"[[{realm}]]" in shared and "[[Nowhere Hall]]" not in shared and "Nowhere Hall" in shared

    built = player_vault.build(str(world), "c1")
    archive = zipfile.ZipFile(io.BytesIO(built["zip"]))
    names = archive.namelist()
    page = next(name for name in names if name.endswith("/Lore/The Salt Guild.md"))
    assert "guildmaster" not in archive.read(page).decode("utf-8")
    assert not any("Kept back" in name for name in names)
    index = archive.read(next(name for name in names if name.endswith("/Index.md"))).decode("utf-8")
    assert "## Lore" in index and "[[The Salt Guild]]" in index


def test_an_imported_page_is_shared_and_unshared_with_undo(world):
    review, _ = li.prepare(world, [source("guild.md", PAGE)], {"1": {"type": "faction", "coordinates": False}})
    saved = li.commit(world, [source("guild.md", PAGE)], review["token"], ["1"],
                      {"1": {"type": "faction", "coordinates": False}})
    identifier = saved["report"]["id"]
    read = lrec.edit_record(world, identifier, saved["revision"], page_id="1", players=True)
    assert read["report"]["pages"][0]["players"] is True
    assert by_title(world, "The Salt Guild")["players"] is True
    # The category stays as it was; only who reads it changed.
    assert by_title(world, "The Salt Guild")["category"] == "faction"
    undone = lrec.edit_record(world, identifier, read["revision"], operation="undo")
    assert "players" not in undone["report"]["pages"][0]
    with pytest.raises(ValueError):
        lrec.edit_record(world, identifier, undone["revision"], page_id="1", players="yes")
    # A stale revision is refused, as every lore save is.
    with pytest.raises(li.Conflict):
        lrec.edit_record(world, identifier, saved["revision"], page_id="1", players=True)


def test_a_page_lists_the_campaigns_that_name_it(world):
    from world.gazetteer import build_gazetteer_entry
    realm = build_gazetteer_entry(str(world), "realms:C1")["name"]
    (world / "campaigns.json").write_text(json.dumps({"active_id": "c1", "campaigns": [{
        "id": "c1", "name": "Salt Road",
        "sessions": [{"id": "s1", "number": 3, "title": "The toll", "notes": f"The party crossed into {realm} at dusk.",
                      "secrets": [{"id": "x", "text": "The toll keeper is paid twice."}]},
                     {"id": "s2", "number": 4, "title": "", "notes": "Rain all day."}],
        "quests": [{"id": "q1", "title": f"Reach {realm}", "notes": ""}],
        "board": {"lanes": [{"id": "next", "title": "Next"}], "cards": [
            {"id": "k1", "lane": "next", "title": "Ambush", "body": f"Bandits wait on the road to {realm}."}]},
    }]}), encoding="utf-8")
    page = build_gazetteer_entry(str(world), "realms:C1")
    section = next(row for row in page["sections"] if row["id"] == "campaigns")
    titles = [str(item["title"]) for item in section["items"]]
    assert titles == ["Salt Road: session 3, The toll", f"Salt Road: quest Reach {realm}", "Salt Road: card Ambush"]
    assert section["items"][0]["text"] == f"The party crossed into {realm} at dusk."
    other = build_gazetteer_entry(str(world), "realms:C2")
    assert not any(row["id"] == "campaigns" for row in other["sections"])


def test_a_page_carries_its_roll_tables(world):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    town = next(row for row in build_gazetteer_index(str(world))["entries"] if row["kind"] == "cities")
    table = {"id": "t1", "kind": "rumours", "title": "Westreach — Rumours", "notes": "",
             "entries": [{"text": "A whale was seen in the river.", "weight": 2}, {"text": "Nothing.", "weight": 1}],
             "scope": {"id": "realm:0", "name": "Westreach", "cells": 4, "places": [town["name"]],
                       "biomes": [{"id": "temperate_grass", "name": "Temperate grassland", "share": 1.0}]}}
    (world / "roll_tables.json").write_text(json.dumps({"schema": 1, "revision": 3, "tables": [table]}),
                                            encoding="utf-8")
    realm = build_gazetteer_entry(str(world), "realms:C1")
    assert [row["id"] for row in realm["roll_tables"]] == ["t1"]
    assert realm["roll_tables"][0]["entries"][0] == {"text": "A whale was seen in the river.", "weight": 2}
    assert realm["roll_table_scope"] == {"id": "realm:0", "revision": 3}
    # A town rolls on the tables of the ground it stands in.
    place = build_gazetteer_entry(str(world), town["id"])
    assert [row["id"] for row in place["roll_tables"]] == ["t1"]
    assert "roll_table_scope" not in place
    other = build_gazetteer_entry(str(world), "realms:C2")
    assert "roll_tables" not in other and other["roll_table_scope"]["id"] == "realm:1"


def test_a_page_shows_its_pictures_and_so_does_the_place_it_is_filed_to(world):
    from world.gazetteer import build_gazetteer_entry
    from test_lore_import import _png_bytes
    page = "# The Salt Guild\n\n![[guild hall.png]]\n\nThe guild weighs every cart.\n"
    files = [source("guild.md", page), source("guild hall.png", _png_bytes()),
             source("spare.png", _png_bytes((10, 10, 200)))]
    conversion = {"1": {"type": "faction", "coordinates": False, "scope": {"entries": ["realms:C1"]}}}
    review, _ = li.prepare(world, files, conversion)
    saved = li.commit(world, files, review["token"], ["1"], conversion)
    path = f"codex/Imported lore/{saved['report']['id']}/attachments/guild hall.png"
    row = by_title(world, "The Salt Guild")
    assert row["pictures"] == [path]
    own = ls.dossier(str(world), row["id"])
    assert own["figures"] == [{"kind": "picture", "path": path, "label": "The Salt Guild"}]
    realm = build_gazetteer_entry(str(world), "realms:C1")
    shown = [figure for figure in realm["figures"] if figure["kind"] == "picture"]
    assert [figure["path"] for figure in shown] == [path]
    assert str(shown[0]["label"]) == "From The Salt Guild"
    # A picture the page does not carry is no part of its gallery.
    assert not any("spare.png" in figure["path"] for figure in realm["figures"] + own["figures"])
