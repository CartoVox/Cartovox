"""The existing two climate solves also provide aligned visual comparisons."""

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


def test_climate_comparison_maps_share_scales_and_leave_the_world_unchanged(atlas_page, tmp_path):
    page = atlas_page.page
    config = atlas_page.server.world_dir / 'world_config.json'
    cells = atlas_page.server.world_dir / 'world_data.npz'
    before_config, before_cells = config.read_bytes(), cells.read_bytes()
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-climate-lab')
    expect(page.locator('#climate-lab-parameter')).to_have_value('global_temperature_change_c')
    requests = []
    page.on('request', lambda request: requests.append(request.url)
            if request.method == 'POST' else None)
    page.locator('#climate-lab-value').fill('3')
    with page.expect_response('**/climate-compare', timeout=120000) as answer:
        page.locator('#btn-climate-compare').click()
    assert answer.value.ok
    payload = answer.value.json()
    assert payload['resolution'] == {'width': 180, 'height': 90}
    maps = page.locator('#climate-lab-compare .climate-comparison-maps')
    expect(maps).to_have_count(2)
    expect(maps.nth(0)).to_have_attribute('open', '')
    expect(maps.nth(0)).to_contain_text('Current and scenario share this scale (°C)')
    expect(maps.nth(0)).to_contain_text('Difference · scenario − current')
    images = maps.nth(0).locator('img')
    expect(images).to_have_count(3)
    page.wait_for_function("""() => [...document.querySelectorAll('.climate-comparison-maps[open] img')]
      .every(image => image.complete && image.naturalWidth === 180 && image.naturalHeight === 90)""")
    maps.nth(1).locator('summary').click()
    expect(maps.nth(1)).to_contain_text('mm/year')
    assert page.locator('#climate-lab-compare img').count() == 6
    expect(page.locator('#btn-climate-apply')).to_be_visible()
    maps.nth(0).scroll_into_view_if_needed()
    page.locator('#climate-lab-panel').screenshot(path=str(tmp_path / 'climate-comparison-maps.png'))
    assert [url for url in requests if '/climate-' in url] == [answer.value.url]
    assert config.read_bytes() == before_config
    assert cells.read_bytes() == before_cells
    assert page.locator('#climate-lab-panel').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
