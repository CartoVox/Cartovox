"""Name opacity says why it waits: it follows a solid Name background."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

REASON = "Set Name background to On to choose how solid it is."


@pytest.mark.viewports("desktop", "minimum")
def test_name_opacity_names_the_background_it_waits_for(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    menu = page.locator("#map-view-menu")
    if menu.get_attribute("open") is None:
        menu.locator("summary").first.click()
    style = page.locator("#map-name-style")
    if style.get_attribute("open") is None:
        style.locator("summary").first.click()
    background = page.locator("#map-name-background")
    opacity = page.locator("#map-name-opacity")
    expect(background).to_be_enabled()
    for choice in ("off", "look"):
        background.select_option(choice)
        expect(opacity).to_be_disabled()
        # Not the generic "becomes available when its required inputs are
        # ready": the author is told which control to change.
        expect(opacity).to_have_attribute("aria-description", REASON)
    background.select_option("on")
    expect(opacity).to_be_enabled()
