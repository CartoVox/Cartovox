"""Saved world -> reviewed plate map -> lossless export -> Import -> real build."""
from tests.e2e.map_shell import open_world_export_formats
import io
import json
from pathlib import Path

import numpy as np
from e2e.map_shell import show_tasks
import pytest
from PIL import Image
from playwright.sync_api import expect

from test_authored_deposits_flow import _built_world
from test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def exports(page):
    if page.locator('#export-dropdown-menu').get_attribute('aria-hidden') == 'true' or not page.locator('#btn-dl-rebuild-map').is_visible():
        open_world_export_formats(page)


def rebuild_settings(atlas_page):
    # The World drawer may still be visible behind an active workbench.
    # Select its task, just as an author does, to close that competing tool.
    show_tasks(atlas_page.page)
    task = atlas_page.page.locator('.world-task-button[data-world-task="world"]')
    if task.get_attribute('aria-pressed') != 'true':
        task.click()
    atlas_page.open_world_panel()
    panel = atlas_page.page.locator('#world-rebuild-settings')
    expect(panel).to_be_visible()
    if not panel.evaluate('e => e.open'):
        panel.locator(':scope > summary').click()
    return panel


def plate_map(atlas_page):
    page = atlas_page.page
    if not page.locator('#editor-toolbar').evaluate('e => e.open'):
        page.locator('#btn-open-sculptor').click()
    group = page.locator('.terrain-workflow-guide')
    if not group.evaluate('e => e.open'):
        group.locator(':scope > summary').click()
    page.locator('#btn-apply-plate-map').click()


def completed(page):
    page.wait_for_function('state.isGenerating', timeout=30_000)
    page.wait_for_function('!state.isGenerating', timeout=300_000)
    assert page.locator('#generation-modal').get_attribute('data-interaction-state') == 'completed'
    if page.locator('#generation-modal').is_visible():
        page.locator('#btn-view-generated-world').click()
    page.wait_for_function('!document.querySelector("#map-viewport")?.classList.contains("map-waiting")')


