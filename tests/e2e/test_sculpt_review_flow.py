"""Review the actual saved world before submitting a sculpt rebuild."""
import json
import re
from pathlib import Path

import pytest
from world.manifest import load_manifest
from test_sculpt_protection_flow import open_sculpt, place
from test_sculpt_straight_polygon_flow import _at, _click, _frame

pytestmark=pytest.mark.e2e


def authored_bytes(world):
    return {name:(world/name).read_bytes() if (world/name).exists() else None
            for name in ('world_data.npz','world.json','overrides.json','terrain_preservation.npz')}


def wait_review(page):
    """The whole review: its lead, its facts and its technical details."""
    page.locator('#text-input-modal:not(.hidden)').wait_for(state='visible')
    assert page.locator('#text-input-eyebrow').inner_text()=='Rebuild review'
    technical=page.locator('#text-input-modal .rebuild-review-technical')
    # Folded until asked for: the author reads the lead and the facts.
    assert technical.get_attribute('open') is None
    technical.locator(':scope > summary').click()
    return page.locator('#text-input-modal .text-input-body').inner_text()


def test_measured_review_cancel_leaves_the_world_and_draft(atlas_page,tmp_path):
    page=open_sculpt(atlas_page)
    page.get_by_label('Sculpt tool', exact=True).select_option('preserve'); place(page)
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain'); place(page)
    launches=[]
    page.on('request',lambda req: launches.append(req.url) if req.url.endswith('/resimulate') else None)
    before=authored_bytes(atlas_page.server.world_dir)
    page.locator('#btn-apply-resimulate').click()
    text=wait_review(page)
    lead=page.locator('#text-input-description').inner_text()
    facts=page.locator('#text-input-modal .rebuild-review-facts').inner_text()
    # The lead says what happens and roughly how long, once; the ids, cells
    # and bounds are technical details, never the main text.
    said=lead.split('\n\n')[-1]
    assert said.startswith(('Rebuilds the area around your edit: ', 'Rebuilds the whole world')), lead
    assert re.search(r'About \d+(\.\d+)?[–\s]', said), lead
    for technical in ('local_', 'cells', '°', 'Dependency edge', 'provisional'):
        assert technical not in lead+facts, (technical, lead, facts)
    # Only the kinds of change this batch has.
    assert page.locator('#text-input-modal .rebuild-review-facts dd').first.inner_text()=='2 added'
    assert 'AREA CHANGED' in facts.upper() and 'HEIGHT CHANGE' in facts.upper()
    review=page.locator('#text-input-modal .text-input-body')
    assert review.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    assert '2 added' in text
    assert 'Measured sculpt change:' in text
    assert 'Saved elevation preserved:' in text
    assert 'Selective rebuild boundary:' in text
    assert 'Dependency edge: Climate' in text
    assert 'Boundary evidence local_' in text
    with page.expect_download() as saved:
        page.locator('#text-input-modal .rebuild-review-technical').get_by_role(
            'button',name='Download boundary evidence',exact=True).click()
    assert saved.value.suggested_filename.startswith('local_')
    assert 'full world rebuild' in text
    assert 'after a successful rebuild' in text
    artifact = Path('out/test-artifacts/sculpt-review')
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f'rebuild-review-{atlas_page.viewport["name"]}.png'))
    page.locator('#text-input-modal .modal-foot').get_by_role('button',name='Cancel',exact=True).click()
    boundary=page.locator('#editor-edit-plan .local-regeneration-review')
    boundary.locator(':scope > summary').click()
    # The reasons are the local rebuild's own decision, not a design list.
    reasons=boundary.get_by_text('Why this edit rebuilds the whole world',exact=False)
    if reasons.count():
        reasons.click()
        assert boundary.locator('li strong').count()>0
    detail=boundary.inner_text()
    assert 'What still blocks a safe local solve' not in detail
    assert 'Protection currently covers elevation only' not in detail
    assert 'choose Keep' in detail
    assert 'Affected systems' in detail
    assert 'Protected elevation overlaps' in detail
    with page.expect_download() as saved:
        boundary.get_by_role('button',name='Download boundary evidence',exact=True).click()
    file=tmp_path/saved.value.suggested_filename;saved.value.save_as(file)
    evidence=json.loads(file.read_text())
    assert evidence['review_id'].startswith('local_')
    assert evidence['provenance']['active_revision']==load_manifest(
        str(atlas_page.server.world_dir))['active_revision']
    assert evidence['requested_footprint']['cells']>0
    assert boundary.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    artifact = Path('out/test-artifacts/sculpt-review')
    artifact.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(artifact / f'local-boundary-{atlas_page.viewport["name"]}.png'))
    assert page.evaluate('window.mapEditor.pendingEdits.elevation_nudges.length')==2
    assert not page.locator('#btn-apply-resimulate').is_disabled()
    assert launches==[]
    assert authored_bytes(atlas_page.server.world_dir)==before


