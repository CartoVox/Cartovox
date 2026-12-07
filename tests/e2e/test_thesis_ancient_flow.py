"""Old buildings on young land, and a clash the author settles where it is said."""
import json

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_brief_requirement_ledger_flow import open_brief

pytestmark = pytest.mark.e2e

LANTERN_SEA = ("An ocean world of island chains and rival seafaring cities along a "
               "volcanic arc, while ancient observatories watch the moon from the highest peaks.")


@pytest.mark.viewports("desktop")
def test_temperate_land_in_the_story_reaches_its_setting(atlas_page):
    page = open_brief(atlas_page)
    field = page.locator('#brief-thesis')
    reading = page.locator('#brief-thesis-reading')
    field.fill("A temperate climate.")
    expect(reading.locator('.thesis-chip').filter(has_text='temperate')).to_be_visible()
    target = reading.locator('[data-brief-setting="craton_min_latitude_deg"]')
    expect(target).to_have_count(0)
    field.fill("No tropical land.")
    expect(reading.locator('.thesis-chip.is-applied').filter(has_text='no tropical land')).to_be_visible()
    expect(target.first).to_be_visible()
    expect(page.locator('#brief-wetness')).to_have_value('auto')


def test_ancient_observatories_raise_no_clash_and_a_real_clash_can_be_settled(atlas_page):
    page = open_brief(atlas_page)
    reading = page.locator('#brief-thesis-reading')
    page.locator('#brief-thesis').fill(LANTERN_SEA)
    expect(reading.locator('.thesis-unsupported')).to_contain_text(
        '“Ancient” here is the age of what was built')
    expect(reading.locator('.thesis-echoes li.differs')).to_have_count(0)
    assert 'to settle' not in reading.locator('.thesis-reading-head').inner_text()

    # A phrase that does clash says so, and the author can say what it meant.
    page.locator('#brief-thesis').fill('Ancient mountains rise on a volcanic arc.')
    clash = reading.locator('.thesis-echoes li.differs')
    expect(clash).to_contain_text('“volcanic” asks for young, violent geology')
    expect(reading.locator('.thesis-reading-head')).to_contain_text('1 to settle')
    button = clash.locator('[data-thesis-echo-dismiss]')
    expect(button).to_have_attribute('aria-label', 'Not what I meant: young, violent geology')
    clipped = [row for row in scan(page) if 'echo' in row['selector'] or 'Not what I meant' in row['text']]
    assert not clipped, format_rows(clipped)
    button.click()
    settled = reading.locator('.thesis-echoes li.dismissed')
    expect(settled).to_contain_text('is not about young, violent geology')
    expect(reading.locator('.thesis-reading-head')).not_to_contain_text('to settle')
    page.wait_for_function("""() => (JSON.parse(localStorage.getItem('fantasymap.worldBrief')).dismissed || [])
        .some(row => row.phrase === 'volcanic')""")
    # And it can be offered again.
    settled.locator('[data-thesis-echo-restore]').click()
    expect(reading.locator('.thesis-echoes li.differs')).to_have_count(1)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    stored = json.loads(page.evaluate("localStorage.getItem('fantasymap.worldBrief')"))
    assert not any(row.get('phrase') for row in stored.get('dismissed') or [])
