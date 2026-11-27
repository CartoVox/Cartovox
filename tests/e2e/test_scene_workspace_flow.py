"""Scene task discovery, disclosure and saved artwork on real isolated canvases."""
import shutil
import pytest
pytestmark = pytest.mark.e2e

# Read the canvas column's two load-bearing edges plus what a pointer actually
# lands on just inside the drawing's bottom edge and at the middle of the action
# bar. Measuring the edges catches the overlap itself; hit testing catches it the
# way a person meets it, as a click that silently reaches the wrong element.
CANVAS_COLUMN_GEOMETRY = """
() => {
  const drawing = document.querySelector('#render-object-viewport');
  const bar = document.querySelector('.scene-canvas-actions');
  const d = drawing.getBoundingClientRect(), b = bar.getBoundingClientRect();
  const at = (x, y) => document.elementFromPoint(Math.round(x), Math.round(y));
  const inDrawing = at(d.left + d.width / 2, d.bottom - 4);
  const onBar = at(b.left + b.width / 2, b.top + b.height / 2);
  return {
    gap: b.top - d.bottom,
    drawingHeight: d.height,
    drawingBottomVisible: d.bottom <= innerHeight,
    barTopVisible: b.top >= 0 && b.top <= innerHeight,
    hitsDrawing: !!inDrawing && !!inDrawing.closest('#render-object-viewport'),
    hitsBar: !!onBar && !!onBar.closest('.scene-canvas-actions'),
  };
}
"""


def assert_document_controls_stay_in_view(page):
    """A deep task must not move the drawing or its save/history bar offscreen."""
    seen = page.evaluate("""() => {
      const ids = ['btn-map-document-save', 'btn-object-undo', 'btn-object-redo',
                   'btn-render-preview', 'scene-tool-search', 'map-document-select'];
      const fits = element => {
        const r = element.getBoundingClientRect();
        return r.width > 0 && r.left >= 0 && r.right <= innerWidth + 1
          && r.top >= 0 && r.bottom <= innerHeight;
      };
      return {desktop: innerWidth >= 900, scrollY,
        controls: ids.every(id => fits(document.getElementById(id))),
        canvas: fits(document.getElementById('render-object-viewport')),
        status: fits(document.querySelector('.scene-document-status'))};
    }""")
    if seen['desktop']:
        assert seen == dict(desktop=True, scrollY=0, controls=True, canvas=True, status=True)