def test_described_cave_has_one_truthful_preview_plan_and_review(atlas_page):
    page = open_sculpt(atlas_page)
    page.evaluate("""
      window.mapEditor.recordOperation('region_briefs', {
        id:'edit_region_cave_review', shape:'circle', lat:8.79, lon:-5.49,
        radius_km:250, text:'cave system', name:'Lantern Caves'
      })
    """)
    # The described region's terrain words are applied by the live engine
    # in the browser, so its measured change is there before any review.
    page.wait_for_function(
        "window.mapEditor.live?.ready && window.mapEditor.live.summary()?.affected_cells > 0")
    preview = page.locator('#sculpt-preview-summary').inner_text()
    assert 'changed' in preview
    page.locator('#sculpt-open-edits').click()
    plan = page.locator('#editor-edit-plan')
    plan.get_by_text('1 × Described region', exact=False).wait_for()
    plan_text = plan.inner_text()
    assert 'The whole world' in plan_text
    assert 'nothing is re-simulated' not in plan_text

    page.locator('#btn-apply-resimulate').click()
    review_text = wait_review(page)
    assert 'Measured sculpt change:' in review_text
    assert 'Re-simulating runs the whole cascade' in review_text
    assert 'Apply runs the full world rebuild.' in review_text
    assert 'nothing is re-simulated' not in review_text
    page.locator('#text-input-modal .modal-foot').get_by_role(
        'button', name='Cancel', exact=True).click()


def test_applied_removal_reviews_released_area_without_fake_delta(atlas_page):
    p=dict(id='edit_preserved_test',mode='protect',protection_scope='terrain',lat=0,lon=0,radius_km=800)
    (atlas_page.server.world_dir/'overrides.json').write_text(json.dumps({'elevation_nudges':[p]}))
    page=open_sculpt(atlas_page)
    page.locator('#sculpt-open-edits').click()
    page.locator('#applied-edits-panel > summary').click()
    page.locator('[data-applied-action="remove"]').click()
    page.locator('#btn-apply-resimulate').click()
    text=wait_review(page)
    assert '1 removed' in text and '0 added' not in text
    assert 'RELEASED GROUND' in page.locator('#text-input-modal .rebuild-review-facts').inner_text().upper()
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


