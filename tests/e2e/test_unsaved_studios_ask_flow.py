"""Closing a studio with unsaved work asks first; it was dropped in silence."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _refuse_then_leave(page, dialog, close):
    """Escape and × both ask; Cancel keeps the work, Discard closes."""
    ask = page.get_by_role("dialog", name="Discard changes?")
    page.keyboard.press("Escape")
    ask.locator(".btn", has_text="Cancel").click()
    expect(ask).to_have_count(0)
    expect(dialog).to_be_visible()
    close.click()
    ask.get_by_role("button", name="Discard changes").click()
    expect(dialog).to_be_hidden()


def test_the_dynasty_studio_asks_before_a_sketched_family_goes(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    dialog = page.locator("#dynasty-dialog")

    def open_studio():
        page.evaluate("document.getElementById('btn-open-dynasty').click()")
        expect(dialog).to_be_visible()
        expect(page.locator("#dynasty-status")).to_have_text("")

    open_studio()
    page.locator("#dynasty-close").click()
    expect(dialog).to_be_hidden()
    open_studio()
    page.locator("#dynasty-add-member").click()
    page.locator("#dynasty-member-name").fill("Aldric")
    _refuse_then_leave(page, dialog, page.locator("#dynasty-close"))


def test_the_token_composer_asks_before_a_token_goes(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasTokenComposer")
    dialog = page.locator("#token-composer-dialog")
    page.evaluate("AtlasTokenComposer.open({})")
    expect(page.locator("#tok-save")).to_be_enabled()
    page.locator("#tok-name").fill("Captain Veyra")
    page.locator("#tok-save").click()
    expect(page.locator("#tok-status")).to_contain_text("Token saved.")
    page.locator("#tok-banner").fill("Of the Lantern Watch")
    page.locator("#tok-new").click()
    ask = page.get_by_role("dialog", name="Discard changes?")
    ask.locator(".btn", has_text="Cancel").click()
    expect(page.locator("#tok-banner")).to_have_value("Of the Lantern Watch")
    _refuse_then_leave(page, dialog, page.locator("#tok-close"))

    page.evaluate("AtlasTokenComposer.open({})")
    page.locator("#tok-delete").click()
    gone = page.get_by_role("dialog", name="Delete Captain Veyra? This cannot be undone.")
    gone.get_by_role("button", name="Delete").click()
    expect(page.locator("#tok-saved-list .tok-chip")).to_have_count(0)


def test_the_compass_designer_asks_before_a_design_goes(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasCompassDesigner")
    page.evaluate("AtlasCompassDesigner.instance.open()")
    dialog = page.locator("#compass-designer")
    expect(dialog).to_be_visible()
    page.locator("#compass-designer-kind").select_option("border")
    dialog.locator("select[data-design-key]").first.select_option(index=2)
    _refuse_then_leave(page, dialog, dialog.locator("[data-panel-close]"))


def test_the_tongue_studio_keeps_each_part_and_asks_before_it_goes(atlas_page):
    from world.manifest import atomic_write_json
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["tongues"] = {"vahlen": {"label": "Vahlen", "blurb": "Hard consonants.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)
    atlas_page.open_fixture_world()
    page.wait_for_function("() => window.AtlasTongueStudio")
    page.evaluate("id => AtlasTongueStudio.open({worldId: id, tongue: 'vahlen', label: 'Vahlen'})", WORLD_ID)
    studio = page.locator("#tongue-studio")
    signs = studio.locator("[data-tongue-sign]")
    expect(signs.first).to_be_visible()

    # A grammar cell written, then a sign saved: the cell stays.
    studio.get_by_role("tab", name="Grammar").click()
    cell = studio.locator("[data-grammar-cell]").first
    cell.fill("-oth")
    studio.get_by_role("tab", name="Script and font").click()
    signs.first.click()
    studio.get_by_role("button", name="Add dot").click()
    signs.nth(1).click()
    page.get_by_role("dialog", name="Discard changes?").locator(".btn", has_text="Cancel").click()
    studio.get_by_role("button", name="Save sign").click()
    expect(studio.locator("[data-tongue-sign].is-edited")).to_have_count(1)
    studio.get_by_role("tab", name="Grammar").click()
    expect(cell).to_have_value("-oth")
    _refuse_then_leave(page, studio, studio.locator("[data-panel-close]"))
