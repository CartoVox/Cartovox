"""Opt-in capacity proof: real export, browser upload, import and regeneration."""
from tests.e2e.map_shell import open_world_export_formats
import hashlib
import json
import os
from pathlib import Path
import threading

import numpy as np
import psutil
import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.capacity, pytest.mark.viewports('desktop')]


def test_large_edited_rebuild_download_upload_and_generation(atlas_page, tmp_path, request):
    from dataclasses import replace
    from generate import build_world
    from world.config import CONFIG
    from world.manifest import ensure_manifest, record_revision
    # A real build needs an empty folder; the small hand-authored fixture has
    # derived projections that intentionally do not describe this simulation.
    root = atlas_page.server.world_dir.parent / 'world-large-rebuild'
    build_world(replace(CONFIG, seed=991, width=180, height=90, out_dir=str(root),
        moisture_iterations=20, current_iterations=40, erosion_passes=1,
        n_cradles=4, n_secondary=6, n_towns=24, generate_city_maps=False),
        atlas_enabled=False, prepare_deferred_atlas=False)
    ensure_manifest(str(root), world_id=root.name, seed=991, name='Large edited world', project_status='completed')
    record_revision(str(root), kind='generation', label='Large edited fixture')
    # A valid saved map with opaque trailing bytes exercises byte capacity
    # without allocating a hundred-megapixel canvas just to make a big file.
    authored = root / '99_authored-map.png'
    from PIL import Image
    Image.new('RGB', (16, 16), '#345678').save(authored)
    block = os.urandom(1024**2)
    digest = hashlib.sha256()
    digest.update(authored.read_bytes())
    with authored.open('ab') as stream:
        for _ in range(257):
            stream.write(block); digest.update(block)
    from world.lore_override import save_lore_overrides, reapply_to_world
    save_lore_overrides(str(root), {'settlements':{'C1':{
        'history':'Keep this edited history through the large rebuild.'}}})
    reapply_to_world(str(root), strict=True)
    note = root / 'lore_overrides.json'
    expected_note = note.read_bytes()
    with np.load(root / 'world_data.npz') as data:
        ground = {name:data[name].copy() for name in ('elevation', 'land', 'plate_id')}
    page = atlas_page.page
    from world.manager import rebuild_index
    rebuild_index()
    atlas_page.reload()
    page.locator(f'#archive-grid .card-media-open[data-world-id="{root.name}"]').click()
    page.locator('#tab-studio.active').wait_for(state='visible')
    atlas_page.wait_for_map_ready()
    stop = threading.Event()
    process = psutil.Process()
    measured = {'baseline_rss_bytes':0, 'peak_rss_bytes':0}

    def measure():
        total = 0
        for child in [process, *process.children(recursive=True)]:
            try: total += child.memory_info().rss
            except psutil.Error: pass
        if not measured['baseline_rss_bytes']: measured['baseline_rss_bytes'] = total
        measured['peak_rss_bytes'] = max(measured['peak_rss_bytes'], total)

    def sample():
        while not stop.wait(.05): measure()

    measure()
    sampler = threading.Thread(target=sample, daemon=True); sampler.start()
    try:
        open_world_export_formats(page)
        with page.expect_download(timeout=180_000) as download:
            page.locator('#btn-dl-rebuild-map').click()
        package = tmp_path / 'large-rebuild.npz'
        download.value.save_as(package)
        assert package.stat().st_size > 256 * 1024**2
        page.locator('.workspace-btn[data-workspace="home"]').click()
        page.locator('.home-start-actions [data-open-import]').click()
        # Readiness belongs to the import route, not a timer or mocked response.
        upload = page.locator('#terrain-heightfield-file')
        with page.expect_response('**/api/import-workshop/inspect', timeout=240_000) as inspected:
            upload.set_input_files(str(package), timeout=240_000)
        assert inspected.value.ok, inspected.value.status
        # DevTools may evict response bodies after a huge upload. Inspect the
        # application's received result, without copying its payload again.
        page.wait_for_function('state.terrainImportUpload?.preserved_world === true', timeout=240_000)
        page.locator('#create-step-details').click()
        expect(page.locator('[data-import-preserve-world]')).not_to_be_checked()
        page.locator('[data-import-preserve-world]').check()
        page.locator('#create-step-review').click()
        page.locator('[data-confirm-import]').click()
        page.locator('[data-import-continue]').click()
        # Use the production generation runner, including its large request
        # serializer, instead of copying the payload into the Python driver.
        page.locator('.create-make-option:has(#create-make-full)').click()
        with page.expect_response('**/api/generate', timeout=240_000) as started:
            page.locator('#btn-generate-full').click()
            naming = page.locator('#text-input-modal')
            expect(naming).to_be_visible()
            naming.locator('#text-input-value').fill('Restored large world')
            naming.get_by_role('button', name='Build world', exact=True).click()
        assert started.value.ok, started.value.status
        identifier = page.wait_for_function('''source => state.activeJobId
          || (state.activeWorldId !== source && state.activeWorldId)''',
          arg=root.name, timeout=60_000).json_value()
        job = page.wait_for_function('''id => {
          const view=window.largeRebuildStatus||(window.largeRebuildStatus={pending:false,job:null});
          if (!view.pending) {
            view.pending=true;
            fetch('/api/generate/status?world_id='+encodeURIComponent(id)).then(r=>r.json())
              .then(job=>{view.job=job;}).finally(()=>{view.pending=false;});
          }
          return ['completed','failed','cancelled'].includes(view.job?.status) && view.job;
        }''', arg=identifier, polling=500, timeout=300_000).json_value()
        assert job['status'] == 'completed', job
        target = root.parent / (job.get('world_id') or identifier)
        with (target / authored.name).open('rb') as stream:
            assert hashlib.file_digest(stream, 'sha256').digest() == digest.digest()
        assert json.loads((target / note.name).read_bytes()) == json.loads(expected_note)
        with np.load(target / 'world_data.npz') as data:
            for name, values in ground.items(): np.testing.assert_array_equal(data[name], values)
        # Conservative combined resident-set bound, including Chromium's
        # shared pages. The receipt retains raw values for machine comparison.
        # Growth measured on an M5 Pro: 5.90 GiB (6.34 GB) on 2026-10-21 and
        # 5.24 GiB on 2026-10-22. 7 GiB leaves ~1.1 GiB over the larger run
        # for allocator and sampling variance. The grid cannot fill that (a
        # float64 field on 180x90 is 127 KiB); the payload can: the bundle is
        # 257 MiB, 343 MiB as base64, so a transport that holds three or more
        # extra copies at the peak fails here, as the old 8 GiB bound did not.
        limit = int(os.environ.get('CARTOVOX_LARGE_REBUILD_RSS_MB', '7168')) * 1024**2
        measured['rss_growth_limit_bytes'] = limit
        assert measured['peak_rss_bytes'] - measured['baseline_rss_bytes'] < limit, measured
    finally:
        stop.set(); sampler.join(timeout=5); measure()
        evidence = Path(os.environ.get('ATLAS_E2E_ARTIFACTS', str(tmp_path))) / 'large-rebuild-memory.json'
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(json.dumps({'test':request.node.nodeid, **measured}, indent=2)+'\n')