def test_a_polygon_region_is_drawn_corner_by_corner_and_kept_exactly(atlas_page):
    page = open_sculpt(atlas_page)
    page.get_by_label('Sculpt tool', exact=True).select_option('region')
    # Describe a region opens the Region place, where the shape control now
    # lives. Close it before the clicks: the drawer sits on the map.
    page.locator('#regions-panel:not(.hidden)').wait_for()
    assert page.locator('#regions-panel #editor-region-shape').count() == 1
    page.locator('#editor-region-shape').select_option('polygon')
    assert 'click the first again' in page.locator('#editor-region-hint').inner_text()
    page.locator('#btn-close-regions').click()
    page.locator('#regions-panel').wait_for(state='hidden')
    # Draw inside the fitted plate. At wide sizes the dock floats over
    # the left part of that plate, while on phones it sits below it.
    page.locator('#active-map-img').scroll_into_view_if_needed()
    frame = _frame(page)
    dock = page.locator('#editor-toolbar').bounding_box()
    # The Region panel takes the Sculptor's slot, so the dock may already
    # be closed and the whole plate is free to draw on.
    if dock and dock['y'] < frame['top'] + frame['height'] and dock['y'] + dock['height'] > frame['top']:
        uncovered_left = max(frame['left'], dock['x'] + dock['width'])
        frame['width'] -= uncovered_left - frame['left']
        frame['left'] = uncovered_left
    first = _at(frame, .25, .28)
    # Keep each corner outside the first point's 12-pixel closing radius.
    for corner in (first, _at(frame, .67, .28), _at(frame, .69, .63), _at(frame, .54, .70)):
        _click(page, corner)
    assert page.evaluate('window.mapEditor.gesture.points.length') == 4
    # Backspace takes back a corner; the outline follows the pointer meanwhile.
    page.keyboard.press('Backspace')
    assert page.evaluate('window.mapEditor.gesture.points.length') == 3
    _click(page, _at(frame, .31, .72))
    page.locator('.sculpt-region.is-prospective .sculpt-region-outline').first.wait_for()
    # Clicking the first corner again closes the shape and asks what is there.
    _click(page, first)
    page.locator('#text-input-modal:not(.hidden)').wait_for(state='visible')
    assert 'A shape with 4 corners' in page.locator('#text-input-description').inner_text()
    page.locator('#text-input-textarea').fill('keep this ground as it is')
    page.locator('#text-input-submit').click()
    page.wait_for_function(
        "document.getElementById('text-input-title').textContent === 'Name this region'")
    page.locator('#text-input-submit').click()
    page.wait_for_function("window.mapEditor.pendingEdits.region_briefs?.length === 1")
    brief = page.evaluate('window.mapEditor.pendingEdits.region_briefs[0]')
    assert brief['shape'] == 'polygon' and len(brief['points']) == 4
    derived = page.evaluate(
        "[...window.mapEditor.regionTerrain.values()].flat()")
    assert len(derived) == 1 and derived[0]['mode'] == 'protect'
    assert derived[0]['polygon'] == brief['points']
    page.locator('.sculpt-region:not(.is-prospective) .sculpt-region-outline').first.wait_for()
    artifact = Path('out/test-artifacts/sculpt-review')
    artifact.mkdir(parents=True, exist_ok=True)
    page.locator('#map-container').screenshot(
        path=str(artifact / f'polygon-region-{atlas_page.viewport["name"]}.png'))


def test_a_world_another_generator_made_is_said_before_the_rebuild(atlas_page):
    # The fixture world carries no build stamp, like every world saved before
    # worlds were stamped: a full rebuild re-simulates it on different ground.
    from world.build_stamp import STAMP_FIELD, current_stamp
    page = open_sculpt(atlas_page)
    statement = page.locator('#sculpt-preview-statement').inner_text()
    assert statement.startswith('Drawn on the saved map')
    assert 'Made with an earlier CartoVox build' in statement
    page.get_by_label('Sculpt tool', exact=True).select_option('mountain'); place(page)
    page.locator('#sculpt-open-edits').click()
    notice = page.locator('#editor-edit-plan .edit-plan-generator')
    notice.wait_for()
    assert 'Made with an earlier CartoVox build.' in notice.inner_text()

    page.locator('#btn-apply-resimulate').click()
    text = wait_review(page)
    assert text.startswith('Made with an earlier CartoVox build. Rebuilding with ')
    assert 'terrain, water or climate may change' in text
    assert page.locator('#text-input-title').inner_text() == (
        'Re-simulate this world with the current generator?')
    page.locator('#text-input-modal .modal-foot').get_by_role(
        'button', name='Cancel', exact=True).click()
    offer = page.locator('#editor-edit-plan').get_by_role(
        'button', name='Build a comparison draft first', exact=True)
    assert offer.is_visible()

    # Stamped by this build, the same batch says nothing about builds.
    config = atlas_page.server.world_dir / 'world_config.json'
    original = config.read_bytes()
    try:
        saved = json.loads(original)
        config.write_text(json.dumps({**saved, STAMP_FIELD: current_stamp()}),
                          encoding='utf-8')
        page.locator('#btn-apply-resimulate').click()
        text = wait_review(page)
        assert 'Made with' not in text
        assert page.locator('#text-input-title').inner_text() == (
            'Review and re-simulate this world?')
        page.locator('#text-input-modal .modal-foot').get_by_role(
            'button', name='Cancel', exact=True).click()
    finally:
        config.write_bytes(original)


