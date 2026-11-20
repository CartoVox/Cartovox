"""A saved Compendium landmark becomes an editable tabletop site."""
import json

import pytest
from playwright.sync_api import expect
from conftest import reveal

from e2e.compendium_helpers import open_compendium_section
from test_standalone_scene_flow import studio_frame

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def test_a_saved_compendium_ruin_becomes_a_linked_site_map(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / "world_professionalization"
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    capital = summary["cradles"][0]
    summary["places_of_power"] = [{
        "name": "Lantern Ruin", "kind": "Ruins", "lat": capital["lat"], "lon": capital["lon"],
        "magical": False, "area_set": False, "custom_lore": "A weathered keep.",
    }]
    summary["names"]["powers"] = {"P1": "Lantern Ruin"}
    summary_path.write_text(json.dumps(summary))
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Lantern Ruin")
    page.locator('#gazetteer-results [data-gazetteer-id="powers:P1"]').click()
    page.locator("#gazetteer-more-button").click()
    page.get_by_role("menuitem", name="Generate site map").click()
    frame = studio_frame(atlas_page)
    expect(frame.locator("#scene-name")).to_have_value("Lantern Ruin")
    frame.locator("#scene-width").fill("150")
    frame.locator("#scene-cell").fill("5")
    expect(frame.locator("#scene-create-submit")).to_have_text("Generate site map")
    with page.expect_response(lambda response: "/ground" in response.url and response.ok):
        frame.locator("#scene-create-submit").click()
    expect(frame.locator("#scene-title")).to_have_text("Lantern Ruin")
    reveal(frame, "#scene-vtt")
    if not frame.locator("#scene-vtt").evaluate("el => el.open"):
        frame.locator("#scene-vtt > summary").click()
    with page.expect_download() as exported:
        frame.locator("#scene-vtt-svg").click()
    path = tmp_path / "ruin.svg"
    exported.value.save_as(path)
    svg = path.read_text()
    assert "<svg " in svg and "<polyline" in svg and "url(#grid)" in svg
    page.screenshot(path=tmp_path / "linked-ruin.png")
    compare_feature(atlas_page, "compendium-linked-site")
