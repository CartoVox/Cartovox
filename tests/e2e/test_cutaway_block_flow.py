"""Measure's Cutaway block: draw a line on the World map, open its block
diagram, change an option and download it as SVG."""
import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _map_spots(page, fxs):
    """Points across the drawn map, at the first height where every one is
    the map itself rather than a panel lying over it."""
    return page.evaluate("""(fxs) => {
      const box = window.AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'), window.AtlasEditorBridge.currentGeoFrame());
      for (let fy = 0.3; fy < 0.7; fy += 0.02) {
        const spots = fxs.map(fx => [box.left + box.width * fx, box.top + box.height * fy]);
        if (spots.every(([x, y]) => x > 0 && y > 0 && x < innerWidth && y < innerHeight
            && document.elementFromPoint(x, y)?.id === 'active-map-img')) return spots;
      }
      return null;
    }""", fxs)


def test_a_drawn_line_opens_a_cutaway_block_and_downloads_it(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.wait_for_function("() => document.getElementById('active-map-img')?.naturalWidth > 0")
    atlas_page.open_world_tool('#btn-map-measure')
    spots = _map_spots(page, [0.42, 0.58])
    assert spots, 'no free row on the map'
    for x, y in spots:
        page.mouse.click(x, y)
    page.locator('#btn-measure-finish').click()
    expect(page.locator('#map-measure-list .map-measure-item')).to_have_count(1)
    fold = page.locator('#btn-measure-instruments')
    if fold.is_visible() and fold.get_attribute('aria-expanded') != 'true':
        fold.click()
    cutaway = page.locator('#map-measure-instruments [data-measure-instrument="cutaway"]')
    if not cutaway.is_visible():
        page.locator('#map-measure-list [data-measure-action="select"]').first.click()
    expect(cutaway).to_be_enabled()
    cutaway.click()

    dialog = page.locator('#cutaway-block')
    expect(dialog).to_be_visible()
    expect(dialog.locator('#cutaway-block-facts dt')).not_to_have_count(0)
    image = dialog.locator('#cutaway-block-image')
    expect(image).to_have_attribute('src', re.compile('format=svg'))
    page.wait_for_function("() => document.getElementById('cutaway-block-image').naturalWidth > 0")

    # The options popover redraws the block at another depth.
    toggle = dialog.locator('#cutaway-block-options-toggle')
    toggle.click()
    expect(toggle).to_have_attribute('aria-expanded', 'true')
    expect(dialog.locator('#cutaway-block-options')).to_be_visible()
    dialog.locator('#cutaway-block-depth').select_option('5')
    expect(image).to_have_attribute('src', re.compile('depth_km=5&'))
    dialog.locator('[data-cutaway-layer="wind"]').uncheck()
    expect(image).to_have_attribute('src', re.compile(r'layers=[^&]*labels'))
    expect(image).not_to_have_attribute('src', re.compile(r'layers=[^&]*wind'))
    toggle.click()
    expect(dialog.locator('#cutaway-block-options')).to_be_hidden()

    with page.expect_download() as event:
        dialog.locator('[data-cutaway-file="svg"]').click()
    download = event.value
    assert download.suggested_filename.endswith('-cutaway.svg')
    body = open(download.path(), 'rb').read()
    assert body.lstrip().startswith(b'<?xml') and b'<svg' in body
    expect(dialog.locator('#cutaway-block-status')).to_have_text(re.compile('Downloaded'))
    dialog.locator('[data-panel-close]').click()
    expect(dialog).to_be_hidden()
