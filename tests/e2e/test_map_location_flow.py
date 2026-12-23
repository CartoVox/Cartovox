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
    # The arrows walk the menu and go round, and its rows are the app's own.
    items = page.locator('.map-location-menu [role=menuitem]')
    assert items.count() > 1
    page.keyboard.press('ArrowDown')
    expect(items.nth(1)).to_be_focused()
    page.keyboard.press('End')
    expect(items.last).to_be_focused()
    page.keyboard.press('ArrowDown')
    expect(items.first).to_be_focused()
    assert items.first.evaluate("el => getComputedStyle(el).borderTopWidth") == '0px'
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


@pytest.mark.e2e
@pytest.mark.viewports('compact', reason='all six menu translations fit the smallest window')
def test_localised_location_menu_is_not_clipped(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    viewport = page.locator('#map-viewport')
    for lang in ('de', 'en', 'es', 'fr', 'pl', 'pt'):
        page.evaluate('l => window.atlasAppSettings.set({appearance:{language:l}})', lang)
        expect(page.locator('html')).to_have_attribute('lang', lang)
        viewport.focus()
        page.keyboard.press('Shift+F10')
        label = page.evaluate("AtlasInterfaceLanguage.t('New location here')")
        if lang != 'en':
            assert label != 'New location here'
        item = page.get_by_role('menuitem', name=label)
        expect(item).to_be_focused()
        assert item.evaluate("""el => {
          const rect = el.getBoundingClientRect();
          return rect.left >= 0 && rect.top >= 0 && rect.right <= window.innerWidth
            && rect.bottom <= window.innerHeight && el.scrollWidth <= el.clientWidth;
        }""")
        page.keyboard.press('Escape')
        expect(item).to_have_count(0)


@pytest.mark.e2e
@pytest.mark.viewports('desktop', reason='one fine region for the projected map and town plan')
def test_new_location_uses_the_region_under_the_pointer(atlas_page, monkeypatch):
    from world import region_generation, region_maps

    folder = str(atlas_page.server.world_dir)
    monkeypatch.setattr(region_maps, 'DETAIL_LEVELS', {**region_maps.DETAIL_LEVELS, 'standard': 200})
    region = region_maps.create_region(folder, {'kind': 'centre', 'lat': 2, 'lon': -42,
                                                'width': 140, 'height': 120}, 'Town country')['id']
    region_generation.generate(folder, region, 'standard', workers=1)
    atlas_page.open_fixture_world()
    page = atlas_page.page
    assert page.evaluate("id => AtlasContinentMaps.instance.openRegion(id, 'standard')", region)
    canvas = page.locator('#continent-canvas')
    page.wait_for_function("document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'")
    canvas.focus()
    page.keyboard.press('Shift+F10')
    action = page.get_by_role('menuitem', name='New location here')
    expect(action).to_be_focused()
    page.keyboard.press('Escape')
    expect(canvas).to_be_focused()
    box = canvas.bounding_box()
    x, y = round(box['x'] + box['width'] * .52), round(box['y'] + box['height'] * .51)
    place = page.evaluate('([x,y]) => AtlasContinentMaps.instance.placeAt(x, y)', [x, y])
    page.mouse.click(x, y, button='right')
    with page.expect_response(lambda r: r.url.endswith('/story-pins') and r.request.method == 'PATCH') as saved:
        action.click()
    pin = saved.value.json()['pin']
    assert (pin['lat'], pin['lon']) == pytest.approx((place['lat'], place['lon']))
    frame = _builder_frame(atlas_page)
    status(frame, 'Planned ', timeout=180000)
    assert frame.evaluate("new URL(location.href).searchParams.get('region')") == f'{region}:standard'
    assert frame.evaluate(f'{BUILDER}.state.doc.header.recipe.worldContext.source.settlement_id') == pin['id']


@pytest.mark.e2e
@pytest.mark.viewports('laptop', reason='one fine region under the keyboard map cursor')
def test_enter_twice_opens_a_place_on_a_finer_map(atlas_page, monkeypatch):
    from world import region_generation, region_maps

    folder = str(atlas_page.server.world_dir)
    monkeypatch.setattr(region_maps, 'DETAIL_LEVELS', {**region_maps.DETAIL_LEVELS, 'standard': 200})
    region = region_maps.create_region(folder, {'kind': 'centre', 'lat': 2, 'lon': -42,
                                                'width': 140, 'height': 120}, 'Cursor country')['id']
    region_generation.generate(folder, region, 'standard', workers=1)
    atlas_page.open_fixture_world()
    page = atlas_page.page
    assert page.evaluate("id => AtlasContinentMaps.instance.openRegion(id, 'standard')", region)
    page.wait_for_function("document.getElementById('continent-stage').getAttribute('aria-busy') === 'false'")
    page.keyboard.press('Tab')
    page.locator('#map-viewport').focus()
    page.evaluate("document.getElementById('keyboard-map-control').open = true")
    surface = page.locator('#keyboard-map-surface')
    surface.focus()
    reading = page.locator('#keyboard-map-reading')
    expect(reading).to_contain_text('Elevation:', timeout=15000)
    page.keyboard.press('Enter')
    expect(reading).to_contain_text('Press Enter again to open it.')
    expect(page.locator('#continent-selection')).to_be_visible()
    expect(surface).to_be_focused()
    page.keyboard.press('Enter')
    page.wait_for_function("""() => ['cell-inspector', 'continent-place-card', 'lore-feature-card']
        .some(id => document.getElementById(id)?.checkVisibility())""")
