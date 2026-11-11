"""Outline cards take a synopsis, the Timeline orders scenes, Ideas keep a line."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = pytest.mark.e2e


def test_plan_on_the_cards_in_story_time_with_an_idea(atlas_page):
    from world.manuscript import create_book, create_chapter, set_scene_details
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Salt road {atlas_page.viewport['name']}"
    create_book(str(world), book)
    create_chapter(str(world), book, 'The Ferry', markdown='Ilse walked north.\n')
    create_chapter(str(world), book, 'The Letter', markdown='Joran wrote by candlelight.\n')
    set_scene_details(str(world), book, 'The Ferry', 'open', {'year': 412, 'day': 40})
    set_scene_details(str(world), book, 'The Letter', 'open', {'year': 398, 'day': 200})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ferry').wait_for()

    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    synopsis = page.locator('textarea[data-outline-synopsis="The Letter"]')
    synopsis.fill('Joran forges the letter that starts it all.')
    page.locator('textarea[data-outline-summary]').first.click()
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'

    def saved_synopsis():
        rows = json.loads(manifest.read_text(encoding='utf-8'))['chapters']
        return next(row for row in rows if row['file'] == 'The Letter').get('synopsis', '')

    assert wait_until(lambda: saved_synopsis().startswith('Joran forges'),
                      'the synopsis written on the card', timeout=15)

    page.locator('#manuscript-outline-timeline').click()
    years = page.locator('.ms-timeline-year > h3')
    expect(years).to_have_text(['Year 398', 'Year 412'])
    expect(page.locator('.ms-timeline-year').first.locator('.ms-timeline-flag')).to_have_text('Told later')
    page.locator('#manuscript-outline-close').click()

    open_panel(page, 'draft')
    page.locator('#manuscript-idea-text').fill('The ferryman lied about the snow')
    page.locator('#manuscript-idea-add').click()
    expect(page.locator('#manuscript-ideas-list textarea')).to_have_value('The ferryman lied about the snow')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
