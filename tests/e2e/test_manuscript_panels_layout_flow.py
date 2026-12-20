"""Direct optional writing panels retain the page, caret and saved chapter."""
from urllib.parse import quote

import pytest
from playwright.sync_api import expect

from test_manuscript_split_flow import _book

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('appearance', [('cartovox-dark', 'comfortable', 1),
                                        ('parchment-light', 'compact', 1.25)])
def test_optional_panels_are_direct_and_preserve_editing(atlas_page, tmp_path, appearance):
    page = atlas_page.page
    book = f"Panel desk {atlas_page.viewport['name']}"
    chapter, _ = _book(atlas_page, book)
    page.evaluate('''([theme,density,textScale]) =>
      atlasAppSettings.set({appearance:{theme,density,textScale,motion:'reduced'}})
    ''', list(appearance))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    editor = page.locator('#manuscript-editor-pane .manuscript-prose')
    expect(editor).to_contain_text('The lantern swung.')
    if page.locator('#manuscript-side').is_visible():
        page.locator('#manuscript-side-close').click()
    tabs = page.locator('#manuscript-side-tabs [data-side-tab]')
    assert tabs.count() == 6
    for button in tabs.all():
        expect(button).to_be_visible()
        box = button.bounding_box()
        assert 0 <= box['x'] and box['x'] + box['width'] <= atlas_page.viewport['width']
    # The visible Chapters action presses the existing collapse controller.
    if atlas_page.viewport['name'] == 'compact':
        assert page.locator('#write-panel-bar').bounding_box()['height'] <= 84
        page.locator('#write-chapter-menu > summary').click()
        menu_box = page.locator('#write-chapter-menu .write-menu-body').bounding_box()
        assert menu_box['y'] >= 0
        assert menu_box['y'] + menu_box['height'] <= page.locator('.workspace-nav').bounding_box()['y']
        page.keyboard.press('Escape')
    before = page.locator('#manuscript-editor-pane').bounding_box()
    assert before['height'] >= 120
    # Select visible prose, rather than the centre of the page-height editor
    # which can lie outside a compact scrolling viewport.
    editor.locator('p').first.click()
    page.keyboard.press('ControlOrMeta+End')
    page.locator('#write-chapters-toggle').click()
    expect(page.locator('#write-chapters-toggle')).to_have_attribute('aria-expanded', 'false')
    after = page.locator('#manuscript-editor-pane').bounding_box()
    dimension = 'height' if atlas_page.viewport['width'] <= 760 else 'width'
    assert after[dimension] > before[dimension] + 100
    assert page.evaluate('''() => document.querySelector('.manuscript-prose')
      .contains(getSelection().anchorNode)''')
    if atlas_page.viewport['name'] != 'compact':
        page.locator('#write-chapters-toggle').click()
    for target in ('plan', 'draft', 'world', 'search', 'style', 'insights', 'trash'):
        if target == 'trash':
            page.locator('#write-rail-book-menu > summary').click()
            page.locator('#manuscript-trash-open').click()
        else:
            page.locator(f'#manuscript-side-tabs [data-side-tab="{target}"]').click()
        panel_id = 'manuscript-side-find' if target == 'search' else f'manuscript-side-{target}'
        expect(page.locator(f'#{panel_id}')).to_be_visible()
        expect(page.locator('#write-panel-toggle')).to_have_attribute('aria-expanded', 'true')
        side = page.locator('#manuscript-side')
        assert side.evaluate('el => el.scrollWidth <= el.clientWidth + 1'), side.evaluate('''el => {
          const right = el.getBoundingClientRect().left + el.clientWidth;
          return [...el.querySelectorAll('*')].filter(node =>
            node.getBoundingClientRect().right > right + 1).slice(0, 12)
            .map(node => [node.id || node.className || node.tagName, node.getBoundingClientRect().width]);
        }''')
        if target == 'search':
            page.locator('#manuscript-book-search').fill('lantern')
            expect(page.locator('#manuscript-search-results')).to_contain_text('lantern')
            for option in ('case', 'whole', 'regex'):
                toggle = page.locator(f'#manuscript-find-{option}')
                assert toggle.bounding_box()['width'] <= 24
                toggle.check()
                expect(toggle).to_be_checked()
                toggle.uncheck()
            page.locator('#manuscript-side').screenshot(path=str(tmp_path / 'manuscript-find.png'))
        page.locator('#write-panel-toggle').click()
        expect(page.locator('#manuscript-side')).to_be_hidden()
        if target == 'trash':
            expect(page.locator('#write-rail-book-menu > summary')).to_be_visible()
            continue
        expect(page.locator(f'#manuscript-side-tabs [data-side-tab="{target}"]')).to_be_visible()
    # Arrow keys use the same tabs and move focus with selection.
    page.locator('#manuscript-side-tabs [data-side-tab="plan"]').focus()
    page.keyboard.press('ArrowRight')
    expect(page.locator('#manuscript-side-draft')).to_be_visible()
    expect(page.locator('#manuscript-side-tabs [data-side-tab="draft"]')).to_be_focused()
    page.locator('#manuscript-side-tabs [data-side-tab="plan"]').click()
    page.locator('#manuscript-plan-pov').fill('Mara')
    page.locator('#manuscript-plan-pov').press('Tab')
    expect(page.locator('#manuscript-plan-save')).to_contain_text('Plan saved')
    if atlas_page.viewport['name'] != 'compact':
        # Beside an open panel the page keeps a full writing column; the
        # 960 x 640 window (RD44) has 570 px of it, about 70 characters.
        floor = 560 if atlas_page.viewport['name'] == 'minimum' else 590
        assert page.locator('#manuscript-editor-pane').bounding_box()['width'] >= floor
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.keyboard.press('Escape')
    page.screenshot(path=str(tmp_path / 'manuscript-panels.png'), full_page=True)
    # Focus reserves the full width even if a docked panel was open.
    page.locator('#manuscript-focus-toggle').click()
    expect(page.locator('#write-panel-bar')).to_be_hidden()
    expect(page.locator('#manuscript-side')).to_be_hidden()
    body = page.locator('#manuscript-body').bounding_box()
    assert page.locator('#write-desk').bounding_box()['width'] >= body['width'] - 1
    page.locator('#manuscript-focus-toggle').click()
    expect(page.locator('#write-panel-bar')).to_be_visible()
    page.locator('#manuscript-side-close').click()
    editor.fill('A revised arrival at the lantern gate.\n\nThe harbour answered.')
    page.locator('#manuscript-save').click()
    expect(page.locator('#manuscript-status')).to_have_text(f'Saved in {book}')
    url = f'{atlas_page.server.url}/api/worlds/world_professionalization/manuscript/chapter?book={quote(book)}&chapter={quote(chapter)}'
    assert 'A revised arrival' in page.request.get(url).json()['markdown']
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    expect(editor).to_contain_text('A revised arrival')
    page.locator('#manuscript-side-tabs [data-side-tab="plan"]').click()
    expect(page.locator('#manuscript-plan-pov')).to_have_value('Mara')
    expect(page.locator('#write-chapters-toggle')).to_have_attribute(
        'aria-expanded', 'false' if atlas_page.viewport['name'] == 'compact' else 'true')


