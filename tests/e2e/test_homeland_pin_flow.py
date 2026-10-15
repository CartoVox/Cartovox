"""A homeland can be chosen visually without entering geographic coordinates."""
import pytest
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def test_homeland_pin_saves_checks_moves_and_cancels(atlas_page, tmp_path):
    atlas_page.open_fixture_world()
    page = open_create(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#nation-brief-panel').evaluate('el => el.open = true')
    page.locator('#btn-add-realm').click()
    row = page.locator('.nation-realm').last
    row.locator('[data-realm-field=name]').fill('The Great Shard City')
    row.locator('[data-realm-field=identity]').select_option('mercantile')
    assert not row.locator('[data-realm-field=lat]').is_visible()
    row.get_by_role('button', name='Pin homeland on map').click()
    assert page.locator('.nation-pin-content').evaluate('''el => {
      const r=el.getBoundingClientRect();return r.left>=0 && r.right<=innerWidth;
    }''')
    image = page.locator('#nation-pin-image')
    assert 'projection=equirectangular&caption=0' in image.get_attribute('href')
    # Convert an SVG coordinate to the actual screen point, including letterboxing.
    location = page.locator('#nation-pin-map').evaluate('''svg => {
      const p=svg.createSVGPoint();p.x=625;p.y=125;
      const q=p.matrixTransform(svg.getScreenCTM());return {x:q.x,y:q.y};
    }''')
    page.mouse.click(location['x'], location['y'])
    marker = page.locator('#nation-pin-overlay circle')
    clicked_lon = float(marker.get_attribute('cx')) / 1000 * 360 - 180
    page.locator('#nation-pin-area').select_option('120')
    page.locator('#nation-pin-map').focus()
    page.keyboard.press('ArrowRight')
    page.locator('#nation-pin-apply').click()
    home = page.evaluate('nationBriefDomain.payload().realms.at(-1).homeland')
    # Native pointer positions round to screen pixels, especially on narrow maps.
    assert home['lat'] == pytest.approx(45, abs=1)
    assert home['lon'] == pytest.approx(46, abs=1)
    assert home['lon'] == pytest.approx(clicked_lon + 1, abs=0.01)
    assert home['radius_km'] == 120
    assert 'Pinned on the map' in row.inner_text()
    with page.expect_response('**/nation-brief/check') as pending:
        page.locator('#btn-check-realms').click()
    assert pending.value.request.post_data_json['brief']['realms'][-1]['homeland'] == home
    row.get_by_role('button', name='Move homeland pin').click()
    page.locator('#nation-pin-map').focus()
    page.keyboard.press('ArrowDown')
    page.locator('#nation-pin-cancel').click()
    assert page.evaluate('nationBriefDomain.payload().realms.at(-1).homeland') == home
    # The saved brief restores the pin after a full reload.
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#nation-brief-panel').evaluate('el => el.open = true')
    row = page.locator('.nation-realm').last
    assert page.evaluate('nationBriefDomain.payload().realms.at(-1).homeland') == home
    row.get_by_role('button', name='Move homeland pin').click()
    page.screenshot(path=str(tmp_path / 'homeland-pin.png'))
    page.locator('#nation-pin-close').click()
    row.locator('.nation-coordinates > summary').click()
    assert float(row.get_by_label('Homeland latitude').input_value()) == home['lat']
    row.get_by_role('button', name='Let CartoVox choose instead').click()
    assert 'homeland' not in page.evaluate('nationBriefDomain.payload().realms.at(-1)')


def test_homeland_without_terrain_explains_grid_and_allows_keyboard(atlas_page):
    page = open_create(atlas_page)
    page.locator('#brief-tab-peoples').click()
    page.locator('#nation-brief-panel').evaluate('el => el.open = true')
    page.locator('#btn-add-realm').click()
    row = page.locator('.nation-realm').last
    row.locator('[data-realm-field=name]').fill('New realm')
    row.get_by_role('button', name='Pin homeland on map').click()
    assert 'No terrain map yet' in page.locator('#nation-pin-map-note').inner_text()
    assert page.locator('#nation-pin-apply').is_disabled()
    page.locator('#nation-pin-map').focus()
    page.keyboard.press('Shift+ArrowUp')
    page.locator('#nation-pin-apply').click()
    assert page.evaluate('nationBriefDomain.payload().realms.at(-1).homeland') == {
        'lat': 10, 'lon': 0, 'radius_km': 600}
