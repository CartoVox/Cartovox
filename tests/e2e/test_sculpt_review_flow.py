"""Review the actual saved world before submitting a sculpt rebuild."""
import json
import pytest
from test_sculpt_protection_flow import open_sculpt, place

pytestmark=pytest.mark.e2e


def authored_bytes(world):
    return {name:(world/name).read_bytes() if (world/name).exists() else None
            for name in ('world_data.npz','world.json','overrides.json','terrain_preservation.npz')}


def wait_review(page):
    page.locator('#text-input-modal:not(.hidden)').wait_for(state='visible')
    assert page.locator('#text-input-eyebrow').inner_text()=='Rebuild review'
    return page.locator('#text-input-description').inner_text()


def test_measured_review_cancel_leaves_the_world_and_draft(atlas_page):
    page=open_sculpt(atlas_page)
    page.locator('[data-tool="preserve"]').click(); place(page)
    page.locator('[data-tool="mountain"]').click(); place(page)
    launches=[]
    page.on('request',lambda req: launches.append(req.url) if req.url.endswith('/resimulate') else None)
    before=authored_bytes(atlas_page.server.world_dir)
    page.locator('#btn-apply-resimulate').click()
    text=wait_review(page)
    assert '2 added, 0 changed, 0 removed' in text
    assert 'Measured sculpt change:' in text
    assert 'Saved elevation preserved:' in text
    assert 'full world rebuild' in text
    assert 'after a successful rebuild' in text
    page.screenshot(path=f'/private/tmp/atlas-rebuild-review-{atlas_page.viewport["name"]}.png')
    page.locator('#text-input-modal .modal-foot').get_by_role('button',name='Cancel',exact=True).click()
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')==2
    assert not page.locator('#btn-apply-resimulate').is_disabled()
    assert launches==[]
    assert authored_bytes(atlas_page.server.world_dir)==before


def test_applied_removal_reviews_released_area_without_fake_delta(atlas_page):
    p=dict(id='edit_preserved_test',mode='protect',protection_scope='terrain',lat=0,lon=0,radius_km=800)
    (atlas_page.server.world_dir/'overrides.json').write_text(json.dumps({'elevation_nudges':[p]}))
    page=open_sculpt(atlas_page)
    page.locator('#applied-edits-panel > summary').click()
    page.locator('[data-applied-action="remove"]').click()
    page.locator('#btn-apply-resimulate').click()
    text=wait_review(page)
    assert '0 added, 0 changed, 1 removed' in text
    assert 'Released by this batch:' in text
    assert 'not measured in this review' in text
    assert 'Measured sculpt change:' not in text
    page.locator('#text-input-modal .modal-foot').get_by_role('button',name='Cancel',exact=True).click()


@pytest.mark.parametrize('when',['during','after'])
def test_changed_draft_never_launches_reviewed_batch(atlas_page,when):
    page=open_sculpt(atlas_page); place(page)
    launches=[]
    page.on('request',lambda req: launches.append(req.url) if req.url.endswith('/resimulate') else None)
    change="window.mapEditor.recordOperation('custom_pois',{name:'Concurrent draft',lat:1,lon:2})"
    if when=='during':
        def respond(route):
            response=route.fetch()
            page.evaluate(change)
            route.fulfill(response=response)
        page.route('**/sculpt-review',respond)
    page.locator('#btn-apply-resimulate').click()
    if when=='after':
        wait_review(page)
        page.evaluate(change)
        page.locator('#text-input-submit').click()
    page.wait_for_function('!window.mapEditor._reviewInFlight')
    assert page.locator('#text-input-modal').is_hidden()
    assert launches==[]
    assert page.evaluate('window.mapEditor.pendingEdits.custom_pois.length')==1
    assert not page.locator('#btn-apply-resimulate').is_disabled()


def test_confirm_submits_exactly_the_reviewed_revision_and_overrides(atlas_page):
    page=open_sculpt(atlas_page); place(page)
    captured=[]
    def acknowledge(route):
        captured.append(route.request.post_data_json)
        route.fulfill(status=200,content_type='application/json',body='{"status":"started"}')
    page.route('**/resimulate',acknowledge)
    # Keep this a submission-contract test; actual simulation and recovery
    # are covered by the separate solver tests and disposable rebuild checks.
    page.evaluate("window.AtlasEditorBridge={...window.AtlasEditorBridge,pollGenerationLogs:()=>{}}")
    expected=page.evaluate('window.mapEditor.rebuildSubmission()')
    page.locator('#btn-apply-resimulate').click(); wait_review(page)
    page.locator('#text-input-submit').click()
    page.wait_for_function('window.AtlasEditorBridge.state.isGenerating')
    assert len(captured)==1
    assert captured[0]['overrides']==expected['overrides']
    assert captured[0]['active_revision']==expected['active_revision']
    assert captured[0]['override_strategy']==expected['override_strategy']
