"""Review a profile, apply it locally, and reopen it from the title screen."""

import hashlib
import json

import pytest
from playwright.sync_api import expect

from tests.e2e.test_title_screen_flow import launch


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop")
def test_import_confirms_before_applying_and_remembers_only_allowed_settings(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    saved = atlas_page.server.world_dir / "world_data.npz"
    before = hashlib.sha256(saved.read_bytes()).digest()
    page.evaluate("window.pywebview ||= {api:{}}")
    machine = {"build_cores": None, "build_priority": "normal", "memory_allowance_gb": None,
               "processors": 8, "installed_gb": 16, "min_gb": 4,
               "gpu": {"supported_platform": False}}
    writes = []

    def performance(route):
        if route.request.method == "POST":
            body = route.request.post_data_json
            writes.append(body)
            machine.update(body)
        route.fulfill(json=machine)

    page.route("**/api/performance", performance)
    page.locator("#app-settings-launcher").click()
    page.locator('[data-settings-section="customise"]').click()
    profile = {"schema_version": 1, "kind": "CartoVox profile", "name": "Reading desk",
               "preferences": {"workspace": {"surface": "essentials", "undoDepth": "light",
                                             "recentWorld": "/Users/private/Secret"},
                               "appearance": {"density": "compact"},
                               "creation": {"gen-tier": "quick", "path": "/Users/private"},
                               "defaults": {"vectorMap": {"style": "sea-chart", "size": "poster-24x36",
                                                           "seaChartProjection": "waterman"},
                                            "mapLook": {"map_style": "portolan"}},
                               "identity": {"name": "Ada"}},
               "performance": {"build_priority": "background", "build_cores": 4,
                               "gpu_backend": "metal"}}
    content = {"name": "reading.cvxprofile", "mimeType": "application/json",
               "buffer": json.dumps(profile).encode()}
    file_input = page.locator("#profile-file")
    file_input.set_input_files(content)
    review = page.locator("#profile-confirm")
    expect(review).to_be_visible()
    expect(review).to_contain_text("Undo steps")
    expect(review).to_contain_text("Your defaults")
    tier = review.locator("li").filter(has_text="Simulation detail")
    expect(tier).to_contain_text("Full")
    expect(tier).to_contain_text("→ Quick")
    expect(review).to_contain_text("Waterman butterfly")
    expect(review).to_contain_text("Cores a build may use")
    assert not writes
    assert page.evaluate("atlasAppSettings.get().workspace.surface") == "everything"

    review.get_by_role("button", name="Cancel").click()
    assert not writes
    file_input.set_input_files(content)
    page.locator("#profile-apply").click()
    expect(review).to_be_hidden()
    assert writes == [{"build_cores": 4, "build_priority": "background"}]
    prefs = page.evaluate("atlasAppSettings.get()")
    assert prefs["workspace"]["surface"] == "essentials"
    assert not prefs["workspace"].get("recentWorld")
    assert prefs["appearance"]["density"] == "compact"
    assert page.locator('input[name="header-tier"]:checked').input_value() == "quick"
    assert hashlib.sha256(saved.read_bytes()).digest() == before

    with page.expect_download() as caught:
        page.locator('[data-profile-action="export"]').click()
    exported = json.loads(caught.value.path().read_text())
    assert exported["kind"] == "CartoVox profile"
    assert "recentProfiles" not in exported["preferences"]["workspace"]
    assert exported["preferences"]["creation"]["gen-tier"] == "quick"
    assert "gpu_backend" not in exported["performance"]
    assert exported["preferences"]["defaults"] == profile["preferences"]["defaults"]

    atlas_page.failures.ignore_navigation_aborts = True
    launch(atlas_page, reduced=True)
    atlas_page.failures.ignore_navigation_aborts = False
    page.locator('[data-title-action="settings"]').click()
    page.locator("#title-profiles summary").click()
    expect(page.locator('#title-profiles [data-profile-choice="recent:0"]')).to_have_text("Reading desk")
    expect(page.locator('#title-profiles [data-profile-choice="starter:lightweight"]')).to_be_visible()

    page.locator('#title-profiles [data-profile-choice="recent:0"]').click()
    expect(review).to_be_visible()
    expect(review).to_contain_text("Apply Reading desk?")
    review.get_by_role("button", name="Cancel").click()
    expect(page.locator("#title-screen")).to_be_visible()
