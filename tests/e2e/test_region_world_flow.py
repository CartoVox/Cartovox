"""A region world, from Create to its home map and its Library card
(docs/region-worlds.md, R2).

Create › A region: 50 × 50 miles at Standard detail, with a short brief.
Find places builds the host planet (a Sketch world) and shows the places on
it that fit, each a preview cut from the planet. Building the first one makes
it the world's home map: the world opens on the region in the continent
viewer, "Planet" in its scope switch, a click reads a fine cell, and the
Library card says "Region · 50 × 50 mi" with the region's own picture.
"""
import shutil

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout

pytestmark = pytest.mark.e2e

BRIEF = "a cold coastal kingdom of fjords and pine forest"


def _nothing_clipped(page, selector):
    """No text cut off in the controls and labels under ``selector``."""
    clipped = page.evaluate("""selector => [...document.querySelectorAll(
        `${selector} button, ${selector} label, ${selector} dd, ${selector} strong`)]
      .filter(node => node.offsetParent && getComputedStyle(node).display !== 'inline'
        && (node.scrollWidth > node.clientWidth + 1
        || node.scrollHeight > node.clientHeight + 1))
      .map(node => node.textContent.trim())""", selector)
    assert clipped == []


@pytest.mark.viewports('desktop', reason='two real builds are the point; one viewport is enough')
def test_a_region_is_described_chosen_built_and_opened_as_the_home_map(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        # The host planet and its region are this journey's own: delete them.
        from world.manager import rebuild_index
        for path in worlds.iterdir():
            if path.is_dir() and path.name not in before:
                shutil.rmtree(path, ignore_errors=True)
        rebuild_index()


def _journey(atlas_page):
    page = atlas_page.page
    atlas_page.open_workspace("create", "explorer")
    page.locator("#create-start-question").filter(
        has_text="How do you want to begin?").wait_for(state="visible")
    page.get_by_role("button", name="A region of my own").click()
    page.locator("#create-start-question").filter(
        has_text="What is this world for?").wait_for(state="visible")
    page.get_by_role("button", name="Writing and world building").click()

    # Describe: the sheet replaces the seed search; the size and detail are
    # chosen, each level says what it costs on this machine.
    sheet = page.locator("#create-region")
    sheet.wait_for(state="visible")
    assert page.locator("#create-workspace").is_hidden()
    page.locator('#region-size-options input[value="50mi"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    page.locator("#region-brief").fill(BRIEF)
    page.locator("#region-reading").filter(has_text="cold").wait_for(state="visible")
    assert "on a coast" in page.locator("#region-reading").inner_text()
    standard = page.locator('#region-level-options [data-level="standard"]')
    standard.locator(".region-level-estimate").filter(has_text="on disk").wait_for()
    assert "40 m cells" in standard.inner_text()
    assert page.locator('#region-level-options [data-level="ultra"]').inner_text().count("5.0 m")
    _nothing_clipped(page, "#create-region")

    # Choose a place: the host planet is built, then the places that fit.
    page.locator("#btn-region-find").click()
    cards = page.locator("#region-candidates .region-candidate")
    cards.first.wait_for(state="visible", timeout=400_000)
    assert 6 <= cards.count() <= 12
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")
    first = cards.first
    assert "match" in first.inner_text() and "cold" in first.inner_text()
    _nothing_clipped(page, "#region-candidates")

    # Build the first: the world opens on its region.
    first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    assert "50 × 50 mi" in page.locator("#region-build-facts").inner_text()
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => AtlasContinentMaps.instance.current()?.home === true", timeout=400_000)
    page.locator("#tab-studio.active").wait_for(state="visible")
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)
    assert page.locator("#continent-scope-world").inner_text() == "Planet"
    _nothing_clipped(page, "#continent-bar")

    # The distance scale measures the region's own frame: a 50-mile region
    # fitted to the screen reads a few km, not the planet's thousands.
    page.wait_for_function("""() => {
      const scale = document.getElementById('map-distance-scale');
      return scale && !scale.hidden && Number(scale.dataset.km) > 0;
    }""")
    scale = page.locator("#map-distance-scale")
    fitted = float(scale.get_attribute("data-km"))
    assert 0.5 <= fitted <= 50, fitted
    assert scale.locator(".map-distance-label").inner_text().endswith((" km", " m", " mi", " ft"))
    page.evaluate("() => AtlasContinentMaps.instance.zoomBy(8)")
    page.wait_for_function("""fitted => Number(document.getElementById('map-distance-scale')
      .dataset.km) < fitted / 2""", arg=fitted)

    # The region's surface and life (R3): natural colour from the bar.
    page.locator("#continent-view-select").select_option("natural_colour")
    page.wait_for_function("""() => {
      const stage = document.getElementById('continent-stage');
      return stage && stage.dataset.view === 'natural_colour'
        && stage.getAttribute('aria-busy') === 'false';
    }""", timeout=60_000)

    # A click reads the fine cell, what of it is simulated, its biome and
    # soil on land, and its world cell.
    # The realm's name stands across the middle and a name opens its card,
    # so the ground is clicked where no name stands.
    box = page.locator("#continent-canvas").bounding_box()
    for fx, fy in ((0.5, 0.5), (0.3, 0.7), (0.7, 0.3), (0.2, 0.2), (0.8, 0.8)):
        page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        try:
            page.wait_for_function(
                "() => document.getElementById('cell-inspector-body')?.dataset.continentCell",
                timeout=8_000)
            break
        except PlaywrightTimeout:
            page.keyboard.press("Escape")
    else:
        raise AssertionError("No click on the region read a fine cell")
    reading = page.locator("#cell-inspector-body").inner_text()
    assert "region map" in reading and "Height" in reading and "Detail" in reading
    assert "world cell it lies in" in reading.lower()
    if "Land" in reading.split("Height")[0]:
        assert "Soil" in reading

    # Planet shows the host world; the chip goes back to the region.
    page.locator("#continent-scope-world").click()
    page.wait_for_function("() => !AtlasContinentMaps.instance.isOpen()")
    page.locator("#region-home-chip").click()
    page.wait_for_function("() => AtlasContinentMaps.instance.current()?.home === true")

    # World overview describes the region, not its hidden host planet: its
    # area, detail, places, realm, waters and year; no continents, no
    # planet's Sketch note, no offer to rebuild the planet finer.
    dashboard = atlas_page.open_world_panel()
    dashboard.locator(".dashboard-region-facts").wait_for()
    said = dashboard.inner_text().lower()
    for term in ("area", "detail", "settlements", "rivers and lakes", "climate"):
        assert term in said, term
    assert "40 m cells" in said and "town" in said
    assert "continent" not in said and "coarse by design" not in said, said
    assert "rebuild at full simulation resolution" not in said, said
    assert page.locator("#world-realms").count() == 0
    assert "sketch" not in said and "441 settlements" not in said, said
    _nothing_clipped(page, "#world-dashboard .dashboard-region-facts")

    # The Library card says it is a region, and shows it and what it holds.
    world_id = page.evaluate("() => state.activeWorldId")
    atlas_page.open_workspace("home", "archive")
    card = page.locator(".world-card").filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first
    card.locator(".card-region").filter(has_text="Region · 50 × 50 mi").wait_for()
    assert "region-world/picture" in (card.locator("img").first.get_attribute("src") or "")
    details = card.locator(".card-details").first.inner_text().lower()
    assert "standard · 40 m cells" in details and "village" in details
    assert "continent" not in details and "m km²" not in details
    # So does Continue, the Library's hero, for the world last open.
    hero = page.locator("#library-continue")
    hero.locator(".library-continue-figures").wait_for()
    figures = hero.locator(".library-continue-figures").inner_text().lower()
    assert "settlements" in figures and "climate" in figures and "continents" not in figures
    assert "sketch" not in hero.inner_text().lower()
    assert "sketch" not in card.inner_text().lower()
    _nothing_clipped(page, "#library-continue")
