"""The grid on a continent map (the owner, 5 November 2026: "add grid lines
to continent and region maps too").

A line marked on the World map's grid is the world's: opened on one of its
continents, the World map's Grid button turns on the continent's own grid,
traced through its frame, at 1° when asked; the Lines popover there is the
same list, with the world's tropics and polar circles; Measure distance
measures on the continent; and the Large map starts with its graticule.
"""
import json
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_continent_map_flow import _nothing_clipped
from tests.e2e.map_shell import GRID

pytestmark = pytest.mark.e2e

WORLD_ID = "world_continent_grid_journey"
WORLD_NAME = "Continent Grid Journey"


def _build_world():
    """A Sketch world with its smallest continent generated."""
    import dataclasses
    from e2e.prebuilt import build_world
    from world.continent_generation import generate
    from world.continent_views import _frame
    from world.continents import list_continents
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=11,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rows = list_continents(str(world_dir))["continents"]
    smallest = min(rows, key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    if smallest["status"] != "generated":
        generate(str(world_dir), smallest["number"])
    rebuild_index()
    return world_dir, smallest["number"], _frame(str(world_dir), smallest["number"]).lat0


def _drawn(page):
    page.wait_for_function(
        """() => {
          const stage = document.getElementById('continent-stage');
          return stage && !stage.hidden && stage.getAttribute('aria-busy') === 'false';
        }""", timeout=60_000)


@pytest.fixture
def continent_grid_world(atlas_server, isolated_library):
    """Remove the owned world after browser teardown has captured and closed."""
    from world.manager import rebuild_index
    from world.paths import worlds_root

    world_dir = Path(worlds_root()) / WORLD_ID
    try:
        yield _build_world()
    finally:
        with atlas_server.request_lifecycle.quiesce():
            if world_dir.exists():
                shutil.rmtree(world_dir)
            rebuild_index()


@pytest.mark.viewports('desktop', 'compact', reason='a real continent build; the bar is checked at a phone width too')
def test_a_world_line_and_a_1_degree_grid_on_a_continent(continent_grid_world, atlas_page):
    world_dir, number, lat0 = continent_grid_world
    _journey(atlas_page, world_dir, number, round(lat0, 1))


def _journey(atlas_page, world_dir, number, latitude):
    page = atlas_page.page
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{WORLD_ID}"]').click()
    page.locator("#tab-studio.active").wait_for(state="visible", timeout=240_000)
    atlas_page.wait_for_map_ready()
    page.wait_for_function("() => Boolean(state.mapPresentation?.parallels)")

    # The World map's grid: a line of the author's own across the continent.
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-viewport > .map-grid-card:not(.continent-grid) .map-grid-lines-toggle").click()
    world_panel = page.locator("#map-grid-lines-panel")
    world_panel.locator("input.map-grid-degrees").fill(str(latitude))
    world_panel.locator("input.map-grid-name").fill("Home parallel")
    world_panel.get_by_role("button", name="Add line").click()
    world_panel.locator(".map-grid-line-name", has_text="Home parallel").wait_for(state="visible")

    # The continent: the World map's grid card steps aside for its own.
    page.wait_for_function("() => window.AtlasContinentMaps?.instance")
    page.evaluate(f"AtlasContinentMaps.instance.openContinent({number})")
    _drawn(page)
    assert page.locator("#map-viewport > .map-grid-card:not(.continent-grid)").is_hidden()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    card = page.locator("#continent-grid")
    card.wait_for(state="visible")
    assert page.locator(GRID).get_attribute("aria-pressed") == "true"
    assert page.locator("#continent-grid").is_visible()
    offered = page.locator("#continent-grid-size option").evaluate_all("nodes => nodes.map(n => n.value)")
    assert "1" in offered
    page.locator("#continent-grid-size").select_option("1")
    # Drawn at 1°, or thinned to a readable spacing and said so.
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      const note = document.querySelector('#continent-grid .map-grid-note')?.textContent || '';
      return stage.dataset.gridStep === '1' || /zoom in for 1°/.test(note);
    }""")
    page.locator("#btn-zoom-in").click()
    page.locator("#btn-zoom-in").click()
    page.wait_for_function("() => document.getElementById('continent-stage').dataset.gridStep === '1'")
    assert int(page.locator("#continent-stage").get_attribute("data-grid-lines")) > 4

    # The Lines popover is the world's: the World map's line, and the tropics.
    card.locator(".map-grid-lines-toggle").click()
    panel = page.locator("#continent-grid-lines-panel")
    panel.wait_for(state="visible")
    panel.locator(".map-grid-line-name", has_text="Home parallel").wait_for(state="visible")
    page.wait_for_function("() => Number(document.getElementById('continent-stage').dataset.gridMarks) >= 1")
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/worlds/{WORLD_ID}/presentation")
    ) as saved_parallels:
        panel.get_by_label("Tropics and polar circles").check()
    response = saved_parallels.value
    assert response.ok, response.status
    assert response.json()["graticule"]["parallels"] is True
    saved = json.loads((world_dir / "presentation.json").read_text())
    assert saved["graticule"]["parallels"] is True
    assert [line["name"] for line in saved["graticule"]["lines"]] == ["Home parallel"]
    page.locator("#btn-export-dropdown").click()
    expect(page.locator("#continent-export-items")).to_be_visible()
    expect(page.locator(".map-export-grid")).to_contain_text("1°")
    expect(card).to_be_hidden()
    page.keyboard.press("Escape")
    expect(panel).to_be_visible()
    expect(page.locator("#continent-grid-size")).to_have_value("1")
    _nothing_clipped(page, "#continent-grid")
    for card in (page.locator("#continent-grid"), panel):
        assert card.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    box = panel.bounding_box()
    width = page.evaluate("window.innerWidth")
    assert box["x"] >= 0 and box["x"] + box["width"] <= width + 0.5, (box, width)

    # Measure distance from the popover measures on the continent.
    panel.get_by_role("button", name="Measure distance").click()
    page.locator("#continent-measure").wait_for(state="visible")
    # Two points of the map itself, clear of the bar (a phone's bar spans it).
    spots = page.evaluate("""() => {
      const canvas = document.getElementById('continent-canvas');
      const box = canvas.getBoundingClientRect();
      const out = [];
      for (let fy = 0.9; fy > 0.1 && out.length < 2; fy -= 0.05) {
        for (let fx = 0.3; fx < 0.8 && out.length < 2; fx += 0.2) {
          const x = box.left + box.width * fx, y = box.top + box.height * fy;
          if (document.elementFromPoint(x, y) === canvas) out.push([x, y]);
        }
      }
      return out;
    }""")
    assert len(spots) == 2, spots
    for x, y in spots:
        page.mouse.click(x, y)
    page.wait_for_function("() => Number(document.getElementById('continent-stage').dataset.measureKm) > 0")
    assert "over 2 points" in page.locator("#continent-measure-total").inner_text()
    _nothing_clipped(page, "#continent-measure")
    # One × in the header closes it, as the World map's Measure does; no
    # Done button (owner, 20 Dec). Esc stops measuring too.
    measure = page.locator("#continent-measure")
    assert measure.get_by_role("button", name="Done", exact=True).count() == 0
    close = measure.locator(".continent-measure-head").get_by_role("button", name="Close measuring")
    assert close.inner_text() == "×"
    close.click()
    measure.wait_for(state="hidden")
    if not panel.is_visible():
        page.locator("#continent-grid .map-grid-lines-toggle").click()
    panel.get_by_role("button", name="Measure distance").click()
    measure.wait_for(state="visible")
    page.keyboard.press("Escape")
    if measure.is_visible():
        page.keyboard.press("Escape")   # the Lines popover steps back first
    measure.wait_for(state="hidden")

    # The Large map starts with the graticule while the grid is on.
    page.evaluate("AtlasContinentMaps.instance.openLargeMap()")
    page.locator('#continent-export input[data-large-map-layer][value="graticule"]').wait_for(state="attached")
    assert page.locator('#continent-export input[data-large-map-layer][value="graticule"]').is_checked()

    # Back on the World map its own Grid button says its own grid's state.
    page.keyboard.press("Escape")
    page.evaluate("AtlasContinentMaps.instance.close()")
    assert page.locator("#btn-map-grid").get_attribute("aria-pressed") == "true"


@pytest.mark.viewports('desktop', reason='one real continent and region cover the shared hex controls')
def test_playable_hex_grids_and_exports_follow_each_closer_map(continent_grid_world, atlas_page, tmp_path):
    from urllib.parse import parse_qs, urlsplit
    import zipfile

    from PIL import Image
    from world.continent_views import _frame
    from world.region_generation import generate
    from world.region_maps import create_region

    world_dir, number, _ = continent_grid_world
    frame = _frame(str(world_dir), number)
    region = create_region(str(world_dir), {"kind": "centre", "lat": frame.lat0, "lon": frame.lon0,
                           "width": 50, "height": 50, "unit": "mi"}, "Hex crawl region")["id"]
    generate(str(world_dir), region, "standard")
    page = atlas_page.page
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{WORLD_ID}"]').click()
    atlas_page.wait_for_map_ready()
    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("Hex width")
    page.locator('.cmdk-row[data-cmd-id="view:hex-width"]').click()
    expect(page.locator("#continents-panel")).to_be_visible()
    page.evaluate("number => AtlasContinentMaps.instance.openContinent(number)", number)
    _drawn(page)
    expect(page.locator("#continent-hex-width")).to_be_focused()

    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("hex")
    page.get_by_role("option", name="Hex grid Map appearance", exact=True).click()
    expect(page.locator("#continent-grid")).to_be_visible()
    mode = page.locator("#continent-grid-mode")
    preset = page.locator("#continent-hex-preset")
    size = page.locator("#continent-hex-width")
    expect(mode).to_have_value("hex")
    assert preset.locator("option").all_text_contents() == ["2 km", "5 km", "10 km", "20 km", "40 km", "Custom"]
    preset.select_option("2")
    stage = page.locator("#continent-stage")
    expect(stage).to_have_attribute("data-grid-step", "2")

    page.evaluate("() => atlasAppSettings.set({appearance: {units: 'imperial'}})")
    expect(preset.locator("option").first).to_have_text("1 mi")
    assert preset.locator("option").all_text_contents() == ["1 mi", "3 mi", "6 mi", "12 mi", "24 mi", "Custom"]
    expect(stage).to_have_attribute("data-grid-step", "2")
    preset.select_option("24")
    expect(stage).to_have_attribute("data-grid-step", "38.624256")
    page.locator("#btn-export-dropdown").click()
    folded = page.locator(".map-export-grid")
    expect(folded).to_contain_text("24 mi")
    folded.click()
    expect(page.locator("#continent-export-items")).to_be_hidden()
    expect(size).to_be_focused()
    expect(stage).to_have_attribute("data-grid-step", "38.624256")

    page.evaluate("id => AtlasContinentMaps.instance.openRegion(id, 'standard')", region)
    _drawn(page)
    page.keyboard.press("ControlOrMeta+k")
    page.locator(".cmdk-input").fill("Hex size")
    page.locator('.cmdk-row[data-cmd-id="view:hex-width"]').click()
    expect(size).to_be_focused()
    preset.select_option("3")
    expect(stage).to_have_attribute("data-grid-step", "4.828032")
    page.wait_for_function("Number(document.getElementById('continent-stage').dataset.gridLines) > 0")
    preset.select_option("custom")
    size.fill("2.5")
    size.press("Tab")
    expect(stage).to_have_attribute("data-grid-step", "4.02336")
    preset.select_option("1")

    def download(fmt, filename, route):
        page.locator("#continent-hex-export").click()
        dialog = page.locator("#hexcrawl-modal")
        expect(dialog).to_be_visible()
        expect(page.locator("#hexcrawl-size")).to_have_value("1.609344")
        expect(page.locator("#hexcrawl-region")).to_have_value("view")
        page.locator("#hexcrawl-format").select_option(fmt)
        page.locator("#hexcrawl-pixels").select_option("2048")
        with page.expect_request(lambda r: route in r.url and "preview" not in r.url) as sent, \
                page.expect_download(timeout=120_000) as saved:
            page.locator("#btn-hexcrawl-export").click()
        target = tmp_path / filename
        saved.value.save_as(str(target))
        expect(dialog).to_be_hidden()
        query = parse_qs(urlsplit(sent.value.url).query)
        assert query["size_km"] == ["1.609344"]
        assert 0 < float(query["north"][0]) - float(query["south"][0]) < 2
        assert 0 < float(query["east"][0]) - float(query["west"][0]) < 2
        return target

    with Image.open(download("png", "closer.png", "/export/hexcrawl?")) as image:
        assert json.loads(image.text["cartovox:hexmap"])["size_km"] == 1.609344
    with zipfile.ZipFile(download("dd2vtt", "closer.zip", "/export/vtt-map?")) as bundle:
        assert json.loads(bundle.read("hexes.json"))["size_km"] == 1.609344
    expect(stage).to_have_attribute("data-subject", "region")
    expect(stage).to_have_attribute("data-grid-step", "1.609344")
    mode.select_option("square")
    expect(stage).to_have_attribute("data-grid-mode", "square")
