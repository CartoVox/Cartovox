"""Build-tier previews, cache switches, and an actual seed-to-saved-world workflow."""
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e
SEED = 1808296636


def tier_preview(response, tier):
    if not response.url.endswith('/api/preview') or response.request.method != 'POST':
        return False
    body = response.request.post_data_json
    return body.get('tier') == tier and body.get('seed') == SEED


def ready(page, tier):
    page.wait_for_function("""([seed,tier]) => {
      const data = candidateViewDomain.sharpFor(seed);
      const image = document.getElementById('create-choose-sharp');
      return data?.preview?.tier === tier && image?.complete
        && image.naturalWidth > 0 && image.src === data.thumbnail;
    }""", arg=[SEED, tier], timeout=120_000)
    return page.evaluate('seed => candidateViewDomain.sharpFor(seed)', SEED)


def test_detail_preview_changes_with_build_tier_and_low_memory(atlas_page,tmp_path):
    page = open_create(atlas_page)
    atlas_page.open_create_step('build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    with page.expect_response(lambda response: tier_preview(response, 'sketch'),timeout=120_000) as request:
        page.locator('#header-seed-input').fill(str(SEED))
    assert request.value.ok
    sketch = ready(page, 'sketch')
    assert sketch['preview']['resolution'] == [360,180]
    for tier,width in [('quick',720),('full',1440)]:
        with page.expect_response(lambda response: tier_preview(response, tier),timeout=120_000) as request:
            page.locator(f'.create-make-option:has(#create-make-{tier})').click()
        assert request.value.ok
        detail = ready(page,tier)
        assert detail['preview']['resolution'] == [width,width//2]
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    cached = ready(page,'sketch')
    assert cached['metrics'] == sketch['metrics'] and cached['thumbnail'] == sketch['thumbnail']
    # Low memory changes the hidden tier radios programmatically. It must
    # refresh the preview just as clicking an output tier does.
    page.locator('#header-memory-profile').select_option('low_memory')
    low_memory = ready(page,'quick')
    assert low_memory['preview']['resolution'] == [720,360]
    expect(page.locator('#header-tier-quick')).to_be_checked()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.locator('#create-choose').screenshot(path=str(tmp_path/'tier-preview.png'))


def test_preview_seed_build_save_and_reopen_preserve_inputs(atlas_page,tmp_path):
    if atlas_page.viewport['name'] != 'desktop':
        pytest.skip('Run the real generation once; controls run at every size.')
    page = open_create(atlas_page)
    atlas_page.open_create_step('build')
    page.locator('.create-make-option:has(#create-make-sketch)').click()
    with page.expect_response(lambda response: tier_preview(response,'sketch'),timeout=120_000):
        page.locator('#header-seed-input').fill(str(SEED))
    detail = ready(page,'sketch')
    # The standalone World preview must use the same grid as Build too.
    with page.expect_response(lambda response: tier_preview(response,'sketch'),timeout=120_000) as request:
        page.get_by_role('button',name='Preview this seed',exact=True).click()
    expect(page.locator('#candidate-preview-status')).to_contain_text('Approximate preview ready',timeout=120_000)
    standalone = request.value.json()
    assert standalone['preview']['resolution'] == detail['preview']['resolution']
    assert standalone['metrics'] == detail['metrics']
    atlas_page.open_workspace('create','explorer')
    atlas_page.open_create_step('build')
    with page.expect_response('**/api/generate',timeout=60_000) as generated:
        page.get_by_role('button',name='Create Sketch world',exact=True).click()
    assert generated.value.ok
    body = generated.value.request.post_data_json
    assert body['seed'] == SEED and body['tier'] == 'sketch'
    page.locator('#btn-view-generated-world').wait_for(state='visible',timeout=600_000)
    page.locator('#tab-studio.active').wait_for(state='visible',timeout=60_000)
    page.wait_for_function('state.activeWorldId && state.activeWorldData?.id===state.activeWorldId',timeout=60_000)
    atlas_page.wait_for_map_ready()
    world_id = page.evaluate('state.activeWorldId')
    world = page.request.get(atlas_page.server.url+f'api/worlds/{world_id}').json()
    assert world['seed'] == SEED
    assert world['resolution']['width'] == 360 and world['resolution']['height'] == 180
    # Inspect the actual persisted configuration, then reopen the saved world.
    root = atlas_page.server.world_dir.parent/world_id
    config = json.loads((root/'world_config.json').read_text())
    assert config['seed'] == SEED and config['width'] == 360 and config['height'] == 180
    (tmp_path/'preview-and-build.json').write_text(json.dumps({
        'preview':detail['preview'],'metrics':detail['metrics'],
        'world_id':world_id,'resolution':world['resolution'],
    },indent=2)+'\n')
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{world_id}"]').click()
    page.wait_for_function('id=>state.activeWorldId===id && state.activeWorldData?.id===id',arg=world_id,timeout=60_000)
    atlas_page.wait_for_map_ready()
