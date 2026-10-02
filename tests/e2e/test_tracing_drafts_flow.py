"""Real browser recovery of unfinished traces and portable reference images."""
import json
import os
from pathlib import Path

import pytest

from tests.e2e.test_v082_flow import open_create
from tests.map_fixtures import framed_painted_map, _png

pytestmark = pytest.mark.e2e


def snapshot(page):
    return page.evaluate('JSON.parse(JSON.stringify(importViewerDomain.draft()))')


def close_viewer(page):
    page.wait_for_function("document.querySelector('#import-coast-panel').getAttribute('aria-busy') === 'false'", timeout=60000)
    page.locator('#import-viewer-close').click()
    page.locator('#import-viewer').wait_for(state='hidden')


def test_trace_survives_close_reload_and_portable_file(atlas_page, tmp_path):
    page = open_create(atlas_page)
    page.locator('#btn-advanced-settings').click()
    page.locator('#terrain-heightfield-file').set_input_files({
        'name': 'long-project.png', 'mimeType': 'image/png',
        'buffer': (Path(os.environ['ATLAS_IMPORT_REFERENCE_FILE']).read_bytes()
                   if os.environ.get('ATLAS_IMPORT_REFERENCE_FILE') else _png(framed_painted_map()[0]))})
    page.locator('[data-import-trace]').click()
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function('!document.querySelector("#import-viewer-apply").disabled')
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
    assert json.loads(path.read_text()) == expected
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
    assert snapshot(page) == expected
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
    assert page.locator('[data-import-original]').get_attribute('src') == expected['source_data_url']
