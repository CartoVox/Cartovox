"""Reopen an actual baseline built world, review epoch14 and explicitly rebuild."""
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import numpy as np
import pytest

from world.build_stamp import GENERATOR_EPOCH

pytestmark = pytest.mark.e2e


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


BASELINE = '42ed53af'

#: Run inside the baseline's own source tree: build the world, put a walled
#: city on rainy land and rebuild it with that brief, all as 42ed53af did.
_LEGACY_BUILD = """
import json, sys
from dataclasses import replace
import numpy as np
from generate import build_world
from world.config import CONFIG
from world.override import resimulate_with_overrides
from world.sphere import Grid
job = json.loads(sys.argv[1])
cfg = replace(CONFIG, **job['config'])
build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
with np.load(cfg.out_dir + '/world_data.npz') as fields:
    candidates = np.argwhere(fields['land'] & (fields['precip_annual'] > 500.))
    row, col = candidates[len(candidates) // 2]
grid = Grid(cfg.width, cfg.height, cfg.radius_km)
built = dict(job['built'], lat=float(grid.lat_deg[row]), lon=float(grid.lon_deg[col]))
logs = []
resimulate_with_overrides(job['world_id'], cfg.seed, 'balanced', {'region_briefs': [built]},
                          output_dir=cfg.out_dir, register=False, log_callback=logs.append)
print(json.dumps(dict(built=built, logs=logs)))
"""


