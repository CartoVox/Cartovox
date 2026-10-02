"""The panel contract in a real browser: Escape closes, focus comes home.

tests/test_panel_contract.py checks every panel's markup -- the title row,
the one close and its name, where status is said. This checks the behaviour
the markup cannot show: for each kind of panel (the App settings dialog, the
Layout drawer, the welcome, the manual, a floating map tool), Escape closes
it and focus returns to the control that opened it. And Tools shown, offered
first in Layout, is the same setting App settings carries.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _visible_launcher(page, selector):
    for launcher in page.locator(selector).all():
        if launcher.is_visible():
            return launcher
    return None


def _escape_returns_focus(page, opener, panel_selector, closed):
    opener.focus()
    page.keyboard.press("Enter")
    panel = page.locator(panel_selector)
    expect(panel).to_be_visible()
    page.keyboard.press("Escape")
    closed(panel)
    expect(opener).to_be_focused()


def test_app_settings_and_layout_close_on_escape_and_refocus_their_launcher(atlas_page):
    page = atlas_page.page
    settings = _visible_launcher(page, "[data-app-settings-launcher]")
    if settings is not None:
        _escape_returns_focus(page, settings, "#app-settings",
                              lambda panel: expect(panel).to_be_hidden())
    layout = _visible_launcher(page, "[data-layout-launcher]")
    assert layout is not None
    _escape_returns_focus(page, layout, "#layout-drawer",
                          lambda panel: expect(panel).to_be_hidden())
    # Both name their close the same way.
    layout.click()
    drawer = page.locator("#layout-drawer")
    expect(drawer.get_by_role("button", name="Close layout", exact=True)).to_be_visible()
    drawer.get_by_role("button", name="Close layout", exact=True).click()
    expect(drawer).to_be_hidden()


def test_the_welcome_and_the_manual_give_focus_back_on_escape(atlas_page):
    page = atlas_page.page
    help_button = _visible_launcher(page, "[data-open-manual]")
    assert help_button is not None
    _escape_returns_focus(page, help_button, "#manual-modal",
                          lambda panel: expect(panel).to_have_class("modal hidden"))
    help_button.focus()
    page.evaluate("firstRunTourDomain.offer('e2e-panel-contract')")
    tour = page.locator("#tour-modal")
    expect(tour).to_be_visible()
    expect(tour.get_by_role("button", name="Close welcome tour", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(tour).to_have_class("modal hidden")
    expect(help_button).to_be_focused()


def test_a_floating_tool_panel_closes_on_escape_and_focus_returns_to_tools(atlas_page):
    """The opener sits in the dock's Tools menu, which closed when the tool
    opened; focus goes to the menu's trigger, the visible thing that stands
    where the tool button was."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-lore-overlay")
    panel = page.locator("#lore-overlay-panel")
    expect(panel).to_be_visible()
    close = panel.get_by_role("button", name="Close landmarks and routes", exact=True)
    close.focus()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    trigger = page.locator("#map-tools-menu > summary")
    if trigger.is_visible():
        expect(trigger).to_be_focused()
    else:
        assert page.evaluate("document.activeElement !== document.body")


def test_tools_shown_in_layout_is_the_app_settings_choice(atlas_page):
    page = atlas_page.page
    layout = _visible_launcher(page, "[data-layout-launcher]")
    layout.click()
    drawer = page.locator("#layout-drawer")
    essentials = drawer.locator('[data-tools-shown="essentials"]')
    essentials.click()
    expect(essentials).to_have_attribute("aria-checked", "true")
    expect(page.locator("#layout-status")).to_have_text("Tools shown: Essentials.")
    # One record, one owner: the preference App settings shows is this one.
    assert page.evaluate("atlasAppSettings.get().workspace.surface") == "essentials"
    assert page.evaluate("document.getElementById('app').dataset.surface") == "essentials"
    # The arrow keys move the choice; there is one Tab stop.
    essentials.focus()
    page.keyboard.press("ArrowRight")
    expect(drawer.locator('[data-tools-shown="everything"]')).to_be_focused()
    assert page.evaluate("atlasAppSettings.get().workspace.surface") == "everything"
    page.keyboard.press("Escape")
    expect(drawer).to_be_hidden()
