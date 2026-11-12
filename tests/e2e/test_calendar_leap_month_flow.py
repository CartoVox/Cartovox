"""A leap month set in the calendar designer is saved and reaches the Simple Calendar file."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_leap_month_is_designed_saved_and_exported(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    page.get_by_role('button', name='Design calendars', exact=True).click()
    dialog = page.locator('#calendar-designer')
    expect(dialog).to_be_visible()
    dialog.locator('[data-leap="on"]').check()
    every = dialog.locator('[data-leap="every"]')
    expect(every).to_be_visible()
    every.fill('3')
    every.press('Tab')
    dialog.locator('[data-leap="name"]').fill('Greymoon')
    dialog.locator('[data-leap="name"]').press('Tab')
    dialog.get_by_role('button', name='Save calendar', exact=True).click()
    dialog.locator('#calendar-designer-status').filter(has_text='Saved.').wait_for(state='visible')
    kept = json.loads((atlas_page.world_dir_now() / 'calendars.json').read_text())['calendars'][0]
    assert kept['intercalation']['leap_month']['every'] == 3
    assert kept['intercalation']['leap_month']['name'] == 'Greymoon'
    expect(dialog.locator('#calendar-designer-body')).to_contain_text('Over 3 years the calendar')
    with page.expect_download() as download:
        dialog.get_by_role('button', name='Simple Calendar (Foundry)', exact=True).click()
    simple = json.loads(download.value.path().read_text())['calendars'][0]
    assert simple['leapYear'] == {'rule': 'custom', 'customMod': 3}
    assert any(row['name'] == 'Greymoon' and row['numberOfDays'] == 0 for row in simple['months'])
    dialog.get_by_role('button', name='Close Calendars', exact=True).click()
    expect(dialog).to_be_hidden()
