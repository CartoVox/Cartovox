"""Society tools on a built world: the name forge and trade flows from World › Tools."""
import pytest

pytestmark = pytest.mark.e2e


def test_name_forge_and_trade_flows_open_from_the_tools_menu(atlas_page):
    if atlas_page.viewport['name'] == 'compact':
        pytest.skip('Desktop composition')
    atlas_page.open_fixture_world()
    page = atlas_page.page

    atlas_page.open_world_tool('#btn-name-forge')
    forge = page.locator('#name-forge')
    forge.wait_for(state='visible')
    page.locator('#name-forge-list li').first.wait_for(state='visible')
    first = page.locator('#name-forge-list .name-forge-name').first.inner_text()
    page.locator('#name-forge-kind').select_option('inn')
    page.locator('#name-forge-go').click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('#name-forge-list .name-forge-name')]"
        ".every(node => node.textContent.startsWith('The '))")
    assert first
    page.get_by_role('button', name='Close name forge').click()
    forge.wait_for(state='hidden')

    atlas_page.open_world_tool('#btn-trade-flows')
    page.locator('#trade-flows').wait_for(state='visible')
    # The fixture world keeps no markets: the panel says so rather than
    # drawing an empty overlay.
    page.wait_for_function(
        "() => document.querySelector('#trade-flows-status')?.textContent.includes('No market')")
    assert page.locator('#trade-flow-overlay:not(.hidden)').count() == 0
    page.get_by_role('button', name='Close trade flows').click()
    page.locator('#trade-flows').wait_for(state='hidden')
