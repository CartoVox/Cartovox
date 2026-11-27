"""Travel is map-first: the route map and its controls stay in reach beside the result.

The hands-on round of 24 October: the journey heading, result cards, actions
and report links filled the top of Travel, and the route map sat below the
window with its controls off-screen.
"""
import pytest
from playwright.sync_api import expect

from test_travel_result_flow import _solve

pytestmark = pytest.mark.e2e


def _box(page, selector):
    return page.locator(selector).bounding_box()


def test_the_route_map_and_its_bar_are_in_view_beside_the_result(atlas_page, tmp_path):
    page = atlas_page.page
    _solve(atlas_page)
    viewport = atlas_page.viewport
    name = viewport['name']
    route_map, canvas = _box(page, '#travel-map'), _box(page, '#travel-map-canvas')
    bar = _box(page, '#travel-map > .map-view-controls')
    # The bar of viewing controls is the map's own top edge, not a float over it.
    assert bar['y'] <= canvas['y'] and bar['y'] >= route_map['y'] - 1
    for control in ('#travel-zoom-in', '#travel-zoom-out', '#travel-zoom-fit',
                    '#travel-map .map-fullscreen-toggle'):
        expect(page.locator(control)).to_be_visible()
    # The drawing keeps its 2:1 sheet.
    assert abs(canvas['width'] / canvas['height'] - 2) < 0.02
    page.screenshot(path=str(tmp_path / f'travel-map-first-{name}.png'))
    if name == 'compact':
        # The map comes first; the result follows it down the page.
        assert route_map['y'] < _box(page, '#travel-summary')['y']
        assert route_map['y'] + route_map['height'] <= viewport['height']
    else:
        # The whole map and its bar are in the window, the result beside it.
        assert route_map['y'] + route_map['height'] <= viewport['height'] + 1
        column = _box(page, '#travel-result-column')
        assert column['x'] >= route_map['x'] + route_map['width'] - 1
        assert column['y'] + column['height'] <= viewport['height'] + 1
        expect(page.locator('#travel-summary')).to_be_in_viewport()
        # The page does not scroll; the result column does, on its own.
        assert page.evaluate("document.querySelector('#tab-travel .travel-stage').scrollHeight "
                             "<= document.querySelector('#tab-travel .travel-stage').clientHeight + 1")
        column_width = _box(page, '.travel-desk-main')['width']
        # Closing the result gives its width back to the map and elevation profile.
        page.locator('#travel-result-close').click()
        expect(page.locator('#travel-result-column')).to_be_hidden()
        expect(page.locator('#travel-result-toggle')).to_be_focused()
        expect(page.locator('#travel-result-toggle')).to_have_attribute('aria-expanded', 'false')
        page.wait_for_function(
            "width => document.querySelector('.travel-desk-main').getBoundingClientRect().width > width + 100",
            arg=column_width)
        # A short window can already be using the full available sheet height.
        expanded = _box(page, '#travel-map-canvas')
        assert expanded['width'] >= canvas['width'] - 1
        assert abs(expanded['width'] / expanded['height'] - 2) < 0.02
        profile = _box(page, '#travel-map-foot')
        assert profile['y'] >= expanded['y'] + expanded['height'] - 1
        assert profile['y'] + profile['height'] <= viewport['height'] + 1
        page.locator('#travel-result-toggle').click()
        expect(page.locator('#travel-result-column')).to_be_visible()
        if viewport['width'] <= 1520:
            # One column beside the map: the result folded the setup away,
            # and opening the setup puts the result away.
            assert 'is-panel-collapsed' in (page.locator('#travel-setup').get_attribute('class') or '')
            page.locator('#travel-setup-toggle').click()
            expect(page.locator('#travel-solve')).to_be_visible()
            expect(page.locator('#travel-result-column')).to_be_hidden()
        else:
            expect(page.locator('#travel-solve')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
