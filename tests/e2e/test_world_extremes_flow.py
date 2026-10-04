"""The tallest peak and the deepest trench take you there (a Delta V1
tester: "Is there an easy way to locate the highest peak and deepest
depth?")."""
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _marker(page):
    return page.locator("#map-point-overlay .map-focus-marker")


def test_the_planet_figures_locate_the_highest_and_deepest_points(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    peak = page.locator('[data-world-extreme="highest"]')
    if not peak.is_visible():
        pytest.skip("the Planet panel is folded away at this size")
    # Straight after opening: the click must not be lost to the map loading.
    peak.click()
    expect(_marker(page)).to_have_attribute("aria-label", "Highest point. 1,750 m above the sea. Open details")
    expect(page.locator("#cell-inspector-title")).to_have_text("Highest point")
    assert page.evaluate("state.mapZoom") > 1

    page.locator('[data-world-extreme="deepest"]').click()
    expect(_marker(page)).to_have_attribute("aria-label", "Deepest point. 2,800 m below the sea. Open details")
    # One marker at a time.
    expect(_marker(page)).to_have_count(1)


def test_the_gazetteer_finds_the_deepest_point_and_marks_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    search = page.locator("#gazetteer-search")
    search.fill("deepest trench")
    page.get_by_text("Deepest point", exact=True).first.click()
    expect(page.get_by_text("2,800 m below the sea").first).to_be_visible()
    page.get_by_role("button", name="Show on map").click()
    expect(_marker(page)).to_have_attribute("aria-label", "Deepest point. 2,800 m below the sea. Open details")
