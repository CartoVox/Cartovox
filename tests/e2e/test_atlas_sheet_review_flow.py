"""A sheet's review notice follows its own saved proof and lettering."""
import json

import pytest
from playwright.sync_api import expect

from atlas_helpers import stamp_atlas

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_review_filter_and_selected_proof_follow_each_sheet(atlas_page, tmp_path, theme):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    stamp_atlas(str(root))
    original = (root / 'plates/00-world.png').read_bytes()
    (root / 'plates/01-unverified.png').write_bytes(original)
    summary_path = root / 'world_summary.json'
    summary = json.loads(summary_path.read_text())
    summary['names']['cities']['C1'] = 'A changed name'
    summary['atlas_plates'].append({'file': '12-missing', 'title': 'Missing coast',
                                   'path': 'plates/12-missing.png', 'variant': 'named'})
    summary_path.write_text(json.dumps(summary))
    atlas_page.set_theme(theme)
    if theme == 'light':
        page.evaluate("atlasAppSettings.set({appearance:{textScale:1.25,density:'compact'}})")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    review = page.locator('#atlas-sheet-review')
    cards = page.locator('#atlas-plate-list .atlas-sheet-card:visible')
    notice = page.locator('#atlas-sheet-status')
    refresh = page.locator('#atlas-sheet-refresh')
    expect(review).to_have_text('Needs review · 2')
    expect(notice).to_contain_text('Labelled · Needs redraw.')
    expect(notice).to_contain_text('saved names have changed')
    # Refresh atlas labels is offered once, on the rail's card, not again
    # in the strip above the sheet.
    expect(page.locator('#btn-refresh-atlas-labels')).to_be_visible()
    expect(refresh).to_be_hidden()
    review.click()
    expect(review).to_have_attribute('aria-pressed', 'true')
    expect(cards).to_have_count(2)
    # No-label proof stays current after a name edit; it cannot inherit the
    # named warning. The unverified continent is still reviewable by fallback.
    page.get_by_role('button', name='No labels', exact=True).click()
    expect(notice).to_contain_text('No labels · Current.')
    expect(refresh).to_be_hidden()
    expect(review).to_have_text('Needs review · 1')
    expect(cards).to_have_count(1)
    expect(cards.first).to_contain_text('Needs redraw')
    page.screenshot(path=str(tmp_path / 'atlas-sheet-review.png'), full_page=True)
    cards.first.get_by_role('button').click()
    expect(notice).to_contain_text('Labelled · Needs redraw.')
    expect(notice).to_contain_text('no verified saved-input record')
    expect(refresh).to_be_hidden()
    # Review and category filters compose, and can be cleared directly.
    page.locator('[data-atlas-sheet-kind="world"]').click()
    expect(cards).to_have_count(0)
    expect(page.locator('[data-atlas-sheet-none]')).to_be_visible()
    review.click()
    expect(cards).to_have_count(1)
    cards.first.get_by_role('button').click()
    expect(notice).to_contain_text('No labels · Current.')
    page.locator('#atlas-show-generation').click()
    expect(page.locator('.atlas-generate')).to_have_attribute('open', '')
    expect(page.locator('#atlas-generate-world')).to_be_focused()
    expect(page.locator('#atlas-generate-submit')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    assert (root / 'plates/00-world.png').read_bytes() == original


def test_no_label_refresh_uses_the_saved_source_and_clears_its_warning(atlas_page):
    page = atlas_page.page
    root = atlas_page.server.world_dir
    stamp_atlas(str(root))
    fields = (root / 'world_data.npz').read_bytes()
    config_path = root / 'world_config.json'
    config = json.loads(config_path.read_text())
    config['atlas_ground_softness'] = 0.5
    config_path.write_text(json.dumps(config))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace('world', 'atlas')
    # Let the named thumbnail load before replacing it with the no-label
    # edition. A slow initial picture can otherwise be cancelled by the switch.
    page.wait_for_function("""() => {
      const preview = document.querySelector('#atlas-plate-list img[src*="/plate-preview/plates/00-world."]');
      return preview?.complete && preview.naturalWidth > 0;
    }""")
    page.get_by_role('button', name='No labels', exact=True).click()
    notice = page.locator('#atlas-sheet-status')
    expect(notice).to_contain_text('No labels · Needs redraw.')
    with page.expect_response(lambda reply: '/atlas/render-variants' in reply.url
                              and reply.request.method == 'POST') as started:
        page.locator('#atlas-sheet-refresh').click()
    assert started.value.status in (200, 202)
    body = started.value.request.post_data_json
    assert body['label_output'] == 'unlabelled' and not body['missing_only']
    page.wait_for_function("""() =>
      document.getElementById('generation-modal').dataset.interactionState === 'completed'
    """, timeout=60_000)
    page.locator('#btn-view-generated-world').click()
    atlas_page.open_workspace('world', 'atlas')
    expect(notice).to_have_attribute('data-freshness', 'current', timeout=15_000)
    expect(notice).to_contain_text('No labels · Current.')
    expect(page.locator('#atlas-sheet-refresh')).to_be_hidden()
    assert (root / 'world_data.npz').read_bytes() == fields
