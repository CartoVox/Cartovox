"""A long book title stays whole in the Manuscript book menu.

At 960 x 640 with 125% text the chapter rail is narrow, and a native
select used to clip the chosen title. The author's rule is that no text
there is cut off, in every interface language.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from clipped_text import CANDIDATES, SCAN, format_rows
from test_manuscript_split_flow import _book
from test_no_clipped_text import _wait_for_rendered_controls

pytestmark = [pytest.mark.e2e, pytest.mark.viewports(
    'minimum', reason='the 960 x 640 window where a long book title was cut off')]

LANGUAGES = ('en', 'de', 'fr', 'es', 'pt', 'pl')
LONG_TITLE = (
    'The Chronicle of the Northern Marches and the Lost Harbour of Vahlen'
)
BOOK_MENU = (
    '#write-rail-book, #manuscript-book-select, #write-rail-book-menu, '
    '#write-book-menu'
)


def _scan_book_menu(page, language):
    rows = page.evaluate(SCAN, {
        'candidates': f'{BOOK_MENU}, {BOOK_MENU} :is({CANDIDATES})',
        'userText': [],
    })
    kept = []
    for row in rows:
        inside = page.locator(row['selector']).evaluate(
            """e => !!(e.closest('#write-rail-book')
                       || e.closest('#write-book-menu')
                       || e.id === 'manuscript-book-select')"""
        )
        if inside:
            kept.append({**row, 'viewport': 'minimum', 'theme': 'dark',
                         'surface': f'Manuscript book menu/{language}'})
    return kept


def test_a_long_book_title_is_shown_whole_in_the_book_menu(atlas_page):
    page = atlas_page.page
    _book(atlas_page, LONG_TITLE)
    page.evaluate(
        "() => atlasAppSettings.set({appearance:{textScale:1.25, motion:'reduced'}})"
    )
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(LONG_TITLE)
    page.locator('#manuscript-editor-pane .manuscript-prose').filter(
        has_text='The lantern swung.').wait_for()

    failures = []
    for language in LANGUAGES:
        page.evaluate(
            """language => atlasAppSettings.set({
                 appearance: {language, textScale: 1.25, motion: 'reduced'}
               })""",
            language,
        )
        expect(page.locator('html')).to_have_attribute('lang', language)
        expect(page.locator('html')).to_have_attribute('data-text-scale', '1.25')
        _wait_for_rendered_controls(page)

        select = page.locator('#manuscript-book-select')
        expect(select).to_be_visible()
        shown = select.evaluate("""el => {
          const option = el.selectedOptions[0];
          return {
            title: option ? option.textContent : '',
            scrollWidth: el.scrollWidth,
            clientWidth: el.clientWidth,
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
          };
        }""")
        assert shown['title'] == LONG_TITLE
        if (shown['scrollWidth'] > shown['clientWidth'] + 1
                or shown['scrollHeight'] > shown['clientHeight'] + 1):
            failures.append(
                f"{language}: book title cut off in the selector "
                f"({shown['scrollWidth']}x{shown['scrollHeight']} in "
                f"{shown['clientWidth']}x{shown['clientHeight']})"
            )

        failures.extend(format_rows(_scan_book_menu(page, language)).splitlines())

        page.evaluate("document.getElementById('write-rail-book-menu').open = true")
        _wait_for_rendered_controls(page)
        failures.extend(format_rows(_scan_book_menu(page, language)).splitlines())
        page.evaluate("document.getElementById('write-rail-book-menu').open = false")

        page.evaluate("document.getElementById('write-book-menu').open = true")
        _wait_for_rendered_controls(page)
        failures.extend(format_rows(_scan_book_menu(page, language)).splitlines())
        page.evaluate("document.getElementById('write-book-menu').open = false")

    assert not failures, 'Cut-off text in the Manuscript book menu:\n' + '\n'.join(
        line for line in failures if line)
