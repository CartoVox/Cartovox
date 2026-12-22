"""A route drawn by hand on the journey map: drawn, read, changed, saved, reopened."""
import json
import re
import shutil

import pytest
from playwright.sync_api import expect

from e2e.browser_helpers import decline_campaign_clock

pytestmark = pytest.mark.e2e


def _setup(page):
    if not page.locator('#travel-way-draw').is_visible():
        page.locator('#travel-setup-toggle').click()
        expect(page.locator('#travel-way-draw')).to_be_visible()


def _at(page, x, y):
    box = page.locator('#travel-map-stage').bounding_box()
    return box['x'] + box['width'] * x, box['y'] + box['height'] * y


def test_a_route_drawn_on_the_map_is_read_undone_saved_and_opened_again(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    # Finding the route is still how Travel opens.
    expect(page.locator('#travel-way-find')).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#travel-draw-tools')).to_be_hidden()

    page.locator('#travel-way-draw').click()
    expect(page.locator('#travel-start')).to_be_hidden()
    expect(page.locator('#travel-solve')).to_be_disabled()
    page.locator('#travel-map-canvas').scroll_into_view_if_needed()
    page.locator('#travel-zoom-fit').click()
    page.wait_for_function("getComputedStyle(document.querySelector('#travel-map-stage')).transform === 'matrix(1, 0, 0, 1, 0, 0)'")
    for point in ((.3, .4), (.4, .5), (.5, .45)):
        page.mouse.click(*_at(page, *point))
    expect(page.locator('#travel-draw-count')).to_have_text('3 points')

    # A freehand stroke, drawn on from the line's end, is one step to undo.
    page.mouse.move(*_at(page, .5, .45))
    page.mouse.down()
    for step in range(1, 25):
        page.mouse.move(*_at(page, .5 + step / 200, .45 + (step % 8) / 200))
    page.mouse.up()
    expect(page.locator('#travel-draw-count')).not_to_have_text('3 points')
    page.locator('#travel-draw-undo').click()
    expect(page.locator('#travel-draw-count')).to_have_text('3 points')

    with page.expect_response(lambda response: '/travel/route' in response.url) as answered:
        page.locator('#travel-draw-finish').click()
    result = answered.value.json()
    sent = json.loads(answered.value.request.post_data)
    assert len(sent['drawn']) == 3 and 'start_id' not in sent
    # The route is the line: every drawn point is on it, in order.
    route = [tuple(point) for point in result['route']['coordinates']]
    places = [route.index(min(route, key=lambda row: abs(row[0] - lon) + abs(row[1] - lat)))
              for lon, lat in sent['drawn']]
    assert places == sorted(places)
    for (lon, lat), index in zip(sent['drawn'], places):
        assert route[index] == pytest.approx((lon, lat), abs=1e-3)
    expect(page.locator('#travel-overview')).to_be_visible()
    expect(page.locator('#travel-subtitle')).to_contain_text('drawn by hand')
    expect(page.locator('#travel-route-overlay .travel-route-line').first).to_be_attached()
    assert bool(result['drawn']['crossings']) == page.locator('[data-travel-assumed]').is_visible()
    page.screenshot(path=str(tmp_path / 'drawn.png'), full_page=True)

    # A point moved is read again at once, and Undo puts it back.
    x, y = _at(page, .4, .5)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 40, steps=4)
    with page.expect_response(lambda response: '/travel/route' in response.url) as answered:
        page.mouse.up()
    assert answered.value.json()['distance_km'] != result['distance_km']
    with page.expect_response(lambda response: '/travel/route' in response.url) as answered:
        page.locator('#travel-draw-undo').click()
    assert answered.value.json()['distance_km'] == result['distance_km']

    expect(page.locator('#travel-save-campaign')).to_be_enabled()
    page.locator('#travel-save-campaign').click()
    title = f"A drawn journey {atlas_page.viewport['name']}"
    page.locator('#text-input-value').fill(title)
    page.locator('#text-input-submit').click()
    expect(page.locator('#tab-campaign')).to_have_class('tab-view active')
    decline_campaign_clock(page)
    saved = json.loads((atlas_page.server.world_dir / 'campaigns.json').read_text())
    track, = [row for campaign in saved['campaigns'] for row in campaign['tracks'] if row['title'] == title]
    assert track['journey']['drawn'] == [pytest.approx(point, abs=1e-6) for point in sent['drawn']]

    # Opened again after a reload, it is the same line and the same journey.
    page.reload()
    atlas_page.wait_until_settled()
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'campaign')
    button = page.locator(f'[data-campaign-open-journey="{track["id"]}"]')
    with page.expect_response(lambda response: '/travel/route' in response.url and 'drawn' in (
            response.request.post_data or '')) as answered:
        button.click()
    again = answered.value.json()
    assert again['distance_km'] == result['distance_km'] and again['travel_days'] == result['travel_days']
    expect(page.locator('#travel-way-draw')).to_have_attribute('aria-pressed', 'true')
    expect(page.locator('#travel-draw-count')).to_have_text('3 points')
    expect(page.locator('#travel-subtitle')).to_contain_text('drawn by hand')

    # Clearing takes the line and its journey away.
    page.locator('#travel-draw-clear').click()
    expect(page.locator('#travel-draw-count')).to_have_text('0 points')
    expect(page.locator('#travel-overview')).to_be_hidden()
    _setup(page)
    page.locator('#travel-way-find').click()
    expect(page.locator('#travel-start')).to_be_visible()
    expect(page.locator('#travel-solve')).to_be_enabled()


