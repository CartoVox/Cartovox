"""Author a giant-host sibling and run the saved Planetarium study."""
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="one real integration and a saved sibling")
def test_the_planetarium_studies_a_giant_hosts_saved_moons(atlas_page, tmp_path):
    from world.exomoon import derived_fields

    folder = atlas_page.server.world_dir
    path = folder / "world_config.json"
    saved = json.loads(path.read_text())
    saved.update(exomoon_enabled=True, exomoon_distance_km=900000.0,
                 exomoon_sub_host_lon_deg=63.0, exomoon_eccentricity=0.02)
    saved.update(derived_fields(saved))
    path.write_text(json.dumps(saved))
    archive = folder / "world_data.npz"
    before = archive.read_bytes()
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_world_tool("#btn-weather-year")
    page.locator("#btn-sky-observatory").click()
    expect(page.locator("#sky-report")).to_contain_text("Giant host")
    page.locator("#sky-setup-section > summary").click()
    page.locator('[data-sky-add="host_moons"]').click()
    sibling = page.locator('[data-sky-kind="host_moons"]')
    sibling.locator('[data-sky-body="name"]').fill("Ash")
    sibling.locator('[data-sky-body="distance_km"]').fill("1800000")
    page.locator("#sky-save").click()
    expect(page.locator("#sky-status")).to_have_text("Saved")
    assert json.loads((folder / "sky_scenario.json").read_text())["host_moons"][0]["name"] == "Ash"
    page.locator("#sky-setup-section > summary").click()
    page.locator("#sky-moon-study > summary").click()
    expect(page.get_by_text("Run a finite integration", exact=False)).to_be_visible()
    expect(page.get_by_text("Saved climate is unchanged", exact=False)).to_be_visible()
    page.locator("#sky-moon-study").screenshot(path=tmp_path / "moon-study-before.png")
    with page.expect_response(lambda res: res.url.endswith("observatory?study=1"), timeout=60000) as observed:
        page.locator("#sky-study-run").click()
    body = observed.value.json()
    assert body["host"]["n_body"]["target_outer_orbits"] == 1000
    assert body["host"]["n_body"]["simulated_days"] > 0
    expect(page.locator("#sky-study-results")).to_contain_text("Moons orbiting the giant host")
    expect(page.locator("#sky-study-results")).to_contain_text("Ash")
    expect(page.locator("#sky-study-results")).to_contain_text("Host climate inputs")
    expect(page.locator("#sky-study-results")).to_contain_text("Earth days")
    compare_feature(atlas_page, "world-moon-study", locator=page.locator("#sky-moon-study"))
    page.locator("#sky-moon-study").screenshot(path=tmp_path / "moon-study-after.png")
    assert archive.read_bytes() == before
