"""Main coastline plus a separate tectonic guide is reviewed before Build."""
import pytest
from tests.e2e.test_v082_flow import open_create
from tests.test_tectonic_import_guide import boundary_map, coast, colours, png
from PIL import Image, ImageDraw
from pathlib import Path
import numpy as np

pytestmark = pytest.mark.e2e


def choose_guide(page, data, name='plates.png'):
    with page.expect_file_chooser() as chooser:
        page.locator('[data-import-guide-choose="tectonic"]').click()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        chooser.value.set_files({'name': name, 'mimeType': 'image/png', 'buffer': data})
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    return response.value.json()


def test_boundary_or_colour_guide_is_previewed_errors_block_confirmation_and_format_reaches_build(atlas_page, tmp_path):
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'coast.png', 'mimeType': 'image/png', 'buffer': coast()[1]})
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    # Guide layers have a page of their own.
    page.locator('#create-step-guides').click()
    with page.expect_file_chooser() as chooser:
        page.locator('[data-import-guide-choose="height"]').click()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        chooser.value.set_files({'name': 'height.png', 'mimeType': 'image/png',
                                'buffer': png(np.tile(np.linspace(30, 240, 96).astype(np.uint8), (48, 1)))})
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    with page.expect_download() as downloaded:
        page.locator('[data-import-tectonic-example]').click()
    assert downloaded.value.suggested_filename == 'tectonic-boundary-lines-example.png'
    example = Path(downloaded.value.path()).read_bytes()
    report = choose_guide(page, example)
    assert 'height' in report['guides']['layers']
    assert not report['guides']['errors']
    assert report['guides']['layers']['tectonic']['plate_count'] == 2
    row = page.locator('[data-import-guide-row="tectonic"]')
    assert 'until you do, its speed and direction are simulated' in row.inner_text()
    assert row.locator('[data-import-tectonic-format]').input_value() == 'boundary-lines'
    assert row.locator('img').is_visible() and page.locator('[data-confirm-import]').is_enabled()
    row.scroll_into_view_if_needed()
    assert row.locator('img').bounding_box()['width'] <= row.bounding_box()['width'] + 1
    page.screenshot(path=str(tmp_path / 'tectonic-boundary-review.png'))
    image = Image.new('L', (96,48), 255); ImageDraw.Draw(image).line((20,20,60,20), fill=0, width=2)
    refused = choose_guide(page, png(np.asarray(image)), 'open-lines.png')
    assert 'Painted lines' in refused['guides']['errors']['tectonic']
    assert page.locator('[data-confirm-import]').is_disabled()
    # The open ends are ringed on a picture of the lines, where the plates would be.
    assert row.locator('[data-import-guide-open-ends]').is_visible()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        row.locator('[data-import-tectonic-format]').select_option('plate-colors')
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    with page.expect_download() as downloaded:
        page.locator('[data-import-tectonic-example]').click()
    assert downloaded.value.suggested_filename == 'tectonic-plate-colors-example.png'
    report = choose_guide(page, Path(downloaded.value.path()).read_bytes(), 'coloured-plates.png')
    assert 'height' in report['guides']['layers']
    assert report['guides']['layers']['tectonic']['format'] == 'plate-colors'
    assert page.locator('[data-confirm-import]').is_enabled()
    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload.interpretation.confirmed')
    assert page.evaluate('state.terrainImportUpload.guides.tectonic.format') == 'plate-colors'
    # The height guide travels as an upload (IM-1), not as base64.
    assert page.evaluate('/^[a-f0-9]{32}$/.test(state.terrainImportUpload.guides.height.upload_id)')
