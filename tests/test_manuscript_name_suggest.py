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
    assert dossier["naming"] == {"tongue": "nordic", "realm": "The North", "culture": "Fjordfolk", "gender": ""}
    # Their pronouns choose the form of the given names Suggest a name offers.
    create_character(str(world), "Aud Varrow", {"tongue": "nordic", "pronouns": "she/her"})
    assert build_gazetteer_entry(str(world), "characters:Aud Varrow")["naming"]["gender"] == "feminine"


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
