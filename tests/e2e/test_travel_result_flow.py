"""Journey results stay useful, direct and tied to the inputs actually solved."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _setup(page):
    """The journey setup, opened from the map's bar where a result folded it
    away to give the map its room (1100 to 1520 px wide, R05)."""
    if not page.locator('#travel-solve').is_visible():
        page.locator('#travel-setup-toggle').click()
        expect(page.locator('#travel-solve')).to_be_visible()


def _prepare_route(atlas_page, mode):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_fixture_journey_setup()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('s1')
    page.locator('#travel-mode').select_option(mode)


def _calculate_route(page):
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    return response.value.json()


def _solve(atlas_page, mode='foot'):
    _prepare_route(atlas_page, mode)
    return _calculate_route(atlas_page.page)


@pytest.mark.parametrize('appearance', [('cartovox-dark', 'comfortable', 1),
                                        ('parchment-light', 'compact', 1.25)])
def test_result_and_direct_reports_preserve_layout_and_input_identity(atlas_page, tmp_path, appearance):
    page = atlas_page.page
    page.evaluate('''([theme,density,textScale]) =>
      atlasAppSettings.set({appearance:{theme,density,textScale,motion:'reduced'}})
    ''', list(appearance))
    solved = _solve(atlas_page)
    summary = page.locator('#travel-summary')
    expect(summary).to_contain_text('Estimated time')
    expect(summary).to_contain_text('Distance')
    expect(page.locator('#travel-subtitle')).to_contain_text('party of 4')
    _setup(page)
    heading = page.locator('.travel-controls .side-head h2').bounding_box()
    head = page.locator('.travel-controls .side-head').bounding_box()
    assert heading['y'] + heading['height'] <= head['y'] + head['height']
    # Back to the result, which the setup put away where one column fits.
    if not page.locator('#travel-result-column').is_visible():
        page.locator('#travel-result-toggle').click()
    buttons = page.locator('.travel-next-actions button')
    assert buttons.count() == 4
    # Map first (R05, 24 October): beside the route map in the result column,
    # or after it when the window is too narrow for a column.
    route_map = page.locator('#travel-map').bounding_box()
    for button in buttons.all():
        expect(button).to_be_enabled()
        box = button.bounding_box()
        if atlas_page.viewport['name'] != 'compact':
            assert box['x'] >= route_map['x'] + route_map['width'] - 1
        else:
            assert box['y'] > route_map['y']
    if atlas_page.viewport['name'] != 'compact':
        assert buttons.last.bounding_box()['y'] + buttons.last.bounding_box()['height'] < atlas_page.viewport['height']
    else:
        page.locator('#travel-save-campaign').scroll_into_view_if_needed()
        save = page.locator('#travel-save-campaign').bounding_box()
        assert 0 <= save['y'] and save['y'] + save['height'] < atlas_page.viewport['height'] - 60
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    # Fixture maps are placeholders; the result comes from the real solver.
    page.keyboard.press('Escape')
    page.screenshot(path=str(tmp_path / 'travel-result.png'), full_page=True)
    for control, target in [('route', 'travel-route-details'),
                            ('logistics', 'travel-logistics-details'),
                            ('journal', 'travel-journal'),
                            ('weather', 'travel-weather')]:
        page.locator(f'#travel-open-{control}').click()
        expect(page.locator(f'#{target}')).to_be_focused()
        box = page.locator(f'#{target}').bounding_box()
        assert 0 <= box['y'] < atlas_page.viewport['height']
        if control == 'route':
            choices = page.locator('.travel-route-choices > div')
            assert choices.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
            outer = choices.bounding_box()
            for choice in choices.locator('[data-travel-choice]').all():
                bounds = choice.bounding_box()
                assert outer['x'] <= bounds['x']
                assert bounds['x'] + bounds['width'] <= outer['x'] + outer['width'] + 1
    assert page.locator('#travel-journal li').count() == len(solved['journal'])
    assert page.locator('[data-travel-choice]').count() == 1 + len(solved['alternatives'])
    # Its words, whether or not the setup has the column beside the map.
    previous = summary.text_content()
    _setup(page)
    page.locator('#travel-assumptions summary').click()
    for selector, changed, restored in [('#travel-party-size', '7', '4'),
                                         ('#travel-season', 'midwinter', 'annual'),
                                         ('#travel-mode', 'horse', 'foot')]:
        control = page.locator(selector)
        if selector.endswith('size'):
            control.fill(changed)
        else:
            control.select_option(changed)
        expect(page.locator('#travel-result-state')).to_contain_text('Inputs changed')
        assert summary.text_content() == previous
        for button in buttons.all():
            expect(button).to_be_disabled()
        if selector.endswith('size'):
            control.fill(restored)
        else:
            control.select_option(restored)
        for button in buttons.all():
            expect(button).to_be_enabled()
    # A saved layout preference must still hide only analysis, not the map.
    page.evaluate('''() => localStorage.setItem('cartovox.layoutPreferences.v1',
      JSON.stringify({version:2,preset:'custom',hidden:['play.travel-results']}))''')
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_tab('travel')
    expect(page.locator('#travel-results')).to_have_class('travel-results layout-zone-hidden')
    expect(page.locator('#travel-report')).to_have_class('travel-report layout-zone-hidden')
    expect(page.locator('#travel-map')).to_be_visible()


def test_late_route_cannot_be_used_with_changed_inputs(atlas_page):
    page = atlas_page.page
    original = _solve(atlas_page)
    _setup(page)
    page.locator('#travel-mode').select_option('horse')
    held = []
    page.route('**/api/worlds/*/travel/route', lambda route: held.append(route))
    page.locator('#travel-solve').click()
    expect(page.locator('#travel-solve')).to_have_attribute('aria-busy', 'true')
    page.locator('#travel-assumptions summary').click()
    page.locator('#travel-party-size').fill('7')
    held[0].fulfill(response=held[0].fetch())
    page.unroute('**/api/worlds/*/travel/route')
    expect(page.locator('#travel-note')).to_have_text('Inputs changed during calculation. Calculate journey again.')
    assert page.locator('#travel-note').is_visible()
    expect(page.locator('#travel-write-scene')).to_be_disabled()
    assert page.evaluate('state.travelResult') == original
    with page.expect_response(lambda response: '/travel/route' in response.url) as response:
        page.locator('#travel-solve').click()
    expect(page.locator('#travel-write-scene')).to_be_enabled()
    assert response.value.json()['party_size'] == 7
    expect(page.locator('#travel-subtitle')).to_contain_text('party of 7')
    expect(page.locator('#travel-result-state')).to_be_hidden()


def test_visible_save_action_persists_the_solved_campaign_route(atlas_page):
    page = atlas_page.page
    solved = _solve(atlas_page)
    page.locator('#travel-save-campaign').click()
    expect(page.locator('#text-input-title')).to_have_text('Save journey to campaign')
    title = f"Result overview journey {atlas_page.viewport['name']}"
    page.locator('#text-input-value').fill(title)
    page.locator('#text-input-submit').click()
    expect(page.locator('#tab-campaign')).to_have_class('tab-view active')
    saved = json.loads((atlas_page.server.world_dir / 'campaigns.json').read_text())
    tracks = [track for campaign in saved['campaigns'] for track in campaign['tracks']]
    track, = [track for track in tracks if track['title'] == title]
    assert track['source'] == 'travel_lab'
    assert len(track['coordinates']) == len(solved['route']['coordinates'])
    for saved_point, solved_point in zip(track['coordinates'], solved['route']['coordinates']):
        assert saved_point == pytest.approx(solved_point, abs=1e-6)


def test_sea_journey_keeps_nautical_estimates_and_weather_direct(atlas_page, tmp_path):
    page = atlas_page.page
    solved = _solve(atlas_page, mode='ship')
    assert solved['mode'] == 'ship'
    assert solved['routing_model'] == 2
    assert solved['wind_advantage']['applied_to_time'] is False
    assert all(not row['included_in_travel_days'] for row in solved['endpoint_access'])
    expect(page.locator('#travel-summary')).to_contain_text('longest open-water leg')
    expect(page.locator('#travel-summary')).to_contain_text('excluded from sailing time')
    page.screenshot(path=str(tmp_path / 'native-sea-travel.png'), full_page=True)
    page.locator('#travel-open-route').click()
    details = page.locator('#travel-route-details')
    expect(details).to_be_focused()
    for label in ('Open water', 'Longest sea leg', 'Port interval', 'Current effect', 'Wind direction'):
        expect(details.get_by_text(label, exact=True)).to_be_visible()
    expect(details).to_contain_text('not included in sailing time')
    page.screenshot(path=str(tmp_path / 'native-sea-details.png'), full_page=True)
    page.locator('#travel-open-logistics').click()
    expect(page.locator('#travel-logistics-details')).to_contain_text('Vessel capacity')
    expect(page.locator('#travel-logistics-details')).to_contain_text('Potable-water capacity')
    page.locator('#travel-open-weather').click()
    expect(page.locator('#travel-weather')).to_be_focused()
    # This fixture has no seasonal frames; keep that limitation visible at the
    # direct weather destination instead of presenting an empty report.
    expect(page.locator('#travel-weather-note')).to_contain_text(
        'lacks a complete set of saved seasonal frames')


def test_sea_journey_offers_its_door_to_door_trip_with_legs_that_add_up(atlas_page, tmp_path):
    page = atlas_page.page
    solved = _solve(atlas_page, mode='ship')
    whole = solved['door_to_door']
    fold = page.locator('#travel-summary [data-travel-door-to-door]')
    # Folded under the sailing figure, its total readable without opening it.
    expect(fold).to_be_visible()
    assert fold.evaluate('el => el.open') is False
    expect(fold.locator('summary')).to_contain_text('Door to door')
    expect(fold.locator('summary')).to_contain_text(f"{whole['travel_days']:g} days")
    fold.locator('summary').click()
    legs = fold.locator('[data-travel-leg]')
    expect(legs).to_have_count(len(whole['legs']))
    assert [leg.get_attribute('data-travel-leg') for leg in legs.all()] == ['land', 'sea', 'land']
    expect(legs.nth(0)).to_contain_text(f"{solved['start']['name']} to the quay")
    expect(legs.nth(1)).to_contain_text('The water passage')
    expect(legs.nth(2)).to_contain_text(f"The quay to {solved['end']['name']}")
    # The passage is the sailing estimate; the legs make the whole.
    assert (whole['legs'][1]['distance_km'], whole['legs'][1]['travel_days']) == (
        solved['distance_km'], solved['travel_days'])
    assert round(sum(leg['travel_days'] for leg in whole['legs']), 1) == whole['travel_days']
    assert round(sum(leg['distance_km'] for leg in whole['legs']), 1) == whole['distance_km']
    for leg in legs.all():
        assert leg.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    fold.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'door-to-door.png'), full_page=True)
    fold.screenshot(path=str(tmp_path / 'door-to-door-fold.png'))
    # An overland journey has no harbour to leave out. Between 1100 and
    # 1520 px a result folds the setup away (9bae14bc): open it again.
    if 'is-panel-collapsed' in (page.locator('#travel-setup').get_attribute('class') or ''):
        page.locator('#travel-setup-toggle').click()
    page.locator('#travel-mode').select_option('foot')
    with page.expect_response(lambda response: '/travel/route' in response.url):
        page.locator('#travel-solve').click()
    expect(page.locator('#travel-summary [data-travel-door-to-door]')).to_have_count(0)
