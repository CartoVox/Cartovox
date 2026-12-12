"""Moving the party at the table: a move dragged too far is taken back with
the fog it cleared, so the players are shown nothing it passed."""
import pytest
from playwright.sync_api import expect
from test_campaign_table_flow import saved, status

pytestmark = pytest.mark.e2e


def place_seeing_token(page, km='600'):
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .45, 'y': box['height'] * .5})
    status(page, 'Token placed.')
    sees = page.locator('[data-token-field="reveal_km"]')
    sees.fill(km)
    sees.dispatch_event('change')
    status(page, 'Saved.')


def drag_token(page, dx, dy):
    layer = page.locator('#campaign-table-layer')
    circle = page.locator('#campaign-table-layer [data-campaign-token] circle')
    circle.scroll_into_view_if_needed()
    box, mark = layer.bounding_box(), circle.bounding_box()
    page.mouse.move(mark['x'] + mark['width'] / 2, mark['y'] + mark['height'] / 2)
    page.mouse.down()
    page.mouse.move(mark['x'] + mark['width'] / 2 + box['width'] * dx,
                    mark['y'] + mark['height'] / 2 + box['height'] * dy, steps=6)
    page.mouse.up()


def test_undoing_a_move_covers_the_fog_it_cleared(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    panel = page.locator('#campaign-table-panel')
    panel.locator('summary', has_text="Fog on the players' map").click()
    page.locator('#campaign-fog-enabled').check()
    status(page, 'Fog is on')
    place_seeing_token(page)

    drag_token(page, .2, 0)
    status(page, 'moved on')
    assert [step['kind'] for step in saved(atlas_page)['fog']['steps']] == ['circle', 'path']
    undo = page.locator('#campaign-tokens [data-token-undo]')
    expect(undo).to_be_enabled()
    undo.click()
    status(page, 'the fog it cleared is back')
    record = saved(atlas_page)
    assert [step['kind'] for step in record['fog']['steps']] == ['circle']
    assert len(record['tokens'][0]['trail']) == 1
    expect(page.locator('#campaign-tokens [data-token-undo]')).to_be_disabled()


def test_a_move_says_how_far_and_how_long_and_the_clock_takes_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    place_seeing_token(page, '0')
    pace = page.locator('#campaign-tokens [data-token-field="pace"]')
    expect(pace).to_have_value('foot')                     # a party walks
    pace.select_option('horse')
    status(page, 'Saved.')
    assert saved(atlas_page)['tokens'][0]['pace'] == 'horse'
    day = saved(atlas_page)['clock']['day']

    drag_token(page, .1, 0)
    note = page.locator('#campaign-move-note')
    expect(note).to_be_visible()
    expect(note).to_contain_text('as the crow flies')
    expect(note).to_contain_text('Horseback')
    record = saved(atlas_page)
    lon, lat = record['tokens'][0]['lon'], record['tokens'][0]['lat']
    advance = page.locator('#campaign-move-advance')
    expect(advance).to_be_visible()
    days = int(advance.inner_text().split()[1])
    assert days >= 1
    advance.click()
    status(page, 'pass')
    expect(note).to_be_hidden()
    record = saved(atlas_page)
    assert record['clock']['day'] == day + days
    assert (record['tokens'][0]['lon'], record['tokens'][0]['lat']) == (lon, lat)
    # QA116S round 7: Advance is its own undo step; the move is undone apart.
    page.get_by_role('button', name='Undo advance', exact=True).click()
    status(page, 'Advance undone')
    record = saved(atlas_page)
    assert record['clock']['day'] == day
    assert (record['tokens'][0]['lon'], record['tokens'][0]['lat']) == (lon, lat)
    expect(page.get_by_role('button', name='Undo advance', exact=True)).to_be_disabled()
    page.locator('[data-token-undo]').click()
    status(page, 'Last recorded token move undone')
    assert (saved(atlas_page)['tokens'][0]['lon'], saved(atlas_page)['tokens'][0]['lat']) != (lon, lat)


def test_end_session_drafts_what_happened_from_the_table(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'begins on')
    place_seeing_token(page, '0')
    drag_token(page, .1, 0)
    page.locator('#campaign-move-advance').click()
    status(page, 'pass')

    page.locator('#campaign-session-end').click()
    summary = page.locator('#campaign-session-summary')
    summary.fill('They argued with the ferryman.')
    page.get_by_role('button', name='Draft from the table', exact=True).click()
    status(page, 'What the table recorded is in What happened')
    # The game master's own words stay first; the record follows them.
    text = summary.input_value()
    assert text.startswith('They argued with the ferryman.\n\nFrom ')
    assert 'The party travelled' in text and ' km' in text
    expect(summary).to_be_focused()
    page.get_by_role('button', name='End the session', exact=True).click()
    status(page, 'What happened is in its log')
    session = max(saved(atlas_page)['sessions'], key=lambda row: row['number'])
    assert 'The party travelled' in session['summary']
