"""Round ten of Write: a character's arc and the Outline's Arcs view, names
suggested on a character page and in the editor, the full word list, a
chapter's heading picture and a printer's bleed in Read."""
import base64
import io
import json
import re

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import _submit_text, open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one writing workflow; the Write layout is covered elsewhere')]


def _png() -> str:
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', (40, 20), (180, 40, 40)).save(buffer, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def test_arcs_names_word_list_heading_picture_and_bleed(atlas_page):
    from world.manuscript import create_book, create_chapter, update_manuscript
    from world.manuscript.characters import create_character
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Ferry ledger {atlas_page.viewport['name']}"
    person = f"Ilse Varrow {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Ferry', markdown='Joran walked north to the ferry at Westhaven.\n')
    create_chapter(str(world), book, 'The Letter', markdown='The ferry waited by the reeds.\n')
    update_manuscript(str(world), {'action': 'add_research', 'book': book, 'name': 'Crest.png', 'data': _png()})
    create_character(str(world), person, {})
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    saved = lambda: json.loads(manifest.read_text(encoding='utf-8'))
    chapter_text = lambda: (world / 'codex' / 'novels' / book / 'The Ferry.md').read_text(encoding='utf-8')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ferry').wait_for()

    # An editor left alone stays still: a world name's mark carries its hover
    # text as data-tip, so the hints never rewrite it and the editor never
    # redraws it back (that loop ran hundreds of times a second).
    mention = page.locator('#manuscript-editor-pane .ms-mention', has_text='Westhaven')
    expect(mention).to_have_attribute('data-tip', re.compile('Ctrl/Cmd-click'))
    assert page.evaluate("""async () => {
      let changes = 0;
      const observer = new MutationObserver(records => { changes += records.length; });
      observer.observe(document.querySelector('#manuscript-editor-pane .ProseMirror'),
                       { subtree: true, childList: true, attributes: true });
      for (let frame = 0; frame < 30; frame += 1) await new Promise(requestAnimationFrame);
      observer.disconnect();
      return changes;
    }""") == 0

    # A character's page: a beat of their arc at this chapter, and names their people would give.
    open_panel(page, 'world')
    # What the field invites is read whole, not cut off at its edge.
    assert page.locator('#manuscript-side-search').evaluate("""field => {
      const style = getComputedStyle(field), pen = document.createElement('canvas').getContext('2d');
      pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      return pen.measureText(field.placeholder).width
        <= field.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    }""")
    page.locator('#manuscript-side-search').fill(person)
    page.locator(f'#manuscript-side-results [data-gazetteer-id="characters:{person}"]').click()
    arc = page.locator('#manuscript-side-arc')
    expect(arc).to_be_visible()
    arc.locator('summary').click()
    arc.locator('#manuscript-arc-kind').select_option('want')
    arc.locator('#manuscript-arc-text').fill('To cross the river')
    arc.locator('#manuscript-arc-add').click()
    assert wait_until(lambda: [beat['text'] for beat in saved().get('character_arcs', [])] == ['To cross the river'],
                      'the beat', timeout=15)
    expect(page.locator('#manuscript-side-arc .ms-arc-list li')).to_have_count(1)
    page.locator('#manuscript-side-names').click()
    picker = page.locator('.ms-name-picker')
    expect(picker.locator('[data-name-pick]').first).to_be_visible(timeout=20_000)
    picker.locator('[data-name-close]').click()
    expect(picker).to_have_count(0)

    # The Outline's Arcs view lays the beat in its chapter.
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-outline-arcs').click()
    expect(page.locator('#manuscript-outline .ms-arc-beat')).to_have_count(1)
    expect(page.locator('#manuscript-outline .ms-arc-grid tbody th')).to_have_text(person)
    # A chapter no arc touches keeps a narrow column.
    expect(page.locator('#manuscript-outline .ms-arc-grid thead th.ms-arc-quiet')).to_have_text('2')
    page.locator('#manuscript-outline-chapters').click()
    page.locator('#manuscript-outline-close').click()

    # The editor: a selected name right-clicked is offered names in its place.
    first = page.locator('.manuscript-prose p').first
    box = first.bounding_box()
    page.mouse.dblclick(box['x'] + 12, box['y'] + box['height'] / 2)
    page.mouse.click(box['x'] + 12, box['y'] + box['height'] / 2, button='right')
    page.locator('[data-mention-action="name"]').click()
    pick = page.locator('.ms-name-picker [data-name-pick]').first
    expect(pick).to_be_visible(timeout=20_000)
    chosen = pick.locator('b').inner_text()
    pick.click()
    assert wait_until(lambda: chapter_text().startswith(f'{chosen} walked north'), 'the new name saved', timeout=20)

    # A heading picture from the research shelf, drawn above the title in Read,
    # with a printer's bleed outlined.
    open_panel(page, 'plan')
    page.locator('#manuscript-plan-heading-art').select_option('research/Crest.png')
    assert wait_until(lambda: saved()['chapters'][0].get('heading_image') == 'research/Crest.png',
                      'the heading picture', timeout=15)
    # Renamed on the shelf, it stays the chapter's heading picture.
    open_panel(page, 'draft')
    page.locator('#manuscript-research .ms-research-item', has_text='Crest').locator('[data-research-rename]').click()
    _submit_text(page, 'Rename', 'House crest')
    assert wait_until(lambda: saved()['chapters'][0].get('heading_image') == 'research/House crest.png',
                      'the heading picture following the rename', timeout=15)
    open_panel(page, 'plan')
    expect(page.locator('#manuscript-plan-heading-art')).to_have_value('research/House crest.png')
    open_panel(page, 'style')
    page.locator('[data-style-key="print_bleed"]').select_option('3mm')
    assert wait_until(lambda: saved()['style'].get('print_bleed') == '3mm', 'the bleed', timeout=15)
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    pages = page.locator('#manuscript-read-pages')
    expect(pages).to_have_attribute('data-bleed', '3mm')
    chapter = pages.locator('.manuscript-read-chapter').first
    expect(chapter.locator('.manuscript-heading-art img')).to_have_count(1)
    assert chapter.locator('.manuscript-heading-art').evaluate(
        "el => el.compareDocumentPosition(el.parentNode.querySelector('.manuscript-page-chapter')) & Node.DOCUMENT_POSITION_FOLLOWING")
    page.locator('#manuscript-read-close').click()

    # Every word of the book, found and counted per chapter.
    open_book_menu(page)
    page.locator('#manuscript-insights-toggle').click()
    page.locator('#manuscript-insights-scope-view [data-insights-scope="book"]').click()
    rows = page.locator('#manuscript-words-list tbody tr')
    expect(rows.first).to_be_visible(timeout=30_000)
    page.locator('#manuscript-words-find').fill('ferry')
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text('ferry')
    expect(rows.first.locator('td').nth(2)).to_have_text('2')
