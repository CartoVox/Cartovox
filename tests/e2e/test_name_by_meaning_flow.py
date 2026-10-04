"""A name asked for by what it should mean: the Naming studio's *Name it by
meaning* offers names in the place's own tongue built from roots for the
author's words, says which root carries which word, and the one chosen is
locked with that meaning."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _seed_vahlen_name(world):
    """The fixture's names carry no tongue; name Westhaven in Vahlen the way
    a generated world does, so it has a dictionary to be named from."""
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["etymology"] = {"cities": {
        "C1": {"name": "Westhaven", "stem": "Westhaven", "kind": "city", "lang": "vahlen",
               "roots": [{"form": "west", "meaning": "west"}, {"form": "haven", "meaning": "haven"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_a_name_is_found_by_what_it_means_and_kept_with_that_meaning(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_name(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "names")

    card = page.locator("article.name-record:visible").filter(
        has=page.locator("h3", has_text="Westhaven")).first
    card.get_by_role("button", name="Name it by meaning").click()
    dialog = page.locator("#name-meaning-modal")
    expect(dialog).to_be_visible()
    expect(page.locator("#name-meaning-title")).to_have_text("A new name for Westhaven")
    page.locator("#name-meaning-words").fill("wolf harbour north")
    page.locator("#name-meaning-find").click()

    first = dialog.locator("article.name-meaning-card").first
    expect(first).to_be_visible()
    expect(dialog).to_contain_text("is a town named in Vahlen")
    # Each word is carried by a root, or said to be the nearest, or left out.
    expect(first).to_contain_text("for “wolf”")
    expect(dialog).to_contain_text("has nothing for “north”")
    chosen = first.locator("h3").inner_text()
    roots = first.locator("p").nth(1).inner_text()
    assert roots.startswith(("Varg ‘wolf’", "Ulf ‘wolf")), roots
    dialog.locator(".modal-content").screenshot(path=str(tmp_path / "name-by-meaning.png"))

    first.get_by_role("button", name="Use this name").click()
    expect(dialog).to_be_hidden()
    renamed = page.locator("article.name-record:visible").filter(
        has=page.locator("h3", has_text=chosen)).first
    expect(renamed).to_contain_text("(your meaning)")

    choice = json.loads((world / "name_choices.json").read_text())["entities"]["cities:C1"]
    assert choice["selected"] == chosen and choice["locked"] is True
    assert choice["meaning"].startswith("wolf")
