"""The keyboard is never left on nothing: what opens takes the focus, and what
closes hands it back to what opened it."""
import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('laptop', 'minimum',
                                                     reason='the World toolbars at both desktop sizes')]


def press(page, selector):
    """Focus by keyboard modality, then Enter."""
    page.keyboard.press('Shift')
    page.locator(selector).focus()
    page.keyboard.press('Enter')


def tool(page, identifier):
    page.keyboard.press('Shift')
    summary = page.locator('#map-tools-menu > summary')
    summary.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#map-tools-menu')).to_have_attribute('open', '')
    press(page, f'#{identifier}')
    return summary


def test_the_sculptor_takes_the_keyboard_and_gives_it_back(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    opener = page.locator('#btn-open-sculptor')
    press(page, '#btn-open-sculptor')
    expect(page.locator('#editor-toolbar > summary')).to_be_focused()
    # A tool reached by Tab stands below the picker that stays put, and a
    # field's ring is drawn in the dock's own light colour.
    page.locator('#sculpt-tool-select').focus()
    ring, field = page.evaluate("""() => {
        const style = getComputedStyle(document.activeElement);
        const light = text => text.match(/[\\d.]+/g).slice(0, 3).reduce((sum, part) => sum + Number(part), 0);
        return [light(style.outlineColor), light(style.backgroundColor)]; }""")
    assert ring > field + 250
    for _ in range(12):
        page.keyboard.press('Tab')
        assert page.evaluate("""() => { const box = document.activeElement.getBoundingClientRect();
            const hit = document.elementFromPoint(box.x + box.width / 2, box.y + 6);
            return document.activeElement.contains(hit) || !document.activeElement.matches('.editor-tool-btn'); }"""), \
            page.evaluate('document.activeElement.innerText')
    press(page, '#btn-close-sculptor')
    expect(page.locator('#editor-toolbar')).not_to_have_attribute('open', '')
    expect(opener).to_be_focused()


@pytest.mark.parametrize('identifier', ['btn-add-hotspot', 'btn-climate-explain'])
def test_a_tool_that_waits_for_a_place_brings_the_map_cursor(atlas_page, identifier):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    summary = tool(page, identifier)
    cursor = page.locator('#keyboard-map-surface')
    expect(cursor).to_be_focused()
    page.keyboard.press('Escape')
    expect(page.locator(f'#{identifier}')).to_have_attribute('aria-pressed', 'false')
    expect(page.locator('#keyboard-map-control')).to_be_hidden()
    expect(summary).to_be_focused()


def test_escape_puts_the_free_map_cursor_away(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.keyboard.press('Tab')
    viewport = page.locator('#map-viewport')
    viewport.focus()
    # The map fills its frame: its ring is drawn inside, where it shows.
    assert page.evaluate("parseFloat(getComputedStyle(document.activeElement).outlineOffset) < 0")
    page.keyboard.press('Tab')
    page.keyboard.press('Enter')
    page.locator('#keyboard-map-surface').focus()
    page.keyboard.press('Escape')
    expect(page.locator('#keyboard-map-surface')).to_be_hidden()
    expect(viewport).to_be_focused()


def test_going_back_to_the_map_and_the_start_screen_keep_the_keyboard(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    tool(page, 'btn-saved-child-maps')
    expect(page.locator('#tab-region-project')).to_be_visible()
    press(page, '#region-project-back')
    expect(page.locator('.tab-btn[data-tab="studio"]')).to_be_focused()
    press(page, '#rail-start')
    expect(page.locator('#title-screen')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#rail-start')).to_be_focused()


def test_the_first_book_and_chapter_from_the_keyboard(atlas_page):
    """The one button on the empty desk was blue on blue, the first title was
    typed after "Untitled book", and the new book left the keyboard on nothing."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    button = page.locator('.write-empty-action #manuscript-new-book')
    expect(button).to_be_visible()
    button.focus()
    page.keyboard.press('Enter')
    title = page.locator('#text-input-value')
    expect(title).to_be_focused()
    page.keyboard.type('The Dragon Road')
    expect(title).to_have_value('The Dragon Road')
    page.keyboard.press('Enter')
    chapter = page.locator('.write-empty-action #manuscript-new-chapter')
    expect(chapter).to_be_focused()
    ink, fill = chapter.evaluate("""el => { const s = getComputedStyle(el);
        return [s.color, s.backgroundColor]; }""")
    assert ink != fill
    page.keyboard.press('Enter')
    expect(title).to_be_focused()
    page.keyboard.type('Embers')
    page.keyboard.press('Enter')
    expect(page.locator('.ProseMirror').first).to_be_focused()
