"""v0.8.2 compact controls and persistent coastline review regressions."""
import io
import json

import pytest
from PIL import Image, ImageDraw

pytestmark = pytest.mark.e2e


def open_create(atlas_page):
    atlas_page.open_workspace('create', 'explorer')
    page = atlas_page.page
    if page.locator('#create-start').is_visible():
        page.get_by_role('button', name='Generate a world').click()
        page.get_by_role('button', name='Writing and world building').click()
        # Let the selected route finish before switching to a different editor.
        page.locator('#brief-tab-story[aria-selected="true"]').wait_for(state="visible")
        page.locator('#btn-brief-set').click()
        page.locator('#brief-tab-planet[aria-selected="true"]').wait_for(state="visible")
    return page


def story_box(page):
    """Open the Story editor from the current Describe section."""
    thesis = page.locator('#brief-thesis')
    if not thesis.is_visible():
        page.locator('#btn-brief-write').click()
    thesis.wait_for(state='visible')
    return thesis


def test_geojson_import_opens_inspection(atlas_page):
    page = open_create(atlas_page)
    data = {'type':'Polygon','coordinates':[[[-90,-40],[90,-40],[90,40],[-90,40],[-90,-40]]]}
    page.locator('#terrain-heightfield-file').set_input_files({
        'name':'land.geojson','mimeType':'application/geo+json','buffer':json.dumps(data).encode()})
    page.locator('[data-confirm-import]').wait_for()
    # Step 2 shows the coastline large; either preview, or Zoom & inspect,
    # opens the inspector.
    page.locator('[data-import-zoom]:visible').first.click()
    assert page.locator('#import-viewer').is_visible()
    page.locator('#import-viewer-close').click()


def test_drawing_save_formats_download(atlas_page):
    page = open_create(atlas_page)
    page.locator('.create-route-segment[data-create-segment="own"]').click(); page.locator('#btn-draw-world').click()
    page.locator('#wc-export summary').click()
    for kind in ('geojson', 'stl', 'obj'):
        page.locator('#world-canvas-save-format').select_option(kind)
        with page.expect_download() as pending:
            page.locator('#world-canvas-download').click()
        assert pending.value.suggested_filename == 'drawn-world.' + kind


def test_import_review_can_replace_map_and_reselect_same_file(atlas_page):
    page = open_create(atlas_page)
    data = {'type': 'Polygon', 'coordinates': [[[-90, -40], [90, -40], [90, 40], [-90, 40], [-90, -40]]]}
    first = {'name': 'first.geojson', 'mimeType': 'application/geo+json', 'buffer': json.dumps(data).encode()}
    second = dict(first, name='replacement.geojson')
    page.locator('#terrain-heightfield-file').set_input_files(first)
    page.locator('[data-confirm-import]').wait_for()
    page.locator('[data-import-trace]').click()
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')")
    page.locator('#import-viewer-apply').click()
    page.locator('#import-viewer-close').click()
    page.wait_for_function('state.terrainImportUpload.interpretation !== null')
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    # A confirmed coastline opens Build; Build is how "ready" reads now.
    build = page.locator('#create-step-own-build')
    page.locator('#create-stage-build').wait_for(state='visible')
    assert build.get_attribute('aria-disabled') == 'false'
    assert page.evaluate('!!state.terrainImportTrace')
    atlas_page.open_create_step('review')

    # Cancelling the chooser must keep the existing trace and confirmation.
    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    chooser.value.set_files([])
    assert build.get_attribute('aria-disabled') == 'false'
    assert page.evaluate('!!state.terrainImportTrace')

    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    chooser.value.set_files(second)
    page.wait_for_function("state.terrainImportUpload.name === 'replacement.geojson' && state.terrainImportUpload.interpretation !== null")
    assert page.locator('.import-source-name').inner_text() == 'replacement.geojson'
    assert build.get_attribute('aria-disabled') == 'true'
    assert page.evaluate('state.terrainImportTrace === null && state.terrainImportOriginal === null')
    page.locator('[data-confirm-import]').click()
    # Confirming opens On the planet; Build is one click on from there.
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    atlas_page.open_create_step('review')

    # Choosing the same file again also starts an unconfirmed review.
    with page.expect_file_chooser() as chooser:
        page.get_by_role('button', name='Change map', exact=True).click()
    with page.expect_response('**/api/import-workshop/inspect'):
        chooser.value.set_files(second)
    page.wait_for_function("document.querySelector('#import-workshop').getAttribute('aria-busy') !== 'true'")
    assert build.get_attribute('aria-disabled') == 'true'
