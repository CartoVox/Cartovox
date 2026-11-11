"""Labels and fields on the Outline, a saved collection, a scene dragged into
the next chapter, a character fact at the open chapter and the e-reader
preview in Read."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one planning workflow; the Outline layout is covered elsewhere')]

SCENED = 'Ilse walked north.\n\n<!-- atlas:scene id=s1 -->\n\nThe ferry waited.\n'


def test_label_filter_drag_and_a_fact_at_the_chapter(atlas_page):
    from world.manuscript import create_book, create_chapter
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Salt ledger {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Ferry', markdown=SCENED)
    create_chapter(str(world), book, 'The Letter', markdown='Joran wrote by candlelight.\n')
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    saved = lambda: json.loads(manifest.read_text(encoding='utf-8'))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ferry').wait_for()

    # A label and a field, made on the Outline.
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-planning-menu > summary').click()
    page.locator('[data-planning-add="colour_labels"]').click()
    assert wait_until(lambda: saved().get('colour_labels'), 'the new label', timeout=15)
    page.locator('[data-planning-add="scene_fields"]').click()
    assert wait_until(lambda: saved().get('scene_fields'), 'the new field', timeout=15)
    page.locator('#manuscript-planning-menu > summary').click()

    # The Ferry's second scene wears the label; the filter finds it alone.
    page.locator('#manuscript-outline-close').click()
    open_panel(page, 'plan')
    page.locator('#manuscript-scenes-list [data-scene-jump="1"]').click()
    page.locator('#manuscript-scene-colour').select_option('l1')
    assert wait_until(lambda: any(row.get('colour') == 'l1' for row in saved()['chapters'][0]['scenes']),
                      'the scene label', timeout=15)
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    expect(page.locator('.ms-outline-scene[data-colour="red"]')).to_have_count(1)
    filters = page.locator('#manuscript-outline-filters')
    filters.locator('summary').click()
    page.locator('#manuscript-outline-filter-colour').select_option('l1')
    expect(page.locator('.ms-outline-scene')).to_have_count(1)
    page.locator('#manuscript-outline-collection-save').click()
    page.locator('#text-input-value').fill('Red scenes')
    page.locator('#text-input-submit').click()
    assert wait_until(lambda: [row['name'] for row in saved().get('collections', [])] == ['Red scenes'],
                      'the saved collection', timeout=15)
    page.locator('#manuscript-outline-filter-clear').click()
    expect(page.locator('.ms-outline-scene')).to_have_count(3)

    # Drag that scene into The Letter.
    page.locator('.ms-outline-scene[data-colour="red"] .ms-outline-scene-open').drag_to(
        page.locator('[data-outline-section="The Letter"] .ms-outline-scene').first)
    letter = world / 'codex' / 'novels' / book / 'The Letter.md'
    assert wait_until(lambda: 'The ferry waited.' in letter.read_text(encoding='utf-8'),
                      'the scene moved into The Letter', timeout=15)
    expect(page.locator('[data-outline-section="The Letter"] .ms-outline-scene[data-colour="red"]')).to_have_count(1)
    page.locator('#manuscript-outline-close').click()

    # A character fact from the open chapter, in the World panel.
    open_panel(page, 'world')
    facts = page.locator('#manuscript-side-facts')
    facts.locator('summary').click()
    page.locator('#manuscript-fact-character').fill('Ilse')
    page.locator('#manuscript-fact-kind').fill('Age')
    page.locator('#manuscript-fact-value').fill('17')
    page.locator('#manuscript-fact-add').click()
    expect(facts.locator('.ms-fact-list li')).to_contain_text('17')
    assert saved()['character_facts'][0]['from'] == 'The Ferry'

    # Read previews the book on an e-reader.
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    page.locator('#manuscript-read-device').select_option('ereader')
    pages = page.locator('#manuscript-read-pages')
    expect(pages).to_have_attribute('data-device', 'ereader')
    width = page.locator('#manuscript-read-pages .manuscript-read-chapter').first.evaluate('el => el.getBoundingClientRect().width')
    assert width <= 480.5
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
