"""Named RD New and explicit CT16 imports retain ordinary review and confirmation controls."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark=pytest.mark.e2e
FIXTURES=Path(__file__).resolve().parents[1]/'fixtures/delta-v9/oblique-named'


@pytest.mark.parametrize('filename',['oblique-named.geojson','oblique-named.zip','oblique-named.tif','oblique-ct16.tif'])
def test_named_oblique_review_and_confirm(atlas_page,viewport,filename):
    page=atlas_page.page
    atlas_page.open_workspace('create','explorer')
    page.get_by_role('button',name='Generate a new world').click()
    page.get_by_role('button',name='Writing and world building').click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    with page.expect_response('**/api/import-workshop/inspect',timeout=60_000) as inspected:
        page.locator('#terrain-heightfield-file').set_input_files(FIXTURES/filename)
    report=inspected.value.json()
    assert inspected.value.status==200
    assert report['source']['crs']['kind']=='oblique-stereographic'
    assert report['source']['crs']['reprojected'] is True
    assert 'Datum shift applied: Amersfoort' in report['source']['crs']['note']
    confirm=page.locator('[data-confirm-import]')
    expect(confirm).to_be_visible(timeout=30_000)
    panel=page.locator('#import-workshop')
    page.wait_for_function("() => state.terrainImportUpload?.interpretation && document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    report_panel=panel.locator('[data-import-report]')
    report_panel.locator('summary').click()
    note=report_panel.get_by_text('Datum shift applied',exact=False).first
    expect(note).to_be_visible()
    expect(note).to_contain_text('Amersfoort')
    note.scroll_into_view_if_needed()
    evidence_root=os.environ.get('ATLAS_OBLIQUE_NAMED_EVIDENCE')
    if evidence_root:
        directory=Path(evidence_root);directory.mkdir(parents=True,exist_ok=True)
        captured=dict(filename=filename,viewport=viewport,source=report['source'],report=report['report'],
                      review_text=panel.inner_text())
        page.screenshot(path=str(directory/f'{filename}-{viewport["name"]}.png'))
    confirm.click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    expect(page.locator('#create-stage-build')).to_be_visible()
    assert page.evaluate('state.terrainImportUpload.interpretation.confirmed') is True
    if evidence_root:
        captured.update(confirmed=True, build_stage_visible=True)
        (directory/f'{filename}-{viewport["name"]}.json').write_text(json.dumps(captured,indent=2)+'\n')
