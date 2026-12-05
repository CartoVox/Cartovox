"""Map a moon from Sky & planet and export its named features."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e
#: Where a run keeps its screenshots, when asked (never in the repository).
SHOTS = Path(os.environ["ATLAS_E2E_ARTIFACTS"]) if os.environ.get("ATLAS_E2E_ARTIFACTS") else None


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
    # The author's choices, a specialist's: at Everything they show, and each
    # draws the map again; nothing in the panel is clipped.
    page.evaluate("atlasAppSettings.set({workspace: {surface: 'everything'}})")
    adjust = page.locator("#sky-bm-adjust")
    adjust.locator("summary").click()
    expect(adjust.locator('[data-bm-choice="crater_age_gyr"]')).to_be_visible()
    adjust.locator('[data-bm-choice="type"]').select_option("airless")
    for name, value in (("crater_age_gyr", "3.2"), ("crater_density", "1.5"), ("mare_share", "25")):
        adjust.locator(f'[data-bm-choice="{name}"]').fill(value)
    near = adjust.locator('[data-bm-choice="near_side"]')
    with page.expect_response(lambda res: res.request.method == "PATCH" and "body-maps" in res.url,
                              timeout=60000) as applied:
        page.locator("#sky-bm-apply").click()
    chosen = applied.value.json()["body"]["choices"]
    assert chosen["crater_age_gyr"] == 3.2 and chosen["mare_share"] == 0.25 and chosen["type"] == "airless"
    revision = applied.value.json()["revision"]
    with page.expect_response(lambda res: res.request.method == "PATCH" and "body-maps" in res.url,
                              timeout=60000) as rolled:
        page.locator("#sky-bm-reroll").click()
    assert rolled.value.json()["revision"] != revision and "seed" in rolled.value.json()["body"]["choices"]
    expect(near).to_be_attached()
    adjust.locator('summary').click()
    surface = page.locator('#sky-bm-surface')
    surface.locator('summary').click()
    surface.get_by_label('Describe the surface').fill('White marble with veins of iron, luminous')
    with page.expect_response(lambda res: res.request.method == "PATCH" and "body-maps" in res.url,
                              timeout=60000) as appeared:
        page.locator('#sky-bm-apply-surface').click()
    assert appeared.value.ok
    body = appeared.value.json()['body']
    assert body['choices']['crater_age_gyr'] == 3.2
    assert body['appearance']['vein_colour'] == '#656c73'
    expect(page.locator('#sky-bm-unread')).to_contain_text('luminous')
    expect(page.locator('#sky-bm-legend')).to_contain_text('Marble')
    surface.scroll_into_view_if_needed()
    if SHOTS:
        page.locator("#sky-body-map").screenshot(path=str(SHOTS / "body-map-adjust.png"))
    clipped = [row for row in scan(page) if "sky-bm" in row["selector"]]
    assert not clipped, format_rows(clipped)
    page.locator('[data-bm-view="globe"]').click()
    expect(page.locator('[data-bm-view="globe"]')).to_have_attribute("aria-pressed", "true")
    page.locator("#sky-bm-export-what").select_option("geojson")
    with page.expect_download() as exported:
        page.locator("#sky-bm-export").click()
    download = exported.value
    assert download.suggested_filename == "lantern.geojson"
    shapes = json.loads(open(download.path(), encoding="utf-8").read())
    assert shapes["type"] == "FeatureCollection" and shapes["features"]
    assert shapes['body']['appearance']['base_colour'] == '#f0ede8'
    page.locator("#sky-bm-export-what").select_option("disc")
    with page.expect_download() as picture:
        page.locator("#sky-bm-export").click()
    assert picture.value.suggested_filename == "lantern-disc.png"

    expect(page.locator("#sky-bm-status")).to_have_text("Exported.")
    page.locator("#sky-bm-back").click()
    expect(viewer).to_be_hidden()
    assert archive.read_bytes() == before
