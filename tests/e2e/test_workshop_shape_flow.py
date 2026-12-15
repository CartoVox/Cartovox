"""Workshop cards enter the same Shape dialog as generated globes."""
from dataclasses import replace
import json

import numpy as np
import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step, show_flat_world_card

pytestmark = pytest.mark.e2e


@pytest.fixture
def workshop_grid(monkeypatch):
    from world import generation_quality
    full = generation_quality.enforce_studio_quality

    def diagnostic(cfg, *, tier):
        cfg, changes = full(cfg, tier=tier)
        return replace(cfg, width=180, height=90, moisture_iterations=12, current_iterations=24), changes

    monkeypatch.setattr(generation_quality, "enforce_studio_quality", diagnostic)


def paint(page, opener):
    modal = page.locator('#candidate-shape')
    with page.expect_response('**/api/preview/shape', timeout=90000) as opening:
        opener.click()
    assert opening.value.ok, opening.value.text()
    accept = modal.locator('#shape-accept')
    expect(accept).to_be_enabled(timeout=90000)
    assert modal.evaluate("e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight")
    modal.locator('#shape-back').click()
    expect(modal).to_be_hidden()
    opener.click()
    expect(accept).to_be_enabled(timeout=90000)
    modal.locator('#shape-tool').select_option('add')
    canvas = modal.locator('#shape-map')
    canvas.focus()
    with page.expect_response('**/api/preview/shape', timeout=90000) as change:
        canvas.press('Enter')
    assert change.value.ok, change.value.text()
    expect(accept).to_have_text('Use changes', timeout=90000)
    modal.locator('#shape-undo').click()
    expect(accept).to_have_text('Use original', timeout=90000)
    with page.expect_response("**/api/preview/shape", timeout=90000) as redo:
        modal.locator("#shape-redo").click()
    expect(accept).to_have_text('Use changes', timeout=90000)
    accept.click()
    expect(modal).to_be_hidden()
    return redo.value.json()['candidate_shape']


@pytest.mark.parametrize('kind', ['flat', 'torus', 'ringworld'])
def test_shape_sheet_build_and_reopen(atlas_page, atlas_server, workshop_grid, kind):
    page = atlas_page.page
    open_library_shape(page, kind)
    dialog = page.locator('#flat-world-dialog' if kind == 'flat' else f'#{kind}-dialog')
    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('611')
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    cards = dialog.locator('.ringworld-cards article')
    cards.nth(2).wait_for(timeout=120000)
    cards.first.get_by_role('button', name='Select', exact=True).click()
    record = paint(page, dialog.locator('.workshop-shape'))
    expect(dialog.locator('.ringworld-inspect')).to_contain_text('Edited')
    ring_step(dialog, 'build')
    with page.expect_response('**/api/flat-world/build') as started:
        dialog.locator('[type=submit]').click()
    assert started.value.ok, started.value.text()
    page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=180000)
    folder, = [p.parent for p in atlas_server.world_dir.parent.glob('*/workshop_shape.json')
               if record['digest'] in p.read_text()]
    assert json.loads((folder/'workshop_shape.json').read_text())['edits']['sheet'] == record
    with np.load(folder/'flat_world.npz') as data:
        land = data['land']
        assert land[land.shape[0]//2, land.shape[1]//2]
    page.locator('#btn-view-generated-world').click()
    show_flat_world_card(page)
    page.wait_for_function("() => state.activeWorldData && state.activeWorldData.record_part !== 'head'")
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{folder.name}"]').click()
    show_flat_world_card(page)
    page.locator('#tab-studio.active').wait_for(state='visible', timeout=90000)
    page.wait_for_function("() => state.activeWorldData && state.activeWorldData.record_part !== 'head'")


def test_shape_back_of_disc_keeps_original_host(atlas_page, atlas_server, workshop_grid, monkeypatch):
    from world import region_maps, job_costs
    monkeypatch.setitem(region_maps.DETAIL_LEVELS, 'standard', 200)
    monkeypatch.setattr(job_costs, 'machine_room', lambda: (24 << 30, 32 << 30))
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    page.get_by_role('button', name='A disc world').first.click()
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    page.locator('#disc-face-count').select_option('two')
    page.route('**/api/region-world/host', lambda route: route.continue_(
        post_data=json.dumps({**route.request.post_data_json, 'seed': 760038990})), times=1)
    page.locator('#btn-region-find').click()
    page.locator('#region-candidates .region-candidate').first.click(timeout=180000)
    from world.manifest import load_manifest
    from world.region_worlds import unchosen_host
    host, = [p for p in atlas_server.world_dir.parent.glob('*/world_data.npz')
             if unchosen_host(load_manifest(str(p.parent)))]
    original = host.read_bytes()
    record = paint(page, page.locator('[data-shape-face="back"]'))
    assert record['frame']['face'] == 'back'
    with page.expect_response('**/api/region-world/host') as copy:
        page.locator('#btn-region-build').click()
    assert copy.value.ok, copy.value.text()
    ready = "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true"
    page.wait_for_function(ready, timeout=240000)
    assert host.read_bytes() == original
    saved, = [p for p in atlas_server.world_dir.parent.glob('*/workshop_shape.json')
              if record['digest'] in p.read_text()]
    assert json.loads(saved.read_text())['edits'] == {'back': record}
    report = json.loads((saved.parent/'world_summary.json').read_text())['workshop_shape']
    assert report['protected_cells'] > 0 and report['lost_cells'] == 0
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{saved.parent.name}"]').click()
    page.wait_for_function(ready, timeout=90000)


@pytest.mark.viewports('desktop', reason='Serial two-floor build. Belt interactions run at every desktop size.')
def test_shape_one_system_band(atlas_page, atlas_server, workshop_grid):
    page = atlas_page.page
    open_library_shape(page, 'ringworld')
    dialog = page.locator('#ringworld-dialog')
    dialog.locator('[name=ring_arrangement]').select_option('system')
    dialog.locator('[name=system_ring_count]').select_option('2')
    dialog.locator('.ring-system-tab').first.click()
    ring_step(dialog, 'candidates')
    dialog.locator('[name=seed]').fill('611')
    dialog.get_by_role('button', name='Find candidates', exact=True).click()
    cards = dialog.locator('.ringworld-cards article')
    cards.nth(2).wait_for(timeout=120000)
    cards.first.get_by_role('button', name='Select', exact=True).click()
    record = paint(page, dialog.locator('.workshop-shape'))
    dialog.locator('.ring-system-tab').nth(1).click()
    dialog.locator('[name=seed]').fill('202')
    dialog.locator('.ring-system-tab').first.click()
    expect(dialog.locator('.ringworld-inspect')).to_contain_text('Edited')
    ring_step(dialog, 'build')
    with page.expect_response(lambda r: r.url.endswith('/api/flat-world/build')
                              and not r.request.post_data_json.get('estimate_only')) as started:
        dialog.get_by_role('button', name='Build ring system').click()
    assert started.value.ok, started.value.text()
    assert started.value.request.post_data_json['workshop_shapes'] == {record['frame']['band']: record}
    page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=240000)
    floor, = list(atlas_server.world_dir.parent.glob('*/rings/*/workshop_shape.json'))
    assert floor.parent.name == record['frame']['band']
    assert len(list(floor.parent.parent.glob('*/flat_world.npz'))) == 2
