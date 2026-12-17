"""Travel and Campaigns on a region world (docs/region-worlds.md, R5).

A 50 × 50 mile region world is made as Create makes it (the region world
journey's steps). Travel opens on the region: From and To are its villages,
a walk between two of them is timed in hours and travelling days and drawn on
the region's sheet, with the weather along it. Trade road keeps to the main
roads, and a scene is written at the destination. The journey goes to a
campaign, whose overview map is the region: the journey, a token placed and
stationed at a village, and the fog round it all land on the region's sheet.
The campaign lays the region out as its table with a 3-mile hex grid, and the
tabletop's ruler reads the region's true miles.
"""
import json
import re
import shutil

import pytest
from playwright.sync_api import expect
from test_standalone_scene_flow import studio_frame

from e2e.browser_helpers import decline_campaign_clock

pytestmark = pytest.mark.e2e

BRIEF = "a green county of farms and rivers"


@pytest.fixture(autouse=True)
def region_journey_outputs(atlas_server, isolated_library):
    """Remove this journey's generated files after its browser closes."""
    from conftest import _stop_active_jobs
    from world.manager import rebuild_index

    worlds = atlas_server.data_root / "worlds"
    scenes = atlas_server.data_root / "scenes"
    before = {path.name for path in worlds.iterdir()}
    scenes_before = {path.name for path in scenes.iterdir()} if scenes.exists() else set()
    yield
    with atlas_server.request_lifecycle.quiesce():
        leaked = _stop_active_jobs()
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path)
        if scenes.exists():
            for path in scenes.iterdir():
                if path.is_dir() and path.name not in scenes_before:
                    shutil.rmtree(path)
        rebuild_index()
    if leaked:
        pytest.fail(f'This journey left active jobs (cancelled them): {leaked}', pytrace=False)


@pytest.mark.viewports('desktop', reason='a real region build is the point; one viewport is enough')
@pytest.mark.merge_on_demand
def test_a_region_world_travels_and_plays_on_its_region(atlas_page):
    _journey(atlas_page)


def _region_world(atlas_page, brief=BRIEF, seed=None, *, site_index=0):
    """Build a Standard 50 × 50 mile region from a numbered brief match.

    The first site and a fresh host seed suit a general journey. A journey
    that exercises specific terrain can pin both the seed and the site.
    """
    page = atlas_page.page
    if seed is not None:
        def pinned(route):
            body = json.loads(route.request.post_data or "{}")
            route.continue_(post_data=json.dumps({**body, "seed": int(seed)}))
        page.route("**/api/region-world/host", pinned)
    atlas_page.open_workspace("create", "explorer")
    page.get_by_role("button", name="A region as its own world").click()
    page.locator("#create-region").wait_for(state="visible")
    page.locator('#region-size-options input[value="50mi"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    # The author's own words are folded beneath the sheet's menus (9e46c646).
    # Click to open, never to toggle: a brief kept from an earlier run opens
    # the fold by itself (region-create.js), and a click would shut it.
    if not page.locator("#region-words").evaluate("d => d.open"):
        page.locator("#region-words summary").click()
    page.locator("#region-brief").fill(brief)
    page.locator("#btn-region-find").click()
    cards = page.locator("#region-candidates .region-candidate")
    site = cards.nth(site_index)
    site.wait_for(state="visible", timeout=400_000)
    site.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        # The viewer loads with the World workspace, which a region build reaches
        # only once the region opens (the host planet is never shown, ecaaefac8).
        "() => window.AtlasContinentMaps?.instance?.current()?.home === true", timeout=400_000)


def _matches_post(response, endpoint, **fields):
    request = response.request
    if request.method != "POST" or not response.url.endswith(endpoint):
        return False
    payload = request.post_data_json
    return all(payload.get(key) == value for key, value in fields.items())


