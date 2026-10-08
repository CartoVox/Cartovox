"""Caption editing, book cover selection and page furniture through the UI."""
import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e


def open_more_menu(page):
    """Reach a writing tool: the rarer marks live in the strip's Format menu."""
    if page.locator("#write-more").count():
        page.evaluate("document.getElementById('write-more').open = true")
    return page


def open_panel(page, tab):
    """Open the manuscript panel on a tab.

    The strip's one toggle opens it; the panel's own tabs switch it, and
    they are inside the panel, so it has to be showing first.
    """
    side = page.locator('#manuscript-side')
    if side.evaluate("el => el.classList.contains('hidden')"):
        page.locator('#write-panel-toggle').click()
        side.wait_for(state='visible')
    page.locator(f'#manuscript-side-tabs [data-side-tab="{tab}"]').click()
    return page


def open_chapter_menu(page):
    """Reach a chapter action: they live in the strip's Chapter menu."""
    menu = page.locator("#write-chapter-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
    return page


def open_book_menu(page):
    """Reach a book-level control: they live in the strip's Book menu."""
    menu = page.locator("#write-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-book-menu').open = true")
    return page


def test_manuscript_design_survives_reload_and_print(atlas_page, tmp_path):
    from pypdf import PdfReader
    page = atlas_page.page
    book = 'Cover design ' + atlas_page.viewport['name']
    base = '/api/worlds/world_professionalization'

    def command(body):
        return page.evaluate('''async ({url, body}) => {
          const r = await fetch(url, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
          const value = await r.json(); if (!r.ok) throw Error(value.error); return value;
        }''', {'url': base + '/manuscript', 'body': body})

    command({'action': 'create_book', 'title': book})
    command({'action': 'create_chapter', 'book': book, 'title': 'The Sea', 'markdown': 'A paragraph beside the sea.\n'})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    editor = page.locator('.manuscript-prose')
    editor.wait_for(state='visible')
    # Place one paragraph and preserve its Markdown layout hints.
    editor.click()
    open_more_menu(page)
    page.locator('.ms-layout-menu > summary').click()
    page.locator('[data-format="align-right"]').click()
    assert editor.locator('p').first.evaluate('e => getComputedStyle(e).textAlign') == 'right'
    figures = page.request.get(atlas_page.server.url + base + '/manuscript/figures').json()['figures']
    figure = figures[0]['path']
    open_chapter_menu(page)
    page.locator('#manuscript-figure').select_option(figure)
    page.locator('#manuscript-caption').fill('Crossing the jade sea')
    page.locator('#manuscript-figure-width').select_option('50')
    page.locator('#manuscript-figure-align').select_option('right')
    page.locator('#manuscript-insert-apply').click()
    page.locator('.ms-edit-figure').click()
    assert page.locator('#manuscript-caption').input_value() == 'Crossing the jade sea'
    page.locator('#manuscript-caption').fill('Our route across the jade sea')
    page.locator('#manuscript-insert-apply').click()
    # Label and URL are separate inputs, without typing Markdown syntax.
    editor.press('ControlOrMeta+End')
    editor.press('Enter')
    open_more_menu(page)
    page.locator('#manuscript-link-edit').click()
    page.locator('#manuscript-link-label').fill('Field journal')
    page.locator('#manuscript-link-address').fill('https://example.com/journal')
    page.locator('#manuscript-insert-apply').click()
    page.locator('#manuscript-status[data-state="saved"]').wait_for(timeout=15000)
    saved = (atlas_page.server.world_dir / 'codex/novels' / book / 'The Sea.md').read_text()
    assert 'align=right' in saved and '|width=50|align=right' in saved
    assert '[Field journal](https://example.com/journal)' in saved

    open_panel(page, 'style')
    def style(key, value):
        control = page.locator(f'[data-style-key="{key}"]')
        with page.expect_response(lambda r: r.request.method == 'PATCH' and r.url.endswith('/manuscript')) as response:
            if control.evaluate('e=>e.tagName') == 'SELECT': control.select_option(value)
            else:
                control.fill(str(value)); control.press('Tab')
        assert response.value.ok
    style('page_size', 'trade')
    style('cover_title', 'The Jade Sea')
    style('author', 'Mara Venn')
    style('cover_image', figure)
    style('cover_position', 'bottom')
    style('cover_align', 'left')
    style('cover_fit', 'contain')
    style('header', 'custom')
    style('header_text', '{chapter} · Voyages')
    style('header_align', 'right')
    style('footer', 'custom')
    style('footer_text', 'Leaf {page}')
    style('footer_align', 'left')
    style('page_start', '7')
    with page.expect_response(lambda r: r.request.method == 'PATCH' and r.url.endswith('/manuscript')):
        page.locator('#manuscript-showcase').select_option('book')
    listing = page.request.get(atlas_page.server.url + '/api/worlds').json()['worlds']
    assert next(w for w in listing if w['id'] == 'world_professionalization')['showcase']['kind'] == 'book'
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    page.locator('#manuscript-read-info').filter(has_text='1 chapter').wait_for()
    cover = page.locator('.manuscript-page-title')
    rect = cover.bounding_box()
    assert abs(rect['height'] / rect['width'] - 1.5) < .02
    reader = page.locator('#manuscript-read-pages').bounding_box()
    assert rect['y'] + rect['height'] <= reader['y'] + reader['height']
    assert cover.locator('h1').inner_text() == 'The Jade Sea'
    assert page.locator('.manuscript-page-figure figcaption').inner_text() == 'Our route across the jade sea'
    assert page.locator('.manuscript-page-figure').get_attribute('data-align') == 'right'
    page.screenshot(path=str(tmp_path / 'designed-cover.png'))
    page.evaluate('window.print = () => { window.__designPrint = true; }')
    page.locator('#manuscript-read-print').click()
    page.wait_for_function('window.__designPrint === true')
    pdf_path = tmp_path / 'designed-book.pdf'
    page.pdf(path=str(pdf_path), prefer_css_page_size=True, print_background=True)
    pages = [p.extract_text() for p in PdfReader(pdf_path).pages]
    assert 'The Jade Sea' in pages[0] and 'Leaf ' not in pages[0]
    assert 'Leaf 7' in pages[1] and 'Voyages' in pages[1]
    assert any('Our route across the jade sea' in p for p in pages[1:])
    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
    # Reload reaches the saved cover in Library before returning to the book.
    atlas_page.reload()
    card = page.locator('.card-media-open[data-world-id="world_professionalization"] .ms-cover')
    assert card.locator('h1').inner_text() == 'The Jade Sea'
    card_box = card.bounding_box()
    media_box = page.locator('.card-media').filter(has=card).bounding_box()
    assert card_box['y'] >= media_box['y']
    assert card_box['y'] + card_box['height'] <= media_box['y'] + media_box['height']
    assert card_box['x'] >= media_box['x']
    assert card_box['x'] + card_box['width'] <= media_box['x'] + media_box['width']
    resume_cover = page.locator('.library-continue-media .ms-cover')
    assert resume_cover.locator('h1').inner_text() == 'The Jade Sea'
    assert resume_cover.evaluate('''el => {
      const cover = el.getBoundingClientRect(), media = el.parentElement.getBoundingClientRect();
      return cover.left >= media.left && cover.right <= media.right
        && cover.top >= media.top && cover.bottom <= media.bottom;
    }''')
    atlas_page.open_fixture_world()
    page.locator('.world-chip-button').click()
    assert page.locator('.world-chip-row[data-world-id="world_professionalization"] .ms-cover h1').inner_text() == 'The Jade Sea'
    page.locator('.world-chip-button').click()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    page.locator('#manuscript-read-info').filter(has_text='1 chapter').wait_for()
    page.locator('#manuscript-edit-cover').click()
    assert page.locator('#manuscript-cover-map').input_value() == figure
    assert page.locator('[data-style-key="cover_position"]').input_value() == 'bottom'
    with page.expect_response(lambda r: r.request.method == 'PATCH' and r.url.endswith('/manuscript')):
        page.locator('#manuscript-showcase').select_option('none')