def test_scene_tasks_help_and_search(atlas_page, tmp_path):
    shutil.rmtree(atlas_page.server.data_root / "scenes", ignore_errors=True)
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    # The owned fixture page has already loaded Library. Reuse its origin
    # for preferences instead of starting a second archive read then aborting it.
    page.evaluate("""localStorage.setItem('cartovox.appPreferences.v1', JSON.stringify({
      version: 1,
      appearance: {theme: 'parchment-light', density: 'compact', textScale: 1.25,
                   motion: 'reduced', units: 'imperial', explanations: 'folded'}
    }))""")
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.get_by_text('No scenes yet. Create a canvas above.', exact=True).wait_for()
    page.locator('#scene-name').fill('Workspace usability check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('html').get_attribute('data-app-theme') == 'parchment-light'
    assert page.locator('html').get_attribute('data-ui-density') == 'compact'
    assert page.locator('html').get_attribute('data-text-scale') == '1.25'
    assert page.locator('#scene-canvas-settings').evaluate('el => el.open')
    for key in ['scene-draw','scene-look','scene-connections','scene-export']:
        assert not page.locator('#'+key).evaluate('el => el.open')
    assert page.locator('#scene-authoring-workspace').is_visible()
    canvas_box = page.locator('#render-object-viewport').bounding_box()
    assert canvas_box and canvas_box['height'] >= 260
    assert canvas_box['y'] < page.viewport_size['height']
    assert page.locator('#scene-connections').evaluate(
        "el => el.compareDocumentPosition(document.querySelector('#scene-authoring-workspace')) & Node.DOCUMENT_POSITION_PRECEDING")
    assert page.locator('#btn-render-preview').is_visible()
    assert page.locator('#btn-map-document-save').is_visible()
    assert_document_controls_stay_in_view(page)
    page.screenshot(path=str(tmp_path / 'scene-workspace-initial.png'), full_page=True)
    page.get_by_role('button', name='Canvas & grid', exact=True).click()
    # The one thing an author could not guess about the field is on hover,
    # and read with the control.
    columns_label = page.locator('#render-scene-columns').locator('xpath=ancestor::label[1]')
    assert columns_label.get_attribute('title') == 'Rows follow the canvas proportions.'
    assert page.locator('#render-scene-columns-help').inner_text() == 'Rows follow the canvas proportions.'
    assert page.locator('#render-scene-columns').get_attribute('aria-describedby') == 'render-scene-columns-help'
    page.get_by_role('button', name='Draw & arrange', exact=True).click()
    assert page.locator('#scene-authoring-workspace').is_visible()
    assert page.locator('#render-object-canvas').is_visible()
    assert page.locator('#scene-contextual-inspector').is_visible()
    view = page.get_by_role('group', name='Canvas view', exact=True)
    assert view.locator('button').evaluate_all('nodes => nodes.map(n => n.textContent)') == ['−', 'Fit width', '+']
    canvas = page.locator('#render-object-canvas')
    width = canvas.bounding_box()['width']
    saved = page.locator('#map-document-status').inner_text()
    view.get_by_role('button', name='Zoom in', exact=True).click()
    assert canvas.bounding_box()['width'] == pytest.approx(width * 2, abs=2)
    page.locator('#render-object-zoom').select_option('4')
    assert view.get_by_role('button', name='Zoom in', exact=True).is_disabled()
    view.get_by_role('button', name='Zoom out', exact=True).click()
    assert page.locator('#render-object-zoom').input_value() == '2'
    page.locator('#render-object-viewport').evaluate('el => {el.scrollLeft=150;el.scrollTop=100;}')
    view.get_by_role('button', name='Fit width', exact=True).click()
    assert canvas.bounding_box()['width'] == pytest.approx(width, abs=2)
    assert page.locator('#render-object-viewport').evaluate('el => [el.scrollLeft,el.scrollTop]') == [0, 0]
    # Below 100% there is only the whole sheet, offered when the sheet is
    # taller than its window (test_scene_editor_measures_flow.py).
    whole = page.locator('#render-object-zoom option[data-whole-sheet]').count()
    assert view.get_by_role('button', name='Zoom out', exact=True).is_disabled() == (not whole)
    assert page.locator('#map-document-status').inner_text() == saved
    if page.viewport_size['width'] >= 900:
        assert view.bounding_box()['y'] + view.bounding_box()['height'] <= page.viewport_size['height']
    page.screenshot(path=str(tmp_path / 'scene-view-controls.png'), full_page=True)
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
    page.evaluate("(() => { const b = document.getElementById('btn-map-document-save'); if (!b.disabled) { b.click(); return; } const s = document.getElementById('map-document-status')?.dataset.saveState; if (s !== 'saved') throw new Error('Save now is off but the document is ' + s); })()")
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
    assert_document_controls_stay_in_view(page)
    page.get_by_role('button', name='Saved maps', exact=True).click()
    assert page.locator('#btn-map-document-copy').is_visible()
    assert page.locator('#map-document-name').is_visible()
    assert_document_controls_stay_in_view(page)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), page.evaluate("[...document.querySelectorAll('main *')].filter(el=>el.getBoundingClientRect().right>innerWidth+1 && el.getBoundingClientRect().width).map(el=>[el.tagName,el.id,el.className,Math.round(el.getBoundingClientRect().right)]).slice(-25)")
    page.screenshot(path=str(tmp_path / 'scene-workspace.png'), full_page=True)
    page.locator('#scene-back').click()
    page.get_by_role('button', name='Open Workspace usability check', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    assert page.locator('#render-object-list option').count() == 1
    assert float(page.locator('#render-object-shadow').input_value()) == .4


def test_canvas_action_bar_never_covers_the_drawing(atlas_page):
    """The action bar keeps a lane of its own below the drawing, at any window height.

    The bar used to be sticky, so on a column taller than the window it floated up
    over the end of the drawing. A pointerdown in that band reached the bar instead
    of the canvas: transform handles under it did nothing, and because no drag ever
    began there was no status text and no console error to notice. Asserting the
    edges rather than exercising one handle is deliberate — the previous coverage
    only caught this while a handle happened to land in the band.
    """
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.locator('#scene-name').fill('Canvas lane check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    page.get_by_role('button', name='Draw & arrange', exact=True).click()
    bar = page.locator('.scene-canvas-actions')

    # Short windows are the other way in: they grow the column past the window
    # without anyone adding a control to it.
    for height in [1000, 820, 700, 600]:
        page.set_viewport_size({'width': atlas_page.viewport['width'], 'height': height})
        bar.scroll_into_view_if_needed()
        seen = page.evaluate(CANVAS_COLUMN_GEOMETRY)
        where = f"{atlas_page.viewport['name']} at {height}px: {seen}"
        assert seen['gap'] >= 0, where
        assert seen['drawingBottomVisible'] and seen['barTopVisible'], where
        assert seen['hitsDrawing'], where
        assert seen['hitsBar'], where
        # Shrinking the drawing away would satisfy every edge above while making
        # the canvas useless, so hold it to a height a person can draw in.
        assert seen['drawingHeight'] >= 260, where
    page.set_viewport_size({'width': atlas_page.viewport['width'], 'height': atlas_page.viewport['height']})
    page.get_by_role('button', name='Stamp: Place the chosen stamp, shape or imported artwork', exact=True).click()
    page.locator('#render-object-kind').select_option('rectangle')
    bar.get_by_role('button', name='Add at centre', exact=True).click()
    assert '1 selected' in page.locator('#scene-inspector-summary').inner_text()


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
    assert 'add artwork' in undo.get_attribute('aria-label').lower()

    original_paper = page.locator('#render-scene-background').input_value()
    page.locator('#render-scene-background').fill('#a8b8c8')
    page.locator('#btn-scene-apply').click()
    assert 'change scene canvas' in undo.get_attribute('aria-label').lower()

    page.get_by_role('button', name='Text', exact=True).click()
    page.locator('#btn-render-add-caption').click()
    assert page.locator('.render-caption-row').count() == 1
    assert 'add caption' in undo.get_attribute('aria-label').lower()

    undo.click()
    assert page.locator('.render-caption-row').count() == 0
    assert 'Undid add caption.' in page.locator('#render-command-history-status').inner_text()
    undo.click()
    assert page.locator('#render-scene-background').input_value() == original_paper
    assert 'change scene canvas' in redo.get_attribute('aria-label').lower()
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


def test_returning_to_tools_while_preview_loads_keeps_the_canvas_active(atlas_page):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    page.goto(atlas_page.server.url.rstrip('/') + '/scene-studio.html')
    page.locator('#scene-name').fill('Late preview check')
    page.get_by_role('button', name='Create scene', exact=True).click()
    page.wait_for_function("document.querySelector('#map-document-status').textContent.startsWith('Saved with')")
    held = []
    # The scene's own composition is drawn live from its layers (4efbdc147).
    page.route('**/render-studio/preview-layers', lambda route: held.append(route))
    with page.expect_request('**/render-studio/preview-layers'):
        page.locator('#btn-render-preview').click()
    assert len(held) == 1
    assert page.locator('#render-object-viewport').evaluate('el => el.inert')
    page.get_by_role('button', name='Back to scene tools', exact=True).click()
    held[0].continue_()
    page.wait_for_function("document.querySelector('#render-preview-img').naturalWidth > 0")
    assert page.locator('.scene-preview-surface').is_hidden()
    assert not page.locator('#render-object-viewport').evaluate('el => el.inert')
    page.locator('[data-scene-mode="place"]').click()
    page.locator('#btn-object-add').click()
    assert page.locator('#render-object-list option').count() == 1
    page.unroute('**/render-studio/preview-layers')
    page.locator('#btn-render-preview').click()
    page.locator('.scene-preview-surface').wait_for(state='visible')
    page.get_by_role('button', name='Back to scene tools', exact=True).press('Escape')
    assert page.locator('.scene-preview-surface').is_hidden()