def _journey(atlas_page):
    page = atlas_page.page
    _region_world(atlas_page)

    # Travel opens on the region, its own places in From and To.
    atlas_page.open_fixture_journey_setup()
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
        if (a.id !== b.id && d >= 3 && d <= 15) return [a.id, b.id, d, a.name, b.name];
      }
      return null;
    }""")
    assert pair, "two villages a walk apart"
    start, end, straight_km, start_name, end_name = pair
    page.locator("#travel-start").select_option(start)
    page.locator("#travel-end").select_option(end)
    page.locator("#travel-mode").select_option("foot")
    # The suggested journey may still be returning when we start our own.
    with page.expect_response(
            lambda response: _matches_post(response, "/weather-year/route", scope="region",
                                           mode="foot", start_name=start_name, end_name=end_name),
            timeout=60_000) as weather:
        with page.expect_response(
                lambda response: _matches_post(response, "/travel/route", scope="region",
                                               mode="foot", start_id=start, end_id=end,
                                               profile="balanced")) as answer:
            page.locator("#travel-solve").click()
    result = answer.value.json()
    # The journey's weather: the planet's year on the region's own ground.
    reading = weather.value.json()
    assert weather.value.ok and reading["available"], reading.get("note")
    assert all("region_offset_c" in row for row in reading["chosen"]["timeline"])
    # Shown beside the journey: its verdict, the year's sweep, its days.
    expect(page.locator("#travel-weather")).to_be_visible()
    expect(page.locator("#travel-weather .travel-weather-verdict")).not_to_be_empty()
    expect(page.locator("#travel-weather-timeline li").first).to_be_attached()
    expect(page.locator("#travel-weather-note")).to_contain_text("region’s own ground")
    assert result["scope"] == "region" and result["travel_hours"] > 0
    # Plausible: longer than the crow flies, walked at a walker's pace.
    assert straight_km * 0.95 <= result["distance_km"] <= straight_km * 2.5 + 2
    assert 1.5 <= result["distance_km"] / result["travel_hours"] <= 5.6
    hours = page.locator("[data-travel-hours]")
    expect(hours).to_contain_text(re.compile(r"hours|minutes"))
    expect(page.locator("[data-travel-days]")).to_contain_text("days")
    # The route is a vector line on the region's own sheet (data-sheet names
    # the picture once it has arrived).
    expect(page.locator("#travel-route-overlay polyline.travel-route-line").first).to_be_attached()
    page.wait_for_function("""() => {
      const image = document.getElementById('travel-map-image');
      return image.complete && image.naturalWidth > 0
        && (image.dataset.sheet || '').includes('region-world/sheet');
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
    # Trade road: the route options are the planet's, on the region's roads.
    if not page.locator("#travel-profile").is_visible():
        page.locator("#travel-assumptions summary").click()
    expect(page.locator("#travel-profile option")).to_have_count(4)
    page.locator("#travel-profile").select_option("trade")
    with page.expect_response(
            lambda response: _matches_post(response, "/travel/route", scope="region",
                                           mode="foot", start_id=start, end_id=end,
                                           profile="trade")) as answer:
        page.locator("#travel-solve").click()
    traded = answer.value.json()
    assert traded["profile"] == "trade" and traded["travel_hours"] > 0
    expect(page.locator("#travel-subtitle")
           ).to_contain_text("Trade road")
    expect(page.locator("#travel-save-campaign")).to_be_enabled()

    # A scene at the destination: the region's village, the journey from the other.
    book = "Region journey"
    page.locator("[data-travel-write-scene]").click()
    expect(page.locator("#scene-start-confirm")).to_be_enabled()
    expect(page.locator("#scene-start-place")).to_contain_text(f"regionplaces:{end}")
    expect(page.locator("#scene-start-travel-mode")).to_have_value("foot")
    expect(page.locator("#scene-start-travel-profile")).to_have_value("trade")
    page.locator("#scene-start-book").select_option("")
    page.locator("#scene-start-book-new").fill(book)
    page.locator("#scene-start-chapter-new").fill("Arrival")
    page.locator("#scene-start-confirm").click()
    expect(page.locator("#scene-start-modal")).to_be_hidden()
    manifest = json.loads((atlas_page.world_dir_now() / "codex" / "novels" / book / "manuscript.json").read_text())
    card, = manifest["chapters"][0]["scenes"]
    assert (card["location_id"], card["journey_from_id"]) == (f"regionplaces:{end}", f"regionplaces:{start}")
    assert (card["travel_mode"], card["travel_profile"]) == ("foot", "trade")
    atlas_page.open_workspace("world", "travel")
    expect(page.locator("#travel-save-campaign")).to_be_enabled()

    # The journey goes to a campaign, which then lays the region out as its table.
    page.locator("#travel-save-campaign").click()
    expect(page.locator("#text-input-title")).to_have_text("Save journey to campaign")
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and "/campaigns" in response.url):
        page.locator("#text-input-submit").click()
    decline_campaign_clock(page)
    page.locator("#tab-campaign.active").wait_for(state="visible")
    _overview(atlas_page, start, end)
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
    # Whole cells as near three miles as fill the region's width exactly.
    assert table["unit"] == "mi" and abs(table["cell_size"] - 3) <= 0.3
    assert table["region_share"][0] == pytest.approx(1.0, abs=2e-3)

    # The tabletop, in its own tab of the window: the region with its grid,
    # the ruler in true miles.
    table_frame = studio_frame(atlas_page, "tabletop")
    expect(table_frame.locator("#tabletop-sheet")).to_be_visible(timeout=60_000)
    table_frame.wait_for_function("document.getElementById('tabletop-map').naturalWidth>0")
    expect(table_frame.locator("#tabletop-scale")).to_contain_text(f"{table['cell_size']:g} mi per cell")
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


def _plate_point(box, at):
    """A region place's frame fraction on the overview's 1000 x 500 plate."""
    return ((box["left"] + at[0] * box["width"]) * 1000, (box["top"] + at[1] * box["height"]) * 500)


