"""The existing finer-project action explicitly reviews the keep-ground mode."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_keep_ground_resolution_choice_review_and_request(atlas_page, tmp_path):
    page = atlas_page.page
    archive = atlas_page.server.world_dir / 'world_data.npz'
    before = archive.read_bytes()

    def expose_current_small_world(route):
        response = route.fetch()
        world = response.json()
        # This old, deliberately tiny fixture normally offers version migration.
        # Expose the current-build upgrade UI without changing its saved files.
        world.update(legacy=False, ready=True, resolution={
            'width':48, 'height':24, 'full_width':1440, 'full_height':720, 'reduced':True})
        route.fulfill(response=response, json=world)

    page.route('**/api/worlds/world_professionalization', expose_current_small_world)
    atlas_page.open_fixture_world()
    panel = atlas_page.open_world_panel()
    picker = panel.locator('#resolution-upgrade-terrain-mode')
    expect(picker).to_have_value('recipe')
    picker.select_option('keep_ground')
    sent = []

    def stop_after_review(route):
        sent.append(json.loads(route.request.post_data))
        # The real computation is exercised separately on a reduced 2x grid;
        # this browser journey does not enqueue a 1440x720 production build.
        route.fulfill(status=409, json={'error': 'Browser fixture: computation covered by integration test'})

    page.route('**/upgrade-resolution', stop_after_review)
    panel.locator('[data-ui-action="upgrade-simulation-resolution"]').click()
    dialog = page.locator('#text-input-modal:not(.hidden)')
    expect(dialog).to_contain_text('nearest neighbour')
    expect(dialog).to_contain_text('Existing terrain edits are baked once')
    expect(dialog).to_contain_text('The Quick project remains untouched')
    page.screenshot(path=str(tmp_path / 'keep-ground-upgrade-review.png'))
    dialog.locator('#text-input-submit').click()
    expect(page.locator('#generation-step-text')).to_contain_text('Browser fixture: computation covered by integration test')
    expected = 'Failed to load resource: the server responded with a status of 409 (Conflict)'
    assert atlas_page.failures.console_errors.count(expected) == 1
    atlas_page.failures.console_errors.remove(expected)
    assert sent == [{'terrain_mode': 'keep_ground'}]
    assert archive.read_bytes() == before
