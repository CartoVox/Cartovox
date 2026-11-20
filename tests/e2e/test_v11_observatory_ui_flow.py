"""V11 sky instruments remain legible and steady while their data changes."""
import json
from tests.e2e.feature_baselines import compare_feature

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
    page.locator('#sky-layer').select_option('polar')
    expect(page.locator('#sky-status')).to_have_text('Loading…')
    try:
        assert stage.bounding_box()['height']==pytest.approx(height,abs=1)
    finally:
        for route in held:route.continue_()


def _slide(page, selector, value):
    with page.expect_response(lambda r:'/observatory?' in r.url):
        page.locator(selector).evaluate(
            "(el, value) => { el.value = value; el.dispatchEvent(new Event('change', {bubbles: true})); }", value)


def test_sky_play_keeps_the_chosen_date_and_starts_at_local_midnight(atlas_page):
    page,_=_open(atlas_page)
    _slide(page,'#sky-day','301')
    _slide(page,'#sky-hour','0')
    expect(page.locator('#sky-status')).to_have_text('')
    expect(page.locator('#sky-hour-label')).to_have_text('Midnight')
    page.locator('#sky-play').click()
    page.wait_for_function('Number(document.querySelector("#sky-hour").value)>0')
    page.locator('#sky-play').click()
    assert float(page.locator('#sky-day').input_value())==301
    assert 0<float(page.locator('#sky-hour').input_value())<2


