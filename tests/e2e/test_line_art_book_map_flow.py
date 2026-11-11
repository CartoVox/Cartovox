"""Line art on the World map, the book map placed in a chapter, and the
book's paths: the controls an author clicks, end to end."""
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import _remove_manuscript_fixture
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e

DRAWN = """() => {
  const layer = document.getElementById('map-symbol-layer');
  return Boolean(layer && !layer.classList.contains('hidden') && !layer.dataset.pending
    && !state.mapDetailPending && layer.querySelectorAll('use').length > 0);
}"""


def test_symbol_drawing_asks_for_line_art_and_shows_the_symbols(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    atlas_page.wait_for_map_ready()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function("() => !document.getElementById('map-symbols-drawing').disabled")
    with page.expect_response(lambda response: 'set=line_art' in response.url and response.ok):
        page.locator('#map-symbols-drawing').select_option('line_art')
    # Choosing a drawing shows the symbols, drawn from the pen-and-ink family.
    expect(page.locator('#map-symbols-toggle')).to_be_checked()
    page.locator('#map-view-menu > summary').click()
    page.wait_for_function(DRAWN, timeout=60_000)


def test_the_book_map_is_placed_in_the_chapter_and_the_paths_open(atlas_page):
    page = atlas_page.page
    book = 'Book map ' + atlas_page.viewport['name']
    base = '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate('''async ({url, body}) => {
          const r = await fetch(url, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
          const value = await r.json(); if (!r.ok) throw Error(value.error); return value;
        }''', {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'The Coast', 'markdown': 'They rode west.\n'})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace('write', 'manuscript')
        page.locator('#manuscript-book-select').select_option(book)
        page.locator('.manuscript-prose').wait_for(state='visible')
        open_panel(page, 'style')
        fieldset = page.locator('#manuscript-book-map')
        fieldset.scroll_into_view_if_needed()
        expect(fieldset.locator('#book-map-borders')).to_be_checked()
        fieldset.locator('#book-map-roads').check()
        with page.expect_response(lambda response: '/book-map?' in response.url and 'save=1' in response.url
                                  and 'roads=1' in response.url) as answered:
            fieldset.get_by_role('button', name='Place in the chapter').click()
        assert answered.value.ok
        expect(page.locator('#book-map-status')).to_contain_text('Placed in the chapter')

        open_panel(page, 'world')
        page.locator('[data-book-paths]').click()
        dialog = page.locator('#book-paths')
        expect(dialog).to_be_visible()
        expect(dialog.locator('#book-paths-map')).to_be_visible()
        dialog.locator('[data-panel-close]').click()
        expect(dialog).to_be_hidden()
    finally:
        _remove_manuscript_fixture(atlas_page, book)
