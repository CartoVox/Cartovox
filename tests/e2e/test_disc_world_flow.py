"""A disc world, from Create to its home map (docs/design/disc-worlds.md).

Create › A disc world: 2,000 km across at Standard detail, with the words "a
flat disc world with an icy rim". The words choose the sun over the hub (an
icy rim is far from it). Make the disc builds its hidden globe and shows the
one disc on it; Build makes it the world's home map. The disc opens as the
world: no "Show the planet", no projections but its own plane, Esc stays on
it; its grid is rings in km round the hub and spokes; a click reads how far
from the hub a place is; the Library card says it is a disc world.
"""
import os
import shutil

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout

pytestmark = pytest.mark.e2e

#: Where the journey's pictures go when asked for (the lead's review).
SHOTS = os.environ.get("CARTOVOX_DISC_SHOTS")


def _shot(page, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        page.screenshot(path=os.path.join(SHOTS, f"{name}.png"))


def _stage_ready(page, view=None):
    page.wait_for_function("""view => {
      const stage = document.getElementById('continent-stage');
      return stage && !stage.hidden && stage.dataset.subject === 'region'
        && stage.getAttribute('aria-busy') === 'false' && (!view || stage.dataset.view === view);
    }""", arg=view, timeout=90_000)


@pytest.mark.viewports('desktop', reason='a real disc build is the point; one viewport is enough')
def test_a_disc_world_is_described_built_and_opened_as_the_world(atlas_page):
    worlds = atlas_page.server.data_root / "worlds"
    before = {path.name for path in worlds.iterdir()}
    try:
        _journey(atlas_page)
    finally:
        # The disc's globe and its region are this journey's own.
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
    page.get_by_role("button", name="A disc world").first.click()
    page.locator("#create-start-question").filter(
        has_text="What is this world for?").wait_for(state="visible")
    page.get_by_role("button", name="Writing and world building").click()

    # Describe: the region's sheet in its disc shape.
    sheet = page.locator("#create-region")
    sheet.wait_for(state="visible")
    assert sheet.get_attribute("data-region-shape") == "disc"
    assert page.locator("#create-workspace").is_hidden()
    assert page.locator("#region-latitude").is_hidden() and page.locator("#region-coast").is_hidden()
    assert page.locator("#region-size-50mi").is_hidden()
    page.locator('#disc-size-options input[value="2000km"]').check(force=True)
    page.locator('#region-level-options input[value="standard"]').check(force=True)
    assert page.locator("#disc-sun-rim").is_checked()
    # Under a sun circling over the rim the warmest ring is placed, and the
    # sheet says what the disc's climate becomes.
    assert page.locator("#disc-warm").is_visible()
    page.locator("#disc-warm").select_option("middle")
    page.locator("#disc-climate-note").filter(has_text="a warm ring halfway").wait_for()
    page.locator("#disc-warm").select_option("rim")
    # The words choose the disc's settings: an icy rim is far from the sun.
    page.locator("#region-words summary").click()
    page.locator("#region-brief").fill("a flat disc world with an icy rim")
    page.locator("#region-reading").filter(has_text="The sun stands over the hub").wait_for(state="visible")
    page.wait_for_function("() => document.getElementById('disc-sun-hub').checked")
    # A sun standing over the hub always warms the hub.
    page.locator("#disc-warm-field").wait_for(state="hidden")
    standard = page.locator('#region-level-options [data-level="standard"]')
    standard.locator(".region-level-estimate").filter(has_text="on disk").wait_for()
    assert "globe" in page.locator("#region-host-note").inner_text()
    _shot(page, "01-describe")

    # The disc: its globe is built, then the one disc on it.
    page.locator("#btn-region-find").click()
    card = page.locator("#region-candidates .region-candidate")
    card.first.wait_for(state="visible", timeout=400_000)
    assert card.count() == 1
    said = card.first.inner_text()
    assert "at the hub" in said and "at the rim" in said, said
    page.wait_for_function("""() => [...document.querySelectorAll('#region-candidates img')]
      .every(img => img.complete && img.naturalWidth > 0)""")
    assert page.locator("#btn-disc-another").is_visible()
    _shot(page, "02-your-disc")

    card.first.click()
    page.locator('[data-region-stage="build"]').wait_for(state="visible")
    assert "A disc 2,000 km across" in page.locator("#region-build-facts").inner_text()
    page.locator("#btn-region-build").click()
    page.wait_for_function(
        "() => globalThis.AtlasContinentMaps?.instance?.current()?.home === true", timeout=600_000)
    _stage_ready(page)

    # The disc is the world: its globe is never offered.
    disc = page.evaluate("() => AtlasContinentMaps.instance.current().disc")
    assert disc["sun"] == "hub" and disc["diameter_km"] == 2000
    assert page.locator("#continent-scope-world").is_hidden()
    assert page.locator("#continent-projection-select").is_hidden()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    assert page.evaluate("() => AtlasContinentMaps.instance.isOpen()")
    page.locator("#continent-view-select").select_option("natural_colour")
    _stage_ready(page, "natural_colour")
    _shot(page, "03-disc-natural")

    # Day and night is drawn on the disc: under a sun over the hub it is
    # always day, and the explorer says so beside the disc's own picture.
    atlas_page.open_world_tool("#btn-day-night")
    page.locator("#sky-stage.is-disc").wait_for(state="visible")
    page.locator("#sky-disc-note").filter(has_text="always day").wait_for(state="visible")
    assert page.locator("#sky-position").is_hidden()
    _shot(page, "03b-disc-day-night")
    page.locator("#sky-observatory .sky-close").click()
    # The tools that show only the hidden globe are disabled, saying why.
    tectonics = page.locator("#btn-director-audit")
    assert tectonics.get_attribute("aria-disabled") == "true"
    assert "hidden globe" in (tectonics.get_attribute("data-disabled-reason") or "")

    # Its grid: rings round the hub in km, and spokes.
    page.locator("#continent-grid-toggle").check()
    page.wait_for_function("""() => Number(document.getElementById('continent-stage')
      .dataset.gridLines || 0) > 12""")
    options = page.locator("#continent-grid-size option").all_inner_texts()
    assert options and all(text.endswith(" km") for text in options), options
    _shot(page, "04-disc-grid")

    # A reading says how far from the hub a place is.
    box = page.locator("#continent-canvas").bounding_box()
    for fx, fy in ((0.5, 0.5), (0.45, 0.6), (0.6, 0.4), (0.35, 0.35), (0.65, 0.65)):
        page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        try:
            page.wait_for_function(
                "() => document.getElementById('cell-inspector-body')?.dataset.continentCell",
                timeout=8_000)
            break
        except PlaywrightTimeout:
            page.keyboard.press("Escape")
    else:
        raise AssertionError("No click on the disc read a fine cell")
    reading = page.locator("#cell-inspector-body").inner_text()
    assert "km from the hub, bearing" in reading, reading
    assert "°N" not in reading and "°S" not in reading, reading

    # The Library card says it is a disc world.
    world_id = page.evaluate("() => state.activeWorldId")
    atlas_page.open_workspace("home", "archive")
    library_card = page.locator(".world-card").filter(
        has=page.locator(f'[data-world-id="{world_id}"]')).first
    library_card.locator(".card-region").filter(has_text="Disc world · 2,000 km across").wait_for()
