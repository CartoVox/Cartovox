"""Write chooses a world before exposing a book, timeline or lore."""
import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'minimum', 'desktop', reason='The world card and writing actions fit the desk')]


def _write(page, tab):
    page.locator('.workspace-btn[data-workspace=write]').click()
    page.locator(f'.tab-btn[data-tab={tab}]').click()


def test_manuscript_resumes_after_a_choice_in_the_library(atlas_page):
    page = atlas_page.page
    _write(page, 'manuscript')
    expect(page.locator('#manuscript-new-book')).to_be_hidden()
    page.locator('[data-write-library]').click()
    page.locator('#tab-archive [data-ui-action=open-world]:visible').first.click()
    expect(page.locator('#tab-manuscript.active #manuscript-new-book')).to_be_visible(timeout=30000)
    for button in ('new-book', 'import-book', 'import-scrivener'):
        expect(page.locator(f'#manuscript-empty #manuscript-{button}')).to_be_visible()


def test_first_book_paths_return_to_the_calling_desk(atlas_page):
    page = atlas_page.page
    page.route('**/api/worlds', lambda route: route.fulfill(json={'worlds': []}))
    atlas_page.newcomer = True
    atlas_page.reload()
    _write(page, 'chronicle')
    expect(page.locator('#chronicle-context-run')).to_be_hidden()
    for button, tab in [('new', 'explorer'), ('discover', 'discover')]:
        page.locator('[data-write-' + button + ']').click()
        expect(page.locator('#tab-' + tab)).to_be_visible()
        page.locator('#app-back').click()
        expect(page.locator('#tab-chronicle.active [data-write-backup]')).to_be_visible()
    with page.expect_file_chooser() as chooser:
        page.locator('[data-write-backup]').click()
    chooser.value.set_files([])
    expect(page.locator('#tab-chronicle.active [data-write-new]')).to_be_visible()


def test_chronicle_opens_the_named_world_without_switching_desks(atlas_page):
    page = atlas_page.page
    _write(page, 'chronicle')
    expect(page.locator('.write-recent strong')).to_have_text('Meridian Test World')
    page.locator('[data-write-open]').click()
    expect(page.locator('#tab-chronicle.active #chronicle-context-run')).to_be_visible(timeout=30000)
    expect(page.locator('.write-welcome')).to_have_count(0)
