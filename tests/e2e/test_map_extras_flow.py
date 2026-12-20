"""A plain click on the map opens a reading; a drag only pans.

The fork made the map pan-only until an Inspect switch was pressed. Here a
click that ends a drag is already ignored (state.mapWasDragged), so the
owner kept click-to-open (16 Dec) and this journey holds it.
"""

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _map_point(page):
    return page.evaluate("""() => {
      const rect = AtlasMapGeometry.geoRectForImage(
        document.getElementById('active-map-img'),
        AtlasEditorBridge.currentGeoFrame());
      for (const fy of [0.45, 0.55, 0.62, 0.38]) {
        for (const fx of [0.35, 0.48, 0.58]) {
          const x = rect.left + rect.width * fx;
          const y = rect.top + rect.height * fy;
          if (document.elementFromPoint(x, y)?.id === 'active-map-img') return [x, y];
        }
      }
      return null;
    }""")


def test_a_click_selects_a_double_click_opens_and_a_drag_only_pans(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    point = _map_point(page)
    assert point, "the fixture map has no free cell to click"
    page.mouse.move(point[0], point[1])
    page.mouse.down()
    page.mouse.move(point[0] + 60, point[1] + 30, steps=6)
    page.mouse.up()
    expect(page.locator("#cell-inspector")).to_be_hidden()
    point = _map_point(page)
    assert point
    # A click selects the place; a double-click opens it (owner, 19 Dec,
    # replacing FK-6's "a click opens").
    page.mouse.click(point[0], point[1])
    page.wait_for_timeout(800)
    expect(page.locator("#cell-inspector")).to_be_hidden()
    page.mouse.dblclick(point[0], point[1])
    expect(page.locator("#cell-inspector")).to_be_visible()
