"""V11 sky instruments remain legible and steady while their data changes."""
import json
from tests.e2e.feature_baselines import compare_feature

import pytest
from playwright.sync_api import expect
from test_planet_observatory_flow import _open

pytestmark=pytest.mark.e2e


def _picture(page, path):
    page.locator('#sky-observatory').screenshot(path=str(path))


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


def test_sky_recovers_an_initial_read_failure_without_reopening(atlas_page):
    from environment_atlas_helpers import _environment_fields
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
