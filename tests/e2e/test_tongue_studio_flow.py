"""A tongue's studio: the script downloads as a font that opens, joins
Your fonts in one click, and a redrawn sign is kept with the world."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _seed_vahlen(world):
    """Give the fixture's peoples Vahlen, as a generated world records it."""
    from world.manifest import atomic_write_json
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["tongues"] = {"vahlen": {"label": "Vahlen", "blurb": "Hard consonants.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_the_script_becomes_a_font_and_joins_your_fonts(atlas_page, tmp_path):
    from fontTools.ttLib import TTFont
    page = atlas_page.page
    data_root = atlas_page.server.data_root
    world = data_root / "worlds" / WORLD_ID
    _seed_vahlen(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Vahlen")
    page.locator('[data-gazetteer-id="tongues:vahlen"]').first.click()
    script = page.locator('[data-ms-section="tongue-script"]')
    script.locator("summary").click()
    script.get_by_role("button", name="Font, signs and grammar").click()

    studio = page.locator("#tongue-studio")
    expect(studio).to_be_visible()
    expect(studio.locator("[data-tongue-sign]").first).to_be_visible()

    # Download as font: a TrueType file named for the tongue.
    with page.expect_download() as event:
        studio.get_by_role("link", name="Download as font (.ttf)").click()
    download = event.value
    assert download.suggested_filename == "Vahlen-script.ttf"
    saved = tmp_path / download.suggested_filename
    download.save_as(saved)
    font = TTFont(saved)
    assert font["name"].getDebugName(1) == "Vahlen Script" and font["OS/2"].fsType == 0

    # Add to Your fonts: kept in the fonts store, named for the tongue.
    studio.get_by_role("button", name="Add to Your fonts").click()
    expect(studio.locator("[data-tongue-font-status]")).to_contain_text("Added to Your fonts")
    manifest = json.loads((data_root / "fonts" / "manifest.json").read_text())
    assert [row["name"] for row in manifest["fonts"]] == ["Vahlen Script"]

    # Redraw a sign: a dot added to the first sign, saved with the world.
    first = studio.locator("[data-tongue-sign]").first
    unit = first.get_attribute("data-tongue-sign")
    first.click()
    studio.get_by_role("button", name="Add dot").click()
    studio.get_by_role("button", name="Save sign").click()
    expect(studio.locator(f'[data-tongue-sign="{unit}"].is-edited')).to_have_count(1)
    studio.screenshot(path=str(tmp_path / "tongue-script.png"))
    kept = json.loads((world / "codex" / "tongue_studio.json").read_text())
    assert kept["scripts"]["vahlen"]["glyphs"][unit][-1]["points"] == [[6.0, 8.0]]

    # The grammar declines a root of the tongue.
    studio.get_by_role("tab", name="Grammar").click()
    expect(studio.locator('[data-grammar-form^="declension"]').first).not_to_be_empty()
    studio.screenshot(path=str(tmp_path / "tongue-grammar.png"))
    studio.get_by_role("button", name="Close Tongue studio").click()
    expect(studio).to_be_hidden()
