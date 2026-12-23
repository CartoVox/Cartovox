"""Species & creatures and Religions are full Compendium tabs.

Species & creatures lists the author's bestiary and the world's species,
searches them, opens a page for each and hands an entry to the editor that
already owns it (the bestiary dialog, the wildlife editor behind the Species
& varieties map). Religions lists every faith as a linked page, and its Edit
opens the faith's fields in place. Opening either tab writes nothing.
"""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

FIXTURE_ID = "world_professionalization"


def _world(atlas_page):
    return atlas_page.server.data_root / "worlds" / FIXTURE_ID


def _seed_species(world):
    bestiary = {
        "schema": 1, "revision": 0,
        "creatures": [{
            "id": "fenhound1", "name": "Fen hound",
            "description": "Hunts the reed beds at dusk.",
            "danger": 3, "lair": "cave", "biomes": [],
            "near_volcanoes": False, "near_power": False,
            "stats": [{"name": "Armour", "value": "12"}],
        }],
    }
    (world / "bestiary.json").write_text(json.dumps(bestiary))
    config = json.loads((world / "world_config.json").read_text())
    config["custom_species"] = [{
        "id": "author_marshheron", "name": "Marsh heron", "kind": "animal",
        "domain": "land", "note": "Stalks the shallows at dawn.",
        "uses": ["game"], "envelope": {"precip": [400, 1600]},
    }]
    (world / "world_config.json").write_text(json.dumps(config))


def _seed_religion(world):
    faith = {
        "id": "faith_tide", "name": "Tidekeepers",
        "description": "They keep the tides hours.",
        "kind": "Folk", "canon_status": "author_canon",
    }
    for filename in ("world_lore.json", "world_lore.generated.json"):
        path = world / filename
        lore = json.loads(path.read_text()) if path.exists() else {}
        lore["religions"] = [faith]
        path.write_text(json.dumps(lore))


