"""V11 sky instruments remain legible and steady while their data changes."""
import json
import pytest
from playwright.sync_api import expect
from test_planet_observatory_flow import _open

pytestmark=pytest.mark.e2e


def _picture(page, path):
    page.locator('#sky-observatory').screenshot(path=str(path))


def test_sky_tools_fit_dense_and_enlarged_windows(atlas_page,tmp_path):
    page,_=_open(atlas_page)
    host=page.locator('#sky-observatory')
    atlas_page.page.evaluate('atlasAppSettings.set({appearance:{textScale:1.25}})')
    _picture(page,tmp_path/'sky-overview.png')
    host.locator('#sky-setup-section > summary').click()
    page.locator('[data-sky-add=moons]').click()
    page.locator('[data-sky-kind=moons] [data-sky-body=name]').fill('Aurelia'*9)
    page.locator('[data-sky-add=planets]').click()
    page.locator('[data-sky-add=impacts]').click()
    page.locator('#sky-constellation-names').fill('The Lantern Crossing\nThe Long River')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    for theme in ('dark','light'):
        atlas_page.set_theme(theme)
        assert host.evaluate('e=>e.scrollWidth <= e.clientWidth+1')
        page.locator('[data-sky-kind=moons]').scroll_into_view_if_needed()
        _picture(page,tmp_path/f'sky-setup-{theme}.png')
    host.locator('#sky-setup-section > summary').click()
    for layer in ('stars','eclipse','aurora','impacts','polar'):
        with page.expect_response(lambda r:'/observatory?' in r.url):
            page.locator('#sky-layer').select_option(layer)
        expect(page.locator('#sky-status')).to_have_text('')
        assert host.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        page.locator('#sky-layer').scroll_into_view_if_needed()
        _picture(page,tmp_path/f'sky-{layer}.png')
    sizes=host.evaluate('e=>Object.fromEntries([...e.querySelectorAll("button,input,select,textarea")].filter(n=>n.getClientRects().length).map(n=>[n.id||n.dataset.skyBody||n.dataset.skySetting,{w:n.getBoundingClientRect().width,h:n.getBoundingClientRect().height,font:getComputedStyle(n).fontSize}]))')
    (tmp_path/'control-sizes.json').write_text(json.dumps(sizes,indent=2))


def test_sky_request_does_not_collapse_the_map_or_move_the_form(atlas_page):
    page,_=_open(atlas_page)
    stage=page.locator('.sky-stage')
    height=stage.bounding_box()['height']
    held=[]
    page.route('**/observatory?*',lambda route:held.append(route))
    page.locator('#sky-refresh').click()
    expect(page.locator('#sky-status')).to_have_text('Loading…')
    try:
        assert stage.bounding_box()['height']==pytest.approx(height,abs=1)
    finally:
        for route in held:route.continue_()


def test_sky_play_preserves_fractional_season_day_and_local_midnight(atlas_page):
    page,_=_open(atlas_page)
    page.locator('#sky-day').fill('301.5')
    page.locator('#sky-hour').fill('0')
    page.locator('#sky-refresh').click()
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-play').click()
    page.wait_for_function('Number(document.querySelector("#sky-hour").value)>0')
    page.locator('#sky-play').click()
    assert float(page.locator('#sky-day').input_value())==301.5
    assert 0<float(page.locator('#sky-hour').input_value())<2


def test_sky_details_and_authored_focus_survive_refresh_and_language_switch(atlas_page):
    page,_=_open(atlas_page)
    reading=page.locator('#sky-report details').first
    reading.locator('summary').click()
    page.locator('#sky-refresh').click()
    expect(page.locator('#sky-status')).to_have_text('')
    expect(reading).to_have_attribute('open','')
    expect(reading).to_contain_text('Angular diameter')
    page.locator('#sky-setup-section > summary').click()
    page.locator('[data-sky-add=moons]').click()
    name=page.locator('[data-sky-kind=moons] [data-sky-body=name]')
    name.fill('Save')
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator('html')).to_have_attribute('lang','de')
    expect(page.locator('#sky-assumptions > summary')).to_have_text('Modellannahmen')
    expect(name).to_have_value('Save');expect(name).to_be_focused()
    expect(page.locator('#sky-observatory')).to_have_attribute('aria-label','Himmel & Planet')
    page.locator('#sky-layer').select_option('stars')
    expect(page.locator('#sky-status')).to_have_text('')
    assert page.locator('#sky-stars').evaluate('c=>Math.abs(c.width-c.getBoundingClientRect().width*Math.min(devicePixelRatio,2))<2')


def test_sky_recovers_an_initial_read_failure_without_reopening(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world();atlas_page.open_world_tool('#btn-weather-year')
    page=atlas_page.page
    page.route('**/observatory?*',lambda route:route.fulfill(status=503,json={'error':'Temporary sky read failure'}),times=1)
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('Temporary sky read failure')
    expect(page.locator('#sky-save')).to_be_disabled()
    expect(page.locator('#sky-export')).to_be_disabled()
    page.locator('#sky-refresh').click()
    expect(page.locator('#sky-status')).to_have_text('')
    expect(page.locator('#sky-save')).to_be_enabled()
    page.locator('#sky-setup-section > summary').click()
    page.locator('#sky-constellation-names').fill('The Recovered Sky')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    from world import sky_observatory as sky
    assert sky.load(str(atlas_page.server.world_dir))['constellation_names']==['The Recovered Sky']
    expected='Failed to load resource: the server responded with a status of 503 (Service Unavailable)'
    assert atlas_page.failures.console_errors.count(expected)==1
    atlas_page.failures.console_errors.remove(expected)


def test_plate_map_dialog_uses_the_shared_theme_close_and_spacing(atlas_page,tmp_path):
    from test_terrain_snapshot_flow import exports
    page=atlas_page.page;atlas_page.open_fixture_world()
    archive=atlas_page.server.world_dir/'world_data.npz';before=archive.read_bytes()
    for theme in ('light','dark'):
        atlas_page.set_theme(theme)
        exports(page);page.locator('#btn-apply-plate-map').click()
        dialog=page.locator('#terrain-foundation-dialog')
        expect(dialog).to_be_visible()
        assert dialog.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        dialog.screenshot(path=str(tmp_path/f'plate-{theme}.png'))
        page.get_by_role('button',name='Close plate map',exact=True).click()
        expect(dialog).not_to_be_visible()
    exports(page);page.locator('#btn-apply-plate-map').click();page.keyboard.press('Escape')
    expect(page.locator('#terrain-foundation-dialog')).not_to_be_visible()
    assert archive.read_bytes()==before
