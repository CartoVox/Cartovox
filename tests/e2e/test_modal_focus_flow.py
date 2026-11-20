"""A div modal behaves like a modal for the keyboard and for a screen reader."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_help(page):
    help_button = page.locator('.header-actions [data-open-manual]')
    help_button.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#manual-modal')).not_to_have_class('modal hidden')
    return help_button


def test_the_manual_takes_focus_holds_tab_and_gives_focus_back(atlas_page):
    page = atlas_page.page
    help_button = _open_help(page)
    page.wait_for_function(
        "document.getElementById('manual-modal').contains(document.activeElement)")
    # The page behind is inert while the manual is up; live regions are not.
    assert page.locator('main.main-content').evaluate('element => element.inert')
    assert page.locator('header.app-header').evaluate('element => element.inert')
    assert not page.locator('#generation-dock').evaluate('element => element.inert')
    # Tab never leaves the manual, in either direction.
    for key in ['Tab'] * 40 + ['Shift+Tab'] * 40:
        page.keyboard.press(key)
        assert page.evaluate(
            "document.getElementById('manual-modal').contains(document.activeElement)"), key
    page.keyboard.press('Escape')
    expect(page.locator('#manual-modal')).to_have_class('modal hidden')
    expect(help_button).to_be_focused()
    assert not page.locator('main.main-content').evaluate('element => element.inert')


def test_a_modal_that_owns_escape_keeps_it(atlas_page):
    page = atlas_page.page
    marked = page.evaluate("""
        [...document.querySelectorAll('.modal[role="dialog"]')]
          .map(modal => [modal.id, modal.dataset.modalEscape || modal.dataset.modalManager || ''])
    """)
    marks = dict(marked)
    # The drawing canvas and the map review cancel a stroke on Escape before
    # anything closes; the shared confirmation dialog manages itself.
    assert marks['world-canvas'] == 'own'
    assert marks['import-viewer'] == 'own'
    assert marks['text-input-modal'] == 'off'
    assert marks['manual-modal'] == ''


def test_the_first_tab_offers_a_way_past_the_header(atlas_page):
    page = atlas_page.page
    page.evaluate("document.activeElement && document.activeElement.blur()")
    skip = page.locator('[data-skip-link]')
    # Hidden until reached, and reached before anything else in the app.
    assert skip.evaluate("element => element.getBoundingClientRect().bottom <= 0")
    skip.focus()
    assert skip.evaluate("element => element.getBoundingClientRect().top >= 0")
    first = page.evaluate("""
        [...document.querySelectorAll('#app a[href], #app button, #app input, #app select')]
          .find(element => element.offsetParent !== null || element.matches('[data-skip-link]'))
          ?.hasAttribute('data-skip-link')""")
    assert first is True
    page.keyboard.press('Enter')
    expect(page.locator('#main-content')).to_be_focused()


@pytest.mark.viewports('desktop', reason='the keyboard stack is independent of the dock width')
def test_escape_returns_through_palette_shortcuts_and_map_layers(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    palette = page.locator('.cmdk-input')
    # Reopen an existing palette, as on a desk that has already used Search.
    page.keyboard.press('Control+k')
    expect(palette).to_be_focused()
    page.keyboard.press('Escape')
    layers = page.locator('#map-view-menu')
    trigger = layers.locator(':scope > summary')
    trigger.click()
    trigger.focus()
    expect(layers).to_have_attribute('open', '')
    page.keyboard.press('?')
    shortcuts = page.locator('.cmdk-cheat.is-keys')
    close = shortcuts.locator('[data-panel-close]')
    expect(close).to_be_focused()
    page.keyboard.press('Control+k')
    expect(palette).to_be_focused()
    # The field must actually be the top painted item at its centre.
    assert palette.evaluate("""el => {
      const r = el.getBoundingClientRect();
      return el === document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    }""")
    page.keyboard.press('Escape')
    expect(palette).to_be_hidden()
    expect(close).to_be_focused()
    expect(layers).to_have_attribute('open', '')
    page.keyboard.press('Escape')
    expect(shortcuts).to_be_hidden()
    expect(trigger).to_be_focused()
    expect(layers).to_have_attribute('open', '')
    page.keyboard.press('Escape')
    expect(layers).not_to_have_attribute('open', '')
    expect(trigger).to_be_focused()
