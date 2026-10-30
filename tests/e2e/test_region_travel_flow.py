"""Travel and Campaigns on a region world (docs/region-worlds.md, R5).

A 50 × 50 mile region world is made as Create makes it (the region world
journey's steps). Travel opens on the region: From and To are its villages,
a walk between two of them is timed in hours and travelling days and drawn on
the region's sheet. The journey goes to a campaign, the campaign lays the
region out as its table with a 3-mile hex grid, and the tabletop's ruler reads
the region's true miles.
"""
import re
import shutil

import pytest
from playwright.sync_api import expect
from test_standalone_scene_flow import studio_frame

pytestmark = pytest.mark.e2e

BRIEF = "a green county of farms and rivers"


@pytest.mark.viewports('desktop', reason='a real region build is the point; one viewport is enough')
def test_a_region_world_travels_and_plays_on_its_region(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    scenes = atlas_page.server.data_root / "scenes"
    before = {path.name for path in worlds.iterdir()}
    scenes_before = {path.name for path in scenes.iterdir()} if scenes.exists() else set()
    try:
        _journey(atlas_page)
    finally:
        # The host planet, its region and the table are this journey's own.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        if scenes.exists():
            for path in scenes.iterdir():
                if path.is_dir() and path.name not in scenes_before:
                    shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _region_world(atlas_page):
    """Create › A region: 50 × 50 miles at Standard, the first place found."""
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A region of my own").click()
    page.get_by_role("button", name="Writing and world building").click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#region-size-options input[value="50mi"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    page.locator("#region-brief").fill(BRIEF)
    page.locator("#btn-region-find").click()
    cards = page.locator("#region-candidates .region-candidate")
    cards.first.wait_for(state="visible", timeout=400_000)
    cards.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => AtlasContinentMaps.instance.current()?.home === true", timeout=400_000)


def _journey(atlas_page):
    page = atlas_page.page
    _region_world(atlas_page)

    # Travel opens on the region, its own places in From and To.
    atlas_page.open_tab("travel")
    expect(page.locator("#travel-scope")).to_be_visible()
    expect(page.locator("#travel-scope-region")).to_have_attribute("aria-pressed", "true")
    page.wait_for_function(
        "() => state.travelCatalog?.scope === 'region' && !document.getElementById('travel-start').disabled",
        timeout=120_000)
    # Two villages a walk apart: between 3 and 15 km as the crow flies.
    pair = page.evaluate("""() => {
      const catalog = state.travelCatalog;
      const km = catalog.frame.cell_km;
      const villages = catalog.places.filter(p => p.class === 'village');
      const gap = (a, b) => Math.hypot((a.at[0] - b.at[0]) * catalog.frame.width * km,
                                        (a.at[1] - b.at[1]) * catalog.frame.height * km);
      for (const a of villages) for (const b of villages) {
        const d = gap(a, b);
        if (a.id !== b.id && d >= 3 && d <= 15) return [a.id, b.id, d];
      }
      return null;
    }""")
    assert pair, "two villages a walk apart"
    start, end, straight_km = pair
    page.locator("#travel-start").select_option(start)
    page.locator("#travel-end").select_option(end)
    page.locator("#travel-mode").select_option("foot")
    with page.expect_response(lambda response: "/weather-year/route" in response.url,
                              timeout=60_000) as weather:
        with page.expect_response(lambda response: "/travel/route" in response.url) as answer:
            page.locator("#travel-solve").click()
    result = answer.value.json()
    # The journey's weather: the planet's year on the region's own ground.
    reading = weather.value.json()
    assert weather.value.ok
    if reading.get("available"):
        assert all("region_offset_c" in row for row in reading["chosen"]["timeline"])
    assert result["scope"] == "region" and result["travel_hours"] > 0
    # Plausible: longer than the crow flies, walked at a walker's pace.
    assert straight_km * 0.95 <= result["distance_km"] <= straight_km * 2.5 + 2
    assert 1.5 <= result["distance_km"] / result["travel_hours"] <= 5.6
    hours = page.locator("[data-travel-hours]")
    expect(hours).to_contain_text(re.compile(r"hours|minutes"))
    expect(page.locator("[data-travel-days]")).to_contain_text("days")
    # The route is a vector line on the region's own sheet.
    assert "region-world/sheet" in (page.locator("#travel-map-image").get_attribute("src") or "")
    expect(page.locator("#travel-route-overlay polyline.travel-route-line").first).to_be_attached()
    page.wait_for_function("""() => {
      const image = document.getElementById('travel-map-image');
      return image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)
    # The planet's Travel is a click away, and back (the setup, folded away
    # where a result takes the column, opened again from the map's bar).
    if not page.locator("#travel-scope-planet").is_visible():
        page.locator("#travel-setup-toggle").click()
    page.locator("#travel-scope-planet").click()
    page.wait_for_function("() => state.travelCatalog && state.travelCatalog.scope !== 'region'",
                           timeout=60_000)
    page.locator("#travel-scope-region").click()
    page.wait_for_function("() => state.travelCatalog?.scope === 'region'", timeout=60_000)
    page.locator("#travel-start").select_option(start)
    page.locator("#travel-end").select_option(end)
    with page.expect_response(lambda response: "/travel/route" in response.url):
        page.locator("#travel-solve").click()
    expect(page.locator("#travel-save-campaign")).to_be_enabled()

    # The journey goes to a campaign, which then lays the region out as its table.
    page.locator("#travel-save-campaign").click()
    expect(page.locator("#text-input-title")).to_have_text("Save journey to campaign")
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and "/campaigns" in response.url):
        page.locator("#text-input-submit").click()
    page.locator("#tab-campaign.active").wait_for(state="visible")
    section = page.locator("#campaign-region-table")
    expect(section).to_be_visible(timeout=60_000)
    expect(page.locator("#campaign-region-size")).to_contain_text("miles")
    page.locator("#campaign-region-grid").select_option("hex")
    page.locator("#campaign-region-cell").select_option("3")
    page.locator("#campaign-region-unit").select_option("mi")
    with page.expect_response(lambda response: "/campaigns/region-table" in response.url,
                              timeout=120_000) as made:
        page.locator("#campaign-region-open").click()
    table = made.value.json()["table"]
    assert table["unit"] == "mi" and table["cell_size"] == 3

    # The tabletop, in its own tab of the window: the region with its grid,
    # the ruler in true miles.
    table_frame = studio_frame(atlas_page, "tabletop")
    expect(table_frame.locator("#tabletop-sheet")).to_be_visible(timeout=60_000)
    table_frame.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")
    expect(table_frame.locator("#tabletop-scale")).to_contain_text("3 mi per cell")
    table_frame.get_by_role("button", name="Measure", exact=True).click()
    table_frame.wait_for_function("""() => {
      const board=document.getElementById('tabletop-board');
      const image=document.getElementById('tabletop-map');
      const sheet=document.getElementById('tabletop-sheet').getBoundingClientRect();
      const scale=Math.min(board.clientWidth/image.naturalWidth,
        board.clientHeight/image.naturalHeight)*.96;
      return Math.abs(sheet.width-image.naturalWidth*scale)<.1
        && Math.abs(sheet.height-image.naturalHeight*scale)<.1;
    }""")
    sheet = table_frame.locator("#tabletop-sheet").bounding_box()
    page.mouse.move(sheet["x"] + sheet["width"] * .2, sheet["y"] + sheet["height"] * .4)
    page.mouse.down()
    page.mouse.move(sheet["x"] + sheet["width"] * .7, sheet["y"] + sheet["height"] * .4, steps=4)
    page.mouse.up()
    expect(table_frame.locator("#tabletop-measure")).to_contain_text("mi")
    measured = float(table_frame.locator("#tabletop-measure").inner_text().split()[0])
    # Half the sheet's width: half its columns of three miles.
    expected = 0.5 * table["columns"] * table["cell_size"]
    assert abs(measured - expected) <= max(0.6, 0.02 * expected), (measured, expected)
