"""The living world: the party's town hears the news as the clock runs, a
board clock is tied to a realm's war, and the next session opens with what
changed since the last."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def status(page, text):
    page.locator('#campaign-table-status').filter(has_text=text).wait_for(state='visible')


def active(atlas_page):
    data = json.loads((atlas_page.world_dir_now() / 'campaigns.json').read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def test_the_world_moves_with_the_clock(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')

    # The party on the map: the news is read at the town nearest it.
    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .5, 'y': box['height'] * .45})
    status(page, 'Token placed.')
    page.locator('#campaign-tokens [data-token-field="kind"]').select_option('party')
    status(page, 'Saved.')
    expect(page.locator('#campaign-living')).to_contain_text('Heard in')

    # A threat's clock moved by a realm's war.
    page.locator('#campaign-play-tab').click()
    page.locator('#campaign-board-open').click()
    page.locator('#campaign-board-lanes [data-card-add]').first.click()
    editor = page.locator('#campaign-board-editor')
    editor.locator('[data-card-field="clock_segments"]').select_option('8')
    page.locator('#campaign-board-status').filter(has_text='a clock of 8 segments').wait_for(state='visible')
    editor.locator('[data-card-field="clock_driver_kind"]').select_option('war')
    page.locator('#campaign-board-status').filter(has_text='The world moves this clock').wait_for(state='visible')
    expect(editor.locator('[data-card-field="clock_driver_realm"]')).to_be_visible()
    driver = active(atlas_page)['board']['cards'][-1]['clock']['driver']
    assert driver['kind'] == 'war' and driver['every_days'] == 7 and driver['realm'].startswith('C')
    page.locator('#campaign-board-close').click()

    # Two sessions a fortnight apart: the second opens with the world's digest.
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, 'Session 1 begins')
    page.locator('#campaign-clock-days').fill('14')
    page.get_by_role('button', name='Advance', exact=True).click()
    status(page, '14 days pass.')
    page.get_by_role('button', name='Start the next session', exact=True).click()
    status(page, '14 days passed in the world since the last session.')
    expect(page.locator('#campaign-living .living-world-digest')).to_have_attribute('open', '')
    expect(page.locator('#campaign-living .living-world-digest')).to_contain_text('14 days passed')

    # The campaign writes its play into the Chronicle as an era of its own.
    page.locator('#campaign-living [data-living-chronicle]').click()
    page.locator('#campaign-table-status').filter(has_text='Chronicle').wait_for(state='visible')
    history = json.loads((atlas_page.world_dir_now() / 'historical_map.json').read_text())
    assert any(row['id'] == f"era_play_{active(atlas_page)['id']}" for row in history['eras'])
