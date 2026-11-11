"""Suggest mode: what the author types and deletes is kept as suggestions,
saved with the chapter; Read shows the text as accepted (or the suggestions
marked), Read aloud keeps its speed, and Accept all settles the chapter.
A new paragraph and an input method's word are suggestions too, each says
who made it on hover, and the chapter list can show only the chapters with
suggestions to review. A comment on the selected words takes a reply, shows
in the Comments filter, and is resolved and reopened."""
import re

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
    create_chapter(str(world), book, 'Two', markdown='Nothing to review.\n')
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
    body = pages.locator('.manuscript-read-chapter .manuscript-page-body').first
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

    # A name for the suggestions; Enter at the end proposes a paragraph and
    # an input method's word is proposed once it is composed.
    page.locator('#manuscript-suggest-name').fill('Ilse Brandt')
    page.locator('#manuscript-suggest-name').press('Tab')
    prose.get_by_text('Ilse walked home.').click()
    page.keyboard.press('End')
    page.keyboard.press('Enter')
    expect(prose.locator('p.ms-suggest-break-ins')).to_have_count(1)
    # Its ¶ alone carries the tip, not the paragraph around it.
    pilcrow = prose.locator('p.ms-suggest-break-ins .ms-suggest-mark')
    expect(pilcrow).to_have_attribute('data-tip', re.compile(r'^New paragraph, suggested by Ilse Brandt, .*\d:\d\d:\d\d'))
    expect(prose.locator('p.ms-suggest-break-ins')).not_to_have_attribute('data-tip', re.compile('.'))
    cdp = page.context.new_cdp_session(page)
    cdp.send('Input.imeSetComposition', {'text': '\u304b', 'selectionStart': 1, 'selectionEnd': 1})
    cdp.send('Input.insertText', {'text': '\u304b'})
    proposed = prose.locator('ins.ms-suggest-ins')
    expect(proposed).to_have_text('\u304b')
    expect(proposed).to_have_attribute('data-tip', re.compile(r'^Insertion, suggested by Ilse Brandt, '))
    expect(page.locator('#manuscript-suggest-count')).to_have_text('2 suggestions')
    expect(page.locator('#manuscript-words')).to_contain_text('3 words · 1 suggested')
    saved = lambda: chapter.read_text(encoding='utf-8')
    assert wait_until(lambda: 'atlas:break ins' in saved() and 'by="Ilse Brandt"' in saved(),
                      'the proposed paragraph saved with its author', timeout=15)

    # Only the chapters with suggestions to review.
    chapters = page.locator('#manuscript-chapter-list [data-chapter]')
    expect(chapters).to_have_count(2)
    page.locator('#manuscript-filter-suggestions').click()
    expect(page.locator('#manuscript-filter-suggestions')).to_have_attribute('aria-pressed', 'true')
    expect(chapters).to_have_count(1)
    expect(chapters.first).to_contain_text('2 suggestions')
    page.locator('#manuscript-filter-suggestions').click()
    expect(chapters).to_have_count(2)

    page.locator('#manuscript-suggest-reject-all').click()
    expect(prose.locator('.ms-suggest, .ms-suggest-break')).to_have_count(0)
    assert wait_until(lambda: saved().strip() == 'Ilse walked home.',
                      lambda: f'the rejected text saved (read {saved()!r})', timeout=15)
    toggle.click()
    expect(bar).to_be_hidden()

    # A comment on "walked", a reply in its thread, the Comments filter,
    # then resolved (unhighlighted, out of the filter) and reopened.
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    prose.get_by_text('Ilse walked home.').click()
    page.keyboard.press('Home')
    for _ in range(5):
        page.keyboard.press('ArrowRight')
    for _ in range(6):
        page.keyboard.press('Shift+ArrowRight')
    page.locator('#manuscript-note-add-toolbar').evaluate('button => button.click()')
    anchor = prose.locator('[data-note-id="n1"]')
    expect(anchor).to_have_text('walked')
    comments = page.locator('#manuscript-notes-list')
    comments.locator('[data-note-text="n1"]').fill('Too plain a verb?')
    assert wait_until(lambda: 'Too plain a verb?' in manifest.read_text(encoding='utf-8'), 'the comment saved', timeout=15)
    expect(comments.locator('.ms-note-byline').first).to_contain_text('Ilse Brandt')
    comments.locator('[data-note-reply-text="n1"]').fill('Strode, then.')
    comments.locator('[data-note-reply-text="n1"]').press('Enter')
    expect(comments.locator('.ms-note-reply')).to_contain_text('Strode, then.')
    filter_comments = page.locator('#manuscript-filter-comments')
    expect(filter_comments).to_contain_text('(1)')
    filter_comments.click()
    expect(chapters).to_have_count(1)
    expect(chapters.first).to_contain_text('1 comment')
    comments.locator('[data-note-resolve="n1"]').click()
    expect(comments.locator('.ms-note.resolved')).to_have_count(1)
    expect(anchor).to_have_css('background-image', 'none')
    assert anchor.evaluate("node => getComputedStyle(node).backgroundColor") == 'rgba(0, 0, 0, 0)'
    expect(chapters.first).not_to_contain_text('comment')
    comments.locator('.ms-note.resolved summary').click()
    comments.locator('[data-note-resolve="n1"]').click()
    expect(comments.locator('.ms-note.resolved')).to_have_count(0)
    expect(filter_comments).to_contain_text('(1)')
    assert wait_until(lambda: '"resolved"' not in manifest.read_text(encoding='utf-8'), 'the comment reopened', timeout=15)
    # The anchor is kept in the chapter; Read and the exports leave it out.
    assert wait_until(lambda: 'atlas:note id=n1' in saved(), 'the anchor saved in the chapter', timeout=15)