@pytest.mark.viewports("desktop", "laptop", "minimum", reason="The restart stage and duration must fit the review.")
def test_saved_stages_and_estimates_in_the_review(atlas_page, tmp_path):
    """Exercise signed checkpoints in the studio. The drawn fixture has none."""
    from dataclasses import replace
    from e2e.prebuilt import build_world
    from test_stage_checkpoint import _late_edit, PIN_B
    from test_sculpt_protection_flow import raise_sculptor
    from world.config import CONFIG
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, record_revision
    from world.paths import worlds_root

    world_id = 'world_review_points'
    world = Path(worlds_root()) / world_id
    # A new isolated installation has its own signing key. A prebuilt copy
    # from the last layout is correctly refused. Check this build's receipt.
    logs = []
    build_world(replace(CONFIG, seed=7, width=180, height=90, out_dir=str(world),
                        moisture_iterations=20, current_iterations=40, erosion_passes=1,
                        n_cradles=4, n_secondary=6, n_towns=40),
                atlas_enabled=False, log_callback=logs.append)
    assert any("kept the simulated world" in line for line in logs), logs[-10:]
    ensure_manifest(str(world), world_id=world_id, name='River Isles', seed=7, project_status='completed')
    record_revision(str(world), kind='generate', label='Review',
                    resolved_config=json.loads((world / 'world_config.json').read_text()))
    # A normal finished build has its collection receipt. Otherwise the
    # first draft legitimately adds the card ID to the project manifest.
    from world import world_collection
    world_collection.ensure(str(world))
    rebuild_index()
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role('button', name='Open River Isles', exact=True).click()
    atlas_page.wait_for_map_ready()
    raise_sculptor(page)
    before = authored_bytes(world)
    modal = page.locator('#text-input-modal')
    cases = [
        ('draw', 'feature_removals', _late_edit(world, 'draw'), 'hydrology', 'from rivers', 'den Flüssen'),
        ('move', 'feature_removals', _late_edit(world, 'move'), 'settlement', 'from settlements', 'den Siedlungen'),
        ('story', 'custom_pois', PIN_B['custom_pois'][0], 'names', 'Starts at the names', 'Beginnt bei den Namen'),
    ]
    for language, theme in [('en', 'dark'), ('de', 'light')]:
        atlas_page.set_theme(theme)
        page.evaluate('language => atlasAppSettings.set({appearance:{language}})', language)
        page.wait_for_function('lang => document.documentElement.lang === lang', arg=language)
        for kind, bucket, op, stage, english, german in cases:
            page.evaluate('args => window.mapEditor.recordOperation(...args)',
                          [bucket, dict(op, id='edit_review_' + kind)])
            with page.expect_response(lambda r: r.url.endswith('/sculpt-review'), timeout=60000) as response:
                page.locator('#btn-apply-resimulate').click()
            assert response.value.ok
            plan = response.value.json()['plan']
            if kind == 'story':
                assert plan['applied_via'] == 'resume'
                band = plan['estimate']['band']
            else:
                assert plan['restart']['stage'] == stage
                band = plan['restart']['band']
            low, high = band['range_seconds']
            assert 0 < low <= high < 900
            modal.wait_for(state='visible')
            lead = modal.locator('#text-input-description')
            text = lead.inner_text()
            assert (english if language == 'en' else german) in text, text
            assert ('About ' if language == 'en' else 'Etwa ') in text and str(low) in text, text
            assert ".." not in text, text
            assert lead.evaluate('el => el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1')
            assert modal.locator('.text-input-body').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
            modal.locator('#text-input-submit').click(trial=True)
            page.screenshot(path=str(tmp_path / f'{language}-{kind}.png'))
            page.keyboard.press('Escape')
            modal.wait_for(state='hidden')
            page.locator('#btn-undo-edit').click()
    assert authored_bytes(world) == before
