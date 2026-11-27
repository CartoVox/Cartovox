"""Replace in whole book lists every match first; a skipped match stays, and
one Undo replace puts every chapter back."""
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e


def test_book_replace_previews_skips_and_undoes(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Harbour book {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'Arrival', markdown='Westhaven at dawn. Westhaven wakes.\n')
    create_chapter(str(world), book, 'Departure', markdown='They left Westhaven behind.\n')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='Arrival').wait_for()
    open_panel(page, 'search')
    page.locator('#manuscript-replace-find').fill('Westhaven')
    page.locator('#manuscript-replace-with').fill('Saltmere')
    page.locator('#manuscript-replace-book').click()
    rows = page.locator('#manuscript-replace-preview-list input[data-replace-index]')
    expect(rows).to_have_count(3)
    expect(page.locator('#manuscript-replace-preview-summary')).to_contain_text('3 matches')
    folder = world / 'codex' / 'novels' / book
    assert 'Westhaven wakes' in (folder / 'Arrival.md').read_text()
    rows.nth(1).uncheck()
    page.locator('#manuscript-replace-accepted').click()
    expect(page.locator('#manuscript-replace-preview')).to_be_hidden()
    assert (folder / 'Arrival.md').read_text() == 'Saltmere at dawn. Westhaven wakes.\n'
    assert (folder / 'Departure.md').read_text() == 'They left Saltmere behind.\n'
    prose = page.locator('#manuscript-editor-pane .manuscript-prose')
    expect(prose).to_contain_text('Saltmere at dawn. Westhaven wakes.')
    notice = page.locator('#interaction-notices .interaction-notice').filter(has_text='2 replacements made')
    if notice.is_visible():
        notice.get_by_role('button', name='Dismiss status message').click()
    page.locator('#manuscript-replace-undo').click()
    expect(page.locator('#manuscript-replace-undo')).to_be_hidden()
    expect(prose).to_contain_text('Westhaven at dawn. Westhaven wakes.')
    assert (folder / 'Departure.md').read_text() == 'They left Westhaven behind.\n'
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
