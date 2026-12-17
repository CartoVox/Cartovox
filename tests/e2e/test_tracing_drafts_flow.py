"""Real browser recovery of unfinished traces and portable reference images."""
import io
import json
import re
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tests.e2e.test_v082_flow import open_create
from tests.map_fixtures import framed_painted_map, _png

pytestmark = pytest.mark.e2e


def snapshot(page):
    return page.evaluate('JSON.parse(JSON.stringify(importViewerDomain.draft()))')


def trace(draft):
    """A draft without the reference to its picture: an upload on this
    device (IM-1), or the picture itself inside a portable file."""
    return {key: value for key, value in draft.items()
            if key not in ('source_upload_id', 'source_data_url', 'source_url')}


def close_viewer(page):
    page.wait_for_function("document.querySelector('#import-coast-panel').getAttribute('aria-busy') === 'false'", timeout=60000)
    page.locator('#import-viewer-close').click()
    page.locator('#import-viewer').wait_for(state='hidden')


def test_trace_survives_close_reload_and_portable_file(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('#terrain-heightfield-file').set_input_files({
        'name': 'long-project.png', 'mimeType': 'image/png',
        'buffer': (Path(os.environ['ATLAS_IMPORT_REFERENCE_FILE']).read_bytes()
                   if os.environ.get('ATLAS_IMPORT_REFERENCE_FILE') else _png(framed_painted_map()[0]))})
    page.locator('[data-import-trace]').click()
    page.locator('#import-viewer-auto-trace').click()
    # The finish button also offers the detected coastline before anything
    # is traced; wait for the outlines Auto trace made, not for that.
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')")
    # Leave a partly drawn water outline, zoom, and pan without closing it.
    page.locator('#import-viewer-tool-water').click()
    stage = page.locator('#import-viewer-stage')
    stage.click(position={'x': 80, 'y': 80})
    stage.click(position={'x': 115, 'y': 95})
    page.locator('#import-viewer-tool-pan').click()
    page.locator('#import-viewer-zoom-in').click()
    expected = snapshot(page)
    assert len(expected['active']['points']) == 2
    assert expected['history']
    page.locator('#tracing-draft-retry').click()
    page.wait_for_function('!tracingDraftsDomain.dirty()')
    with page.expect_download() as pending:
        page.locator('#tracing-draft-download').click()
    path = tmp_path / 'project.cartovox-trace.json'
    pending.value.save_as(path)
    portable = json.loads(path.read_text())
    # The page keeps the picture as an upload (IM-1); the portable file
    # carries it inside, so it opens on another device.
    assert portable.pop('source_data_url').startswith('data:image/png;base64,')
    assert trace(portable) == trace(expected)
    page.screenshot(path=str(tmp_path / 'trace-draft-controls.png'))
    close_viewer(page)
    page.locator('[data-import-trace]').click()
    assert snapshot(page) == expected
    close_viewer(page)
    # Reload destroys the JavaScript editor; recovery must come from disk.
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('[data-open-tracing-drafts]').filter(has_text='Resume tracing').first.click()
    page.locator('.tracing-draft-row').filter(has_text='long-project.png').first.click()
    page.locator('#import-viewer').wait_for(state='visible')
    assert snapshot(page) == expected
    # A portable file starts an independent draft, including its image and undo.
    close_viewer(page)
    # The resumed draft's map is on step 2, its review; the drafts are
    # reached from step 1's door.
    if page.locator('#create-step-map').get_attribute('aria-current') != 'step':
        atlas_page.open_create_step('map')
    page.locator('[data-open-tracing-drafts]').filter(has_text='Resume tracing').last.click()
    page.locator('#tracing-draft-file').set_input_files(path)
    page.locator('#tracing-drafts-modal').wait_for(state='hidden')
    loaded = snapshot(page)
    assert trace(loaded) == trace(expected)
    # The portable file's picture became an upload of its own. The original
    # is a framed map, traced over its crop (embedded, no upload id), so the
    # two never share an upload.
    assert loaded.get('source_upload_id')
    assert loaded['source_upload_id'] != expected.get('source_upload_id')
    page.locator('#import-viewer-tool-water').click()
    stage.click(position={'x': 130, 'y': 120})
    page.locator('#import-viewer-close-outline').click()
    assert snapshot(page)['active'] is None
    assert len(snapshot(page)['polygons']) == len(expected['polygons']) + 1
    page.locator('#import-viewer-undo').click()
    assert len(snapshot(page)['polygons']) == len(expected['polygons'])
    page.locator('#import-viewer-apply').click()
    close_viewer(page)
    page.locator('[data-confirm-import]').wait_for()
    # The traced picture is the upload the portable file's picture became.
    assert re.fullmatch(r'/api/uploads/[a-f0-9]{32}/file',
                        page.locator('[data-import-original]').get_attribute('src') or '')


def _island_png():
    """One sandy island in a blue sea: the panel reads it without help."""
    image = Image.new('RGB', (1024, 512), (50, 110, 180))
    ImageDraw.Draw(image).ellipse((250, 100, 750, 420), fill=(200, 180, 100))
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


def _screen(page, x, y):
    return page.evaluate("""([x, y]) => {
      const s = importViewerDomain.state, r = document.getElementById('import-viewer-stage').getBoundingClientRect();
      return {x: r.x + s.view.x + x * s.view.zoom, y: r.y + s.view.y + y * s.view.zoom};
    }""", [x, y])


def _detection(page):
    return page.evaluate('JSON.parse(JSON.stringify(importViewerDomain.draft(false).detection || null))')


def _wait_footer(page, text):
    page.wait_for_function(
        "text => document.querySelector('#import-viewer-apply').textContent.trim().startsWith(text)"
        " && !document.querySelector('#import-viewer-apply').disabled", arg=text, timeout=60000)


@pytest.mark.viewports('desktop', 'laptop', reason='the coastline panel covers the island on a phone; the draft is the same')
def test_painted_corrections_survive_save_close_reload_and_become_the_coastline(atlas_page):
    """The tester's trace: Detect, Paint water, Save now, close, reopen.

    Painting corrects only the detection preview. The draft used to keep
    outlines alone, so Save now said "saved" and the corrections were gone
    when the window reopened; Load draft then brought back a draft with
    nothing in it. Painting also folded away the one button that used the
    corrections, and the window's own finish button wanted an outline.
    """
    page = open_create(atlas_page)
    page.locator('#terrain-heightfield-file').set_input_files({
        'name': 'Naked_Map.png', 'mimeType': 'image/png', 'buffer': _island_png()})
    page.locator('[data-import-trace]').first.click()
    page.locator('#import-viewer').wait_for(state='visible')
    # With nothing traced, the finish button offers the detected coastline.
    _wait_footer(page, 'Use detected coastline')
    page.locator('#import-coast-panel summary').filter(has_text='Correct and protect').click()
    page.locator('#import-coast-brush-size').evaluate("el => { el.value = '30'; }")
    page.locator('#import-coast-paint-water').click()
    start, end = _screen(page, 440, 260), _screen(page, 560, 260)
    page.mouse.move(start['x'], start['y'])
    page.mouse.down()
    page.mouse.move(end['x'], end['y'], steps=8)
    page.mouse.up()
    # Painting leaves the way out in reach: the panel's button and the footer.
    assert page.locator('#import-coast-apply').is_visible()
    _wait_footer(page, 'Use corrected coastline')
    painted = _detection(page)
    assert painted['corrections_data_url'].startswith('data:image/png;base64,')
    page.locator('#tracing-draft-retry').click()
    page.wait_for_function('!tracingDraftsDomain.dirty()')
    assert 'saved' in page.locator('#tracing-draft-status').inner_text()
    close_viewer(page)
    # Closing pauses; the review says the corrections are not used yet.
    note = page.locator('[data-import-trace-pending]')
    note.wait_for(state='visible')
    assert 'Trace not used yet' in note.inner_text()
    page.locator('[data-import-trace]').filter(has_text='Continue tracing').click()
    page.locator('#import-viewer').wait_for(state='visible')
    _wait_footer(page, 'Use corrected coastline')
    assert _detection(page) == painted
    assert page.locator('#import-coast-reset-edit').is_enabled()
    # Load draft lists what each draft holds and says what it brought back.
    page.locator('#tracing-draft-controls [data-open-tracing-drafts]').click()
    row = page.locator('.tracing-draft-row').filter(has_text='Naked_Map.png').first
    row.wait_for()
    assert 'painted corrections' in row.inner_text()
    row.click()
    page.locator('#tracing-drafts-modal').wait_for(state='hidden')
    page.wait_for_function(
        "document.querySelector('#tracing-draft-status').textContent.includes('painted corrections')")
    _wait_footer(page, 'Use corrected coastline')
    assert _detection(page) == painted
    close_viewer(page)
    # A reload loses the editor; the corrections come back from disk.
    atlas_page.reload()
    page = open_create(atlas_page)
    page.locator('[data-open-tracing-drafts]').filter(has_text='Resume tracing').first.click()
    page.locator('.tracing-draft-row').filter(has_text='Naked_Map.png').first.click()
    page.locator('#import-viewer').wait_for(state='visible')
    _wait_footer(page, 'Use corrected coastline')
    assert _detection(page) == painted
    # Finishing traces the corrected preview and hands it to the import.
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000):
        page.locator('#import-viewer-apply').click()
    traced = page.evaluate("""() => {
      const s = importViewerDomain.state;
      const mask = AtlasImportViewer.rasterizeLandMask(s.polygons, 1024, 512);
      return {painted: mask[260 * 1024 + 500], island: mask[260 * 1024 + 330], sea: mask[40 * 1024 + 60]};
    }""")
    assert traced == {'painted': 0, 'island': 255, 'sea': 0}
    close_viewer(page)
    assert 'Hand-traced coastline in use' in page.locator('#import-workshop').inner_text()
    assert page.locator('[data-import-trace-pending]').is_hidden()
    assert page.evaluate('state.terrainImportTrace.counts.water') >= 1
