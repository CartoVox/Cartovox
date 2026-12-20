"""Drawings are discoverable and recoverable independently of browser storage."""
import json

import pytest

from tests.e2e.test_v082_flow import open_create
from desktop.launcher import _AUTHOR_DOCUMENT_FLUSH
from tests.map_fixtures import framed_painted_map, _png

pytestmark = pytest.mark.e2e


def open_canvas(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    page.locator('#btn-draw-world').click()
    page.locator('#world-canvas').wait_for(state='visible')
    return page


def test_drawing_export_keeps_editable_copy_and_recovers_without_browser_cache(atlas_page, tmp_path):
    page = open_canvas(atlas_page)
    page.locator("#world-canvas-land-pan").click()
    page.locator("#world-canvas-tool-land").click()
    page.locator('#world-canvas-stage').click(position={'x': 110, 'y': 120})
    # An unfinished coast is progress too: leave it open while saving.
    page.locator('#world-canvas-tool-outline').click()
    stage = page.locator('#world-canvas-stage')
    stage.click(position={'x': 170, 'y': 100})
    stage.click(position={'x': 200, 'y': 130})
    page.evaluate('worldCanvasDomain.state.field[7] = 0.612345')
    expected = page.evaluate('JSON.parse(worldCanvasDomain.draftText(true))')
    assert len(expected['pending']['activeOutline']['points']) >= 2
    page.locator('#world-canvas-undo-point').click()
    assert page.locator('#world-canvas-finish-outline').is_disabled()
    stage.click(position={'x': 240, 'y': 160})
    expected = page.evaluate('JSON.parse(worldCanvasDomain.draftText(true))')
    page.locator('#wc-export summary').click()
    page.locator('#world-canvas-save-format').select_option('png')
    with page.expect_download() as pending:
        page.locator('#world-canvas-download').click()
    assert pending.value.suggested_filename == 'drawn-world.png'
    pending.value.save_as(tmp_path / 'drawn-world.png')
    assert (tmp_path / 'drawn-world.png').stat().st_size > 0
    assert page.evaluate('worldCanvasDomain.flushDraft()')
    page.locator('#world-canvas-close').click()
    atlas_page.open_workspace('home', 'archive')
    page.locator('[popovertarget="library-saved"]').click()
    page.locator('#library-actions [data-open-drawing-drafts]').click()
    page.locator('#drawing-drafts-list button').filter(has_text='Automatic copy').first.wait_for()
    page.locator('#drawing-drafts-list button').filter(has_text='Draft').first.wait_for()
    page.locator('#drawing-drafts-list button img').first.wait_for()
    page.screenshot(path=str(tmp_path / 'drawing-shelf.png'))
    page.locator('#drawing-drafts-close').click()
    # Simulate a new WebView origin/cache: disk recovery must not need either key.
    page.evaluate("localStorage.removeItem('cartovox.worldCanvasDraft'); localStorage.removeItem('cartovox.worldCanvasDraft.identity')")
    atlas_page.reload()
    page.locator('[popovertarget="library-saved"]').click()
    page.locator('#library-actions [data-open-drawing-drafts]').click()
    page.locator('#drawing-drafts-list button').filter(has_text='Automatic copy').first.click()
    page.locator('#world-canvas').wait_for(state='visible')
    actual = page.evaluate('JSON.parse(worldCanvasDomain.draftText(true))')
    assert actual == expected
    # Starting a second drawing does not overwrite either saved copy or draft.
    page.locator('#world-canvas-open').click()
    page.locator('#drawing-draft-new').click()
    page.locator('#drawing-drafts-modal').wait_for(state='hidden')
    assert page.evaluate('worldCanvasDomain.state.strokes') == 0
    page.locator('#world-canvas-stage').click(position={'x': 95, 'y': 95})
    assert page.evaluate('worldCanvasDomain.flushDraft()')
    page.locator('#world-canvas-open').click()
    page.wait_for_function("document.querySelectorAll('#drawing-drafts-list .tracing-draft-row').length >= 3")
    # Every drawing but the open one can be deleted from the shelf.
    rows = page.locator('#drawing-drafts-list .drawing-draft-item')
    assert page.locator('#drawing-drafts-list .drawing-draft-delete').count() == rows.count() - 1
    rows.filter(has_text='Automatic copy').first.locator('.drawing-draft-delete').click()
    page.locator('#text-input-submit').click()
    page.wait_for_function(
        "document.querySelector('#drawing-drafts-status').textContent.startsWith('Deleted ')")
    assert page.locator('#drawing-drafts-modal').is_visible()
    assert rows.filter(has_text='Automatic copy').count() == 0
    # Open draft backup is a real button: the keyboard reaches and presses it.
    page.locator('#drawing-draft-open').focus()
    with page.expect_file_chooser() as chooser:
        page.keyboard.press('Enter')
    assert chooser.value.element.get_attribute('id') == 'drawing-draft-file'


@pytest.mark.parametrize('kind', ['stl', 'obj'])
def test_mesh_download_and_triangle_failure_offer_png_recovery(atlas_page, tmp_path, kind):
    page = open_canvas(atlas_page)
    # A small terrain fixture keeps this download proof quick on every viewport.
    page.evaluate("""() => {
      const s = worldCanvasDomain.state;
      s.width = 64; s.height = 32; s.field = new Float32Array(64 * 32).fill(.62);
      s.surface = null; s.surfaceImage = null; s.shown = null; s.strokes = 1;
      worldCanvasDomain.setTool('land');
    }""")
    page.locator('#wc-export summary').click()
    page.locator('#world-canvas-save-format').select_option(kind)
    with page.expect_download() as pending:
        page.locator('#world-canvas-download').click()
    assert pending.value.suggested_filename == f'drawn-world.{kind}'
    target = tmp_path / f'drawn-world.{kind}'
    pending.value.save_as(target)
    assert target.stat().st_size > 84
    if kind == 'obj':
        text = target.read_text()
        assert '\nv ' in text and '\nf ' in text
    downloads = []
    page.on('download', lambda download: downloads.append(download))
    # Server-side limit behavior is covered by test_drawing_drafts. Here the
    # refusal exercises the user's error panel without making a giant mesh.
    page.route('**/api/world-canvas/export', lambda route: route.fulfill(
        content_type='application/json', body=json.dumps(dict(error='That mesh would exceed 2,200,000 triangles.'))))
    page.locator('#world-canvas-download').click()
    message = page.locator('#world-canvas-export-message')
    message.wait_for(state='visible')
    assert 'file was not saved' in message.inner_text()
    assert 'Heightmap PNG' in message.inner_text()
    assert downloads == []
    # The message can be dismissed and comes back with the next failure.
    page.locator('#world-canvas-export-close').click()
    message.wait_for(state='hidden')
    page.locator('#world-canvas-download').click()
    message.wait_for(state='visible')
    for selector in ('#world-canvas-save-png', '#world-canvas-download', '#world-canvas-apply'):
        box = page.locator(selector).bounding_box()
        assert box and box['y'] >= 0 and box['y'] + box['height'] <= atlas_page.viewport['height'], selector
    page.screenshot(path=str(tmp_path / 'mesh-save-recovery.png'))
    with page.expect_download() as recovery:
        page.locator('#world-canvas-save-png').click()
    assert recovery.value.suggested_filename == 'drawn-world.png'
    message.wait_for(state='hidden')
    assert page.evaluate('worldCanvasDomain.flushDraft()')


def test_close_check_keeps_failed_saves_and_unsubmitted_names_open(atlas_page):
    page = open_canvas(atlas_page)
    page.locator('#world-canvas-stage').click(position={'x': 110, 'y': 120})
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    page.route('**/api/drawing-drafts', lambda route: route.fulfill(
        content_type='application/json', body=json.dumps(dict(error='disk full'))))
    page.evaluate('worldCanvasDomain.state.field[7] = 0.612345; worldCanvasDomain.state.strokes += 1')
    expected = page.evaluate('worldCanvasDomain.state.field[7]')
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == ['A drawing in Draw']
    assert 'Draft not saved' in page.locator('#world-canvas-save-status').inner_text()
    page.locator('#world-canvas-close').click()
    page.locator('#world-canvas-retry').wait_for()
    page.locator('#world-canvas-stay').click()

    assert page.locator('#world-canvas').is_visible()
    assert page.evaluate('worldCanvasDomain.state.field[7]') == expected
    page.unroute('**/api/drawing-drafts')
    page.locator('#world-canvas-close').click()
    page.locator('#world-canvas').wait_for(state='hidden')
    page.locator('#btn-draw-world').click()
    page.locator('#world-canvas-stage').wait_for()

    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    page.evaluate('worldCanvasDomain.openLabelEditor({x: 20, y: 20})')
    page.locator('#world-canvas-label-text').fill('Unfinished town')
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == ['An unfinished name in Draw']
    assert page.locator('#world-canvas-label-text').input_value() == 'Unfinished town'
    page.locator('#world-canvas-label-save').click()
    assert page.evaluate(_AUTHOR_DOCUMENT_FLUSH) == []
    assert page.evaluate('worldCanvasDomain.state.labels[0].text') == 'Unfinished town'


def test_trace_image_is_separate_and_original_returns_after_restart(atlas_page, tmp_path):
    page = open_canvas(atlas_page)
    page.evaluate("""() => {
      const s = worldCanvasDomain.state;
      s.width = 64; s.height = 32; s.field = new Float32Array(2048).fill(.65);
      s.field[7] = .612345; s.strokes = 2; s.shown = null; s.surface = null;
      s.labels = [{x: 12, y: 8, text: 'Original city', kind: 'place'}];
      worldCanvasDomain.setTool('outline');
      s.activeOutline = {points: [[1, 2], [3, 4]]};
      worldCanvasDomain.fit();
    }""")
    expected = page.evaluate('worldCanvasDomain.draftText(true)')
    reference = {'name': 'different-map.png', 'mimeType': 'image/png',
                 'buffer': _png(framed_painted_map()[0])}
    page.locator('#world-canvas-trace-file').set_input_files(reference)
    page.wait_for_function('Boolean(worldCanvasDomain.state.trace && worldCanvasDomain.state.drawingBeforeTrace)')
    page.locator('#world-canvas-lock-reference').click()
    page.wait_for_function('document.querySelector("#world-canvas-trace-clear").disabled')
    page.locator('#world-canvas-show-reference').click()
    page.wait_for_function('worldCanvasDomain.state.traceHidden')
    page.locator('#world-canvas-lock-reference').click()
    page.locator('#world-canvas-show-reference').click()

    assert page.evaluate('worldCanvasDomain.flushBeforeClose()')
    assert page.evaluate('worldCanvasDomain.state.field.every(value => value < .5)')
    assert page.evaluate('worldCanvasDomain.state.labels.length') == 0
    assert page.evaluate('worldCanvasDomain.state.activeOutline') is None
    assert page.evaluate('worldCanvasDomain.state.drawingBeforeTrace') == expected
    page.wait_for_function("document.querySelector('#coast-detect-panel').getAttribute('aria-busy') === 'false'")
    page.screenshot(path=str(tmp_path / 'fresh-tracing-canvas.png'))
    # Progress made over this reference must be saved separately before return.
    page.evaluate('worldCanvasDomain.state.field[9] = .75; worldCanvasDomain.state.strokes = 1')
    assert page.evaluate('worldCanvasDomain.flushBeforeClose()')
    page.evaluate("localStorage.removeItem('cartovox.worldCanvasDraft'); localStorage.removeItem('cartovox.worldCanvasDraft.identity')")
    atlas_page.reload()
    page = open_canvas(atlas_page)
    assert page.evaluate('worldCanvasDomain.flushBeforeClose()')
    assert page.evaluate('Boolean(worldCanvasDomain.state.trace)')
    assert page.evaluate('worldCanvasDomain.state.drawingBeforeTrace') == expected
    page.locator('#world-canvas-rail-reference').click()
    page.locator('#world-canvas-trace-clear').click()
    page.locator('#text-input-submit').click()
    page.wait_for_function('worldCanvasDomain.state.trace === null && worldCanvasDomain.state.drawingBeforeTrace === null')
    assert page.evaluate('worldCanvasDomain.flushBeforeClose()')
    assert page.evaluate('worldCanvasDomain.draftText(true)') == expected
    page.screenshot(path=str(tmp_path / 'original-drawing-restored.png'))
    page.locator('#world-canvas-open').click()
    page.locator('#drawing-drafts-list button').filter(has_text='Traced drawing').first.wait_for()
    page.locator('#drawing-drafts-list button').filter(has_text='Drawing before tracing').first.wait_for()
