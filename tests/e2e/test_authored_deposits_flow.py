"""A metal-rich brief and Sculpt's mineral requests reach saved, visible sites."""
import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from test_sculpt_protection_flow import raise_sculptor
from test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def test_metal_rich_mountains_brief_applies_and_survives_reload(atlas_page):
    page = open_create(atlas_page)
    page.locator('#brief-thesis').fill('A world with metal-rich mountains.')
    abundance = page.evaluate('state.settingsValues.resource_abundance')
    cue = page.locator('[data-thesis-apply="settings.resource_mountain_bias"]')
    cue.wait_for()
    cue.click()
    page.wait_for_function('state.settingsValues.resource_mountain_bias === 1')
    assert page.evaluate('state.settingsValues.resource_abundance') == abundance
    recipe = page.evaluate('collectWorldRecipe()')
    assert recipe['overrides']['resource_mountain_bias'] == 1
    atlas_page.reload()
    page = open_create(atlas_page)
    expect(page.locator('#brief-thesis')).to_have_value('A world with metal-rich mountains.')
    assert page.evaluate('collectWorldRecipe().overrides.resource_mountain_bias') == 1


def _built_world(viewport):
    from generate import build_world
    from world.config import CONFIG
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision, read_json
    from world.paths import worlds_root

    world_id = 'world_mineral_journey_' + viewport
    directory = Path(worlds_root()) / world_id
    cfg = dataclasses.replace(CONFIG, seed=991, width=180, height=90,
        out_dir=str(directory), moisture_iterations=40, current_iterations=60,
        erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=24,
        resource_mountain_bias=1)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    lore = read_json(str(directory / 'world_lore.json'), {})
    ensure_manifest(str(directory), world_id=world_id, seed=991,
                    name=lore.get('world_name') or 'Mineral Journey', project_status='completed')
    record_revision(str(directory), kind='generate', label='Mineral journey',
                    resolved_config=read_json(str(directory / 'world_config.json'), {}))
    rebuild_index()
    with np.load(directory / 'world_data.npz') as fields:
        # An actual built land cell, away from coasts and extreme relief.
        choices = np.argwhere(fields['land'] & (fields['elevation'] > 400) & (fields['elevation'] < 1800))
        r, c = choices[len(choices) // 2]
        point = {'lat': round(float(90 - (r + .5) * 180 / 90), 6),
                 'lon': round(float(-180 + (c + .5) * 360 / 180), 6)}
    return world_id, directory, point


def test_sculpt_minerals_rebuild_reload_inspect_and_export(atlas_page):
    from studio_routes.world_exports import _features_document

    page = atlas_page.page
    world_id, directory, where = _built_world(atlas_page.viewport['name'])
    atlas_page.reload()
    card = page.locator(f'#archive-grid [data-world-id="{world_id}"].card-media-open')
    card.wait_for()
    card.click()
    page.locator('#tab-studio.active').wait_for()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    # The real region dialogs stage a durable operation and explain its effect.
    page.evaluate("""point => {window.mapEditor.promptDescribedRegion({
      shape:'circle',lat:point.lat,lon:point.lon,radius_km:100});} """, where)
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-textarea').fill('rich amethyst, tin and silver deposits')
    page.locator('#text-input-submit').click()
    page.wait_for_function("document.getElementById('text-input-title').textContent === 'Name this region'")
    expect(page.locator('#text-input-description')).to_contain_text('author-placed amethyst deposit')
    page.locator('#text-input-value').fill('Crown workings')
    page.locator('#text-input-submit').click()
    page.locator('#text-input-modal').wait_for(state='hidden')
    assert page.evaluate('window.mapEditor.pendingEdits.region_briefs.length') == 1
    page.locator('#btn-apply-resimulate').click()
    page.locator('#text-input-modal:not(.hidden)').wait_for()
    page.locator('#text-input-submit').click()
    page.locator('#generation-modal:not(.hidden)').wait_for()
    page.wait_for_function('!state.isGenerating', timeout=300_000)
    assert page.locator('#generation-modal').get_attribute('data-interaction-state') == 'completed'
    page.locator('#btn-view-generated-world').click()
    page.wait_for_function('window.mapEditor.pendingEdits.region_briefs.length === 0')

    base = f'{atlas_page.server.url}/api/worlds/{world_id}'
    result = page.request.get(base + '/deposits').json()
    authored = [row for row in result['deposits'] if row.get('origin') == 'authored']
    assert {row['mineral'] for row in authored} == {'amethyst', 'tin', 'silver'}
    assert all(row['lat'] == where['lat'] and row['lon'] == where['lon'] for row in authored)
    menu = page.locator('#map-view-menu')
    if not menu.evaluate('el=>el.open'):
        menu.locator(':scope > summary').click()
    page.locator('#btn-deposits').click()
    page.locator('#deposits-search').fill('Crown workings amethyst')
    page.locator('#deposits-results .deposits-result').first.click()
    expect(page.locator('#deposit-card')).to_contain_text('Author placed')
    expect(page.locator('#deposit-card')).to_contain_text('Crown workings')
    # The cell inspector and vector exports see the same durable authored sites.
    page.evaluate('p=>inspectMapCell(p.lat,p.lon)', where)
    expect(page.locator('#cell-inspector [data-cell-deposit]').filter(has_text='Crown workings').first).to_be_visible()
    exported = [f for f in _features_document(str(directory))['features']
                if f['properties'].get('origin') == 'authored']
    assert len(exported) == 3
    atlas_page.reload()
    reopened = page.request.get(base + '/deposits').json()
    assert [row for row in reopened['deposits'] if row.get('origin') == 'authored'] == authored
    saved = json.loads((directory / 'overrides.json').read_text())
    assert len(saved['region_briefs']) == 1
