"""Suggest a name in Write: a character's page carries the tongue and realm
its names are drawn from, the forge never offers a name the world or the
book holds, and the editor's menu opens only on a selected name."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SURFACE = (ROOT / "web" / "manuscript-surface.js").read_text(encoding="utf-8")
WORLD = (ROOT / "web" / "manuscript-world.js").read_text(encoding="utf-8")


def test_a_characters_dossier_names_its_tongue_realm_and_culture(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.manuscript.characters import create_character
    world = build_professionalization_world(tmp_path)
    create_character(str(world), "Ilse Varrow", {"tongue": "nordic", "realm": "The North", "culture": "Fjordfolk"})
    dossier = build_gazetteer_entry(str(world), "characters:Ilse Varrow")
    assert dossier["naming"] == {"tongue": "nordic", "realm": "The North", "culture": "Fjordfolk", "faith": "",
                                 "culture_tongue": "", "gender": ""}
    # Their pronouns choose the form of the given names Suggest a name offers.
    create_character(str(world), "Aud Varrow", {"tongue": "nordic", "pronouns": "she/her"})
    assert build_gazetteer_entry(str(world), "characters:Aud Varrow")["naming"]["gender"] == "feminine"


def test_a_characters_culture_finds_its_tongue_through_the_worlds_culture_records(tmp_path):
    import json
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.manuscript.characters import create_character
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["names"]["languages"] = {"C1": "nordic", "C2": "latin"}
    summary["names"]["tongues"] = {"nordic": {"label": "Old Harbour"}, "latin": {"label": "Upland"},
                                   "elven": {"label": "Sea Speech"}}
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    lore["realms"][1]["culture_id"] = "culture_1"
    lore["cultures"] = [
        {"id": "culture_1", "name": "Hill Clans", "demonym": "Hillish"},
        # A culture with no realm of its own speaks its naming language.
        {"id": "culture_2", "name": "Drifters", "naming_language": "Sea Speech"},
    ]
    (world / "world_lore.json").write_text(json.dumps(lore), encoding="utf-8")
    found = {}
    for person, culture in (("Ada", "Hill Clans"), ("Bel", "hillish"), ("Cai", "Drifters"), ("Dov", "Nobody")):
        create_character(str(world), person, {"culture": culture})
        found[person] = build_gazetteer_entry(str(world), f"characters:{person}")["naming"]["culture_tongue"]
    assert found == {"Ada": "latin", "Bel": "latin", "Cai": "elven", "Dov": ""}
    # Suggest a name falls back on it after the page's own tongue, realm and culture words.
    assert "wanted.culture_tongue" in WORLD


def test_a_characters_faith_is_the_worlds_or_their_own_and_finds_a_tongue(tmp_path):
    import json
    from tests.professionalization_world import build_professionalization_world
    from world.gazetteer import build_gazetteer_entry
    from world.lore_scope import world_faith_names
    from world.manuscript.characters import create_character
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    summary["names"]["languages"] = {"C1": "nordic", "C2": "latin"}
    (world / "world_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    realm = lore["realms"][1]
    lore["religions"] = [{"id": "faith_1", "name": "The Tide Mother", "canon_status": "author_canon",
                          "follower_realm_ids": [realm["id"]]}]
    (world / "world_lore.json").write_text(json.dumps(lore), encoding="utf-8")
    create_character(str(world), "Ada", {"faith": "the tide mother"})
    dossier = build_gazetteer_entry(str(world), "characters:Ada")
    facts = {fact["label"]: fact["value"] for section in dossier["sections"] for fact in section["facts"]}
    # The world's faith is shown by its own name and opens its dossier...
    assert facts["Faith"] == "The Tide Mother"
    assert any(row["id"] == "religions:faith_1" and row["kind"] == "religions" for row in dossier["related"])
    # ...and Suggest a name finds the tongue its realms speak.
    assert dossier["naming"]["faith"] == "the tide mother" and dossier["naming"]["culture_tongue"] == "latin"
    # A faith in the author's own words is shown as written.
    create_character(str(world), "Bel", {"faith": "Old ways of the hill"})
    dossier = build_gazetteer_entry(str(world), "characters:Bel")
    facts = {fact["label"]: fact["value"] for section in dossier["sections"] for fact in section["facts"]}
    assert facts["Faith"] == "Old ways of the hill" and dossier["naming"]["culture_tongue"] == ""
    assert world_faith_names(str(world)) == ["The Tide Mother"]


def test_the_forge_passes_over_the_worlds_names_and_the_ones_the_book_sends(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.name_forge import forge, taken_names
    world = str(build_professionalization_world(tmp_path))
    first = forge(world, kind="person", count=8)["names"]
    assert first and not {row["stem"].casefold() for row in first} & taken_names(world)
    # The book's cast and every name already shown are sent as exclude.
    again = forge(world, kind="person", count=8, exclude=[row["name"] for row in first])["names"]
    assert not {row["name"] for row in first} & {row["name"] for row in again}


def test_the_editor_menu_opens_on_a_selected_name_and_keeps_the_browsers_menu_otherwise():
    assert "const NAME_LIKE = " in SURFACE and "if (!mention) return openNameMenu(editorViewRef, at, event);" in SURFACE
    # A pick replaces the words only where they still stand.
    assert "state.doc.textBetween(selected.from, selected.to) === selected.name" in SURFACE
    for needle in ("openNamePicker", "data-name-pick", "data-name-more", "data-name-speakers",
                   "manuscript-side-names", "'exclude'", "bookCast()"):
        assert needle in WORLD