@pytest.mark.merge_on_demand
def test_saved_plates_export_import_and_rebuild(atlas_page, tmp_path):
    page = atlas_page.page
    page.add_init_script("window.addEventListener('atlas:ready', () => { window.__roundTripReady = true; });")
    world_id, directory, _ = _built_world(atlas_page.viewport['name'])
    # A real height edit is applied before capturing the exported foundation.
    from world.override import resimulate_with_overrides
    resimulate_with_overrides(world_id, 991, 'balanced', {'elevation_nudges':[
        {'lat':10,'lon':30,'radius_km':600,'delta_m':750}]}, name_continuity=True,
        local=False, log_callback=lambda *_: None)
    with np.load(directory / 'world_data.npz') as saved:
        heights, coast = saved['elevation'].copy(), saved['land'].copy()
    atlas_page.reload()
    page.wait_for_function('window.__roundTripReady === true')
    page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open').click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    plate_map(atlas_page)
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
    rebuild_settings(atlas_page)
    page.locator('#btn-keep-current-terrain').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    completed(page)
    rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Saved terrain')
    # Out-of-band author input is made with the viewer closed, as when a tester
    # edits a companion lore file with CartoVox shut. No stale tile may read it.
    atlas_page.failures.ignore_navigation_aborts = True
    try:
        page.goto(atlas_page.server.url.rstrip('/') + '/api/presets')
    finally:
        atlas_page.failures.ignore_navigation_aborts = False
    # Author canon using the same save/reapply path as the Lore editor.
    from world.lore_override import get_lore_overrides, save_lore_overrides, reapply_to_world
    author = get_lore_overrides(str(directory))
    author.setdefault('renames', {}).setdefault('cities', {})['C1'] = 'Silver Gate'
    author.setdefault('settlements', {})['C1'] = {'history':'Tester canon: the river treaty was signed here.'}
    save_lore_overrides(str(directory), author)
    reapply_to_world(str(directory), strict=True)
    from test_world_reproduction import signature
    expected = signature(directory)
    page.goto(atlas_page.server.url)
    page.wait_for_function('window.__roundTripReady === true')
    page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open').click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    rebuild_settings(atlas_page)
    page.locator('#btn-keep-current-world').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    completed(page)
    rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Saved world')
    assert signature(directory) == expected
    # New exploration state travels with the edited world too, including
    # lettering saved by its real control owner and an authored atlas area.
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-lettering').click()
    page.locator('#map-lettering-text').uncheck()
    page.locator('#map-lettering-iconSize').fill('1.4')
    page.locator('#map-lettering-iconSize').dispatch_event('input')
    page.locator('#map-view-menu > summary').click()
    show_tasks(page)
    page.locator('#btn-map-views').click()
    page.locator('#saved-map-name').fill('Edited coast before archiving')
    page.locator('#saved-map-save').click()
    expect(page.locator('#saved-map-status')).to_have_text('View saved with this world.')
    page.keyboard.press('Escape')
    atlas_page.open_workspace('world', 'atlas')
    page.locator('.atlas-generate > summary').click()
    page.locator('#atlas-generate-world').uncheck()
    page.locator('#atlas-generate-continents').uncheck()
    page.locator('#atlas-generate-regions').check()
    page.locator('#atlas-generate-subject').select_option('rectangle')
    for direction, value in dict(south=-20, north=20, west=170, east=-170).items():
        page.locator('#atlas-region-'+direction).fill(str(value))
    page.locator('#atlas-region-title').fill('Edited date-line coast')
    page.locator('#atlas-generate-lettering').select_option('both')
    page.locator('#atlas-generate-quality').select_option('draft')
    page.locator('#atlas-generate-submit').click()
    completed(page)
    atlas_plates = json.loads((directory/'world_summary.json').read_text())['atlas_plates']
    assert len(atlas_plates) == 2 and all(row['custom_bounds'] for row in atlas_plates)
    kept = {name: (directory/name).read_bytes() for name in [
        'map_views.json', 'physiography.json', 'overrides.json', *[row['path'] for row in atlas_plates]]}
    atlas_page.open_workspace('world', 'studio')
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
    page.locator('#create-step-details').click()
    expect(page.locator('[data-import-preserve-world]')).not_to_be_checked()
    page.locator('[data-import-preserve-world]').check()
    assert page.locator('[data-preserved-world-choice]').evaluate('el => el.scrollWidth <= el.clientWidth')
    page.screenshot(path=str(tmp_path / 'preserved-world-import.png'))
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
    assert signature(rebuilt_dir) == expected
    assert all((rebuilt_dir/name).read_bytes() == data for name, data in kept.items())
    # A fresh full rebuild, with cache reuse disabled by the saved-world mode,
    # still keeps the exact river graph, settlements and generated/authored lore.
    from world.override import resimulate_with_overrides
    resimulate_with_overrides(target, 991, 'balanced', {}, name_continuity=True,
        reuse_checkpoint=False, local=False, log_callback=lambda *_: None)
    assert signature(rebuilt_dir) == expected
    # Open the rebuilt copy fresh from the Library. Reloading here first opens
    # the original automatically and starts its Atlas and arms pictures.
    atlas_page.open_workspace('home', 'archive')
    page.locator(f'#archive-grid [data-world-id="{target}"].card-media-open').click()
    page.wait_for_function('id => state.activeWorldId === id && state.activeWorldData?.id === id', arg=target)
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    assert page.evaluate('state.activeWorldId') == target

    assert page.evaluate("state.activeWorldData.summary.names.cities.C1") == 'Silver Gate'
    from test_world_collection_flow import collection
    page, _ = collection(atlas_page)
    catalogue = page.request.get(atlas_page.server.url.rstrip('/')+'/api/collection').json()
    # A portable copy shares the original receipt and cannot take over its
    # archive controls. Exercise the original card while both worlds exist.
    receipt = next(card for card in catalogue['cards'] if card['world_id'] == world_id)
    card = page.locator('[data-collection-id="'+receipt['id']+'"]')
    card.locator('[data-collection-action="archive"]').click()
    confirm = page.get_by_role('dialog').filter(has=page.get_by_role('button', name='Back up and remove', exact=True))
    expect(confirm).to_be_visible(timeout=60_000)
    confirm.get_by_role('button', name='Back up and remove', exact=True).click()
    expect(page.locator('#collection-status')).to_contain_text('World moved to the Trash', timeout=60_000)
    assert not directory.exists() and rebuilt_dir.exists()
    card.locator('[data-collection-action="restore"]').click()
    page.wait_for_function('id => state.activeWorldId === id && state.activeWorldData?.id === id', arg=world_id)
    atlas_page.wait_for_map_ready()
    assert signature(directory) == expected
    assert all((directory/name).read_bytes() == data for name, data in kept.items())
    show_tasks(page)
    page.locator('#btn-map-views').click()
    page.locator('[data-view-action="open"]').click()
    expect(page.locator('#saved-map-views')).to_be_hidden(timeout=45000)
    assert page.evaluate('state.mapLettering.text') is False
    assert page.evaluate('state.mapLettering.iconSize') == 1.4
    # A fresh regeneration after restore keeps the held rivers and canon.
    resimulate_with_overrides(world_id, 991, 'balanced', {}, name_continuity=True,
        reuse_checkpoint=False, local=False, log_callback=lambda *_: None)
    for kept_world in (directory, rebuilt_dir):
        assert signature(kept_world) == expected
        assert all((kept_world/name).read_bytes() == data for name, data in kept.items())
    assert page.request.get(atlas_page.server.url.rstrip('/')+'/api/collection').json()['damaged'] == []
    rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Saved world')


