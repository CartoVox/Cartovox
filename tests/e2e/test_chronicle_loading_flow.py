"""While the Chronicle is read it says so, and offers nothing to start.

It used to show "No historical eras yet" with live Write the first era and
Run history buttons for the moment the saved history was on its way, so a
quick click could start an era over a world that has a history.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_the_chronicle_reads_before_it_offers_a_first_era(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    held = []

    def hold(route):
        # Held once: a later read (after the release) goes through.
        if held:
            route.continue_()
        else:
            held.append(route)

    page.route('**/api/worlds/*/historical-map', hold)
    atlas_page.open_workspace('write', 'chronicle')
    expect(page.locator('#chronicle-heading')).to_have_text('Reading authored historical eras…')
    expect(page.locator('#chronicle-empty-title')).to_have_text('Reading authored historical eras…')
    expect(page.locator('#chronicle-empty-actions')).to_be_hidden()
    expect(page.locator('#chronicle-read-line')).to_have_text('Reading authored historical eras…')
    expect(page.locator('#chronicle-add-era')).to_be_disabled()
    assert held, 'the Chronicle did not read its history'
    for route in held:
        route.continue_()
    page.unroute('**/api/worlds/*/historical-map', hold)
    expect(page.locator('#chronicle-heading')).not_to_have_text('Reading authored historical eras…')
    # The fixture has a history: its era's map replaces the reading plate.
    expect(page.locator('#chronicle-map-empty')).to_be_hidden()
    expect(page.locator('#chronicle-add-era')).to_be_enabled()
