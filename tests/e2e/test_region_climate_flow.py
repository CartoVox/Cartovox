"""The Climate panel of a region world speaks of the region it opens on.

A region world is simulated on a whole planet its author never sees. The
panel's "Read the climate" gave that planet's coldest and warmest place and
its mean, and "What changed" its rain and deserts. This journey makes a small
region world as Create makes it, reads its year, asks for half as much rain
again and reads the review: both are measured over the region
(world/home_climate.py).
"""
import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan
from test_region_travel_flow import _region_world

pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop", reason="a real region build is the point; the minimum window is set here")
def test_the_climate_panel_reads_and_reviews_the_region(atlas_page):
    page = atlas_page.page
    _region_world(atlas_page, "a mild green coast")
    world = page.evaluate("() => state.activeWorldId")
    atlas_page.open_world_tool("#btn-climate-lab")
    panel = page.locator("#climate-lab-panel")
    panel.wait_for(state="visible")
    readout, line = page.locator("#climate-lab-season-readout"), page.locator("#climate-season-summary")
    expect(readout).to_contain_text("mean over the region")
    expect(line).to_have_text("Four seasons across the region.")
    seen = {}
    for layer in ("temperature", "precip_raw", "pressure", "soil_water"):
        page.locator("#climate-lab-layer").select_option(layer)
        seen[layer] = page.request.get(
            f"{atlas_page.server.url}/api/worlds/{world}/climate-seasons?layer={layer}").json()
        assert seen[layer]["region"], layer
        if seen[layer]["available"]:
            expect(readout).to_contain_text("mean over the region")
        else:
            expect(readout).to_contain_text("no land in this region")
    # A region of 50 miles has no polar night in it: the planet's range has.
    first = seen["temperature"]["frames"][0]
    assert first["max"] - first["min"] < 40
    assert "region's own map" in seen["temperature"]["resolution_note"]
    page.locator("#climate-lab-layer").select_option("temperature")
    for size in ({"width": 960, "height": 640}, {"width": 1280, "height": 800}):
        page.set_viewport_size(size)
        clipped = [row for row in scan(page) if "climate-" in str(row)]
        assert not clipped, format_rows(clipped)

    page.locator("#climate-adjust-rain").fill("50")
    page.locator("#btn-climate-adjust-apply").click()
    page.locator("#text-input-modal:not(.hidden)").wait_for(state="visible", timeout=60_000)
    page.locator("#text-input-submit").click()
    page.wait_for_function("() => typeof state !== 'undefined' && state.isGenerating", timeout=60_000)
    page.wait_for_function("() => typeof state !== 'undefined' && !state.isGenerating", timeout=600_000)
    if not panel.is_visible():
        atlas_page.open_world_tool("#btn-climate-lab")
    review = page.locator("#climate-adjust-review")
    expect(review).to_contain_text("Mean rainfall over the region", timeout=60_000)
    assert "planet" not in review.inner_text()
    rain = page.request.get(
        f"{atlas_page.server.url}/api/worlds/{world}/climate-seasons?layer=precip_raw").json()
    assert "region's own map" in rain["resolution_note"]
    assert rain["frames"][0]["mean"] > seen["precip_raw"]["frames"][0]["mean"]
