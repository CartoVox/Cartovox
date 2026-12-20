"""Show, hide and pin controls without changing a saved world."""

import hashlib
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_customise_remembers_the_workspace_and_search_reveals_a_tool(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    saved = [path for path in atlas_page.server.world_dir.iterdir()
             if path.is_file() and path.suffix in (".npz", ".json")]

    def world_hashes():
        return {path.name: hashlib.sha256(path.read_bytes()).digest() for path in saved}

    before = world_hashes()

    def open_customise():
        page.locator("#app-settings-launcher").click()
        page.locator('[data-settings-section="customise"]').click()
        expect(page.locator("#settings-panel-customise")).to_be_visible()

    open_customise()
    first = page.locator("#customise-first-view")
    expect(page.locator("#customise-workspace")).to_have_value("world")
    page.locator("#customise-preset").select_option("essentials")
    page.locator("[data-customise-preset]").click()
    lab = page.locator('[data-customise-show="tool:btn-erosion-lab"]')
    expect(lab).not_to_be_checked()
    page.locator("#customise-preset").select_option("everything")
    page.locator("[data-customise-preset]").click()
    expect(lab).to_be_checked()
    lab.uncheck()
    page.locator('[data-customise-pin="tool:btn-map-measure"]').check()
    page.locator("#customise-search").fill("planet")
    expect(page.locator('[data-customise-pin="tool:btn-map-measure"]')).to_be_hidden()
    page.locator('[data-customise-show="panel:world-planet"]').uncheck()
    first.select_option("atlas")
    page.locator("#customise-search").clear()
    page.locator("[data-app-settings-close]").click()

    expect(page.locator("#world-planet")).to_have_attribute("data-profile-hidden", "")
    expect(page.locator("#btn-toggle-planet")).to_have_attribute("data-profile-hidden", "")
    page.locator("#workspace-pins > summary").click()
    expect(page.locator('[data-profile-pin="tool:btn-map-measure"]')).to_have_text("Measure")
    page.locator("#workspace-pins > summary").click()

    page.keyboard.press("Control+k")
    page.locator(".cmdk-input").fill("Show Erosion Lab")
    page.locator('[data-cmd-id="show:tool:btn-erosion-lab"]').click()
    expect(page.locator("#btn-erosion-lab")).to_be_visible()
    assert page.evaluate("atlasAppSettings.get().workspace.customise.visibility['tool:btn-erosion-lab']") is False

    atlas_page.failures.ignore_navigation_aborts = True
    page.locator('.workspace-btn[data-workspace="home"]').click()
    page.locator('.workspace-btn[data-workspace="world"]').click()
    expect(page.locator("#tab-atlas")).to_have_class(re.compile(r"\bactive\b"))

    page.reload()
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    atlas_page.failures.ignore_navigation_aborts = False
    open_customise()
    expect(first).to_have_value("atlas")
    expect(lab).not_to_be_checked()
    expect(page.locator('[data-customise-pin="tool:btn-map-measure"]')).to_be_checked()
    assert world_hashes() == before
    page.locator("[data-reset-workspace]").click()
    expect(page.locator('[data-customise-pin="tool:btn-map-measure"]')).not_to_be_checked()
    page.locator("[data-customise-reset]").click()
    expect(first).to_have_value("")
    expect(lab).to_be_checked()
    expect(page.locator('[data-customise-pin="tool:btn-map-measure"]')).not_to_be_checked()
