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


def test_find_scope_and_book_style_follow_the_writing_desk(atlas_page):
    from test_manuscript_split_flow import _book, _open_split

    page = atlas_page.page
    book = 'Salt Road'
    _, second = _book(atlas_page, book)
    _open_split(atlas_page, book, second)
    page.locator('#manuscript-beside-pane .manuscript-prose').click()
    expect(page.locator('#manuscript-status')).to_contain_text('The Harbour')
    page.locator('[data-side-tab="search"]').click()
    scope = page.locator('#manuscript-find-scope')
    expect(scope).to_have_value('chapter')
    page.locator('#manuscript-book-search').fill('lantern')
    results = page.locator('#manuscript-search-results')
    for area in ('book', 'series'):
        scope.select_option(area)
        expect(results).to_contain_text('The Lantern')
        scope.select_option('chapter')
        expect(results).not_to_contain_text('The Lantern')
    page.locator('[data-side-tab="style"]').click()
    expect(page.locator('#manuscript-style-example')).to_contain_text('The harbour slept.')
    measure = page.locator('[data-style-key="measure"]')
    old = measure.input_value()
    measure.select_option(index=0)
    page.locator('#manuscript-style-undo').click()
    expect(measure).to_have_value(old)
    page.locator('#manuscript-side-close').click()
    expect(page.locator('#manuscript-beside-pane .manuscript-prose')).to_be_focused()


def test_overview_questions_and_local_review_history(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'dossier')
    question = page.locator('.author-question-card').first
    expect(question).to_contain_text('Show on map')
    question.get_by_text('Dismiss', exact=True).click()
    expect(question).to_be_hidden()
    page.locator('.codex-nav-link[data-view=questions]').click()
    question.get_by_text('Restore', exact=True).click()
    expect(question).to_contain_text('Dismiss')
    page.locator('#review-open').click()
    page.locator('#review-source-naming').click()
    page.locator('#review-source-questions').click()
    page.locator('#app-back').click()
    expect(page.locator('#review-source-naming')).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('Alt+ArrowLeft')
    expect(page.locator('#review-all')).to_have_attribute('aria-pressed', 'true')
    page.locator('#review-close').click()
    expect(question).to_be_visible()
