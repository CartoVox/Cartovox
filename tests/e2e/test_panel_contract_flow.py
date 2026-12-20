"""The panel contract in a real browser: Escape closes, focus comes home.

tests/test_panel_contract.py checks every panel's markup -- the title row,
the one close and its name, where status is said. This checks the behaviour
the markup cannot show: for each kind of panel (the App settings dialog, the
Layout drawer, the welcome, the manual, a floating map tool), Escape closes
it and focus returns to the control that opened it. And Tools shown, offered
first in Layout, is the same setting App settings carries.
"""

from __future__ import annotations

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect
from e2e.browser_helpers import map_layer_search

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
    # Layout is a section of App settings (1.0): Escape closes the dialog
    # around it, and it goes with it.
    page.evaluate("atlasLayout.open()")
    drawer = page.locator("#layout-drawer")
    expect(drawer).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#app-settings")).to_be_hidden()
    expect(drawer).to_be_hidden()


def test_the_welcome_and_the_manual_give_focus_back_on_escape(atlas_page):
    page = atlas_page.page
    help_button = _visible_launcher(page, "[data-open-manual]")
    assert help_button is not None
    _escape_returns_focus(page, help_button, "#manual-modal",
                          lambda panel: expect(panel).to_have_class("modal hidden"))
    # The climate card is now opened on demand from Help & guides.
    atlas_page.as_newcomer()
    page.evaluate("sessionStorage.removeItem('cartovox.titleScreenSeen')")
    atlas_page.reload()
    welcome = page.locator("#title-welcome")
    expect(welcome).to_be_hidden()
    page.locator('[data-title-action="help"]').click()
    page.locator('[data-title-welcome-open]').click()
    expect(welcome).to_be_visible()
    expect(welcome.get_by_role("button", name="Close welcome", exact=True)).to_be_visible()
    welcome.get_by_role("button", name="Start my own world", exact=True).focus()
    page.keyboard.press("Escape")
    expect(welcome).to_be_hidden()
    expect(page.locator("#title-screen")).to_be_visible()
    page.wait_for_function(
        "document.getElementById('title-screen').contains(document.activeElement)")
    page.keyboard.press("Escape")
    page.wait_for_function("document.documentElement.dataset.titleScreen === 'left'")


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
    """Layout lives under the Tools shown field in App settings, the one
    place it is chosen (Delta V16: two homes read as two settings)."""
    page = atlas_page.page
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    page.evaluate("atlasLayout.open()")
    drawer = page.locator("#layout-drawer")
    expect(drawer).to_be_visible()
    assert drawer.locator("[data-tools-shown]").count() == 0
    expect(page.locator("#settings-panel-workspace")).to_be_visible()
    expect(page.locator('#settings-panel-workspace input[name="surface"][value="essentials"]')).to_be_checked()
    page.locator('#settings-panel-workspace label:has(input[name="surface"][value="everything"])').click()
    assert page.evaluate("atlasAppSettings.get().workspace.surface") == "everything"
    page.keyboard.press("Escape")


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_map_overview_layers_and_planet_have_reachable_close_controls(atlas_page, theme):
    page = atlas_page.page
    atlas_page.set_theme(theme)
    page.evaluate("atlasAppSettings.set({workspace:{surface:'everything'}})")
    atlas_page.open_fixture_world()
    for task, panel_id, close_id in (
        ('world', 'world-context-panel', 'btn-close-world-overview'),
        ('maps', 'generated-map-library', 'btn-close-map-library'),
    ):
        show_tasks(page)
        opener = page.locator(f'[data-world-task="{task}"]')
        panel = page.locator(f'#{panel_id}')
        if not panel.is_visible():
            opener.click()
        close = page.locator(f'#{close_id}')
        expect(close).to_be_visible()
        assert close.evaluate('''el => {
          const r = el.getBoundingClientRect();
          return r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight
            && el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        }''')
        close.click()
        expect(panel).to_be_hidden()
        expect(opener).to_be_focused()
        opener.click()
        close.focus()
        page.keyboard.press('Escape')
        expect(panel).to_be_hidden()
        expect(opener).to_be_focused()

    # Search Escape clears the query, then folds the field back to its
    # button, before it closes the library.
    atlas_page.open_map_library()
    field = map_layer_search(page)
    field.fill('river')
    field.press('Escape')
    expect(field).to_have_value('')
    expect(page.locator('#generated-map-library')).to_be_visible()
    field.press('Escape')
    expect(field).to_be_hidden()
    expect(page.locator('#btn-map-search')).to_be_focused()
    expect(page.locator('#generated-map-library')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#generated-map-library')).to_be_hidden()

    planet = page.locator('#world-planet')
    if not planet.is_visible():
        page.locator('#map-view-menu > summary').click()
        page.locator('#btn-toggle-planet').click()
    # At laptop widths it is folded; the close must still be available.
    close = page.locator('#btn-close-planet')
    expect(close).to_be_visible()
    box = close.bounding_box()
    assert min(box['width'], box['height']) >= 32
    assert close.evaluate('''el => {
      const r = el.getBoundingClientRect();
      return r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight
        && el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    }''')
    if planet.evaluate("el => el.classList.contains('is-folded')"):
        # Folded to its pill, the close stands on the same row, after it.
        pill = page.locator('#btn-unfold-planet').bounding_box()
        box = close.bounding_box()
        assert box['x'] >= pill['x'] + pill['width']
        assert abs((box['y'] + box['height'] / 2) - (pill['y'] + pill['height'] / 2)) <= 2
    close.click()
    expect(planet).to_be_hidden()
    expect(page.locator('#btn-toggle-planet')).to_have_attribute('aria-pressed', 'false')
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-toggle-planet').click()
    expect(planet).to_be_visible()
    page.locator('#map-view-menu > summary').click()
    close.focus()
    page.keyboard.press('Escape')
    expect(planet).to_be_hidden()


def test_manual_tasks_are_searchable_and_their_workspace_paths_open(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('[data-open-manual]:visible').first.click()
    manual = page.locator('#manual-modal')
    index = manual.locator('.manual-task-index')
    index.locator('summary').click()
    paths = index.locator('.manual-task-path').all_text_contents()
    search = manual.get_by_role('searchbox')
    search.fill('numbered models')
    expect(index.locator('article:visible')).to_have_count(1)
    expect(index.get_by_role('heading', name='Interlocking map tiles')).to_be_visible()
    search.press('Escape')
    expect(search).to_have_value('')
    manual.locator('[data-close-manual][data-panel-close]').click()
    tabs = {
        'Create › Brief': ('create', 'explorer'), 'Create › Deep Time': ('create', 'history'),
        'World › Map': ('world', 'studio'), 'World › Travel': ('world', 'travel'),
        'World › Atlas': ('world', 'atlas'), 'World › Campaign': ('world', 'campaign'),
        'World › Scene Studio': ('world', 'scenes'), 'Write › Compendium': ('write', 'dossier'),
        'Write › Chronicle': ('write', 'chronicle'), 'Write › Manuscript': ('write', 'manuscript'),
        'Discover': ('discover', 'discover'), 'Library': ('home', 'archive'),
    }
    assert set(paths) == {*tabs, 'Settings'}
    for workspace, tab in tabs.values():
        atlas_page.open_workspace(workspace, tab)
    page.locator('#app-settings-launcher').click()
    expect(page.locator('#app-settings')).to_be_visible()
