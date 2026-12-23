"""The campaign day: the clock read in a culture's calendar, the party's
weather today, a month renamed in the calendar designer, and a threat's
progress clock ticked on the board."""
import json
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def status(page, text):
    page.locator('#campaign-table-status').filter(has_text=text).wait_for(state='visible')


def saved(atlas_page, name='campaigns.json'):
    return json.loads((atlas_page.world_dir_now() / name).read_text())


def test_the_clock_reads_in_a_cultures_calendar_with_the_partys_weather(atlas_page):
    page = atlas_page.page
    # World opening reads campaign pins for the map. The forecast and living
    # world belong to the table and must leave that connection free until entry.
    readings = []
    page.on("request", lambda request: readings.append(request.url)
            if re.search(r"/campaigns/(today|living)\?", request.url) else None)
    with page.expect_request(re.compile(r"/campaigns\?part=map$")):
        atlas_page.open_fixture_world()
    page.wait_for_function("""() => document.querySelector('#campaign-select')?.value""")
    assert readings == []
    with (page.expect_request(re.compile(r"/campaigns$")),
          page.expect_request(re.compile(r"/campaigns/today\?")),
          page.expect_request(re.compile(r"/campaigns/living\?"))):
        atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    expect(page.locator('#campaign-table-panel')).to_be_visible()

    # The party on the map: today's weather is read where it stands.
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .5, 'y': box['height'] * .45})
    status(page, 'Token placed.')
    page.locator('#campaign-tokens [data-token-field="kind"]').select_option('party')
    status(page, 'Saved.')
    expect(page.locator('#campaign-today')).to_contain_text('Where the party stands')

    # The clock read in the first culture's calendar.
    calendar = page.locator('#campaign-calendar')
    expect(calendar.locator('option')).not_to_have_count(1)
    chosen = calendar.locator('option').nth(1).get_attribute('value')
    calendar.select_option(chosen)
    status(page, 'The clock reads in')
    # The picker has its line to itself: beside its label, a calendar's full
    # name was cut short.
    label = page.locator('.campaign-calendar-line .campaign-clock-days > span').bounding_box()
    assert calendar.bounding_box()['y'] >= label['y'] + label['height']
    expect(page.locator('#campaign-clock-label')).to_have_text(re.compile(r'^Day 1 · .+, 1 .+'))
    campaign = next(row for row in saved(atlas_page)['campaigns'] if row['id'] == saved(atlas_page)['active_id'])
    assert campaign['calendar'] == chosen

    # The designer renames the first month; the clock reads the new name.
    page.get_by_role('button', name='Design calendars', exact=True).click()
    dialog = page.locator('#calendar-designer')
    expect(dialog).to_be_visible()
    first = dialog.locator('[data-month="0"]')
    first.fill('Hearthmoon')
    first.press('Tab')
    dialog.get_by_role('button', name='Save calendar', exact=True).click()
    dialog.locator('#calendar-designer-status').filter(has_text='Saved.').wait_for(state='visible')
    kept = saved(atlas_page, 'calendars.json')['calendars']
    assert kept[0]['months'][0]['name'] == 'Hearthmoon'
    # The calendar for Obsidian's Calendarium, as fantasy-calendar.com writes it.
    with page.expect_download() as download:
        dialog.get_by_role('button', name='Calendarium (Obsidian)', exact=True).click()
    assert download.value.suggested_filename.endswith('.fantasy-calendar.json')
    calendarium = json.loads(download.value.path().read_text())
    assert calendarium['static_data']['year_data']['timespans'][0]['name'] == 'Hearthmoon'
    dialog.get_by_role('button', name='Close Calendars', exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator('#campaign-clock-label')).to_contain_text('1 Hearthmoon')

    # A threat's progress clock on the board, ticked once.
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    page.locator('#campaign-board-lanes [data-card-add]').first.click()
    editor = page.locator('#campaign-board-editor')
    editor.locator('[data-card-field="clock_segments"]').select_option('6')
    page.locator('#campaign-board-status').filter(has_text='a clock of 6 segments').wait_for(state='visible')
    page.locator('#campaign-board-lanes [data-clock-tick="1"]').click()
    page.locator('#campaign-board-status').filter(has_text='moves on').wait_for(state='visible')
    expect(page.locator('#campaign-board-lanes .campaign-board-clock')).to_contain_text('1/6')
    board = next(row for row in saved(atlas_page)['campaigns'] if row['id'] == saved(atlas_page)['active_id'])['board']
    assert board['cards'][-1]['clock'] == {'segments': 6, 'filled': 1, 'session_end': False}

    # The session's prep downloads as a page, with the board's clock on it.
    page.locator('#campaign-board-close').click()
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'Session 1 begins')
    sessions = page.locator('details.campaign-disclosure', has=page.locator('#campaign-sessions')).last
    if sessions.get_attribute('open') is None:
        sessions.locator('summary').first.click()
    prep = page.locator('[data-session-prep]').first
    if prep.get_attribute('open') is None:
        prep.locator('summary').click()
    with page.expect_download() as download:
        prep.locator('[data-session-download]').click()
    text = download.value.path().read_text()
    assert text.startswith('# Session 1') and '## Strong start' in text and 'New card: 1/6' in text
