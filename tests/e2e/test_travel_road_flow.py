"""Roll the road: an encounter check on each day of the travel journal, rolled
again one day at a time and downloaded as Markdown."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_journey_rolls_its_road_and_one_day_rolls_again(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option('foot')
    page.locator('#travel-solve').click()
    expect(page.locator('#travel-open-journal')).to_be_enabled()
    page.locator('#travel-open-journal').click()
    switch = page.locator('#travel-journal [data-travel-roll-road]')
    seed = page.locator('#travel-journal [data-travel-road-seed]')
    download = page.locator('#travel-journal [data-travel-road-md]')
    expect(seed).to_have_attribute('aria-description', 'Turn on Roll the road to change the road seed.')
    expect(download).to_have_attribute('aria-description', 'Roll encounters for this journey before downloading them.')
    with page.expect_response(lambda response: '/travel/roll' in response.url) as rolled:
        switch.check()
    first = rolled.value.json()
    assert first['rolls'] and first['seed'] >= 0
    roll = page.locator('#travel-journal .travel-road-roll').first
    expect(roll).to_contain_text('Encounter chance')
    expect(seed).to_be_enabled()
    expect(seed).to_have_value(str(first['seed']))
    with page.expect_response(lambda response: '/travel/roll' in response.url) as again:
        roll.locator('[data-travel-road-reroll]').click()
    second = again.value.json()
    # The other days keep their rolls.
    assert second['seed'] == first['seed']
    assert second['rolls'][1:] == first['rolls'][1:] or len(first['rolls']) == 1
    expect(download).to_be_enabled()
    with page.expect_download() as event:
        download.click()
    assert event.value.suggested_filename.endswith('.md')