def _translate(locator):
    x, y = re.search(r"translate\(([-\d.]+) ([-\d.]+)\)", locator.get_attribute("transform")).groups()
    return float(x), float(y)


def _overview(atlas_page, start, end):
    """The campaign's overview map on a region world is the region: the
    region's sheet, the saved journey from village to village on it, a token
    placed there and stationed at the other village, and fog round it at the
    region's scale."""
    page = atlas_page.page
    page.wait_for_function("""() => {
      const image = document.getElementById('campaign-map-image');
      return (image.getAttribute('src') || '').includes('region-world/sheet')
        && image.complete && image.naturalWidth > 0;
    }""", timeout=60_000)
    expect(page.locator("#campaign-player-map option")).to_have_count(4)
    catalog = page.evaluate("() => state.travelCatalog")
    assert catalog["scope"] == "region"
    places = {row["id"]: row for row in catalog["places"]}
    box = page.evaluate("() => AtlasCampaignRegion.plate(state).box")
    # The sheet fills the region's box on the plate, not the whole plate.
    image = page.locator("#campaign-map-image").bounding_box()
    canvas = page.locator("#campaign-map-overlay").bounding_box()
    assert abs(image["width"] - canvas["width"] * box["width"]) < 2
    assert abs(image["height"] - canvas["height"] * box["height"]) < 2
    # The journey starts at the first village where the region's sheet has it.
    line = page.locator("#campaign-map-overlay polyline.campaign-track-line").first
    first = [float(v) for v in line.get_attribute("points").split()[0].split(",")]
    sx, sy = _plate_point(box, places[start]["at"])
    assert abs(first[0] - sx) < 2 and abs(first[1] - sy) < 2, (first, sx, sy)

    # A token placed on the first village stands there in the campaign.
    page.get_by_role("button", name="Place a token", exact=True).click()
    layer = page.locator("#campaign-table-layer")
    layer.scroll_into_view_if_needed()
    bounds = layer.bounding_box()
    layer.click(position={"x": bounds["width"] * sx / 1000, "y": bounds["height"] * sy / 500})
    page.locator("#campaign-table-status").filter(has_text="Token placed.").wait_for(state="visible")

    def campaign():
        data = json.loads((atlas_page.world_dir_now() / "campaigns.json").read_text())
        return next(row for row in data["campaigns"] if row["id"] == data["active_id"])

    token, = campaign()["tokens"]
    km = catalog["frame"]["cell_km"] * catalog["frame"]["width"] / (box["width"] * 1000)
    near = page.evaluate("""([lon, lat]) => AtlasCampaignRegion.plate(state).project(lon, lat)""",
                         [token["lon"], token["lat"]])
    assert abs(near["x"] - sx) * km < 1.0 and abs(near["y"] - sy) * km < 1.0

    # Stationed at the other village from the region panel, its mark moves there.
    page.locator("#campaign-region-token").evaluate(
        "(select, id) => { select.value = id; select.dispatchEvent(new Event('change')); }", token["id"])
    page.locator("#campaign-region-place").evaluate("(select, id) => { select.value = id; }", end)
    page.locator("#campaign-region-station").click()
    expect(page.locator("#campaign-region-status")).to_contain_text("is stationed at")
    ex, ey = _plate_point(box, places[end]["at"])
    mark = page.locator(f'#campaign-table-layer g[data-campaign-token="{token["id"]}"]')
    page.wait_for_function(r"""([id, x, y]) => {
      const mark = document.querySelector(`#campaign-table-layer g[data-campaign-token="${id}"]`);
      const at = /translate\(([-\d.]+) ([-\d.]+)\)/.exec(mark?.getAttribute('transform') || '');
      return at && Math.abs(Number(at[1]) - x) < 1.5 && Math.abs(Number(at[2]) - y) < 1.5;
    }""", arg=[token["id"], ex, ey])
    assert abs(_translate(mark)[0] - ex) < 1.5

    # Fog round it, a region's few kilometres, not a planet's hundreds.
    page.locator("#campaign-table-panel summary", has_text="Fog on the players' map").click()
    page.locator("#campaign-fog-enabled").check()
    page.locator("#campaign-table-status").filter(has_text="Fog is on").wait_for(state="visible")
    expect(page.locator("#campaign-fog-radius")).to_have_value("5")
    page.locator("#campaign-fog-around").click()
    page.locator("#campaign-table-status").filter(has_text="Revealed 5 km").wait_for(state="visible")
    ring = page.locator("#campaign-fog-layer mask polygon").last
    xs = [float(pair.split(",")[0]) for pair in ring.get_attribute("points").split()]
    across_km = (max(xs) - min(xs)) * km
    assert 8.5 <= across_km <= 10.5, across_km
    assert abs((max(xs) + min(xs)) / 2 - ex) < 2
