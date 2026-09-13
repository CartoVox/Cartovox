"""Scene task discovery, disclosure and saved artwork on real isolated canvases."""
import shutil
import pytest
pytestmark = pytest.mark.e2e


def test_scene_tasks_help_and_search(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.locator('#scene-name').fill('Workspace usability check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#scene-canvas-settings').evaluate('el => el.open')
    for key in ['scene-draw','scene-look','scene-connections','scene-export']:
        assert not page.locator('#'+key).evaluate('el => el.open')
    assert page.locator('#btn-render-preview').is_visible()
    assert page.locator('#btn-map-document-save').is_visible()
    page.screenshot(path=str(tmp_path / 'scene-workspace-initial.png'), full_page=True)
    help_summary = page.locator('summary[aria-label="Help: Grid columns across canvas"]')
    help_summary.focus(); page.keyboard.press('Enter')
    assert page.locator('#render-scene-columns-help').is_visible()
    assert page.locator('#render-scene-columns').get_attribute('aria-describedby') == 'render-scene-columns-help'
    page.get_by_role('button', name='Draw & arrange', exact=True).click()
    assert page.locator('#scene-authoring-workspace').is_visible()
    assert page.locator('#render-object-canvas').is_visible()
    assert page.locator('#scene-contextual-inspector').is_visible()
    assert page.locator('#scene-inspector-title').inner_text() == 'Objects'
    assert page.locator('[data-scene-mode="select"]').get_attribute('aria-pressed') == 'true'
    page.get_by_role('button', name='Stamp: Place the chosen stamp, shape or imported artwork', exact=True).click()
    assert page.locator('#render-object-mode').input_value() == 'place'
    assert page.locator('#scene-inspector-title').inner_text() == 'Tool'
    assert page.locator('#render-object-kind').is_visible()
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    assert '1 selected' in page.locator('#scene-inspector-summary').inner_text()
    page.get_by_role('button', name='Brush: Paint a freehand stroke', exact=True).click()
    assert 'Drag to paint' in page.locator('#scene-tool-help').inner_text()
    page.get_by_role('tab', name='Objects', exact=True).click()
    assert page.locator('#render-object-list').is_visible()
    page.get_by_role('tab', name='Look', exact=True).click()
    page.get_by_role('tab', name='Look', exact=True).press('ArrowRight')
    assert page.locator('#scene-inspector-title').inner_text() == 'Layers'
    search = page.locator('#scene-tool-search')
    search.fill('shadow')
    assert page.locator('#scene-search-results button').count() > 0
    page.locator('#scene-search-results button').filter(has_text='Shadow opacity').focus()
    page.keyboard.press('Enter')
    assert page.locator('#render-object-shadow').evaluate('el => el === document.activeElement')
    assert page.locator('#render-object-shadow').is_visible()
    assert page.locator('#scene-inspector-title').inner_text() == 'Look'
    assert page.locator('#render-object-canvas').is_visible()
    page.locator('#render-object-shadow').fill('0.4')
    page.locator('#btn-object-apply').click()
    page.locator('#btn-map-document-save').click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    search.fill('no-such-scene-tool')
    assert 'No matching tool' in page.locator('#scene-search-status').inner_text()
    search.press('Escape')
    assert search.input_value() == ''
    assert page.locator('#scene-search-results button').count() == 0
    search.fill('hotspot')
    page.locator('#scene-search-results button').filter(has_text='Add or edit a hotspot').click()
    assert page.locator('#hotspot-label').is_visible()
    assert page.locator('#scene-connections').evaluate('el => el.open')
    page.locator('#btn-render-preview').click()
    page.locator('#render-preview-img').wait_for(state='visible')
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth > 0")
    page.get_by_role('button', name='Back to scene tools', exact=True).click()
    assert search.evaluate('el => el === document.activeElement')
    search.fill('latitude')
    assert 'No matching tool' in page.locator('#scene-search-status').inner_text()
    search.fill('')
    page.get_by_role('button', name='Export', exact=True).click()
    assert page.locator('#scene-backup').is_visible()
    assert page.locator('#btn-render-bundle').is_visible()
    assert page.locator('#btn-render-preview').is_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), page.evaluate("[...document.querySelectorAll('main *')].filter(el=>el.getBoundingClientRect().right>innerWidth+1 && el.getBoundingClientRect().width).map(el=>[el.tagName,el.id,el.className,Math.round(el.getBoundingClientRect().right)]).slice(-25)")
    page.screenshot(path=str(tmp_path / 'scene-workspace.png'), full_page=True)
    page.locator('#scene-back').click()
    page.get_by_role('button', name='Open Workspace usability check', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#render-object-list option').count() == 1
    assert float(page.locator('#render-object-shadow').input_value()) == .4


def test_one_scene_history_spans_canvas_text_and_artwork(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.locator('#scene-name').fill('Unified history check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    undo = page.locator('#btn-object-undo')
    redo = page.locator('#btn-object-redo')
    assert undo.is_disabled() and redo.is_disabled()

    page.get_by_role('button', name='Draw & arrange', exact=True).click()
    page.get_by_role('button', name='Stamp: Place the chosen stamp, shape or imported artwork', exact=True).click()
    page.locator('#render-object-kind').select_option('rectangle')
    page.locator('#btn-object-add').click()
    assert page.locator('#render-object-list option').count() == 1
    assert 'add artwork' in undo.inner_text().lower()

    original_paper = page.locator('#render-scene-background').input_value()
    page.locator('#render-scene-background').fill('#a8b8c8')
    page.locator('#btn-scene-apply').click()
    assert 'change scene canvas' in undo.inner_text().lower()

    page.get_by_role('button', name='Text', exact=True).click()
    page.locator('#btn-render-add-caption').click()
    assert page.locator('.render-caption-row').count() == 1
    assert 'add caption' in undo.inner_text().lower()

    undo.click()
    assert page.locator('.render-caption-row').count() == 0
    assert 'Undid add caption.' in page.locator('#render-command-history-status').inner_text()
    undo.click()
    assert page.locator('#render-scene-background').input_value() == original_paper
    assert 'change scene canvas' in redo.inner_text().lower()
    redo.click()
    assert page.locator('#render-scene-background').input_value() == '#a8b8c8'

    # Canvas shortcuts join the same timeline; a new edit after undo clears Redo.
    page.locator('#render-object-canvas').focus()
    page.keyboard.press('Control+z')
    assert page.locator('#render-scene-background').input_value() == original_paper
    page.locator('#btn-render-add-caption').click()
    assert redo.is_disabled()
    undo.click()
    undo.click()
    assert page.locator('#render-object-list option').count() == 0
    assert undo.is_disabled()
