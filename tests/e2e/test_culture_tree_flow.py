"""Cultures: add a subculture, hide a generated culture, and bring it back."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _seed(world) -> None:
    from world.manifest import atomic_write_json

    culture = {"id": "culture_1", "name": "Seed People", "demonym": "Seeder",
               "archetype": "fishers", "philosophy": "The tide decides.",
               "environment": "coast", "primary_hearth": "Haven"}
    lore_path = world / "world_lore.json"
    lore = json.loads(lore_path.read_text()) if lore_path.exists() else {}
    lore["cultures"] = [culture]
    atomic_write_json(str(lore_path), lore)
    generated = world / "world_lore.generated.json"
    generated_lore = json.loads(generated.read_text()) if generated.exists() else {}
    generated_lore["cultures"] = [culture]
    atomic_write_json(str(generated), generated_lore)
    summary = json.loads((world / "world_summary.json").read_text())
    names = summary.setdefault("names", {})
    tongues = names.setdefault("tongues", {})
    tongues["vahlen"] = {"label": "Vahlen", "blurb": "Hard consonants.", "stress": "initial"}
    if isinstance(summary.get("lore"), dict):
        summary["lore"]["cultures"] = [culture]
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_add_a_subculture_and_hide_a_generated_culture(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    _seed(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "cultures")
    expect(page.get_by_role("heading", name="Culture tree")).to_be_visible()
    expect(page.locator(".culture-tree-node", has_text="Seed People")).to_be_visible()
    generated = (world / "world_lore.generated.json").read_bytes()

    form = page.locator("[data-culture-form]")
    form.locator("input[name=name]").fill("Harbour Kin")
    form.get_by_role("button", name="Add a culture").click()
    harbour = page.locator(".culture-tree-branch", has_text="Harbour Kin")
    expect(harbour.first).to_be_visible()
    harbour.first.get_by_role("button", name="Add a subculture").click()
    form.locator("input[name=name]").fill("Net Menders")
    form.get_by_role("button", name="Add a culture").click()
    expect(harbour.first.locator(".culture-tree-children")).to_contain_text("Net Menders")

    page.locator(".culture-tree-node", has_text="Seed People").get_by_role("button", name="Hide").click()
    expect(page.locator(".culture-tree-node", has_text="Seed People")).to_have_count(0)
    hidden = page.locator(".culture-tree-hidden")
    expect(hidden).to_contain_text("Seed People")
    hidden.get_by_role("button", name="Bring back").click()
    expect(page.locator(".culture-tree-node", has_text="Seed People")).to_be_visible()
    page.locator(".culture-tree-node", has_text="Net Menders").get_by_role("button", name="Remove").click()
    # The author's own is gone for good, so it asks first.
    ask = page.get_by_role("dialog", name="Delete Net Menders? This cannot be undone.")
    ask.get_by_role("button", name="Remove").click()
    expect(page.locator(".culture-tree-node", has_text="Net Menders")).to_have_count(0)

    assert (world / "world_lore.generated.json").read_bytes() == generated
    overlay = json.loads((world / "codex" / "culture_tree.json").read_text())
    assert overlay["cultures"]["hidden"] == []
    assert [row["name"] for row in overlay["cultures"]["added"]] == ["Harbour Kin"]
