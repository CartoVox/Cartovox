"""A coastline map with a river guide beside it is reviewed before Build."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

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
    # What each detail can hold of them, before anything is built.
    assert row.locator('[data-river-fits] [data-river-fit]').count() == 3
    assert row.locator('img[data-import-guide-picture="rivers"]').is_visible()
    assert row.locator('[data-import-rivers-mode]').input_value() == 'only-mine'
    row.scroll_into_view_if_needed()
    assert row.locator('img').first.bounding_box()['width'] <= row.bounding_box()['width'] + 1
    page.screenshot(path=str(tmp_path / 'river-guide-review.png'))
    assert row.locator('[data-import-river-count]').input_value() == 'auto'
    poster = row.locator('[data-import-river-palette-picture="posterised"]')
    expect(poster).to_be_visible()
    poster.click(position={"x": 4, "y": 4})
    assert page.evaluate('document.activeElement.hasAttribute("data-import-river-role")')
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-river-count]').select_option('3')
    settle(page)
    read = response.value.json()['guides']['layers']['rivers']
    assert len(read['palette']['rows']) == 3
    lake = row.locator(f'[data-import-river-role="{read["lake_colour"]}"]')
    expect(lake).to_have_value('lake')
    # Reassign the lake paint, then verify the interpretation reaches Build.
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        lake.select_option('ignore')
    settle(page)
    assert response.value.json()['guides']['layers']['rivers']['lake_count'] == 0
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        row.locator('[data-import-rivers-detect]').click()
    settle(page)
    assert response.value.json()['guides']['layers']['rivers']['lake_count'] == 1
    assert row.locator('[data-import-river-count]').input_value() == '3'
    assert row.locator('[data-import-rivers-tolerance]').is_visible()
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        lake.select_option('ignore')
    settle(page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        row.locator('[data-import-rivers-mode]').select_option('with-tributaries')
    settle(page)
    assert page.locator('[data-confirm-import]').is_enabled()
    page.locator('#create-step-review').click()
    page.locator('[data-confirm-import]').click()
    page.locator('[data-import-continue]').click()
    page.locator('#create-stage-build').wait_for(state='visible')
    assert page.evaluate('state.terrainImportUpload.guides.rivers.mode') == 'with-tributaries'
    assert page.evaluate('state.terrainImportUpload.guides.rivers.legend')[read['lake_colour']] == 'ignore'


def test_rivers_in_a_map_file_are_counted_at_every_detail(atlas_page, tmp_path):
    """The count a river guide gets, for a GeoJSON map's own rivers."""
    page = open_create(atlas_page)
    land = {'type': 'Feature', 'properties': {'kind': 'land'}, 'geometry': {
        'type': 'Polygon', 'coordinates': [[[-60, -35], [60, -35], [60, 35], [-60, 35], [-60, -35]]]}}
    rivers = [{'type': 'Feature', 'properties': {'waterway': 'river'}, 'geometry': {
        'type': 'LineString', 'coordinates': [[-55 + index * .3, 34], [-55 + index * .3, 20]]}}
        for index in range(300)]
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000) as response:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'rivers.geojson', 'mimeType': 'application/json',
            'buffer': json.dumps({'type': 'FeatureCollection', 'features': [land] + rivers}).encode()})
    settle(page)
    fit = response.value.json()['river_fit']
    assert [row['rivers'] for row in fit] == [300, 300, 300]
    assert fit[0]['rivers_apart'] < fit[2]['rivers_apart'] == 300
    counts = page.locator('[data-river-fits="map"]')
    assert counts.locator('[data-river-fit]').count() == 3
    assert '300' in counts.inner_text()
    page.set_viewport_size({'width': 960, 'height': 640})
    counts.scroll_into_view_if_needed()
    expect(counts).to_be_visible()
    assert counts.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    page.screenshot(path=str(tmp_path / 'river-counts.png'))