def test_species_and_creatures_tab_lists_searches_and_edits(atlas_page):
    page = atlas_page.page
    world = _world(atlas_page)
    _seed_species(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    # Opening the world may canonise its lore files; the tab itself must not
    # write, so the reading is taken from here.
    unchanged = {name: (world / name).read_bytes()
                 for name in ("world_data.npz", "world_lore.json", "world_lore.generated.json")}
    open_compendium_section(page, "species")
    content = page.locator("#dossier-content")
    expect(content.get_by_role("heading", name="Species & creatures", exact=True)).to_be_visible()
    expect(content.locator('[data-species-creature="fenhound1"]')).to_be_visible()
    expect(content.locator('[data-species-species="author_marshheron"]')).to_be_visible()

    # Search narrows the list; clearing it brings every section back.
    page.locator("#codex-search").fill("heron")
    expect(content.locator('[data-species-species="author_marshheron"]')).to_be_visible()
    expect(content.locator('[data-species-creature="fenhound1"]')).to_have_count(0)
    page.locator("#codex-search").fill("")
    expect(content.locator('[data-species-creature="fenhound1"]')).to_be_visible()

    # A creature opens its page, and closes its editor without writing.
    content.locator('[data-species-creature="fenhound1"]').click()
    expect(content.get_by_role("heading", name="Fen hound", exact=True)).to_be_visible()
    expect(content.get_by_text("Hunts the reed beds at dusk.")).to_be_visible()
    content.locator("[data-species-edit-creature]").click()
    editor = page.locator("#codex-creature-editor")
    expect(editor).to_be_visible()
    expect(page.locator("#codex-bestiary-name")).to_have_value("Fen hound")
    page.locator("#codex-bestiary-preview summary").click()
    draft = page.locator("#codex-bestiary-preview article")
    expect(draft.locator("h1")).to_have_text("Fen hound")
    page.locator("#codex-bestiary-description").fill("Reeds and rain")
    expect(draft).to_contain_text("Reeds and rain")
    page.locator("#codex-creature-editor-close").click()
    expect(editor).to_be_hidden()
    for name, before in unchanged.items():
        assert (world / name).read_bytes() == before, name

    # Editing saves through the bestiary, and the page reads the new words.
    content.locator("[data-species-edit-creature]").click()
    page.locator("#codex-bestiary-description").fill("Hunts the harbour pilings at dusk.")
    page.locator("#codex-bestiary-save").click()
    expect(page.locator("#codex-bestiary-status")).to_contain_text("Creature saved", timeout=30000)
    page.locator("#codex-creature-editor-close").click()
    expect(content.get_by_text("Hunts the harbour pilings at dusk.")).to_be_visible(timeout=30000)
    saved = json.loads((world / "bestiary.json").read_text())
    assert saved["creatures"][0]["description"] == "Hunts the harbour pilings at dusk."

    # A species page edits in the wildlife editor the map already owns.
    content.locator("[data-species-back]").click()
    content.locator('[data-species-species="author_marshheron"]').click()
    expect(content.get_by_role("heading", name="Marsh heron", exact=True)).to_be_visible()
    content.locator("[data-species-edit-species]").click()
    wildlife = page.locator("#wildlife-editor")
    expect(wildlife).to_be_visible()
    expect(wildlife.locator('[name="name"]')).to_have_value("Marsh heron")
    wildlife.locator('[name="note"]').fill("Stalks the tidal flats.")
    wildlife.get_by_role('button', name='Save species').click()
    expect(wildlife).to_be_hidden(timeout=30000)
    expect(content.get_by_text("Stalks the tidal flats.")).to_be_visible(timeout=30000)
    config = json.loads((world / "world_config.json").read_text())
    assert config["custom_species"][0]["note"] == "Stalks the tidal flats."


def test_religions_tab_lists_faiths_opens_their_pages_and_edits_in_place(atlas_page):
    page = atlas_page.page
    world = _world(atlas_page)
    _seed_religion(world)
    lore_files = ("world_lore.json", "world_lore.generated.json")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    # Opening the world may canonise its lore files; the tab itself must not
    # write, so the reading is taken from here.
    unchanged = {name: (world / name).read_bytes() for name in lore_files}
    open_compendium_section(page, "religions")
    content = page.locator("#dossier-content")
    expect(content.get_by_role("heading", name="Religions", exact=True)).to_be_visible()
    faith_link = content.locator('a[data-wikilink="Tidekeepers"]')
    expect(faith_link).to_be_visible()
    expect(content.get_by_text("They keep the tides hours.")).to_be_visible()

    # The Compendium search reads the page's words.
    page.locator("#codex-search").fill("Tidekeepers")
    expect(content.get_by_role("heading", name='Search results for "Tidekeepers"')).to_be_visible()
    page.locator("#codex-search").fill("")
    expect(content.get_by_role("heading", name="Religions", exact=True)).to_be_visible()

    # The faith's name opens its Gazetteer page, and reading it writes nothing.
    faith_link.click()
    expect(page.locator(".gazetteer-article header h3")).to_contain_text("Tidekeepers")
    for name, before in unchanged.items():
        assert (world / name).read_bytes() == before, name

    # Edit sits on the Religion page and saves the faith in place.
    open_compendium_section(page, "religions")
    content.get_by_role("button", name="Edit Tidekeepers").click()
    field = content.locator('[data-describe-field$="|domain"]')
    expect(field).to_be_visible()
    field.fill("Tides")
    field.press("Tab")
    expect(content.get_by_text("Saved", exact=True)).to_be_visible(timeout=30000)
    content.get_by_role("button", name="Back to Religions").click()
    expect(content.get_by_text("Tides", exact=True)).to_be_visible(timeout=30000)


def test_a_creature_being_written_is_kept_and_deleting_one_asks(atlas_page):
    """Another creature, New creature or a reload dropped what was typed, and
    Delete creature took one away at once with no way back."""
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    world = _world(atlas_page)
    _seed_species(world)

    def edit():
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "dossier")
        open_compendium_section(page, "species")
        page.locator('#dossier-content [data-species-creature="fenhound1"]').click()
        page.locator("#dossier-content [data-species-edit-creature]").click()

    description = page.locator("#codex-bestiary-description")
    edit()
    description.fill("Howls at the spring tide.")
    page.locator("#codex-bestiary-new").click()
    expect(description).to_have_value("")
    page.locator("#codex-bestiary-name").fill("Mud drake")
    page.locator("#codex-bestiary-select").select_option("fenhound1")
    expect(description).to_have_value("Howls at the spring tide.")
    expect(page.locator("#codex-bestiary-status")).to_have_text("Not saved yet.")

    atlas_page.reload()
    edit()
    expect(description).to_have_value("Howls at the spring tide.")
    page.locator("#codex-bestiary-new").click()
    expect(page.locator("#codex-bestiary-name")).to_have_value("Mud drake")
    page.locator("#codex-bestiary-discard").click()
    expect(page.locator("#codex-bestiary-name")).to_have_value("")
    page.locator("#codex-bestiary-select").select_option("fenhound1")
    page.locator("#codex-bestiary-discard").click()
    expect(description).to_have_value("Hunts the reed beds at dusk.")
    expect(page.locator("#codex-bestiary-discard")).to_be_hidden()

    page.locator("#codex-bestiary-delete").click()
    ask = page.get_by_role("dialog", name="Delete Fen hound? This cannot be undone.")
    ask.locator(".btn", has_text="Cancel").click()
    assert json.loads((world / "bestiary.json").read_text())["creatures"]
    page.locator("#codex-bestiary-delete").click()
    ask.get_by_role("button", name="Delete creature").click()
    expect(page.locator("#codex-bestiary-status")).to_have_text("Creature deleted.")
    assert not json.loads((world / "bestiary.json").read_text())["creatures"]
