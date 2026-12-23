"""Panels and dialogs opened from the keyboard keep the keyboard
(web/modal-focus.js).

A tool chosen from a menu opened where focus was not, a modal ``<dialog>``
let Tab fall out of the page, one opened from a menu gave focus back to a
hidden menu item, and a dozen tablists ignored the arrow keys.
"""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e,
              pytest.mark.viewports('desktop', reason='focus order does not change with the layout')]

INSIDE = "selector => document.querySelector(selector).contains(document.activeElement)"


def test_a_tool_chosen_from_the_tools_menu_takes_the_focus_and_gives_it_back(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    trigger = page.locator('#map-tools-menu > summary')
    trigger.focus()
    page.keyboard.press('Enter')
    page.locator('#btn-cataclysm-lab').focus()
    page.keyboard.press('Enter')
    panel = page.locator('#cataclysm-lab-panel')
    expect(panel).to_be_visible()
    # Focus is in the panel, so Tab goes on to its controls.
    page.wait_for_function(INSIDE, arg='#cataclysm-lab-panel')
    page.keyboard.press('Tab')
    assert page.evaluate(INSIDE, '#cataclysm-lab-panel')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    expect(trigger).to_be_focused()


def test_a_modal_dialog_keeps_tab_and_its_tabs_follow_the_arrow_keys(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function('Boolean(globalThis.AtlasRealmDashboard)')
    page.evaluate("""AtlasRealmDashboard.open({document, worldId: state.activeWorldId,
      realm: 'C1', name: 'Westreach'})""")
    dialog = page.locator('#realm-dashboard')
    expect(dialog).to_be_visible()
    # Tab and Shift+Tab never fall out of the page.
    for key in ['Tab'] * 14 + ['Shift+Tab'] * 14:
        page.keyboard.press(key)
        assert page.evaluate(INSIDE, '#realm-dashboard'), key
    tabs = dialog.get_by_role('tab')
    tabs.first.focus()
    page.keyboard.press('ArrowRight')
    expect(tabs.nth(1)).to_be_focused()
    expect(tabs.nth(1)).to_have_attribute('aria-selected', 'true')
    page.keyboard.press('End')
    expect(tabs.last).to_be_focused()
    page.keyboard.press('Home')
    expect(tabs.first).to_be_focused()
    # One Tab stop for the tabs; the next is the panel they show.
    assert [tabs.nth(i).get_attribute('tabindex') for i in range(tabs.count())].count('0') == 1
    page.keyboard.press('Tab')
    expect(dialog.get_by_role('tabpanel')).to_be_focused()
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()


def test_a_dialog_opened_from_a_menu_gives_focus_back_to_the_menu(atlas_page):
    from e2e.browser_helpers import open_book_menu
    from world.manuscript import create_book, create_chapter
    page = atlas_page.page
    world = atlas_page.server.world_dir
    if not (world / 'codex' / 'novels' / 'Keys').exists():
        create_book(str(world), 'Keys')
        create_chapter(str(world), 'Keys', 'The Ford', markdown='Ilse crossed at dawn.\n')
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('write', 'manuscript')
    page.locator('#manuscript-book-select').select_option('Keys')
    page.locator('#manuscript-title').filter(has_text='The Ford').wait_for()
    open_book_menu(page)
    page.locator('#manuscript-story-canvas').focus()
    page.keyboard.press('Enter')
    canvas = page.locator('#story-canvas')
    expect(canvas).to_be_visible()
    # Space presses a button here as anywhere: the board's own Space (to
    # pan) took it from every button in the dialog.
    first = canvas.locator('[data-sc-first]')
    if first.count():
        first.focus()
        page.keyboard.press('Space')
        expect(first).to_have_count(0)
    cards = canvas.locator('[data-sc-card]')
    before = cards.count()
    canvas.get_by_role('button', name='Sticky note', exact=True).focus()
    page.keyboard.press('Space')
    expect(cards).to_have_count(before + 1)
    # Escape leaves the new note's text, lets go of the note, then closes.
    for _ in range(3):
        page.keyboard.press('Escape')
    expect(canvas).to_be_hidden()
    # The story canvas button is in Book tools, which closed behind it.
    expect(page.locator('#write-book-menu > summary')).to_be_focused()


def test_a_tool_that_opens_no_panel_leaves_focus_where_the_author_can_go_on(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    trigger = page.locator('#map-tools-menu > summary')

    def choose(tool):
        trigger.focus()
        if not page.evaluate("document.getElementById('map-tools-menu').open"):
            page.keyboard.press('Enter')
        page.locator(tool).focus()
        page.keyboard.press('Enter')

    # A map mode waits for a place on the map: the map cursor takes the
    # keyboard, and Escape hands it back to Tools.
    choose('#btn-atlas-rectangle')
    expect(page.locator('#keyboard-map-surface')).to_be_focused()
    page.keyboard.press('Escape')
    expect(trigger).to_be_focused()
    # Render Studio opens at the far side of the map: its title row takes focus.
    choose('#btn-open-render')
    expect(page.locator('#render-studio-summary')).to_be_focused()
    page.locator('#btn-close-render-studio').click()
    # Working maps replaces the World map: focus goes to the new view.
    choose('#btn-saved-child-maps')
    page.locator('#tab-region-project.active').wait_for(state='visible')
    page.wait_for_function("document.getElementById('tab-region-project').contains(document.activeElement)")


def test_a_question_asked_from_a_dialog_is_drawn_above_it_and_answered_from_the_keyboard(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function('Boolean(globalThis.AtlasRealmDashboard)')
    page.evaluate("""AtlasRealmDashboard.open({document, worldId: state.activeWorldId,
      realm: 'C1', name: 'Westreach'})""")
    dialog = page.locator('#realm-dashboard')
    expect(dialog).to_be_visible()
    opener = dialog.locator('[data-realm-dashboard-file]').first
    opener.focus()
    # The calendar designer asks this way when it closes with unsaved changes.
    page.evaluate("() => { window.__answer = requestConfirmation({title: 'Discard?', description: 'Unsaved'}); }")
    submit = page.locator('#text-input-submit')
    # The safe answer waits under the keyboard, not the discarding one.
    expect(page.locator('#text-input-modal .modal-foot [data-cancel-text-input]')).to_be_focused()
    # Drawn above the dialog's top layer, not behind it.
    assert submit.evaluate("""el => { const r = el.getBoundingClientRect();
      return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === el; }""")
    for _ in range(6):
        page.keyboard.press('Tab')
        assert page.evaluate("document.getElementById('text-input-modal').contains(document.activeElement)")
    page.keyboard.press('Escape')
    expect(page.locator('#text-input-modal')).to_be_hidden()
    assert page.evaluate('window.__answer.then(value => value)') is False
    expect(dialog).to_be_visible()
    expect(opener).to_be_focused()


def test_enter_on_the_map_cursor_clicks_the_map_there(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    trigger = page.locator('#map-tools-menu > summary')
    trigger.focus()
    page.keyboard.press('Enter')
    page.locator('#btn-atlas-rectangle').focus()
    page.keyboard.press('Enter')
    rectangle = page.locator('#btn-atlas-rectangle')
    expect(rectangle).to_have_attribute('aria-pressed', 'true')
    # The tool waits for places on the map, so the map cursor comes with it.
    surface = page.locator('#keyboard-map-surface')
    expect(surface).to_be_focused()
    expect(page.locator('#keyboard-map-reading')).to_contain_text('Elevation:', timeout=15000)
    # The first corner, chosen with Enter; the frame then asks for the other.
    page.keyboard.press('Enter')
    expect(rectangle).to_have_text('Choose opposite atlas corner')
    expect(surface).to_be_focused()
    page.keyboard.press('Escape')
    expect(trigger).to_be_focused()


def test_enter_twice_on_the_map_cursor_opens_the_place(atlas_page):
    """A click only selects a place, so one Enter could never open it."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.keyboard.press('Tab')
    page.locator('#map-viewport').focus()
    page.keyboard.press('Tab')
    page.keyboard.press('Enter')
    surface = page.locator('#keyboard-map-surface')
    surface.focus()
    reading = page.locator('#keyboard-map-reading')
    expect(reading).to_contain_text('Elevation:', timeout=15000)
    page.keyboard.press('Enter')
    expect(reading).to_contain_text('Press Enter again to open it.')
    expect(surface).to_be_focused()
    expect(page.locator('#cell-inspector')).to_be_hidden()
    # A step away selects anew: Enter there does not open the last place.
    page.keyboard.press('ArrowRight')
    expect(reading).not_to_contain_text('Press Enter again')
    expect(reading).to_contain_text('Elevation:')
    page.keyboard.press('Enter')
    expect(page.locator('#cell-inspector')).to_be_hidden()
    page.keyboard.press('Enter')
    expect(page.locator('#cell-inspector')).to_be_visible()
    expect(reading).not_to_contain_text('Press Enter again')


def test_a_named_place_opens_as_itself_and_the_panel_uncovers_the_cursor(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.keyboard.press('Tab')
    page.locator('#map-viewport').focus()
    page.keyboard.press('Tab')
    page.keyboard.press('Enter')
    surface, reading = page.locator('#keyboard-map-surface'), page.locator('#keyboard-map-reading')
    surface.focus()
    expect(reading).to_contain_text('Elevation:', timeout=15000)
    apart = """() => { const a = document.getElementById('keyboard-map-cursor').getBoundingClientRect();
        const b = document.getElementById('keyboard-map-control').getBoundingClientRect();
        return a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom; }"""
    panel = page.locator('#keyboard-map-control').bounding_box()
    # Walk the cursor under the panel's corner.
    for key, edge in (('ArrowRight', 'left'), ('ArrowDown', 'top')):
        for _ in range(90):
            box = page.locator('#keyboard-map-cursor').bounding_box()
            if box and (box['x'] > panel['x'] + 20 if edge == 'left' else box['y'] > panel['y'] + 20):
                break
            page.keyboard.press(key)
            page.wait_for_timeout(30)
    page.wait_for_function(apart)
    page.locator('#keyboard-map-next').press('Enter')
    expect(surface).to_be_focused()
    expect(reading).to_contain_text('Elevation:')
    name = reading.text_content().split(',')[0]
    page.keyboard.press('Enter')
    expect(reading).to_contain_text('Press Enter again')
    page.keyboard.press('Enter')
    expect(page.locator('#cell-inspector')).to_be_visible()
    expect(page.locator('#cell-inspector')).to_contain_text(name)


def test_tab_from_a_dialog_body_given_focus_stays_in_the_dialog(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function('Boolean(globalThis.AtlasSkyDates)')
    page.evaluate("AtlasSkyDates.open({document, worldId: state.activeWorldId, mode: 'convert'})")
    dialog = page.locator('#sky-dates')
    expect(dialog).to_be_visible()
    # Dates and skies focuses its body, the last thing in it, to be read.
    page.locator('#sky-dates-body').focus()
    page.keyboard.press('Tab')
    assert page.evaluate(INSIDE, '#sky-dates')
    page.locator('#sky-dates-body').focus()
    page.keyboard.press('Shift+Tab')
    assert page.evaluate(INSIDE, '#sky-dates')
    page.keyboard.press('Escape')
    expect(dialog).to_be_hidden()


@pytest.mark.viewports("desktop", reason="the pitch and recovery use keyboard navigation")
def test_present_two_frames_and_restore_the_board(atlas_page):
    from e2e.browser_helpers import open_book_menu
    from world import story_canvas
    folder = str(atlas_page.server.world_dir)
    from world.manuscript import create_book, create_chapter
    create_book(folder, "Salt tales")
    create_chapter(folder, "Salt tales", "The crossing", markdown="The tide runs high.")
    board = story_canvas.create(folder, "Salt crossing")
    cards = [
        {"id": "second", "type": "frame", "title": "Landing", "x": 500, "y": 0, "w": 400, "h": 300},
        {"id": "first", "type": "frame", "title": "Harbour", "x": 0, "y": 0, "w": 400, "h": 300},
        {"id": "visible", "type": "note", "text": "Tide chart", "x": 20, "y": 20, "w": 140, "h": 90},
        {"id": "hidden", "type": "note", "text": "Secret cargo", "hidden": True, "x": 30, "y": 30}]
    story_canvas.save(folder, board["id"], 1, {"title": board["title"], "cards": cards})
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "manuscript")
    page = atlas_page.page
    page.locator("#manuscript-book-select").select_option("Salt tales")
    expect(page.locator("#manuscript-title")).to_contain_text("The crossing")
    open_book_menu(page)
    page.locator("#manuscript-story-canvas").click()
    page.locator("#story-canvas-present").click()
    slides = page.locator("#story-canvas-slides")
    expect(slides).to_contain_text("Tide chart")
    expect(slides).not_to_contain_text("Secret cargo")
    page.keyboard.press("ArrowRight")
    expect(slides).to_contain_text("2 / 2 · Landing")
    page.keyboard.press("Escape")
    expect(slides).to_be_hidden()
    remove = page.locator("#story-canvas-delete")
    remove.click()
    remove.click()
    page.locator("#story-canvas-trash summary").click()
    page.get_by_role("button", name="Restore Salt crossing").click()
    expect(page.locator("#story-canvas-present")).to_be_enabled()
    expect(page.locator("#story-canvas-name")).to_have_value("Salt crossing")