def _built_ringworld(label: str):
    """One small ringworld (air field) cached per viewport for the UI journey."""
    import dataclasses
    from world import flat_world
    from world.config import CONFIG
    from world.manager import rebuild_index, worlds_dir
    from world.manifest import ensure_manifest, record_revision

    world_id = f'e2e-ring-kt1-{label}'
    directory = Path(worlds_dir()) / world_id
    if not (directory / 'world_data.npz').is_file():
        cfg = dataclasses.replace(
            CONFIG,
            seed=4242,
            world_shape='flat',
            flat_edge='ring',
            flat_outline='rectangle',
            flat_width_km=12000.0,
            flat_height_km=3000.0,
            ring_air_holder='field',
            width=180,
            height=90,
            out_dir=str(directory),
        )
        flat_world.build(cfg)
        ensure_manifest(str(directory), world_id=world_id, seed=4242, name='Sahra-Akhet',
                        preset='balanced', project_status='completed')
        record_revision(str(directory), kind='generation', label='Initial generation',
                        resolved_config=dataclasses.asdict(cfg))
        rebuild_index()
    return world_id, directory


def test_ringworld_keep_terrain_and_world_in_ui(atlas_page):
    """KT-1 journey: World overview -> Rebuild settings -> Keep terrain only & Keep world features on a ringworld."""
    page = atlas_page.page
    page.add_init_script("window.addEventListener('atlas:ready', () => { window.__kt1Ready = true; });")
    world_id, directory = _built_ringworld(atlas_page.viewport['name'])
    with np.load(directory / 'world_data.npz', allow_pickle=False) as saved:
        heights, coast = saved['elevation'].copy(), saved['land'].copy()

    atlas_page.reload()
    page.wait_for_function('window.__kt1Ready === true')
    page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open').click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()

    panel = rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Original recipe')
    # Verify Rebuild settings panel fits cleanly without horizontal overflow at desktop and 960x640
    assert panel.evaluate('el => el.scrollWidth <= el.clientWidth + 1')

    # Keep terrain only
    page.locator('#btn-keep-current-terrain').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    completed(page)
    with np.load(directory / 'world_data.npz', allow_pickle=False) as saved:
        np.testing.assert_array_equal(saved['elevation'], heights)
        np.testing.assert_array_equal(saved['land'], coast)
    rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Saved terrain')

    # Keep world features
    lore_before = (directory / 'world_lore.json').read_bytes()
    page.locator('#btn-keep-current-world').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    completed(page)
    assert (directory / 'world_lore.json').read_bytes() == lore_before
    with np.load(directory / 'world_data.npz', allow_pickle=False) as saved:
        np.testing.assert_array_equal(saved['elevation'], heights)
        np.testing.assert_array_equal(saved['land'], coast)
    rebuild_settings(atlas_page)
    expect(page.locator('#world-rebuild-mode')).to_have_text('Saved world')
