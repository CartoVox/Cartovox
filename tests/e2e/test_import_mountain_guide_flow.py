"""Mountain guide on Import's guide page: paint where the mountains go.

A tester: "here are my mountains, can you base YOUR mountains on my
placement". The guide page's Mountain guide card takes a picture of the
marks, or the author paints them over their own coastline; the painting
becomes the guide's picture, read the way an uploaded one is
(world/mountain_guide.py), and travels to the build with the import.
"""
import pytest

from tests.e2e.test_v082_flow import open_create
from tests.test_tectonic_import_guide import coast

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


def _settled(page):
    page.wait_for_function(
        "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def test_mountains_are_painted_over_the_coast_and_reach_the_build(atlas_page, tmp_path):
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'coast.png', 'mimeType': 'image/png', 'buffer': coast()[1]})
    _settled(page)
    page.locator('#create-step-guides').click()
    row = page.locator('[data-import-guide-row="mountains"]')
    row.scroll_into_view_if_needed()
    assert 'Not added' in row.inner_text()

    # Paint a belt of mountains across the middle of the island, then a
    # patch of high peaks at its east end.
    page.locator('[data-import-mountain-paint-open]').click()
    _settled(page)
    canvas = page.locator('[data-import-mountain-canvas]')
    canvas.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('[data-import-mountain-base]')?.naturalWidth > 0")
    box = canvas.bounding_box()

    def at(fx, fy):
        return box['x'] + fx * box['width'], box['y'] + fy * box['height']

    assert page.locator('[data-import-mountain-use]').is_disabled()
    page.mouse.move(*at(0.32, 0.5))
    page.mouse.down()
    for step in range(1, 11):
        page.mouse.move(*at(0.32 + 0.3 * step / 10, 0.5 - 0.06 * step / 10))
    page.mouse.up()
    page.locator('[data-import-mountain-brush="high"]').click()
    assert page.locator('[data-import-mountain-brush="high"]').get_attribute('aria-pressed') == 'true'
    # Reaching the brushes can scroll the page under the sheet: measure again.
    box = canvas.bounding_box()
    page.mouse.move(*at(0.64, 0.42))
    page.mouse.down()
    page.mouse.move(*at(0.66, 0.44))
    page.mouse.up()
    page.screenshot(path=str(tmp_path / 'import-mountain-paint.png'))

    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        page.locator('[data-import-mountain-use]').click()
    _settled(page)
    report = response.value.json()
    assert not (report['guides'].get('errors') or {}).get('mountains')
    read = report['guides']['layers']['mountains']
    assert read['strength'] == 'by-tone'
    assert read['strength_shares']['mountains'] > 0 and read['strength_shares']['high'] > 0
    assert 0.02 < read['marked_land_share'] < 0.6
    assert 'Added' in row.inner_text() and 'Marked:' in row.inner_text()
    assert row.locator('img[data-import-guide-picture="mountains"]').is_visible()
    assert page.evaluate('state.terrainImportUpload.guides.mountains.on_sheet') is True

    # Letting CartoVox keep its own ranges is read again and kept.
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-mountain-own]').check()
    _settled(page)
    assert response.value.json()['guides']['layers']['mountains']['own_ranges'] is True

    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload.interpretation.confirmed')
    assert page.evaluate('state.terrainImportUpload.guides.mountains.own_ranges') is True
    assert page.evaluate('Boolean(state.terrainImportUpload.guides.mountains.data_url)')
