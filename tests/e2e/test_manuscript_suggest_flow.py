"""Suggest mode: what the author types and deletes is kept as suggestions,
saved with the chapter; Read shows the text as accepted (or the suggestions
marked), Read aloud keeps its speed, and Accept all settles the chapter."""
import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one writing workflow; the Write layout is covered elsewhere')]


def test_suggest_mode_tracks_edits_and_read_shows_them_accepted(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Suggestions {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'One', markdown='She walked home.\n')
    chapter = world / 'codex' / 'novels' / book / 'One.md'
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='One').wait_for()
    prose = page.locator('#manuscript-editor-pane .manuscript-prose')
    prose.wait_for(state='visible')

    toggle = page.locator('#manuscript-format [data-format="suggest"]')
    toggle.click()
    expect(toggle).to_have_attribute('aria-pressed', 'true')
    bar = page.locator('#manuscript-suggest-bar')
    expect(bar).to_be_visible()
    # Typed at the end, and "She" typed over: three suggestions.
    prose.get_by_text('She walked home.').click()
    page.keyboard.press('End')
    page.keyboard.type(' Then she slept.')
    page.keyboard.press('Home')
    for _ in range(3):
        page.keyboard.press('Shift+ArrowRight')
    page.keyboard.type('Ilse')
    expect(prose.locator('del.ms-suggest-del')).to_have_text('She')
    expect(page.locator('#manuscript-suggest-count')).to_have_text('3 suggestions')
    assert wait_until(lambda: chapter.read_text(encoding='utf-8').count('<!-- atlas:ins id=') == 2,
                      'the suggestions saved with the chapter', timeout=15)

    # Read shows the chapter as accepted; Show suggestions marks them.
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    pages = page.locator('#manuscript-read-pages')
    body = pages.locator('.manuscript-read-chapter .manuscript-page-body')
    expect(body).to_contain_text('Ilse walked home. Then she slept.')
    show = page.locator('#manuscript-read-suggestions')
    expect(show).to_be_visible()
    show.check()
    expect(body.locator('del.ms-suggest-del')).to_have_text('She')
    expect(body.locator('ins.ms-suggest-ins').first).to_have_text('Ilse')
    # Read aloud's speed is a kept preference.
    page.locator('#manuscript-read-rate').select_option('1.25')
    assert page.evaluate("JSON.parse(localStorage.getItem('cartovox.manuscriptReadAloud.v1')).rate") == 1.25
    page.locator('#manuscript-read-close').click()

    # One by one: from "Ilse", Next selects the sentence typed after it, and
    # Reject takes it away.
    prose.locator('ins.ms-suggest-ins').first.click()
    page.locator('#manuscript-suggest-next').click()
    page.locator('#manuscript-suggest-reject').click()
    expect(page.locator('#manuscript-suggest-count')).to_have_text('2 suggestions')
    page.locator('#manuscript-suggest-accept-all').click()
    expect(prose.locator('.ms-suggest')).to_have_count(0)
    expect(page.locator('#manuscript-suggest-count')).to_have_text('Suggesting: your edits are marked for review.')
    assert wait_until(lambda: chapter.read_text(encoding='utf-8').strip() == 'Ilse walked home.',
                      lambda: f'the accepted text saved (read {chapter.read_text(encoding="utf-8")!r})', timeout=15)
    toggle.click()
    expect(bar).to_be_hidden()
