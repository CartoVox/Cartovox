"""A tongue's dossier offers given names for a character, and Add as
character makes the page (its tongue set) and opens its dossier."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _seed_vahlen(world):
    """The fixture's peoples speak no tongue the naming engine knows; give
    it Vahlen, the way a generated world records its tongues."""
    from world.manifest import atomic_write_json
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["tongues"] = {"vahlen": {"blurb": "Hard consonants and long compounds.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_a_name_from_a_tongue_becomes_a_character(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('[data-gazetteer-id="tongues:vahlen"]').first.click()

    names = page.locator(".ms-person-names")
    expect(names.locator("li")).to_have_count(8)
    first = names.locator("li").first
    chosen = first.locator("b").inner_text()
    expect(first).to_contain_text("“")                       # what the name means
    names.screenshot(path=str(tmp_path / "tongue-names.png"))
    first.get_by_role("button", name="Add as character").click()

    expect(page.locator(".gazetteer-article h3")).to_have_text(chosen)
    text = (world / "codex" / "characters" / f"{chosen}.md").read_text()
    assert "tongue: Vahlen" in text

    # Back on the tongue, the name is taken and no longer offered.
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('[data-gazetteer-id="tongues:vahlen"]').first.click()
    expect(page.locator(".ms-person-names li").first).not_to_contain_text(chosen)
