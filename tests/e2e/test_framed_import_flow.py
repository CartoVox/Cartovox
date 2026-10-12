"""Map-area choices remain aligned through the real import and trace UI."""
import os
from pathlib import Path

import pytest

from tests.e2e.test_v082_flow import open_create
from tests.map_fixtures import framed_painted_map, _png

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("source", ["synthetic", "local-reference"])
def test_painted_map_review_and_trace(atlas_page, tmp_path, source):
    if source == "local-reference":
        reference = os.environ.get("ATLAS_IMPORT_REFERENCE_FILE")
        if not reference:
            pytest.skip("set ATLAS_IMPORT_REFERENCE_FILE for a private tester image")
        file = Path(reference)
        raw, name = file.read_bytes(), file.name
    else:
        raw, name = _png(framed_painted_map()[0]), "painted-map.png"
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000) as pending:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': name, 'mimeType': 'image/png', 'buffer': raw})
    review = pending.value.json()
    choice = page.locator('[data-import-crop-frame]')
    assert choice.is_checked()
    assert review['source']['frame']['applied']
    assert .25 < review['after']['land_share'] < .60
    original = page.locator('[data-import-original]')
    assert original.get_attribute('src') == review['source_data_url']
    page.wait_for_function("document.querySelector('[data-import-original]')?.naturalWidth > 0")
    assert original.evaluate('el => [el.naturalHeight, el.naturalWidth]') == review['source']['working_shape']
    choice.click(trial=True)
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000) as pending:
        choice.uncheck()
    assert pending.value.request.post_data_json['crop_frame'] is False
    assert not pending.value.json()['source']['frame']['applied']
    page.wait_for_function("document.querySelector('#import-workshop').getAttribute('aria-busy') !== 'true'")
    assert not choice.is_checked()
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000):
        choice.check()
    page.wait_for_function("document.querySelector('#import-workshop').getAttribute('aria-busy') !== 'true'")
    page.screenshot(path=str(tmp_path / 'painted-map-review.png'))
    page.locator('[data-import-trace]').first.click()
    page.locator('#import-viewer').get_by_role('button', name='Zoom in', exact=True).click()
    page.locator('#import-viewer-zoom-fit').click()
    page.locator('#import-viewer-auto-trace').click()
    page.wait_for_function("document.querySelector('#import-viewer-apply').textContent.includes('Use traced coastline')", timeout=60000)
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000):
        page.locator('#import-viewer-apply').click()
    assert page.locator('#import-viewer').is_visible()
    page.locator('#import-viewer-close').click()
    # The original comparison still shows the cropped image used for tracing.
    assert page.locator('[data-import-original]').get_attribute('src') == review['source_data_url']
