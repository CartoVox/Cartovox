"""Saved-climate diagnostics and authored sky scenarios through the real UI."""
import json
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open(atlas_page):
    from test_environment_atlas_flow import _environment_fields
    before = _environment_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year')
    page = atlas_page.page
    page.wait_for_function("document.querySelector('#weather-year-layer option[value=circulation]')")
    page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    page.wait_for_function("document.querySelector('#sky-map').naturalWidth === 360")
    return page, before


def test_diagnostics_sky_authoring_animation_and_reload(atlas_page, tmp_path):
    page, before = _open(atlas_page)
    host = page.locator('#sky-observatory')
    for theme in ('light', 'dark'):
        atlas_page.set_theme(theme)
        assert host.evaluate('e=>e.scrollWidth <= e.clientWidth+1')
        assert host.bounding_box()['width'] <= atlas_page.viewport['width']
        if atlas_page.viewport['name']=='desktop':
            output=tmp_path/'captures'
            output.mkdir(parents=True,exist_ok=True)
            host.screenshot(path=str(output/f'sky-{theme}.png'))
    page.locator('#sky-layer').select_option('stars')
    expect(page.locator('#sky-stars')).to_be_visible()
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-play').click()
    page.wait_for_function("Number(document.querySelector('#sky-hour').value)>0")
    page.locator('#sky-play').click()
    expect(page.locator('#sky-play')).to_have_attribute('aria-pressed','false')
    host.locator('#sky-setup-section > summary').click()
    page.locator('[data-sky-add=moons]').click()
    page.locator('[data-sky-kind=moons] [data-sky-body=name]').fill('The Silver Moon')
    page.locator('[data-sky-kind=moons] [data-sky-body=distance_km]').fill('100')
    page.locator('[data-sky-add=impacts]').click()
    page.locator('#sky-constellation-names').fill('The River Treaty')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    expect(page.locator('#sky-warnings')).to_contain_text('Roche')
    expect(page.locator('#sky-report')).to_contain_text('geometry unavailable')
    with page.expect_download() as result:
        page.locator('#sky-export').click()
    path=tmp_path/'sky.json';result.value.save_as(path)
    exported=json.loads(path.read_text())
    assert len(exported['catalogue'])==480
    assert exported['setup']['moons'][0]['name']=='The Silver Moon'
    assert exported['setup']['constellation_names']==['The River Treaty']
    page.locator('#sky-play').click()
    host.get_by_role('button',name='Close sky & planet',exact=True).click()
    expect(host).not_to_be_visible()
    old_hour=page.locator('#sky-hour').input_value()
    page.locator('#weather-year-layer').select_option('hydrography')
    page.locator('#weather-year-cloud').check()
    page.locator('#weather-year-drift').check()
    page.wait_for_function("document.querySelector('#weather-year-canvas').getContext('2d').getImageData(10,10,1,1).data[3]===255")
    assert page.locator('#sky-hour').input_value()==old_hour
    page.locator('#btn-close-weather-year').click()
    atlas_page.reload();atlas_page.open_fixture_world()
    atlas_page.open_world_tool('#btn-weather-year');page.locator('#btn-sky-observatory').click()
    expect(page.locator('#sky-status')).to_have_text('')
    host.locator('#sky-setup-section > summary').click()
    expect(page.locator('[data-sky-kind=moons] [data-sky-body=name]')).to_have_value('The Silver Moon')
    expect(page.locator('#sky-constellation-names')).to_have_value('The River Treaty')
    host.get_by_role('button',name='Close sky & planet',exact=True).click()
    page.locator('#btn-close-weather-year').click()
    assert (atlas_page.server.world_dir/'world_data.npz').read_bytes()==before
    from test_environment_atlas_flow import _open as open_map
    open_map(atlas_page,'waterways','water_air')
    open_map(atlas_page,'settlement_distribution','life_society')


def test_a_refresh_does_not_make_an_old_sky_draft_safe_to_overwrite(atlas_page):
    page, _ = _open(atlas_page)
    host=page.locator('#sky-observatory')
    host.locator('#sky-setup-section > summary').click()
    page.locator('#sky-constellation-names').fill('My unsaved draft')
    from world import sky_observatory as sky
    directory=str(atlas_page.server.world_dir)
    sky.save(directory, {'revision':sky.revision(directory), 'setup':{'constellation_names':['Other window']}})
    # A date refresh must retain the draft's original revision, not silently
    # authorize overwriting a newer setup that was read in the background.
    with page.expect_response(lambda r:'/observatory?' in r.url):
        page.locator('#sky-hour').evaluate(
            "el => { el.value = '3'; el.dispatchEvent(new Event('change', {bubbles: true})); }")
    expect(page.locator('#sky-status')).to_have_text('')
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_contain_text('changed')
    expect(page.locator('#sky-constellation-names')).to_have_value('My unsaved draft')
    assert sky.load(directory)['constellation_names']==['Other window']
    expected='Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected)==1
    atlas_page.failures.console_errors.remove(expected)


def test_typing_during_a_save_keeps_the_newer_form_edit(atlas_page):
    page, _ = _open(atlas_page)
    page.locator('#sky-setup-section > summary').click()
    page.locator('#sky-constellation-names').fill('Sent snapshot')
    def response_with_newer_input(route):
        if route.request.method!='PATCH':
            route.continue_();return
        response=route.fetch()
        page.locator('#sky-constellation-names').fill('Typed while saving')
        route.fulfill(response=response)
    pattern='**/api/worlds/*/observatory'
    page.route(pattern,response_with_newer_input)
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Unsaved form edits')
    expect(page.locator('#sky-constellation-names')).to_have_value('Typed while saving')
    from world import sky_observatory as sky
    assert sky.load(str(atlas_page.server.world_dir))['constellation_names']==['Sent snapshot']
    page.unroute(pattern,response_with_newer_input)
    page.locator('#sky-save').click()
    expect(page.locator('#sky-status')).to_have_text('Saved')
    assert sky.load(str(atlas_page.server.world_dir))['constellation_names']==['Typed while saving']
