"""Finishing a slow world open preserves the author's later navigation."""

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_finishing_world_open_keeps_the_workspace_chosen_while_waiting(atlas_page):
    page = atlas_page.page
    held = []

    def hold(route):
        held.append(route)
        page.evaluate('window.__worldOpenHeld = true')

    page.route('**/regional-projects', hold)
    opener = page.locator('#archive-grid article.world-card').first.locator(
        'button.card-media-open')
    with page.expect_request(lambda request: request.url.endswith('/regional-projects')):
        opener.click()
    page.wait_for_function('window.__worldOpenHeld === true')
    assert len(held) == 1
    expect(page.locator('#world-record-status')).to_be_visible()
    atlas_page.open_workspace('write', 'dossier')
    expect(page.locator('#tab-dossier.active')).to_be_visible()
    held[0].continue_()
    page.unroute('**/regional-projects', hold)
    expect(opener).to_be_enabled(timeout=30_000)
    expect(page.locator('#tab-dossier.active')).to_be_visible()
