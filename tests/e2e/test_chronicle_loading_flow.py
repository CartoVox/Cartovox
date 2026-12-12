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


def test_a_read_that_never_answers_says_why_and_offers_to_read_again(atlas_page):
    """QA116S round 7: the Chronicle sat on "Reading authored historical eras…" for good."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    held = []

    def hold_first(route):
        # The first read never answers; the one Try reading again makes goes through.
        if held:
            route.continue_()
        else:
            held.append(route)

    page.route('**/api/worlds/*/historical-map', hold_first)
    page.clock.install()
    atlas_page.open_workspace('write', 'chronicle')
    expect(page.locator('#chronicle-heading')).to_have_text('Reading authored historical eras…')
    expect(page.locator('#chronicle-empty-retry')).to_be_hidden()
    page.clock.run_for(21000)
    expect(page.locator('#chronicle-empty-title')).to_have_text('The history has not been read')
    expect(page.locator('#chronicle-empty-detail')).to_contain_text('has not answered for 20 seconds')
    retry = page.locator('#chronicle-empty-retry')
    expect(retry).to_be_visible()
    retry.click()
    expect(page.locator('#chronicle-map-empty')).to_be_hidden()
    expect(page.locator('#chronicle-add-era')).to_be_enabled()
    # Letting the route go answers the read still held; it is of an older turn and dropped.
    page.unroute('**/api/worlds/*/historical-map', hold_first)


def test_a_failed_read_says_why_and_offers_to_read_again(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.route('**/api/worlds/*/historical-map', lambda route: route.fulfill(
        status=500, content_type='application/json', body='{"error": "The history file could not be read."}'))
    atlas_page.open_workspace('write', 'chronicle')
    expect(page.locator('#chronicle-empty-detail')).to_have_text('The history file could not be read.')
    expect(page.locator('#chronicle-empty-retry')).to_be_visible()
    page.unroute('**/api/worlds/*/historical-map')
    page.locator('#chronicle-empty-retry').click()
    expect(page.locator('#chronicle-map-empty')).to_be_hidden()
    # The refused read's own console line is the failure this test made.
    atlas_page.failures.console_errors[:] = [message for message in atlas_page.failures.console_errors
                                             if 'status of 500' not in message]
