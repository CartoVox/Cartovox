"""The Export menu shows every choice without scrolling on a laptop or larger."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_export_menu_fits_without_scrolling(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#btn-export-dropdown').click()
    menu = page.locator('#export-dropdown-menu')
    expect(menu).to_be_visible()
    sizes = page.evaluate("""() => {
      const scroll = document.querySelector('#export-dropdown-menu .export-menu-scroll');
      const menu = document.querySelector('#export-dropdown-menu');
      return {scrollHeight: scroll.scrollHeight, clientHeight: scroll.clientHeight,
              menuHeight: menu.getBoundingClientRect().height, viewport: innerHeight};
    }""")
    print(atlas_page.viewport['name'], sizes)
    if atlas_page.viewport['name'] == 'compact':
        return  # a phone may scroll the menu; it is the one place there is no room
    assert sizes['scrollHeight'] <= sizes['clientHeight'] + 1, sizes
    # Save this view is gone (owner, 16 October 2026); the Export menu offers the map as
    # it is on screen among its projection choices instead.
    expect(page.locator('#export-dropdown-menu #btn-dl-this-view')).to_have_count(0)
