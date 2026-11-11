"""Stops on the way: a round trip by way of a stop, each leg its own way of
travel with rest days, solved, drawn and journalled as one journey."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_a_round_trip_by_way_of_a_stop_is_one_journey_of_two_legs(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab('travel')
    expect(page.locator('#travel-start')).to_be_enabled()
    page.locator('#travel-start').select_option('C1')
    page.locator('#travel-end').select_option('C1')
    page.locator('#travel-mode').select_option('foot')
    expect(page.locator('#travel-solve')).to_be_disabled()
    page.locator('#travel-itinerary > summary').click()
    page.locator('#travel-add-stop').click()
    stop = page.locator('#travel-stops [data-travel-stop]')
    expect(stop).to_have_count(1)
    stop.locator('[data-travel-stop-place]').select_option('s1')
    stop.locator('[data-travel-stop-mode]').select_option('horse')
    stop.locator('[data-travel-stop-rest]').fill('2')
    stop.locator('[data-travel-stop-rest]').dispatch_event('change')
    expect(page.locator('#travel-solve')).to_be_enabled()
    with page.expect_response(lambda response: '/travel/itinerary' in response.url) as answer:
        page.locator('#travel-solve').click()
    result = answer.value.json()
    assert [leg['mode'] for leg in result['legs']] == ['horse', 'foot']
    expect(page.locator('#travel-title')).to_have_text('Westhaven → Eastmere → Westhaven')
    expect(page.locator('.travel-itinerary-legs tr')).to_have_count(2)
    expect(page.locator('#travel-route-overlay .travel-route-line')).not_to_have_count(0)
    expect(page.locator('#travel-journal')).to_contain_text('Resting at Eastmere.')
    with page.expect_download() as event:
        page.locator('[data-travel-itinerary-md]').click()
    assert event.value.suggested_filename.endswith('.md')
    # Taking the stop away makes the result stale until it is solved again.
    # A shown journey may have folded the setup away to give the map room.
    if not page.locator('#travel-solve').is_visible():
        page.locator('#travel-setup-toggle').click()
    stop.locator('[data-travel-stop-remove]').click()
    expect(page.locator('#travel-stops [data-travel-stop]')).to_have_count(0)
    expect(page.locator('#travel-solve')).to_be_disabled()
