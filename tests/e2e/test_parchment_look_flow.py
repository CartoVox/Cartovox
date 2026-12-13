"""Map look reaches the visible ground and key without a pan or view change."""
import pytest
from playwright.sync_api import expect

from tests.e2e.test_continent_map_flow import _drawn
from tests.e2e.test_continent_names_flow import _build_world, WORLD_NAME
from tests.e2e.test_satellite_look_flow import _choose_look

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="the same Map look control paints every scope")
def test_parchment_repaints_world_continent_and_region(atlas_page):
    from world.continent_gazetteer import catalogue
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number = _build_world()
    town = next(row for row in catalogue(str(world_dir), number)["places"]
                if row["class"] in {"capital", "city", "town"})
    region = create_region(str(world_dir), {"kind": "centre", "lat": town["lat"], "lon": town["lon"],
                           "width": 50, "height": 50, "unit": "mi"}, "Look region")["id"]
    generate(str(world_dir), region, "standard")

    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {WORLD_NAME}", exact=True).click()
    atlas_page.wait_for_map_ready()

    page.evaluate("""() => {
      window.sampleMapLook = selector => {
        const sample = document.createElement('canvas');
        sample.width = 96;
        sample.height = 48;
        const context = sample.getContext('2d');
        context.drawImage(document.querySelector(selector), 0, 0, sample.width, sample.height);
        const data = context.getImageData(0, 0, sample.width, sample.height).data;
        return Array.from(data).filter((_, index) => index % 4 !== 3);
      };
    }""")
    capture = """() => AtlasContinentMaps.instance.isOpen()
      ? AtlasContinentMaps.instance.captureMap() : [state.mapZoom, state.mapPan, state.activeLayer]"""
    gradient = """() => AtlasContinentMaps.instance.legendView()?.value_scale?.gradient"""
    menu = page.locator("#map-view-menu")
    for scope in ("world", "continent", "region"):
        if scope == "continent":
            page.evaluate("number => AtlasContinentMaps.instance.openContinent(number)", number)
        elif scope == "region":
            page.evaluate("region => AtlasContinentMaps.instance.openRegion(region, 'standard')", region)
        if scope != "world":
            _drawn(page, "relief")
        if menu.get_attribute("open") is None:
            menu.locator("summary").first.click()

        for selector in ("#map-planet-palette-select", "#map-meridian-control"):
            if scope == "world":
                expect(page.locator(selector)).to_be_visible()
            else:
                expect(page.locator(selector)).to_be_hidden()

        def verify_look():
            source = "#active-map-img" if scope == "world" else "#continent-canvas"
            camera = page.evaluate(capture)
            for look in ("classic", "parchment"):
                before = page.evaluate("selector => sampleMapLook(selector)", source)
                previous_key = None
                if scope != "world":
                    previous_key = page.wait_for_function(gradient).json_value()
                _choose_look(page, look)
                if scope != "world" or look == "parchment":
                    # A return to a look can reuse tiles without a network
                    # request. Compare displayed RGB values across the map.
                    page.wait_for_function("""([selector, before]) => {
                      const after = sampleMapLook(selector);
                      const difference = after.reduce((sum, color, i) => sum + Math.abs(color - before[i]), 0);
                      return difference / after.length > 7;
                    }""", arg=[source, before], timeout=60_000)
                if scope != "world":
                    _drawn(page, "relief")
                    page.wait_for_function("""previous => {
                      const current = AtlasContinentMaps.instance.legendView()?.value_scale?.gradient;
                      return current?.length > 0 && JSON.stringify(current) !== JSON.stringify(previous);
                    }""", arg=previous_key, timeout=60_000)
                assert page.evaluate(capture) == camera

        verify_look()
        if scope != "world":
            projection = page.locator("#continent-projection-select")
            projection.select_option("equirectangular")
            expect(page.locator("#continent-stage")).to_have_attribute("data-projection", "equirectangular")
            _drawn(page, "relief")
            verify_look()
