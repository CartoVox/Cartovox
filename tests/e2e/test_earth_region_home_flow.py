"""Create an Earth region, open a named summit or range, and reopen the saved region."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports('desktop', reason='runs both jobs to completion and reopens their saved map')
def test_earth_region_opens_on_its_ground_and_reopens_from_library(atlas_page, monkeypatch):
    from dataclasses import replace
    from world import generation_quality, job_costs, region_maps
    from tests.e2e.map_shell import FIND

    # Only grid and iteration counts are reduced. Both jobs, the Earth data,
    # map labels, Library card and region home view go through the real routes.
    studio_quality = generation_quality.enforce_studio_quality

    def small_grid(cfg, *, tier):
        if tier != 'quick':
            return studio_quality(cfg, tier=tier)
        return replace(cfg, width=144, height=72, moisture_iterations=8, current_iterations=16), {}

    monkeypatch.setattr(generation_quality, 'enforce_studio_quality', small_grid)
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, 'standard', 200)
    monkeypatch.setenv('CARTOVOX_BUILD_CORES', '2')
    monkeypatch.setattr(job_costs, 'machine_room', lambda: (24 << 30, 32 << 30))
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.locator('#btn-create-earth').click()
    card = page.locator('#create-earth-card')
    card.locator('[data-earth-region]').select_option('europe')
    with page.expect_response(lambda r: r.url.endswith('/api/real-earth/build')) as reply:
        card.locator('[data-earth-tier="quick"]').click()
    assert reply.value.ok, reply.value.text()
    world_id = reply.value.json()['world_id']
    page.wait_for_function("() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true",
                           timeout=240_000)
    expect(page.locator('#continent-scope-world')).to_be_visible()
    page.locator(FIND).click()
    page.locator('#continent-find-input').fill('Alps')
    page.locator('#continent-find-results').get_by_text('Alps', exact=True).click()
    expect(page.locator('#continent-dossier-title')).to_have_text('Alps')
    expect(page.locator('#continent-dossier')).to_contain_text('Natural Earth')
    atlas_page.open_workspace('home', 'archive')
    # A new page must reopen the saved world without the previous map's in-memory cache.
    atlas_page.reload()
    saved = page.locator('.world-card').filter(has=page.locator(f'[data-world-id="{world_id}"]')).first
    expect(saved.locator('.card-region')).to_contain_text('Region')
    saved.locator(f'[data-world-id="{world_id}"][data-ui-action="open-world"]').first.click()
    page.wait_for_function("id => state.activeWorldId === id && AtlasContinentMaps.instance.current()?.home",
                           arg=world_id)
    expect(page.locator('#tab-studio.active')).to_be_visible()
    expect(page.locator('#continent-scope-world')).to_be_visible()
