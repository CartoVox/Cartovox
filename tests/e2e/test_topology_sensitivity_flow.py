"""Measured coastline stress is visible without replacing the preview facts."""
import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def test_native_detail_shows_measured_narrow_coastline_stress(atlas_page):
    page = open_create(atlas_page)
    atlas_page.open_create_step('build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    page.locator('#header-seed-input').fill('60613')
    page.wait_for_function("""() => {
      const detail = candidateViewDomain.sharpFor(60613);
      return detail?.preview?.tier === 'sketch'
        && detail?.preview?.coastline_sensitivity?.sensitive;
    }""", timeout=120_000)
    shown = page.evaluate('candidateViewDomain.sharpFor(60613)')
    diagnostic = shown['preview']['coastline_sensitivity']
    assert diagnostic['available'] is True
    assert diagnostic['resolution'] == [360, 180]
    assert diagnostic['split_landmass_count'] > 0
    expect(page.locator('#create-choose-checks')).to_contain_text(diagnostic['note'])
    # The displayed figures/checks still belong to the measured native detail.
    assert shown['metrics']['largest_land_share'] > 0
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_unavailable_stress_does_not_block_preview_build_or_reopen(atlas_page, monkeypatch):
    if atlas_page.viewport['name'] != 'desktop':
        pytest.skip('Run actual generation once; the read-only note is covered at all sizes.')
    from world import topology_sensitivity

    def exhausted(_mask):
        raise MemoryError('diagnostic scratch unavailable')

    monkeypatch.setattr(topology_sensitivity, '_labels', exhausted)
    page = open_create(atlas_page)
    atlas_page.open_create_step('build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    page.locator('#header-seed-input').fill('60613')
    page.wait_for_function("""() => {
      const detail = candidateViewDomain.sharpFor(60613);
      return detail?.preview?.tier === 'sketch'
        && detail?.preview?.coastline_sensitivity?.available === false;
    }""", timeout=120_000)
    detail = page.evaluate('candidateViewDomain.sharpFor(60613)')
    assert detail['preview']['coastline_sensitivity']['sensitive'] is None
    expect(page.locator('#create-choose-checks')).to_contain_text('Coast stress check unavailable.')
    with page.expect_response('**/api/generate', timeout=60_000) as generated:
        page.get_by_role('button', name='Create Sketch world', exact=True).click()
    assert generated.value.ok
    page.locator('#btn-view-generated-world').wait_for(state='visible', timeout=600_000)
    page.wait_for_function('state.activeWorldId && state.activeWorldData?.id===state.activeWorldId', timeout=60_000)
    atlas_page.wait_for_map_ready()
    world_id = page.evaluate('state.activeWorldId')
    root = atlas_page.server.world_dir.parent / world_id
    before = {name: (root / name).read_bytes() if (root / name).is_file() else None
              for name in ('world_data.npz', 'world_lore.json', 'overrides.json')}
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
    page.wait_for_function('id=>state.activeWorldId===id && state.activeWorldData?.id===id', arg=world_id, timeout=60_000)
    atlas_page.wait_for_map_ready()
    assert {name: (root / name).read_bytes() if (root / name).is_file() else None
            for name in before} == before
