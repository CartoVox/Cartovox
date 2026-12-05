"""Map a moon from Sky & planet and export its named features."""
import json

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="one real map drawn on request")
def test_a_moon_is_mapped_from_the_sky_and_exported(atlas_page):
    folder = atlas_page.server.world_dir
    (folder / "sky_scenario.json").write_text(json.dumps({"moons": [{
        "name": "Lantern", "mass_lunar": 1.0, "radius_km": 1737.0, "distance_km": 380000.0,
        "inclination_deg": 5.0, "node_deg": 0.0, "phase_deg": 0.0, "albedo": 0.12}]}))
    archive = folder / "world_data.npz"
    before = archive.read_bytes()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-weather-year")
    page.locator("#btn-sky-observatory").click()
    button = page.locator('[data-body-map="moon-1"]')
    expect(button).to_be_visible()
    with page.expect_response(lambda res: "body-maps?body=moon-1" in res.url, timeout=60000) as drawn:
        button.click()
    assert drawn.value.json()["type"] == "airless"
    viewer = page.locator("#sky-body-map")
    expect(viewer).to_be_visible()
    expect(page.locator("#sky-bm-title")).to_contain_text("Lantern")
    expect(page.locator("#sky-bm-why")).to_contain_text("craters")
    expect(page.locator("#sky-bm-features li").first).to_be_visible()
    page.locator('[data-bm-view="globe"]').click()
    expect(page.locator('[data-bm-view="globe"]')).to_have_attribute("aria-pressed", "true")
    page.locator("#sky-bm-export-what").select_option("geojson")
    with page.expect_download() as exported:
        page.locator("#sky-bm-export").click()
    download = exported.value
    assert download.suggested_filename == "lantern.geojson"
    shapes = json.loads(open(download.path(), encoding="utf-8").read())
    assert shapes["type"] == "FeatureCollection" and shapes["features"]
    expect(page.locator("#sky-bm-status")).to_have_text("Exported.")
    page.locator("#sky-bm-back").click()
    expect(viewer).to_be_hidden()
    assert archive.read_bytes() == before
