"""The extracted archive is a real file:// app, even with the browser offline."""
from pathlib import Path
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from professionalization_world import build_professionalization_world
from world import offline_web_map
from tests.e2e.feature_baselines import compare_feature_page

pytestmark = pytest.mark.e2e


def test_extracted_web_map_uses_only_its_own_folder(tmp_path, browser_engine, monkeypatch):
    monkeypatch.setattr(offline_web_map, "MAX_LEVEL", 1)
    world = build_professionalization_world(tmp_path / "worlds")
    archive_path = Path(offline_web_map.build(str(world)))
    folder = tmp_path / "export"
    try:
        with ZipFile(archive_path) as archive:
            archive.extractall(folder)
    finally:
        archive_path.unlink()
    with browser_engine.new_context(offline=True, color_scheme="light",
                                    viewport={"width": 1440, "height": 1000}) as context:
        page = context.new_page()
        requests, errors = [], []
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((folder / "index.html").as_uri())
        page.wait_for_function("() => document.querySelector('#tiles img')?.naturalWidth > 0")
        page.locator("#search").fill("Westhaven")
        page.locator("#places button").filter(has_text="Westhaven").first.click()
        expect(page.locator("#place")).to_be_visible()
        page.locator("#zoom-in").click()
        page.locator("#layer").select_option("biomes")
        page.wait_for_function("""() => {
          const tiles = [...document.querySelectorAll('#tiles img')];
          return tiles.length > 0 && tiles.every(img =>
            img.complete && img.naturalWidth > 0 && img.src.includes('/biomes/'));
        }""")
        compare_feature_page(page, "offline-web-map")
        assert not errors
        assert requests and all(url.startswith(folder.as_uri() + "/") for url in requests)

    with browser_engine.new_context(offline=True, color_scheme="light",
                                    viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        page.goto((folder / "index.html").as_uri())
        appearance = page.get_by_role("combobox", name="Appearance")
        expect(appearance).to_have_value("system")
        expect(page.locator("body")).to_have_css("background-color", "rgb(228, 217, 194)")
        page.emulate_media(color_scheme="dark")
        expect(page.locator("body")).to_have_css("background-color", "rgb(6, 8, 13)")
        appearance.select_option("atlas-light")
        expect(page.locator("body")).to_have_css("background-color", "rgb(228, 217, 194)")
        appearance.select_option("atlas-dark")
        expect(page.locator("body")).to_have_css("background-color", "rgb(6, 8, 13)")
        assert not page.locator("#map-legend").evaluate("details => details.open")
        search = page.locator("#search")
        bounds = search.bounding_box()
        assert bounds and bounds["y"] + bounds["height"] <= 844
        page.locator("#map-legend summary").click()
        assert page.locator("#map-legend").evaluate("details => details.open")
        page.locator("#map-legend summary").click()
        search.fill("Westhaven")
        page.get_by_role("button", name="Westhaven", exact=True).first.click()
        page.get_by_role("button", name="Show on map").click()
        expect(page.get_by_role("region", name="World map")).to_be_focused()
        page.wait_for_function("""() => {
          const map = document.querySelector('#map').getBoundingClientRect();
          const pin = document.querySelector('#pin').getBoundingClientRect();
          return map.top >= 0 && map.bottom <= innerHeight + 1 && pin.width > 0
            && Math.abs((pin.left + pin.right) - (map.left + map.right)) <= 2;
        }""")
