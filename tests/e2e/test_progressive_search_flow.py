"""A real search exposes usable passing candidates before its seed budget ends."""
import pytest

pytestmark = pytest.mark.e2e


def test_early_candidate_can_be_kept_compared_and_carried_through_completion(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    if page.get_by_role('button', name='Generate a new world').is_visible():
        page.get_by_role('button', name='Generate a new world').click()
        page.get_by_role('button', name='Writing and world building').click()
    page.locator('#brief-thesis').fill('A world of rival kingdoms and coast roads.')
    # Deep: with Quick's 24 seeds the first passing world could arrive in the
    # search's last poll, and the journey then saw a finished grid, not a
    # search still running beside the card it chose.
    page.locator('#brief-budget').select_option('72')
    with page.expect_response(lambda response: response.url.endswith('/api/search')
                              and response.status == 202) as started:
        page.locator('#btn-roll-batch').click()
    assert started.value.json()['job_id']
    first = page.locator('#seed-grid .candidate-pick').first
    first.wait_for(timeout=120_000)
    assert page.locator('#seed-grid').get_attribute('aria-busy') == 'true'
    seed = first.get_attribute('data-seed')
    # Progress can re-sort the grid between two reads of `.first`, so read
    # the name from this seed's own card, not from whichever card is first.
    name = page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"] .candidate-name').inner_text()
    # Choose and compare the first real passing result while evaluation continues.
    page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]').click()
    page.locator(f'#seed-grid [data-ui-action="candidate-compare"][data-seed="{seed}"]').click()
    chosen = page.locator(f'#seed-grid .candidate-pick[data-seed="{seed}"]')
    assert chosen.get_attribute('aria-checked') == 'true'
    page.wait_for_function("document.getElementById('seed-grid').getAttribute('aria-busy') === 'false'",
                           timeout=300_000)
    assert chosen.get_attribute('aria-checked') == 'true'
    assert chosen.locator('.candidate-name').inner_text() == name
    assert page.locator(f'#seed-grid [data-ui-action="candidate-compare"][data-seed="{seed}"]').get_attribute('aria-pressed') == 'true'
    page.locator('#btn-create-to-choose').click()
    page.locator('#create-stage-choose').wait_for(state='visible')
    assert page.locator('#create-chosen-seed').inner_text() == seed
    atlas_page.reload()
    atlas_page.open_workspace('create', 'explorer')
    assert page.locator('#create-chosen-seed').inner_text() == seed
