"""Territory with dates on the campaign map: drawn for a realm, in force from today, ended later."""
import pytest
from playwright.sync_api import expect
from test_campaign_table_flow import saved, status
pytestmark = pytest.mark.e2e


def presented(page, selector):
    page.locator('#campaign-present').click()
    page.wait_for_function("document.body.classList.contains('campaign-player-presenting')")
    count = page.locator(selector).count()
    page.locator('#campaign-exit-present').click()
    page.wait_for_function("!document.body.classList.contains('campaign-player-presenting')")
    return count


def test_a_realm_holds_an_area_from_today_until_it_ends(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('campaign')
    page.locator('#campaign-player-summary').wait_for(state='visible')
    panel = page.locator('#campaign-table-panel')
    panel.locator('summary', has_text='Territory').click()
    realm = page.locator('#campaign-territory-realm')
    options = realm.locator('option').all()
    chosen = options[1].get_attribute('value') if len(options) > 1 else ''
    realm.select_option(chosen)
    page.get_by_role('button', name='Draw a territory', exact=True).click()
    layer = page.locator('#campaign-table-layer')
    layer.scroll_into_view_if_needed()
    box = layer.bounding_box()
    for fx, fy in ((.4, .35), (.55, .35), (.55, .6), (.4, .6)):
        layer.click(position={'x': box['width'] * fx, 'y': box['height'] * fy})
    page.get_by_role('button', name='Finish the territory (4 points)', exact=True).click()
    status(page, 'Territory drawn')
    change = saved(atlas_page)['territory'][0]
    assert (change['realm'], change['from_day'], change['until_day'], change['player_visible']) == (chosen, 0, None, False)
    expect(page.locator('#campaign-table-layer .campaign-territory-area')).to_have_count(1)
    expect(page.locator('#campaign-territory')).to_contain_text('in force today')
    page.locator('#campaign-map').screenshot(path=str(tmp_path / 'campaign-territory.png'))

    # Players do not know of it until it is ticked; then it is on their map and handout.
    assert presented(page, '#campaign-table-layer .campaign-territory-area') == 0
    page.locator('[data-territory-field="player_visible"]').check()
    status(page, 'Saved.')
    assert presented(page, '#campaign-table-layer .campaign-territory-area') == 1
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator('#campaign-handout').click()
    assert 'class="territory"' in download.value.path().read_text(encoding='utf-8')

    # Three days on, it is lost: gone from the map, kept in the list with its days.
    page.locator('#campaign-clock-days').fill('3')
    page.get_by_role('button', name='Advance', exact=True).click()
    status(page, '3 days pass.')
    page.get_by_role('button', name='It ends today', exact=True).click()
    status(page, 'ends on Day 4')
    assert saved(atlas_page)['territory'][0]['until_day'] == 3
    expect(page.locator('#campaign-table-layer .campaign-territory-area')).to_have_count(0)
    expect(page.locator('#campaign-territory')).to_contain_text('Held days 1–3.')
