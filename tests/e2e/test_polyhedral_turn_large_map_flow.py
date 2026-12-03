"""The polyhedral World map turned for the fewest cuts, then the whole world
as a large map.

The World map's Polyhedral projection offers Pole up or Fewest cuts; the
turn is this world's own (found on the server, kept with the world) and
every overlay and reading follows it. Export › Large map… then draws the
whole world, opening on the projection on screen.
"""

from tests.e2e.map_shell import open_world_export_formats
import pytest
from PIL import Image

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]


def test_turn_the_polyhedral_map_then_export_the_whole_world(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    page.locator('#map-view-menu > summary').click()
    turn = page.locator('#map-polyhedral-turn-control')
    assert turn.is_hidden()
    page.locator('#map-projection-select').select_option('icosahedron')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'icosahedron'
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=60000)
    turn.wait_for(state="visible")
    page.locator('#map-polyhedral-turn-select').select_option('fewest-cuts')
    page.wait_for_function("""() => window.AtlasMapProjection.isTurned(window.AtlasMapProjection.activeId())
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=icosahedron-turn-')
        && document.querySelector('#active-map-img').complete
        && document.querySelector('#active-map-img').naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=60000)
    shape = page.evaluate("""() => { const p = window.AtlasMapProjection; const id = p.activeId();
      const f = p.activeToFraction(40, -20); const plain = p.toFraction('icosahedron', 40, -20);
      return { id, back: p.activeFromFraction(f.x, f.y), moved: Math.hypot(f.x - plain.x, f.y - plain.y),
               faces: p.activeOutlines().length,
               chosen: document.getElementById('map-polyhedral-turn-select').value }; }""")
    assert shape["chosen"] == "fewest-cuts" and shape["faces"] == 20
    assert abs(shape["back"]["lon"] - 40) < 1e-6 and abs(shape["back"]["lat"] + 20) < 1e-6
    assert shape["moved"] > 1e-3
    # The server drew the same turn the browser draws through.
    turned = shape["id"]
    from world.presentation import forward_fraction
    fx, fy = forward_fraction(turned, 40.0, -20.0)
    browser = page.evaluate("id => window.AtlasMapProjection.toFraction(id, 40, -20)", turned)
    assert abs(browser["x"] - float(fx)) < 1e-12 and abs(browser["y"] - float(fy)) < 1e-12

    # Export › Large map… for the whole world, opening on the turned sheet.
    page.keyboard.press("Escape")
    open_world_export_formats(page)
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    page.locator("#btn-dl-large-map").click()
    panel = page.locator("#world-large-map")
    panel.wait_for(state="visible")
    assert page.locator("#large-map-projection").input_value() == turned
    # The whole world carries the World map's names through its projection,
    # the turned polyhedral one too (a9b6987af).
    assert page.locator("[data-large-map-layer][value='labels']").count() == 1
    page.locator("#large-map-size").select_option("8k")
    page.wait_for_function("""() =>
        document.querySelector('#large-map-estimate')?.textContent.includes('8,192') &&
        document.querySelector('#large-map-detail')?.textContent.includes('zoomed map')""")
    page.locator("#large-map-size").select_option("custom")
    page.locator("#large-map-custom").fill("1024")
    page.wait_for_function("""() => document.getElementById('world-large-map')?.dataset.plan === 'fits'
        && /1,024/.test(document.getElementById('large-map-estimate')?.textContent || '')""",
                           timeout=60000)
    page.locator("#large-map-start").click()
    download = page.locator("#large-map-download")
    download.wait_for(state="visible", timeout=180_000)
    atlas_page.failures.ignore_navigation_aborts = True
    with page.expect_download(timeout=120_000) as caught:
        download.click()
    atlas_page.failures.ignore_navigation_aborts = False
    picture = caught.value
    assert picture.suggested_filename.endswith("1024 px.png")
    with Image.open(picture.path()) as image:
        assert image.width == 1024 and abs(image.width / image.height - 2.117) < 0.01
    page.locator("[data-large-map-close]").click()
    panel.wait_for(state="hidden")
