"""A book set in German prints its own words in German in Read, with a cast
page; the Session log opens and closes; Full screen hides the app and
Escape brings it back."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one writing workflow; the Write layout is covered elsewhere')]


def test_book_language_cast_page_session_log_and_full_screen(atlas_page):
    from world.manuscript import create_book, create_chapter, set_book_style, update_manuscript
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Ember ledger {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Ford', markdown='Ilse crossed at dawn.\n')
    set_book_style(str(world), book, {'chapter_numbers': True, 'contents_page': True})
    update_manuscript(str(world), {'book': book, 'action': 'set_planning', 'planning': {'character_facts': [
        {'character': 'Ilse', 'fact': 'Age', 'value': '17', 'from': 'The Ford'}]}})
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    saved = lambda: json.loads(manifest.read_text(encoding='utf-8'))['style']
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ford').wait_for()

    # The book's language and its cast page, chosen in Style.
    open_panel(page, 'style')
    page.locator('#manuscript-side-style [data-style-key="language"]').select_option('de')
    assert wait_until(lambda: saved().get('language') == 'de', 'the book language', timeout=15)
    page.locator('#manuscript-side-style [data-style-key="dramatis_personae"]').check()
    assert wait_until(lambda: saved().get('dramatis_personae') is True, 'the cast page', timeout=15)
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    pages = page.locator('#manuscript-read-pages')
    expect(pages.locator('.manuscript-matter-contents h2')).to_have_text('Inhalt')
    expect(pages.locator('.manuscript-read-chapter h2.manuscript-page-chapter')).to_have_text('Kapitel 1: The Ford')
    expect(pages.locator('.manuscript-matter-dramatis')).to_contain_text('Age: 17')
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()

    # The Session log, from the Chapter panel's goal.
    open_panel(page, 'plan')
    page.locator('#manuscript-session-open').click()
    dialog = page.locator('#manuscript-session-dialog')
    expect(dialog).to_be_visible()
    expect(dialog.locator('.ms-session-clock .ms-session-hour')).to_have_count(24)
    dialog.locator('[data-panel-close]').click()
    expect(dialog).to_be_hidden()

    # Full screen covers the app; Escape leaves it.
    page.locator('#manuscript-fullscreen-toggle').click()
    assert wait_until(lambda: page.evaluate("document.body.classList.contains('manuscript-fullscreen')"),
                      'full screen on', timeout=5)
    expect(page.locator('#manuscript-fullscreen-exit')).to_be_visible()
    page.keyboard.press('Escape')
    assert wait_until(lambda: not page.evaluate("document.body.classList.contains('manuscript-fullscreen')"),
                      'full screen off', timeout=5)
    expect(page.locator('#manuscript-fullscreen-exit')).to_be_hidden()
