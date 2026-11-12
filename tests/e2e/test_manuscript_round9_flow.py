"""Writing days share out the book's words, List my other books fills the
Also by page Read prints, and a scene field rated from 1 to 10 is drawn by
the Outline's Ratings view."""
import json

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import open_book_menu, wait_until
from e2e.browser_helpers import open_manuscript_panel as open_panel

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'desktop', reason='one writing workflow; the Write layout is covered elsewhere')]

SCENED = 'Ilse walked north.\n\n<!-- atlas:scene id=s1 -->\n\nThe ferry waited.\n'


def test_writing_days_also_by_and_scene_ratings(atlas_page):
    from world.manuscript import create_book, create_chapter, set_book_style, update_manuscript
    page, world = atlas_page.page, atlas_page.server.world_dir
    book = f"Salt ledger {atlas_page.viewport['name']}"
    earlier = f"Salt road {atlas_page.viewport['name']}"
    create_book(str(world), earlier)
    set_book_style(str(world), earlier, {'author': 'Ana Vel'})
    create_book(str(world), book)
    set_book_style(str(world), book, {'author': 'Ana Vel'})
    create_chapter(str(world), book, 'The Ferry', markdown=SCENED)
    create_chapter(str(world), book, 'The Letter', markdown='Joran wrote by candlelight.\n')
    update_manuscript(str(world), {'action': 'set_goal', 'book': book, 'book_words': 90000,
                                   'deadline': '2099-12-31'})
    manifest = world / 'codex' / 'novels' / book / 'manuscript.json'
    saved = lambda: json.loads(manifest.read_text(encoding='utf-8'))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    page.locator('#manuscript-title').filter(has_text='The Ferry').wait_for()

    # Writing days: Saturday and Sunday off, and the pace speaks of writing days.
    open_panel(page, 'plan')
    days = page.locator('#manuscript-book-days [data-writing-day]')
    expect(days).to_have_count(7)
    days.nth(5).uncheck()
    assert wait_until(lambda: saved()['goals']['writing_days'] == [0, 1, 2, 3, 4, 6], 'Saturday off', timeout=15)
    days.nth(6).uncheck()
    assert wait_until(lambda: saved()['goals']['writing_days'] == [0, 1, 2, 3, 4], 'the weekend off', timeout=15)
    expect(page.locator('#manuscript-book-progress')).to_contain_text('writing day')

    # A rated scene field, set on the Outline and scored in the Plan tab.
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-planning-menu > summary').click()
    page.locator('[data-planning-add="scene_fields"]').click()
    assert wait_until(lambda: saved().get('scene_fields'), 'the new field', timeout=15)
    page.locator('[data-planning-row="scene_fields"] [data-planning-scale]').check()
    assert wait_until(lambda: saved()['scene_fields'][0].get('scale') is True, 'the scale', timeout=15)
    page.locator('#manuscript-planning-menu > summary').click()
    page.locator('#manuscript-outline-close').click()
    rating = page.locator('#manuscript-scene-custom [data-scene-field="f1"]')
    expect(rating).to_have_attribute('type', 'number')
    rating.fill('7')
    rating.press('Tab')
    scene = lambda ident: next((row for row in saved()['chapters'][0].get('scenes', []) if row['id'] == ident), {})
    assert wait_until(lambda: scene('open').get('fields') == {'f1': '7'},
                      'the first rating', timeout=15)
    page.locator('#manuscript-scenes-list [data-scene-jump="1"]').click()
    rating.fill('3')
    rating.press('Tab')
    assert wait_until(lambda: scene('s1').get('fields') == {'f1': '3'},
                      'the second rating', timeout=15)
    open_book_menu(page)
    page.locator('#manuscript-outline-toggle').click()
    page.locator('#manuscript-outline-ratings').click()
    chart = page.locator('#manuscript-outline .ms-rating-chart')
    expect(chart.locator('.ms-rating-dot')).to_have_count(2)
    expect(chart.locator('.ms-rating-line')).to_have_count(1)
    expect(page.locator('.ms-rating-legend')).to_have_text('Field 1')
    page.locator('#manuscript-outline-chapters').click()
    page.locator('#manuscript-outline-close').click()

    # Also by: the world's other book by Ana Vel, printed under her name.
    open_panel(page, 'style')
    page.locator('#manuscript-also-by-fill').click()
    assert wait_until(lambda: saved()['style'].get('also_by') == earlier, 'the Also by page', timeout=15)
    expect(page.locator('#manuscript-also-by')).to_have_value(earlier)
    open_book_menu(page)
    page.locator('#manuscript-read-toggle').click()
    also = page.locator('#manuscript-read-pages .manuscript-matter-also-by')
    expect(also.locator('h2')).to_have_text('Also by Ana Vel')
    expect(also).to_contain_text(earlier)
