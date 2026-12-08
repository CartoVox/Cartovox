"""The flat World map opened about another meridian, then the whole world as
a large map.

Map appearance › Middle of the map moves the meridian at the middle of a
flat World map. The map is redrawn about it, every overlay and reading
follows it (the projection id carries it), and Export › Large map… draws the
whole world about the same meridian.
"""

from tests.e2e.map_shell import open_world_export_formats
import pytest
from PIL import Image

pytestmark = [pytest.mark.e2e, pytest.mark.viewports("desktop")]


def test_move_the_middle_of_the_map_then_export_the_whole_world(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('robinson')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'robinson'
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=60000)
    control = page.locator('#map-meridian-control')
    control.wait_for(state="visible")
    before = page.locator('#active-map-img').get_attribute('src')
    slider = page.locator('#map-meridian-range')
    slider.evaluate("""node => { node.value = '120';
        node.dispatchEvent(new Event('input', { bubbles: true }));
        node.dispatchEvent(new Event('change', { bubbles: true })); }""")
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'robinson-meridian-p12000'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=robinson-meridian-p12000')
        && document.querySelector('#active-map-img').complete
        && document.querySelector('#active-map-img').naturalWidth > 0
        && document.querySelector('#map-viewport').getAttribute('aria-busy') !== 'true'""",
                           timeout=60000)
    assert page.locator('#active-map-img').get_attribute('src') != before
    assert page.locator('#map-meridian-label').text_content().strip() == "120°E"
    shape = page.evaluate("""() => { const p = window.AtlasMapProjection;
      const f = p.activeToFraction(120, 10);
      return { middle: f.x, back: p.activeFromFraction(f.x, f.y), seam: p.activeMeridian(),
               runs: p.activeLineRuns([[-70, 0], [-50, 0]], 2).length }; }""")
    assert abs(shape["middle"] - 0.5) < 1e-9
    assert abs(shape["back"]["lon"] - 120) < 1e-6 and abs(shape["back"]["lat"] - 10) < 1e-6
    assert shape["seam"] == 120 and shape["runs"] == 2
    from world.presentation import forward_fraction
    fx, fy = forward_fraction("robinson-meridian-p12000", 40.0, -20.0)
    browser = page.evaluate("() => window.AtlasMapProjection.toFraction('robinson-meridian-p12000', 40, -20)")
    assert abs(browser["x"] - float(fx)) < 1e-9 and abs(browser["y"] - float(fy)) < 1e-9

    # Export › Large map… for the whole world, drawn about the same meridian.
    page.keyboard.press("Escape")
    open_world_export_formats(page)
    page.locator("#export-dropdown-menu").wait_for(state="visible")
    page.locator("#btn-dl-large-map").click()
    panel = page.locator("#world-large-map")
    panel.wait_for(state="visible")
    assert page.locator("#large-map-projection").input_value() == "robinson-meridian-p12000"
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
    with Image.open(caught.value.path()) as image:
        assert image.width == 1024 and abs(image.width / image.height - 1.972) < 0.01
    page.locator("[data-large-map-close]").click()
    panel.wait_for(state="hidden")


def test_16k_export_shows_its_machine_cost_before_starting(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    open_world_export_formats(page)
    page.locator("#btn-dl-large-map").click()
    page.locator("#world-large-map").wait_for(state="visible")

    launches = []
    page.on("request", lambda request: launches.append(request.url)
            if request.method == "POST" and "/large-map/export" in request.url else None)
    page.locator("#large-map-size").select_option("16k")
    page.wait_for_function("""() => {
        const estimate = document.querySelector('#large-map-estimate')?.textContent || '';
        return estimate.includes('16,384') && /about .* (sec|min).* of memory/.test(estimate)
            && estimate.includes('On this machine') && estimate.includes('free now');
    }""", timeout=60_000)
    assert page.locator("#large-map-start").is_enabled()
    assert launches == []
