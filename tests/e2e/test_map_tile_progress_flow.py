"""YT14: the World map says on the map itself that a layer's tiles are coming.

A tester's "Show on map" for temperature cells took ~50 s with no sign on
screen, and a zoom outran its sharper tiles in silence. The tile requests are
held here, so the slow server is certain rather than hoped for.
"""
import re

import pytest

pytestmark = pytest.mark.e2e

PROGRESS = "#map-tile-progress"
TEMPERATURE_TILES = re.compile(r"/map-tile\?.*view=temperature")
SHARP = """() => state.mapViewportDrawing?.view === 'temperature'
  && !state.mapDetailPending && !state.mapDetailDebounceTimer
  && document.querySelector('.map-sharp-layer .map-sharp-tile')"""


def _hold(page):
    held = []

    def hold(route):
        held.append(route)
    page.route(TEMPERATURE_TILES, hold)
    return held


def _release(page, held):
    page.unroute(TEMPERATURE_TILES)
    for route in held:
        try:
            route.continue_()
        except Exception:  # noqa: BLE001 - a request the page has since aborted
            pass


def _label(page):
    return page.locator(f"{PROGRESS} .map-tile-progress-label").inner_text()


def test_a_slow_layer_says_it_is_drawing_then_goes_when_its_tiles_are_in(atlas_page, tmp_path):
    page = atlas_page.page
    atlas_page.failures.ignore_navigation_aborts = True
    atlas_page.open_fixture_world()
    title = page.evaluate("""() => {
      const view = state.mapCatalog.find(v => v.id === 'temperature');
      return view?.available && view.resolution?.tiles
        ? (AtlasInterfaceLanguage?.t?.(view.title) ?? view.title) : null;
    }""")
    assert title, "the fixture world draws Temperature as tiles"
    box = page.locator(PROGRESS)
    assert not box.is_visible()

    page.emulate_media(reduced_motion="reduce")
    held = _hold(page)
    page.evaluate("selectMapView('temperature')")
    box.wait_for(state="visible", timeout=10_000)
    assert box.get_attribute("data-kind") == "drawing"
    assert box.get_attribute("role") == "status"
    assert _label(page) == f"Drawing {title}…"
    count = page.locator(f"{PROGRESS} .map-tile-progress-count").inner_text()
    assert re.fullmatch(r"0 of \d+ tiles", count), count
    # Nothing in yet, and a while: the first time is said to be slow, and the
    # bar waits still rather than sweeping (reduced motion).
    page.wait_for_function(
        """() => document.querySelector('#map-tile-progress .map-tile-progress-label')
          .textContent.startsWith('Preparing the map')""", timeout=10_000)
    assert "is-waiting" in box.get_attribute("class")
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "waiting.png"))
    assert page.evaluate("""() => getComputedStyle(document.querySelector(
      '#map-tile-progress .map-tile-progress-bar > span')).animationName""") == "none"
    # It never takes the pointer from the map under it.
    assert page.evaluate(f"getComputedStyle(document.querySelector('{PROGRESS}')).pointerEvents") == "none"

    _release(page, held)
    page.wait_for_function(SHARP, timeout=90_000)
    box.wait_for(state="hidden", timeout=10_000)

    # A zoom over the tiles on screen is sharpening them, not a new drawing.
    held = _hold(page)
    page.evaluate("state.mapZoom = 4; updateMapTransform()")
    box.wait_for(state="visible", timeout=10_000)
    assert box.get_attribute("data-kind") == "sharpening"
    assert _label(page) == "Sharpening…"
    page.locator("#map-viewport").screenshot(path=str(tmp_path / "sharpening.png"))
    _release(page, held)
    page.wait_for_function(SHARP + " && state.mapViewportDrawing.zoom === 4", timeout=90_000)
    box.wait_for(state="hidden", timeout=10_000)
