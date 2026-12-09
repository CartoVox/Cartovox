"""Build each planet + ring mode in Create and visit both physical bodies."""
import json

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, ring_step

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop")
@pytest.mark.parametrize("mode", ["inside", "orbit", "outside"])
def test_planet_and_ring_round_trip(atlas_page, atlas_server, mode):
    page = atlas_page.page
    open_library_shape(page, "ringworld")
    dialog = page.locator("#ringworld-dialog")
    dialog.locator("[name=ring_arrangement]").select_option("planet_ring")
    dialog.locator("[name=habitat_mode]").select_option(mode)
    dialog.locator("[name=home_name]").fill("Meridian")
    dialog.locator("[name=home_thesis]").fill("A home beneath the ring.")
    dialog.locator("[name=home_land]").select_option("archipelago")
    dialog.locator("[name=orbit_radius]").fill("10000")
    dialog.locator("[name=orbit_tilt]").fill("12")
    if mode == "outside":
        dialog.locator("[name=shared_story]").select_option("yes")
    ring_step(dialog, "candidates")
    dialog.locator("[name=seed]").fill("72")
    ring_step(dialog, "build")
    dialog.locator("[name=name]").fill("Meridian " + mode)
    invalid = dialog.locator("input:invalid,select:invalid,textarea:invalid").evaluate_all(
        "(items) => items.map(i => [i.name, i.value, i.validationMessage])")
    assert not invalid, invalid
    with page.expect_response(lambda r: r.url.endswith("/api/flat-world/build")
                              and not r.request.post_data_json.get("estimate_only")) as response:
        dialog.get_by_role("button", name="Build planet + ring").click()
    assert response.value.ok, response.value.text()
    world_id = response.value.json()["world_id"]
    folder = atlas_server.world_dir.parent / world_id
    page.locator("#generation-modal.is-revealed #btn-view-generated-world").click(timeout=300_000)
    picker = page.locator("#ring-system-picker")
    planet = picker.locator('[data-ring-id="planet"]')
    ring = picker.locator('[data-ring-id="ring-1"]')
    expect(planet).to_have_text("Meridian")
    planet.click()
    expect(planet).to_have_attribute("aria-pressed", "true", timeout=60000)
    record = page.request.get(atlas_server.url + f"/api/worlds/{world_id}").json()
    assert record["planet_radius_km"] == 6371 and not record.get("flat_world")
    assert record["brief"]["topology"]["archetype"] == "archipelago"
    ring.click()
    expect(ring).to_have_attribute("aria-pressed", "true", timeout=60000)
    assert json.loads((folder / "ring_system.json").read_bytes())["habitat_mode"] == mode
    assert (folder / "rings/planet/world_data.npz").is_file()
