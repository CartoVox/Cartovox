"""A Photoshop file on Create › Import: its layers each given a part.

The author drops a layered .psd; CartoVox lists the layers with a picture
and a part suggested by each name, the author changes one, and the chosen
layers arrive at the coastline review as the main map and its guide files
(world/import_psd.py, web/import-workshop.js).
"""
import numpy as np
import pytest

from tests.e2e.clipped_text import format_rows, scan
from tests.e2e.test_v082_flow import open_create
from tests.psd_fixtures import rgba, write_psd

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop', 'minimum', 'compact')]


def layered_map():
    yy, xx = np.mgrid[:48, :96]
    island = ((xx - 48) / 32) ** 2 + ((yy - 24) / 18) ** 2 < 1
    land = np.zeros((48, 96, 4), np.uint8)
    land[..., :3] = np.where(island[..., None], 255, 0)
    land[..., 3] = 255
    river = rgba(3, 40, (0, 0, 255))
    return write_psd(96, 48, [
        {'name': 'Land', 'pixels': land},
        {'name': 'Rivers', 'left': 28, 'top': 22, 'pixels': river},
        {'name': 'Ranges sketch', 'left': 40, 'top': 14, 'pixels': rgba(6, 16, (60, 40, 20))},
        {'name': 'Labels', 'left': 10, 'top': 4, 'pixels': rgba(4, 30, (0, 0, 0))},
    ], compression=1)


def test_a_layered_photoshop_file_reaches_the_coastline_review(atlas_page, tmp_path):
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/psd', timeout=60_000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'Valoria.psd', 'mimeType': 'image/vnd.adobe.photoshop',
            'buffer': layered_map()})
    dialog = page.locator('#import-psd-modal')
    dialog.wait_for(state='visible')
    assert "96 × 48 px" in dialog.locator("#import-psd-meta").inner_text()
    assert 'Pixels are read as painted' in dialog.inner_text()
    rows = dialog.locator('[data-psd-row]')
    assert rows.count() == 5
    names = [rows.nth(i).locator('.import-psd-name strong').inner_text() for i in range(5)]
    assert names == ['Whole picture (flattened)', 'Labels', 'Ranges sketch', 'Rivers', 'Land']
    assert [rows.nth(i).locator('select').input_value() for i in range(5)] == [
        'ignore', 'ignore', 'mountains', 'rivers', 'main']
    assert rows.nth(4).locator('img.import-psd-thumb').evaluate('img => img.naturalWidth') > 0
    clipped = scan(page)
    assert clipped == [], format_rows(clipped)
    dialog.screenshot(path=str(tmp_path / 'import-psd-layers.png'))

    # One part per layer: giving the rivers to Labels takes them from Rivers.
    rows.nth(1).locator('select').select_option('rivers')
    assert rows.nth(3).locator('select').input_value() == 'ignore'
    assert 'Rivers is ignored now' in page.locator('#import-psd-status').inner_text()
    rows.nth(1).locator('select').select_option('ignore')
    rows.nth(3).locator('select').select_option('rivers')

    with page.expect_response('**/api/import-workshop/inspect', timeout=90_000):
        page.locator('#import-psd-use').click()
    dialog.wait_for(state='hidden')
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    upload = page.evaluate("""() => {
        const upload = state.terrainImportUpload;
        return { name: upload.name, guides: Object.keys(upload.guides || {}).sort(),
          png: upload.data_url.startsWith('data:image/png;base64,') };
    }""")
    assert upload == {'name': 'Valoria - Land.png', 'guides': ['follow_biomes', 'mountains', 'rivers'],
                      'png': True}
    review = page.locator('#import-workshop .import-page[data-import-page="review"]')
    review.wait_for(state='visible')
    assert 'Valoria - Land.png' in page.locator('#terrain-heightfield-status').inner_text()
