"""A sub-language is chosen at the top of the tongue studio, and its grammar is its own."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _seed(world) -> None:
    from world.manifest import atomic_write_json

    summary = json.loads((world / "world_summary.json").read_text())
    summary.setdefault("names", {})["tongues"] = {
        "vahlen": {"label": "Vahlen", "blurb": "Hard consonants.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_the_studio_writes_a_sub_language(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    _seed(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "cultures")
    expect(page.get_by_role("heading", name="Language tree")).to_be_visible()

    form = page.locator("[data-language-form]")
    form.locator("select[name=parent]").select_option(label="Vahlen")
    form.locator("input[name=name]").fill("High Vahlen")
    form.get_by_role("button", name="Add a sub-language").click()
    expect(page.locator(".culture-tree-node", has_text="High Vahlen")).to_be_visible()
    overlay = json.loads((world / "codex" / "culture_tree.json").read_text())
    ident = next(row["id"] for row in overlay["languages"]["added"] if row["name"] == "High Vahlen")

    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('[data-gazetteer-id="tongues:vahlen"]').first.click()
    script = page.locator('[data-ms-section="tongue-script"]')
    script.locator("summary").click()
    script.get_by_role("button", name="Font, signs and grammar").click()
    studio = page.locator("#tongue-studio")
    expect(studio).to_be_visible()
    studio.locator("#tongue-studio-language").select_option(value=ident)
    expect(studio.locator("#tongue-studio-script-note")).to_contain_text("Vahlen")
    expect(studio.locator("#tongue-studio-title")).to_contain_text("High Vahlen")
    studio.get_by_role("tab", name="Grammar").click()
    studio.get_by_role("button", name="Save grammar").click()
    expect(studio.locator("#tongue-studio-status")).to_contain_text("The grammar is saved")

    stored = json.loads((world / "codex" / "tongue_studio.json").read_text())
    assert ident in stored["tongues"] and "vahlen" not in stored["tongues"]
    assert stored["tongues"][ident]["grammar"]["nouns"]["cases"]
