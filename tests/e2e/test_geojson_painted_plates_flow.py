"""A tester's workflow: four GeoJSON continents chosen together make one
world, and a stitched JPEG of them with rough red plate lines painted over
it becomes the plate guide, fitted to the imported land and adjustable."""
import pytest

from tests.e2e.test_v082_flow import open_create
from tests.test_tectonic_painted import case

pytestmark = pytest.mark.e2e

BUSY = "document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'"


def settle(page):
    page.wait_for_function(BUSY)


def test_geojson_files_merge_and_a_painted_plate_picture_is_read_placed_and_kept(atlas_page, tmp_path):
    files, jpeg, extent, _meant = case(margin=6.0)
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/merge-vectors', timeout=90000) as merged:
        with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
            page.locator('#terrain-heightfield-file').set_input_files([
                {'name': row['filename'], 'mimeType': 'application/geo+json', 'buffer': row['data']}
                for row in files])
    settle(page)
    assert [row['filename'] for row in merged.value.json()['files']] == [row['filename'] for row in files]
    assert page.evaluate('state.terrainImportUpload.name') == 'combined-map.geojson'
    assert not page.locator('#import-mosaic').is_visible()

    page.locator('#create-step-guides').click()
    with page.expect_file_chooser() as chooser:
        page.locator('[data-import-guide-choose="tectonic"]').click()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        chooser.value.set_files({'name': 'stitched-plates.jpg', 'mimeType': 'image/jpeg', 'buffer': jpeg})
    settle(page)
    layer = response.value.json()['guides']['layers']['tectonic']
    assert layer['format'] == 'painted-lines' and layer['plate_count'] == 4
    assert layer['painted']['placement_source'] == 'fitted'
    assert abs(layer['painted']['placement_degrees']['west'] - extent['west']) < 1
    row = page.locator('[data-import-guide-row="tectonic"]')
    assert row.locator('[data-import-tectonic-format]').input_value() == 'painted-lines'
    painted = row.locator('[data-import-painted]')
    assert painted.locator('[data-import-painted-picture="lines"]').is_visible()
    assert painted.locator('[data-import-painted-picture="align"]').is_visible()
    assert painted.locator('[data-import-painted-colour]').input_value() == layer['painted']['line_colour']
    assert 'Fitted to your land' in painted.inner_text()
    painted.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'painted-plates-review.png'), full_page=False)

    # No gap bridging: the gaps stay open and fewer plates close.
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        painted.locator('[data-import-painted-gap]').fill('0')
    settle(page)
    assert response.value.json()['guides']['layers']['tectonic']['plate_count'] < 4
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-painted-gap]').fill('4')
    settle(page)
    assert response.value.json()['guides']['layers']['tectonic']['plate_count'] == 4

    # The author moves the picture; "Fit to my land" puts it back.
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-painted-place="left"]').fill('30')
        row.locator('[data-import-painted-place="left"]').press('Tab')
    settle(page)
    moved = response.value.json()['guides']['layers']['tectonic']['painted']
    assert moved['placement_source'] == 'chosen' and abs(moved['placement']['left'] - .3) < 1e-6
    assert 'Placed by you' in row.locator('[data-import-painted]').inner_text()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-painted-fit]').click()
    settle(page)
    assert response.value.json()['guides']['layers']['tectonic']['painted']['placement_source'] == 'fitted'
    page.wait_for_function("document.querySelector('[data-import-painted]')?.innerText.includes('Fitted to your land')")

    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload.interpretation.confirmed')
    assert page.evaluate('state.terrainImportUpload.guides.tectonic.format') == 'painted-lines'
    assert page.evaluate('state.terrainImportUpload.guides.tectonic.gap') == 0.04
