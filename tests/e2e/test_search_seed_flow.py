"""Recorded search seeds remain readable when choosing and restoring worlds."""
import json
from pathlib import Path

import pytest

from e2e.test_v082_flow import story_box

pytestmark = pytest.mark.e2e


def test_recorded_search_seed_survives_choice_repeat_history_and_reload(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    if page.get_by_role('button', name='Generate a world').is_visible():
        page.get_by_role('button', name='Generate a world').click()
        page.get_by_role('button', name='Writing and world building').click()
    story_box(page).fill('Rival kingdoms and coast roads.')
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-depth').select_option('24')
    note = page.locator('#candidate-search-seed')
    for index in range(2):
        previous = page.evaluate_handle('state.searchResult')
        try:
            with page.expect_response(lambda response: response.url.endswith('/api/search')
                                      and response.json().get('status') == 'completed', timeout=180_000):
                page.locator('#btn-roll-batch').click()
            page.wait_for_function("""previous => state.searchResult !== previous
              && state.searchResult?.status === 'completed' && !state.isScanning""",
                                   arg=previous, timeout=180_000)
        finally:
            previous.dispose()
        recorded = page.evaluate('state.searchResult.search_seed')
        assert note.inner_text() == f'Search seed: {recorded}'
        if index == 0:
            original = recorded
            first = page.locator('#seed-grid .candidate-pick').first
            chosen = first.get_attribute('data-seed')
            first.click()
            assert page.locator('#header-seed-input').input_value() == chosen
            assert note.inner_text() == f'Search seed: {original}'
        else:
            assert recorded != original
    page.locator('#candidate-history-panel').evaluate('(node) => node.open = true')
    page.locator('#btn-candidate-search-previous').click()
    assert note.inner_text() == f'Search seed: {original}'
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#create-step-candidates').click()
    assert note.inner_text() == f'Search seed: {original}'
    output = Path('/tmp/cartovox-v9-tenth-search')
    output.mkdir(exist_ok=True)
    name = atlas_page.viewport['name']
    page.screenshot(path=str(output / f'{name}.png'), full_page=True)
    (output / f'{name}.json').write_text(json.dumps({
        'viewport': name, 'initial_search_seed': original,
        'repeat_search_seed': recorded, 'chosen_world_seed': chosen,
        'restored_label': note.inner_text()}, indent=2))