def _legacy_world(tmp_path, world_id, config, built):
    """A world built and rebuilt by the baseline's whole pipeline.

    The baseline's own tree, not its hydrology module inside today's
    pipeline: each change to the pipeline since (0d8b51f0's settle-later
    run, 65403262's delta forms) broke that mixture, and an artifact of
    neither version proves nothing about worlds the old one saved.
    """
    tree = tmp_path / f'baseline-{BASELINE}'
    tree.mkdir()
    archive = subprocess.check_output(['git', 'archive', BASELINE, '--', 'world', ':(glob)*.py'],
                                      cwd=Path(__file__).resolve().parents[2])
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(tree, filter='data')
    env = dict(os.environ, PYTHONPATH=str(tree))
    job = dict(world_id=world_id, config=config, built=built)
    done = subprocess.run([sys.executable, '-c', _LEGACY_BUILD, json.dumps(job)], cwd=tree, env=env,
                          capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stderr[-4000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.viewports('desktop', reason='One actual full rebuild; responsive update UI is covered by existing journeys.')
def test_existing_built_region_reopens_unchanged_and_explicit_update_accounts_rain(atlas_page, tmp_path):
    from world.config import CONFIG
    from world.manifest import ensure_manifest, record_revision, update_manifest
    from world.manager import rebuild_index
    from world.paths import worlds_root
    from world.sphere import Grid
    from world.region_briefs import sealed_mask
    from test_version_update_flow import _open, _wait_for_world_open

    # ATLAS_SEALED_RUNOFF_EVIDENCE names a folder to keep the evidence in.
    evidence = Path(os.environ.get('ATLAS_SEALED_RUNOFF_EVIDENCE') or tmp_path / 'sealed-ready')
    evidence.mkdir(parents=True, exist_ok=True)
    world_id, name = 'world_sealed_rain_journey', 'Stonehaven drain journey'
    world = Path(worlds_root()) / world_id
    cfg = replace(CONFIG, seed=60613, width=180, height=90, moisture_iterations=20,
                  current_iterations=40, erosion_passes=0, n_cradles=4,
                  n_secondary=6, n_towns=40, out_dir=str(world))
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    # The disposable saved legacy artifact is built by the exact old source,
    # not a new-model save with its marker simply removed. The city stands on
    # existing real land with rain, rather than at a guessed coordinate.
    legacy = _legacy_world(tmp_path, world_id, dict(
        seed=cfg.seed, width=cfg.width, height=cfg.height, moisture_iterations=20,
        current_iterations=40, erosion_passes=0, n_cradles=4, n_secondary=6, n_towns=40,
        out_dir=str(world)), dict(id='edit_stonehaven_existing', shape='circle',
                                  radius_km=1200, text='a walled stone city', name='Stonehaven'))
    built = legacy['built']
    (evidence / 'legacy-generation.log').write_text('\n'.join(legacy['logs']) + '\n')
    ensure_manifest(str(world), world_id=world_id, seed=cfg.seed, project_status='completed')
    update_manifest(str(world), {'name': name, 'project_status': 'completed'})
    config = json.loads((world / 'world_config.json').read_text())
    config['made_with']['generator_epoch'] = 13
    (world / 'world_config.json').write_text(json.dumps(config))
    record_revision(str(world), kind='generate', label='Saved legacy built region', resolved_config=config)
    rebuild_index()
    before = _sha(world / 'world_data.npz')
    with np.load(world / 'world_data.npz') as legacy:
        assert 'sealed_runoff_schema' not in legacy.files
        mask = sealed_mask(grid, [built]) & legacy['land']
        assert mask.any() and not legacy['hydrology_runoff_source'][mask].any()
        legacy_q = legacy['discharge_mean_m3s'].copy()
    dashboard = _open(atlas_page, name)
    assert _sha(world / 'world_data.npz') == before, 'opening must not rewrite old resolved hydrology'
    update = dashboard.locator('#world-version-update')
    update.get_by_role('button', name='Update to this version', exact=True).click()
    page = atlas_page.page
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    # The time it takes leads; the changes are the block under it (48550be0).
    # It lists the newest eight changes (15527dd62); this world's rain change
    # is older than those, so it is in the plan and counted in the rest.
    from world.build_stamp import changes_since
    owed = [row['text'] for row in changes_since(config)]
    assert any(row.startswith('Built ground drains its rain and melt; hollows mostly under it stay dry.')
               for row in owed), owed
    notes = page.locator('#version-update-notes')
    # What changed in the engine is folded under what it means for the world.
    notes.locator('summary').click()
    text = notes.inner_text()
    assert 'Built ground drains its rain and melt' in text or 'more changes (see Settings' in text, text
    page.screenshot(path=str(evidence / 'legacy-rebuild-disclosure.png'), full_page=True)
    page.locator('#text-input-modal .modal-foot').get_by_role(
        'button', name='Keep a copy and rebuild', exact=True).click()
    # Await the completion outcome, including a build that finishes before polling.
    page.wait_for_function("""() => typeof state !== 'undefined' && !state.isGenerating
        && document.getElementById('generation-step-text')?.textContent.startsWith('Updated to ')
        """, timeout=600_000)
    assert page.locator('#generation-step-text').inner_text().startswith('Updated to ')
    view = page.locator('#btn-view-generated-world')
    if view.is_visible():
        view.click()
    _wait_for_world_open(page)
    config_after = json.loads((world / 'world_config.json').read_text())
    assert config_after['made_with']['generator_epoch'] == GENERATOR_EPOCH
    with np.load(world / 'world_data.npz') as current:
        assert int(current['sealed_runoff_schema']) == 1
        mask = current['sealed_runoff_mask']
        assert mask.any() and current['hydrology_runoff_source'][mask].all()
        assert not current['is_river'][mask].any() and not current['lake'][mask].any()
        assert not current['groundwater_recharge_mm_yr'][mask].any()
        # Drains carry the liquid less the urban loss (world/built_ground.py).
        np.testing.assert_allclose(current['runoff_annual_mm'][mask] + current['sealed_urban_loss_mm_yr'][mask],
                                   current['surface_liquid_annual_mm'][mask]
                                   + current['sealed_glacier_melt_mm_yr'][mask], rtol=5e-7)
        changed_q = int(np.count_nonzero(current['discharge_mean_m3s'] != legacy_q))
        assert changed_q > 0
    graph = json.loads((world / 'hydrology_graph.json').read_text())
    assert graph['lake_routing']['sealed_runoff']['model_version'] == 1
    kept = [p for p in Path(worlds_root()).iterdir() if (p / 'world.json').is_file()
            and json.loads((p / 'world.json').read_text()).get('kept_version')]
    assert any(_sha(p / 'world_data.npz') == before for p in kept)
    assert any(row.get('name') == 'Stonehaven' for row in json.loads((world / 'overrides.json').read_text())['region_briefs'])
    dashboard = atlas_page.open_world_panel()
    dashboard.locator('#world-version-update').filter(has_text='Updated from').wait_for()
    page.screenshot(path=str(evidence / 'updated-built-world.png'), full_page=True)
    (evidence / 'journey.json').write_text(json.dumps(dict(
        baseline=BASELINE, legacy_npz_sha256=before, updated_npz_sha256=_sha(world / 'world_data.npz'),
        seed=cfg.seed, width=cfg.width, height=cfg.height, built_region=built, changed_discharge_cells=changed_q,
        sealed_account=graph['lake_routing']['sealed_runoff'], budget=graph['lake_routing']['budget_m3yr'],
        review_text=text, legacy_bytes_preserved_on_open=True, previous_version_bytes_preserved=True), indent=2) + '\n')
