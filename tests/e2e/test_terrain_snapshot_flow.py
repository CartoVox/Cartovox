"""Saved world -> reviewed plate map -> lossless export -> Import -> real build."""
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect

from test_authored_deposits_flow import _built_world
from test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def exports(page):
    if page.locator('#export-dropdown-menu').get_attribute('aria-hidden') == 'true' or not page.locator('#btn-dl-rebuild-map').is_visible():
        page.locator('#btn-export-dropdown').click()


def completed(page):
    page.wait_for_function('state.isGenerating', timeout=30_000)
    page.wait_for_function('!state.isGenerating', timeout=300_000)
    assert page.locator('#generation-modal').get_attribute('data-interaction-state') == 'completed'
    if page.locator('#generation-modal').is_visible():
        page.locator('#btn-view-generated-world').click()
    page.wait_for_function('!document.querySelector("#map-viewport")?.classList.contains("map-waiting")')


def test_saved_plates_export_import_and_rebuild(atlas_page, tmp_path):
    page = atlas_page.page
    world_id, directory, _ = _built_world(atlas_page.viewport['name'])
    # A real height edit is applied before capturing the exported foundation.
    from world.override import resimulate_with_overrides
    resimulate_with_overrides(world_id, 991, 'balanced', {'elevation_nudges':[
        {'lat':10,'lon':30,'radius_km':600,'delta_m':750}]}, name_continuity=True,
        local=False, log_callback=lambda *_: None)
    with np.load(directory / 'world_data.npz') as saved:
        heights, coast = saved['elevation'].copy(), saved['land'].copy()
    atlas_page.reload()
    page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open').click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    exports(page)
    page.locator('#btn-apply-plate-map').click()
    dialog = page.locator('#terrain-foundation-dialog')
    expect(dialog).to_be_visible()
    image = Image.new('RGB', (180,90), 'red'); image.paste('blue',(90,0,180,90))
    output = io.BytesIO(); image.save(output,'PNG')
    page.locator('#terrain-foundation-file').set_input_files({
        'name':'plates.png','mimeType':'image/png','buffer':output.getvalue()})
    page.locator('#terrain-foundation-format').select_option('plate-colors')
    page.locator('#terrain-foundation-review').click()
    expect(page.locator('#terrain-foundation-apply')).to_be_enabled(timeout=30_000)
    expect(page.locator('#terrain-foundation-status')).to_contain_text('2 supplied plate regions')
    expect(page.locator('#terrain-foundation-preview')).to_be_visible()
    assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
    page.screenshot(path=str(tmp_path / 'reviewed-plates.png'))
    page.locator('#terrain-foundation-apply').click()
    completed(page)
    with np.load(directory / 'world_data.npz') as saved:
        np.testing.assert_array_equal(saved['elevation'], heights)
        np.testing.assert_array_equal(saved['land'], coast)
        plates = saved['plate_id'].copy()
    # The command to keep the ground by itself uses the same safe foundation.
    exports(page)
    page.locator('#btn-keep-current-terrain').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    completed(page)
    exports(page)
    with page.expect_download() as download:
        page.locator('#btn-dl-rebuild-map').click()
    data = Path(download.value.path()).read_bytes()
    assert download.value.suggested_filename.endswith('_rebuild-map.npz')
    recipe = page.request.get(f'{atlas_page.server.url}/api/worlds/{world_id}/recipe?embed_terrain=1&terrain=current').json()
    assert recipe['terrain_import']['name'] == 'rebuild-map.npz'
    assert recipe['seed'] == 991
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90_000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name':'rebuild-map.npz','mimeType':'application/octet-stream','buffer':data})
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    assert page.evaluate('state.terrainImportUpload.interpretation.outcome') == 'as_supplied'
    assert page.evaluate('state.terrainImportUpload.interpretation.operations') == []
    assert page.evaluate('state.terrainImportUpload.interpretation.sea_level') == 0
    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    # Use the exported recipe's settings with the reviewed upload to run the
    # production generation endpoint; no solver or job response is mocked.
    response = page.request.post(atlas_page.server.url.rstrip('/') + '/api/generate',
        headers={'X-Atlas-Session':page.locator('meta[name="atlas-session-token"]').get_attribute('content')}, data={
        'seed':recipe['seed'],'preset':recipe['preset'],'atlas':False,'tier':'full',
        'overrides':recipe['overrides'],'terrain_import':page.evaluate('state.terrainImportUpload')})
    assert response.ok, response.text()
    target = response.json()['world_id']
    status = page.wait_for_function("""id => {
      const job=window.__terrainRoundTripJob||(window.__terrainRoundTripJob={reading:false,status:null});
      if(!job.reading){job.reading=true;
        fetch('/api/generate/status?world_id='+encodeURIComponent(id)).then(r=>r.json())
          .then(value=>{job.status=value;}).finally(()=>{job.reading=false;});}
      return ['completed','failed','cancelled'].includes(job.status?.status)&&job.status;
    }""", arg=target, polling=500, timeout=300_000).json_value()
    assert status['status'] == 'completed', status
    target = status.get('world_id') or target
    rebuilt_dir = directory.parent / target
    from world.manifest import load_manifest
    manifest = load_manifest(str(rebuilt_dir))
    assert manifest['project_status'] == 'completed'
    with np.load(rebuilt_dir / 'world_data.npz') as rebuilt:
        np.testing.assert_array_equal(rebuilt['elevation'], heights)
        np.testing.assert_array_equal(rebuilt['land'], coast)
        np.testing.assert_array_equal(rebuilt['plate_id'], plates)
    atlas_page.reload()
    page.locator(f'#archive-grid [data-world-id="{target}"].card-media-open').click()
    page.wait_for_function('id => state.activeWorldId === id && state.activeWorldData?.id === id', arg=target)
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    assert page.evaluate('state.activeWorldId') == target