def test_sky_date_and_clock_read_in_the_worlds_own_calendar(atlas_page):
    page,_=_open(atlas_page)
    calendar=page.evaluate("fetch(`/api/worlds/${state.activeWorldId}/calendar`).then(r=>r.json())")
    synodic=(calendar.get('month') or {}).get('synodic_days')
    _slide(page,'#sky-day','40')
    label=page.locator('#sky-day-label')
    if synodic:
        month=int(40//synodic)+1
        expect(label).to_contain_text(f'Month {month}, day {int(40-(month-1)*synodic)+1}')
    else:
        expect(label).to_contain_text(f"Day 41 of {round(calendar['year']['days'])}")
    expect(label).to_contain_text('Northern ')
    expect(page.locator('#sky-day')).to_have_attribute('aria-valuetext', label.inner_text())
    day=page.evaluate("Number(document.querySelector('#sky-hour').max)")
    _slide(page,'#sky-hour',str(day/2))
    expect(page.locator('#sky-hour-label')).to_have_text('Noon')


def test_clicking_the_picture_moves_the_observer(atlas_page):
    page,_=_open(atlas_page)
    picture=page.locator('#sky-map').bounding_box()
    with page.expect_response(lambda r:'/observatory?' in r.url) as answered:
        page.mouse.click(picture['x']+picture['width']*.75,picture['y']+picture['height']*.25)
    from urllib.parse import parse_qs
    query=parse_qs(answered.value.url.split('?',1)[1])
    lat,lon=float(query['lat'][0]),float(query['lon'][0])
    # A click lands on a whole pixel: within a pixel's worth of the point.
    assert abs(lat-45)<=1 and abs(lon-90)<=1, query
    expect(page.locator('#sky-observer-readout')).to_have_text(f'{lat:.1f}°N {lon:.1f}°E')
    marker=page.locator('#sky-marker').bounding_box()
    assert abs(marker['x']+marker['width']/2-(picture['x']+picture['width']*.75))<=2
    assert abs(marker['y']+marker['height']/2-(picture['y']+picture['height']*.25))<=2
    # The exact position is there to type, and says the same place.
    page.locator('#sky-position > summary').click()
    expect(page.locator('#sky-lat')).to_have_value(f'{lat:.1f}')
    page.locator('#sky-lon').fill('-30')
    with page.expect_response(lambda r:'/observatory?' in r.url and 'lon=-30' in r.url):
        page.locator('#sky-lon').press('Enter')
    expect(page.locator('#sky-observer-readout')).to_have_text(f'{lat:.1f}°N 30.0°W')


def test_sky_dialog_follows_the_theme_and_fits_the_window(atlas_page):
    page,_=_open(atlas_page)
    host=page.locator('#sky-observatory')
    view=atlas_page.viewport
    for theme in ('light','dark'):
        atlas_page.set_theme(theme)
        ink=host.evaluate("e=>getComputedStyle(e).backgroundColor")
        light=sum(int(x) for x in ink[ink.index('(')+1:ink.index(')')].split(',')[:3])>3*160
        assert light==(theme=='light'), (theme, ink)
        box=host.bounding_box()
        assert box['y']>=0 and box['y']+box['height']<=view['height'], box
        foot=page.locator('.sky-foot').bounding_box()
        assert foot['y']+foot['height']<=box['y']+box['height']+1
        if view['width']>=900:
            # Two columns: the picture and its controls fit above the foot;
            # narrower, the body stacks and scrolls under a fixed foot.
            stage=page.locator('#sky-stage').bounding_box()
            assert stage['y']+stage['height']<=foot['y'], (stage, foot)
            assert host.evaluate("e=>e.querySelector('.sky-body').scrollHeight<=e.querySelector('.sky-body').clientHeight+1")
    close=host.get_by_role('button',name='Close sky & planet',exact=True)
    assert close.get_attribute('data-panel-close') is not None
    expect(page.locator('#sky-legend .sky-key-item')).to_have_count(4)


def test_sky_details_and_authored_focus_survive_refresh_and_language_switch(atlas_page):
    page,_=_open(atlas_page)
    # The first moon's reading; the pole star's leads the report since
    # 329aed928.
    reading=page.locator('#sky-report details[data-sky-reading="moon-0"]')
    reading.locator('summary').click()
    _slide(page,'#sky-hour','3')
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
    # The way on is offered beside the failure, and only then.
    expect(page.locator('#sky-refresh')).to_have_text('Try again')
    page.locator('#sky-refresh').click()
    expect(page.locator('#sky-refresh')).to_be_hidden()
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
    from test_terrain_snapshot_flow import plate_map
    page=atlas_page.page;atlas_page.open_fixture_world()
    archive=atlas_page.server.world_dir/'world_data.npz';before=archive.read_bytes()
    for theme in ('light','dark'):
        atlas_page.set_theme(theme)
        plate_map(atlas_page)
        dialog=page.locator('#terrain-foundation-dialog')
        expect(dialog).to_be_visible()
        assert dialog.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        dialog.screenshot(path=str(tmp_path/f'plate-{theme}.png'))
        page.get_by_role('button',name='Close plate map',exact=True).click()
        expect(dialog).not_to_be_visible()
    plate_map(atlas_page);page.keyboard.press('Escape')
    expect(page.locator('#terrain-foundation-dialog')).not_to_be_visible()
    assert archive.read_bytes()==before


@pytest.mark.viewports("desktop", reason="one saved-world sky report covers both projected readings")
def test_sky_shows_seeded_stream_peaks_and_largest_crater(atlas_page, tmp_path):
    page, _ = _open(atlas_page)
    report = page.locator('#sky-report')
    page.locator('#sky-layer').select_option('stars')
    stream = report.locator('[data-sky-reading="stream-1"]')
    expect(stream).to_be_visible()
    stream.locator('summary').click()
    expect(stream).to_contain_text('Radiant altitude')
    stream.locator('..').screenshot(path=str(tmp_path/'stream.png'))
    compare_feature(atlas_page, "observatory-meteor-stream", locator=report)
    page.locator('#sky-layer').select_option('craters')
    craters = report.locator('[data-sky-reading="impacts"]')
    expect(craters).to_be_visible()
    craters.locator('summary').click()
    expect(craters).to_contain_text('Largest crater’s remaining bowl depth')
    craters.locator('..').screenshot(path=str(tmp_path/'craters.png'))
    compare_feature(atlas_page, "observatory-impact-history", locator=report)
