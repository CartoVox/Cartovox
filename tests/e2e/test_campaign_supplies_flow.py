"""The party's rations and water: the Today card from the campaign's first
day, the counts run low as the clock moves, and a restock asked for in town."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def status(page, text):
    page.locator('#campaign-table-status').filter(has_text=text).wait_for(state='visible')


def tokens(atlas_page):
    data = json.loads((atlas_page.world_dir_now() / 'campaigns.json').read_text())
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])['tokens']


def test_rations_and_water_run_low_and_the_today_card_says_so(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')

    # Today is a card from the start, saying how to read the weather.
    today = page.locator('#campaign-today')
    expect(today.locator('.campaign-today-head')).to_contain_text('Today')
    expect(today).to_contain_text('Place a party token')

    page.get_by_role('button', name='Place a token', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    layer.click(position={'x': box['width'] * .5, 'y': box['height'] * .45})
    status(page, 'Token placed.')

    row = page.locator('#campaign-tokens [data-token]').first
    row.locator('[data-token-field="supplies_days"]').fill('5')
    row.locator('[data-token-field="supplies_days"]').press('Tab')
    status(page, 'Saved.')
    row = page.locator('#campaign-tokens [data-token]').first
    row.locator('[data-token-field="water_days"]').fill('4')
    row.locator('[data-token-field="water_days"]').press('Tab')
    status(page, 'Saved.')
    assert (tokens(atlas_page)[0]['supplies_days'], tokens(atlas_page)[0]['water_days']) == (5, 4)

    # A day on the clock: water down to three is running low.
    page.locator('#campaign-clock-next').click()
    status(page, 'Running low')
    row = page.locator('#campaign-tokens [data-token]').first
    expect(row.locator('.campaign-clock-days.is-low')).to_have_count(1)
    expect(today.locator('.campaign-today-warning')).to_contain_text('Running low')
    assert (tokens(atlas_page)[0]['supplies_days'], tokens(atlas_page)[0]['water_days']) == (4, 3)

    # Restocking needs a town within reach; either way the table says what happened.
    row.locator('[data-token-restock]').click()
    said = page.locator('#campaign-table-status').filter(has_text='restock')
    said.wait_for(state='visible')
    if 'No town within' in said.inner_text():
        # Refused with its reason: the one 400 the refusal answers is expected.
        refused = 'Failed to load resource: the server responded with a status of 400 (Bad Request)'
        assert atlas_page.failures.console_errors.count(refused) == 1
        atlas_page.failures.console_errors.remove(refused)
        assert tokens(atlas_page)[0]['water_days'] == 3
    else:
        assert tokens(atlas_page)[0]['water_days'] == 10