def test_a_plague_is_carried_along_the_drawn_route(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-way-draw').click()
    towns = page.evaluate("""async () => (await (await fetch(
        `/api/worlds/${encodeURIComponent(state.activeWorldId)}/travel/contagion/places`)).json()).places""")
    first, last = towns[0], towns[-1]
    page.locator('#travel-map-canvas').scroll_into_view_if_needed()
    page.locator('#travel-zoom-fit').click()
    page.wait_for_function("getComputedStyle(document.querySelector('#travel-map-stage')).transform === 'matrix(1, 0, 0, 1, 0, 0)'")
    for town in (first, last):
        page.mouse.click(*_at(page, (town['lon'] + 180) / 360, (90 - town['lat']) / 180))
    expect(page.locator('#travel-draw-count')).to_have_text('2 points')
    _setup(page)
    page.locator('#travel-open-contagion').click()
    panel = page.locator('#travel-contagion')
    expect(panel.locator('#travel-contagion-way')).to_be_checked()
    expect(panel.locator('#travel-contagion-origin')).to_be_hidden()
    with page.expect_response(lambda response: '/travel/contagion?' in response.url) as answered:
        panel.get_by_role('button', name='Let it spread').click()
    spread = answered.value.json()
    assert spread['origin']['id'] == first['id'] and len(spread['way']['points']) == 2
    assert next(row for row in spread['towns'] if row['id'] == last['id'])['by'] == 'way'
    expect(page.locator('#travel-contagion-overlay .travel-contagion-way')).to_be_attached()

    # Unticked, it starts in a chosen town as before.
    panel.locator('#travel-contagion-way').uncheck()
    expect(panel.locator('#travel-contagion-origin')).to_be_visible()
    with page.expect_response(lambda response: '/travel/contagion?' in response.url) as answered:
        panel.get_by_role('button', name='Let it spread').click()
    assert 'way' not in answered.value.json()['settings']


def test_a_scene_is_written_along_the_drawn_route(atlas_page, tmp_path):
    from e2e.browser_helpers import open_manuscript_panel
    page = atlas_page.page
    book = f"Drawn journey {atlas_page.viewport['name']}"
    directory = atlas_page.server.world_dir / 'codex' / 'novels' / book
    shutil.rmtree(directory, ignore_errors=True)
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_fixture_journey_setup()
        page.locator('#travel-way-draw').click()
        towns = {row['id']: row for row in page.evaluate("() => state.travelCatalog.places")}
        first, last = towns['C1'], towns['s1']
        page.locator('#travel-map-canvas').scroll_into_view_if_needed()
        page.locator('#travel-zoom-fit').click()
        page.wait_for_function("getComputedStyle(document.querySelector('#travel-map-stage')).transform === 'matrix(1, 0, 0, 1, 0, 0)'")
        start, end = [((row['lon'] + 180) / 360, (90 - row['lat']) / 180) for row in (first, last)]
        # Over the hills, and short of the town it makes for.
        for point in (start, ((start[0] + end[0]) / 2, start[1] - .08), (end[0], end[1] + .06)):
            page.mouse.click(*_at(page, *point))
        with page.expect_response(lambda response: '/travel/route' in response.url) as answered:
            page.locator('#travel-draw-finish').click()
        solved = answered.value.json()
        assert solved['end']['nearest']['id'] == 's1' and not solved['end']['nearest']['at']
        page.locator('[data-travel-write-scene]').click()
        expect(page.locator('#scene-start-confirm')).to_be_enabled()
        expect(page.locator('#scene-start-place')).to_contain_text(last['name'])
        expect(page.locator('#scene-start-event')).to_contain_text('follows the route you drew')
        expect(page.locator('#scene-start-event')).to_contain_text(f"from {last['name']}")
        page.screenshot(path=str(tmp_path / 'handoff.png'))
        page.locator('#scene-start-book').select_option('')
        page.locator('#scene-start-book-new').fill(book)
        page.locator('#scene-start-chapter-new').fill('Over the hills')
        page.locator('#scene-start-confirm').click()
        expect(page.locator('#scene-start-modal')).to_be_hidden()
        scene, = json.loads((directory / 'manuscript.json').read_text())['chapters'][0]['scenes']
        assert (scene['location_id'], scene['journey_from_id']) == ('cities:s1', 'cities:C1')
        assert len(scene['journey_drawn']['points']) == 3
        open_manuscript_panel(page, 'plan')
        card = page.locator('#manuscript-scene-world')
        expect(card).to_contain_text('drawn by hand', timeout=20_000)
        expect(card.locator('.ms-where-journey')).to_have_attribute('d', re.compile(r'^M[^L]*L[^L]*L[^L]*$'))
        card.screenshot(path=str(tmp_path / 'card.png'))
        # Saving the card's own fields leaves the line where it was.
        page.locator('#manuscript-scene-title').fill('The long way')
        expect(page.locator('#manuscript-scene-save')).to_have_text('Scene saved', timeout=15_000)
        with page.expect_response(lambda response: '/travel/route' in response.url) as answered:
            card.locator('[data-world-route]').click()
        assert answered.value.json()['distance_km'] == solved['distance_km']
        expect(page.locator('#travel-draw-count')).to_have_text('3 points')
    finally:
        shutil.rmtree(directory, ignore_errors=True)
