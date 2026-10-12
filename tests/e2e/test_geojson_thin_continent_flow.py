"""A QGIS GeoJSON with a thin continent, through the real import review.

Tester report on Delta V6: the middle continent of a QGIS export was gone
from the review and the world. "Remove small artifacts" deleted it as a pen
stroke, and the review called the world-spanning file a 68% region. See
tests/test_geojson_thin_land.py for the cause.
"""
import base64
import io

import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import expect

from test_geojson_thin_land import _counts, qgis_geojson
from world.terrain_interchange import geojson_land

pytestmark = pytest.mark.e2e


def test_geojson_thin_continent_is_kept_on_the_whole_planet(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace('create', 'explorer')
    if page.get_by_role('button', name='Generate a new world').is_visible():
        page.get_by_role('button', name='Generate a new world').click()
        page.get_by_role('button', name='Writing and world building').click()
    page.locator('.create-route-segment[data-create-segment="own"]').click()
    raw = qgis_geojson()
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000) as pending:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'Alt_Earth.geojson', 'mimeType': 'application/geo+json', 'buffer': raw})
    review = pending.value.json()
    assert pending.value.ok
    request = pending.value.request.post_data_json
    # The browser still asks for its default cleanup; the server keeps every polygon.
    assert {'op': 'despeckle', 'min_cells': 8} in request['operations']
    assert review['rejected'][0]['op'] == 'despeckle'
    encoded = review['land_mask_data_url'].split(',', 1)[1]
    with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
        mask = np.asarray(image.convert('L')) > 127
    expected = _counts(geojson_land(raw)[0] > 0.5)
    assert _counts(mask)['middle'] == expected['middle'] > 500
    assert review['world_extent']['suggested'] == 'planet'

    page.locator('[data-confirm-import]').wait_for(timeout=30000)
    panel = page.locator('#import-workshop')
    # The whole planet is chosen, and says why; no region width is offered.
    expect(panel.locator('input[name="import-extent"][value="planet"]')).to_be_checked()
    expect(panel.locator('.import-extent-reason')).to_contain_text('longitude and latitude')
    expect(panel.locator('[data-import-coverage-field]')).to_be_hidden()
    # "Remove small artifacts" is not offered for a vector file.
    panel.locator('.import-corrections > summary').click()
    expect(panel.locator('[data-import-vector-kept]')).to_be_visible()
    expect(panel.locator('[data-import-op="despeckle"]')).to_have_count(0)

    page.locator('[data-confirm-import]').click()
    page.wait_for_function(
        "state.terrainImportUpload?.interpretation?.confirmed === true", timeout=30000)
    interpretation = page.evaluate("state.terrainImportUpload.interpretation")
    assert interpretation['complete_world'] is False