@pytest.mark.viewports('compact', reason='bottom sheets can cover their own triggers on a phone')
def test_can_dismiss_compact_book_tools_without_choosing_an_action(atlas_page):
    page = atlas_page.page
    book = "Pocket notebook"
    _book(atlas_page, book)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    menu = page.locator('#write-book-menu')
    trigger = menu.locator(':scope > summary')
    trigger.click()
    close = menu.get_by_role('button', name='Close', exact=True)
    expect(close).to_be_in_viewport()
    close.click()
    expect(trigger).to_be_focused()
    expect(menu.locator('.write-menu-body')).to_be_hidden()
    expect(page.locator('#manuscript-editor-pane .manuscript-prose')).to_contain_text('The lantern swung.')


@pytest.mark.viewports('desktop', reason='chapter tools wrap to the right of the desk at 900 pixels')
def test_docked_chapter_menu_fits_the_writing_desk(atlas_page):
    page = atlas_page.page
    book = 'Docked desk'
    _book(atlas_page, book)
    page.set_viewport_size({'width': 900, 'height': 720})
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    menu = page.locator('#write-chapter-menu')
    menu.locator(':scope > summary').click()
    body = menu.locator('.write-menu-body').bounding_box()
    desk = page.locator('#manuscript-main').bounding_box()
    assert body['x'] >= desk['x'] - 1
    assert body['x'] + body['width'] <= desk['x'] + desk['width'] + 1


def test_a_long_chapter_name_wraps_whole_beside_a_panel(atlas_page):
    """With Insights open, a long chapter name was cut to "Chapter 1-
    Crossing at Kara…" (QA116S turn 4): it wraps instead, whole."""
    from clipped_text import scan
    from test_manuscript_split_flow import BASE, _remove_manuscript_fixture
    page = atlas_page.page
    book = f"Long names {atlas_page.viewport['name']}"
    title = "Chapter Twelve and the Long Road Down from the Salt Marshes to the Sea"
    _remove_manuscript_fixture(atlas_page, book)
    for body in ({"action": "create_book", "title": book},
                 {"action": "create_chapter", "book": book, "title": title,
                  "markdown": "The road ran on.\n"}):
        page.evaluate("""async ({url, body}) => {
          const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(body)});
          if (!r.ok) throw Error((await r.json()).error);
        }""", {"url": BASE + "/manuscript", "body": body})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option(book)
    expect(page.locator('#manuscript-title')).to_have_text(title)
    page.locator('#manuscript-side-tabs [data-side-tab="insights"]').click()
    expect(page.locator('#manuscript-side-insights')).to_be_visible()
    assert scan(page, '#manuscript-title') == []
