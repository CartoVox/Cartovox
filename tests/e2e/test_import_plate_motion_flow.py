"""Plate motion arrows on Import's plate map page.

A tester: "When importing tectonics, is it possible to define a direction on
them?" Each region of the plate map gets a numbered dot; dragging out of it
draws the arrow the build fits the plate's motion to, a speed preset sets its
length, and the page says what each shared edge does. The arrows travel in
the Tectonic Director's plan as a drift bearing and a speed in cm/yr.
"""
import json

import pytest

from tests.e2e.test_tectonic_guide_flow import choose_guide
from tests.e2e.test_v082_flow import open_create
from tests.test_tectonic_import_guide import boundary_map, coast

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


def _sheet_point(page, lat, lon):
    canvas = page.locator('[data-import-plate-canvas]')
    canvas.scroll_into_view_if_needed()
    box = canvas.bounding_box()
    return (box['x'] + (lon + 180.0) / 360.0 * box['width'],
            box['y'] + (90.0 - lat) / 180.0 * box['height'])


def _applied_plates(page):
    raw = page.evaluate("localStorage.getItem('cartovox.tectonicIntent')")
    return {plate['guide_region']: plate for plate in json.loads(raw or '{}').get('plates', [])
            if plate.get('guide_region') is not None}


def test_an_arrow_is_dragged_out_of_a_plate_and_reaches_the_plan(atlas_page):
    page = open_create(atlas_page)
    with page.expect_response('**/api/import-workshop/inspect', timeout=90000):
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'coast.png', 'mimeType': 'image/png', 'buffer': coast()[1]})
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    page.locator('#create-step-guides').click()
    report = choose_guide(page, boundary_map(), 'plates.png')
    world = report['guides']['layers']['tectonic']['world']
    inner = min(world['regions'], key=lambda region: region['share'])

    panel = page.locator('[data-import-plate-motions-panel]')
    panel.scroll_into_view_if_needed()
    assert panel.locator('.import-plate-seed').count() == 2
    assert 'keeps a simulated motion' in panel.inner_text()
    # Drag north out of the inner plate's dot.
    start = _sheet_point(page, inner['lat'], inner['lon'])
    end = _sheet_point(page, inner['lat'] + 12.0, inner['lon'])
    page.mouse.move(*start)
    page.mouse.down()
    for step in range(1, 9):
        page.mouse.move(start[0], start[1] + (end[1] - start[1]) * step / 8)
    page.mouse.up()
    page.wait_for_function(
        f"JSON.parse(localStorage.getItem('cartovox.tectonicIntent') || '{{}}').plates"
        f"?.some(row => row.guide_region === {inner['id']} && row.speed_cm_yr > 0)")
    plate = _applied_plates(page)[inner['id']]
    assert abs(plate['drift_bearing_deg']) < 3 or abs(plate['drift_bearing_deg'] - 360) < 3
    assert 6.0 <= plate['speed_cm_yr'] <= 10.0
    status = page.locator('[data-import-plate-status]')
    assert f"Plate {inner['id'] + 1} drifts" in status.inner_text()
    assert page.locator('.import-plate-arrow.has-motion .import-plate-shaft').count() == 1

    # A preset sets the speed and keeps the direction.
    page.locator('[data-import-plate-preset="fast"]').click()
    page.wait_for_function(
        f"JSON.parse(localStorage.getItem('cartovox.tectonicIntent')).plates"
        f".find(row => row.guide_region === {inner['id']}).speed_cm_yr === 10")
    # The outer plate given an arrow too, the shared edge is read in words.
    outer = next(region for region in world['regions'] if region['id'] != inner['id'])
    start = _sheet_point(page, outer['lat'], outer['lon'])
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + 4, start[1] + 6)
    page.mouse.move(start[0] + 8, start[1] + 14)
    page.mouse.up()
    page.locator('[data-import-plate-preset="slow"]').click()
    page.locator('.import-plate-edges li').first.wait_for()
    assert 'edge' in page.locator('.import-plate-edges').inner_text()
    assert set(_applied_plates(page)) == {0, 1}

    # Leaving the outer plate simulated takes its arrow away again.
    page.locator('[data-import-plate-clear]').click()
    page.wait_for_function(
        f"!JSON.parse(localStorage.getItem('cartovox.tectonicIntent')).plates"
        f".find(row => row.guide_region === {outer['id']})?.speed_cm_yr")
    assert page.locator('.import-plate-arrow.has-motion').count() == 1
