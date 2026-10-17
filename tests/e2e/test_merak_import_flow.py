"""Real UI import, review, generation and saved source for a synthetic Merak document."""
import json

import pytest
from playwright.sync_api import expect

from conftest import opened_world_id
from tests.merak_fixtures import map_bytes

pytestmark = pytest.mark.e2e


def test_merak_review_build_and_saved_source_keep_named_geometry(atlas_page):
    page=atlas_page.page
    atlas_page.open_workspace('create','explorer')
    if page.get_by_role('button',name='Generate a new world').is_visible():
        page.get_by_role('button',name='Generate a new world').click()
        page.get_by_role('button',name='Writing and world building').click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    raw=map_bytes()
    with page.expect_response('**/api/import-workshop/inspect',timeout=60000) as pending:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name':'fixture.warmap','mimeType':'application/json','buffer':raw})
    review=pending.value.json()
    assert pending.value.ok and review['merak']['projection']=='equirect'
    assert review['geojson_geometry']['carried']['cities']==1
    page.locator('[data-confirm-import]').wait_for(timeout=30000)
    report=page.locator('#import-workshop')
    expect(report).to_contain_text('Merak')
    # What the author wants from the map is one of its details.
    atlas_page.open_create_step('details')
    field=page.locator('[data-import-outcome-field]')
    field.locator('.import-outcome-choice',has_text='Keep my land and heights as they are').click()
    page.wait_for_function("state.terrainImportUpload.interpretation.outcome === 'as_supplied'")
    atlas_page.open_create_step('review')
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    # Use a real Sketch world, through the ordinary generation action.
    page.evaluate("""() => {
      const tier=document.querySelector('input[name="header-tier"][value="sketch"]');
      tier.checked=true;tier.dispatchEvent(new Event('change',{bubbles:true}));
      const atlas=document.getElementById('header-atlas');atlas.checked=false;
      atlas.dispatchEvent(new Event('change',{bubbles:true}));
    }""")
    with page.expect_response('**/api/generate',timeout=60000) as started:
        page.evaluate("void triggerFullGeneration(4243,'balanced')")
        page.get_by_role('button', name='Build world', exact=True).click()
    assert started.value.ok
    started_id=started.value.json()['world_id']
    page.wait_for_function("id => state.activeWorldId === window.AtlasWorldFolder.current(id) && !state.isGenerating",
                           arg=started_id,timeout=240000)
    world_id=opened_world_id(page,started_id)
    root=atlas_page.server.world_dir.parent/world_id
    recipe=json.loads((root/'terrain_import_recipe.json').read_text())
    assert recipe['merak']['world_name']=='Merak fixture coast'
    drawn=recipe['drawn_canvas']
    assert drawn['source']=='merak' and drawn['cities'][0]['name']=='Fixture Harbour'
    assert drawn['roads'] and drawn['rivers'] and drawn['realms']
    summary=json.loads((root/'world_summary.json').read_text())
    assert 'Fixture Harbour' in json.dumps(summary)
    assert (root/'source_map_original.warmap').read_bytes()==raw
    assert 'Left out of the Merak map' in (root/'import_report.md').read_text()
