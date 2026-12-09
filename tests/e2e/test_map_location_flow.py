"""A place saved where the author points goes straight to its city builder."""
import pytest
from playwright.sync_api import expect

from test_city_builder_integration_flow import BUILDER, _builder_frame, status


@pytest.mark.e2e
@pytest.mark.viewports('desktop', reason='one complete town plan at the clicked map point')
def test_new_location_opens_its_town_at_the_clicked_coordinates(atlas_page):
    atlas_page.open_fixture_world()
    page = atlas_page.page
    viewport = page.locator('#map-viewport')
    viewport.focus()
    page.keyboard.press('Shift+F10')
    action = page.get_by_role('menuitem', name='New location here')
    expect(action).to_be_focused()
    page.keyboard.press('Escape')
    expect(viewport).to_be_focused()
    box = viewport.bounding_box()
    x, y = round(box['x'] + box['width'] * .56), round(box['y'] + box['height'] * .47)
    place = page.evaluate('([x,y]) => AtlasMapGeometry.pointToLatLon(currentGeoRect(), x, y)', [x, y])
    page.mouse.click(x, y, button='right')
    with page.expect_response(lambda r: r.url.endswith('/story-pins') and r.request.method == 'PATCH') as saved:
        action.click()
    pin = saved.value.json()['pin']
    assert (pin['lat'], pin['lon']) == pytest.approx((place['lat'], place['lon']))
    frame = _builder_frame(atlas_page)
    status(frame, 'Planned ', timeout=180000)
    source = frame.evaluate(f'{BUILDER}.state.doc.header.recipe.worldContext.source')
    assert source['settlement_id'] == pin['id']
    assert (source['lat'], source['lon']) == pytest.approx((pin['lat'], pin['lon']))
