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


@pytest.mark.parametrize('kind', ['flat'])
def test_shape_sheet_build_and_reopen(atlas_page, atlas_server, workshop_grid, kind):
    page = atlas_page.page
    open_library_shape(page, kind)
    dialog = page.locator('#flat-world-dialog')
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
        dialog.get_by_role('button', name='Build the flat world').click()
    assert started.value.ok, started.value.text()
    page.locator('#generation-modal.is-revealed #btn-view-generated-world').wait_for(timeout=180000)
    folder, = [p.parent for p in atlas_server.world_dir.parent.glob('*/workshop_shape.json')
               if record['digest'] in p.read_text()]
    assert json.loads((folder/'workshop_shape.json').read_text())['edits']['sheet'] == record
    with np.load(folder/'flat_world.npz') as data:
        land = data['land']
        assert land[land.shape[0]//2, land.shape[1]//2]
    page.wait_for_load_state("networkidle")
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{folder.name}"]').click()
    show_flat_world_card(page)
    page.locator('#tab-studio.active').wait_for(state='visible', timeout=90000)
    page.wait_for_load_state("networkidle")
