"""A coastline map with a river guide beside it is reviewed before Build."""
from pathlib import Path

import pytest

from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "river_guide"


def settle(page):
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")


def test_the_river_guide_is_read_over_the_coastline_and_its_choices_reach_build(atlas_page, tmp_path):
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'coast.png', 'mimeType': 'image/png',
            'buffer': (FIXTURES / 'coast.png').read_bytes()})
    settle(page)
    page.locator('#create-step-guides').click()
    with page.expect_file_chooser() as chooser:
        page.locator('[data-import-guide-choose="rivers"]').click()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        chooser.value.set_files({'name': 'rivers.png', 'mimeType': 'image/png',
                                 'buffer': (FIXTURES / 'rivers.png').read_bytes()})
    settle(page)
    report = response.value.json()['guides']
    assert not report['errors']
    read = report['layers']['rivers']
    assert read['river_count'] == 5 and read['lake_count'] == 1
    row = page.locator('[data-import-guide-row="rivers"]')
    assert '5 river lines, 1 lake' in row.inner_text()
    assert row.locator('img[data-import-guide-picture="rivers"]').is_visible()
    assert row.locator('[data-import-rivers-mode]').input_value() == 'only-mine'
    row.scroll_into_view_if_needed()
    assert row.locator('img').first.bounding_box()['width'] <= row.bounding_box()['width'] + 1
    page.screenshot(path=str(tmp_path / 'river-guide-review.png'))
    # Lakes switched off: read again without them.
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-rivers-none="lake_colour"]').check()
    settle(page)
    assert response.value.json()['guides']['layers']['rivers']['lake_count'] == 0
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        row.locator('[data-import-rivers-mode]').select_option('with-tributaries')
    settle(page)
    assert page.locator('[data-confirm-import]').is_enabled()
    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload.guides.rivers.mode') == 'with-tributaries'
    assert page.evaluate('state.terrainImportUpload.guides.rivers.lake_colour') == 'none'
