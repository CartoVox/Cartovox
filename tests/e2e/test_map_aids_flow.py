"""Map aids stay where they belong: the grid on the map, the dock off the
Time strip. Both from a Delta V1 tester round (2026-09-26)."""

import re

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e

GRID_FIT = """() => {
  const img = document.getElementById('active-map-img');
  const gridNode = document.querySelector('#map-container .map-grid-overlay');
  if (!img?.complete || !img.naturalWidth || !gridNode?.getClientRects().length) return null;
  const grid = gridNode.getBoundingClientRect(), box = img.getBoundingClientRect();
  const ratio = img.naturalWidth / img.naturalHeight;
  let width = box.width, height = width / ratio;
  if (height > box.height) { height = box.height; width = height * ratio; }
  const plate = {left: box.left + (box.width - width) / 2,
    top: box.top + (box.height - height) / 2, width, height};
  return {dx: Math.abs(grid.left - plate.left), dy: Math.abs(grid.top - plate.top),
    dw: Math.abs(grid.width - plate.width), dh: Math.abs(grid.height - plate.height)};
}"""


def _boxes(page, selectors):
    return page.evaluate("""(selectors) => Object.fromEntries(selectors.map(sel => {
      const node = document.querySelector(sel);
      if (!node || !node.getClientRects().length) return [sel, null];
      const r = node.getBoundingClientRect();
      return [sel, {left: r.left, top: r.top, right: r.right, bottom: r.bottom}];
    }))""", selectors)


def _hover_settled(locator):
    """Point at a control once the popover around it has stopped moving.

    A language change rewrites the key and the popover's words, and the dock
    re-places its popover when they resize (map-dock.js); a scroll dismisses
    a pending tip, its event a frame after the scroll (ui-hints.js, and the
    same helper in tests/test_ui_hints_folding.py). Pointing before either
    lands leaves the pointer off the control or the tip dismissed as it
    arrived: about one run in six at laptop width with larger text.

    The map's detail status sits at the top of the same popover: "Visible
    map sharp" shows once the opened map has sharpened and leaves 1.6 s
    later (map-detail.js hideStatusSoon), lifting every control below it by
    a line. A hover in that window, just after a world opens, lands on the
    control and is left below it a moment later, before its tip is due. A
    detail drawing still under way ends by showing it, so that waits too.
    """
    locator.page.wait_for_function(
        "!state.mapDetailPending && !state.mapDetailStatusTimer"
        " && document.getElementById('map-detail-status')?.classList.contains('hidden') !== false")
    locator.evaluate("""el => new Promise(done => {
      el.scrollIntoView({block: 'nearest'});
      const place = () => {
        const box = el.getBoundingClientRect();
        const out = [box.left, box.top, box.width, box.height, scrollX, scrollY];
        for (let node = el.parentElement; node; node = node.parentElement) {
          out.push(node.scrollLeft, node.scrollTop);
        }
        return out.join();
      };
      // Six frames (about 100 ms) in the same place, so a scroll event or a
      // re-placed popover has had its frame to arrive.
      let last = place(), still = 0;
      const tick = () => {
        const now = place();
        still = now === last ? still + 1 : 0;
        last = now;
        if (still >= 6) done();
        else requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    })""")
    locator.hover()


def _overlap(a, b):
    return not (a["right"] <= b["left"] or b["right"] <= a["left"]
                or a["bottom"] <= b["top"] or b["bottom"] <= a["top"])


POPOVER_TOPS = """() => [...document.querySelectorAll(
  '#map-view-menu > .map-dock-popover > * > :not(#map-detail-status-line),'
  + ' #map-view-menu .world-view-detail > :not(#map-detail-status-line)')]
  .filter(el => el.getClientRects().length)
  .map(el => [el.id || el.className, Math.round(el.getBoundingClientRect().top * 2) / 2])"""


def test_exports_save_a_file_from_this_window(atlas_page):
    """Delta V1 tester: "every time I try to create an svg it does nothing".
    Exports went to window.open, which the desktop app hands to the system
    browser, where there is no CartoVox session. They are fetched and saved
    from the app's own window now."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    opened = []
    page.context.on("page", lambda popup: opened.append(popup.url))
    with page.expect_download(timeout=120_000) as caught:
        page.evaluate("document.getElementById('btn-dl-svg').click()")
    download = caught.value
    # Since Delta V4 the quick SVG is the layered vector map in the map's
    # own projection, not the flat sheet.
    assert download.suggested_filename.endswith("_vector_map.svg")
    path = download.path()
    head = open(path, "rb").read(1200).decode("utf-8", "replace")
    assert "<svg" in head
    assert opened == [], "no second window or browser tab"
    page.locator(".interaction-notice.is-completed").filter(
        has_text="vector_map.svg").wait_for(state="visible")


GRID_STATE = """() => {
  const svg = document.querySelector('#map-container .map-grid-overlay');
  const lines = svg.querySelector('.map-grid-lines');
  return {curved: Boolean(lines), pattern: Boolean(svg.querySelector('pattern')),
          d: lines ? lines.getAttribute('d').length : 0, hidden: svg.hasAttribute('hidden')};
}"""


def test_the_grid_curves_with_the_two_hemispheres(atlas_page, tmp_path):
    """The user saw a square grid laid flat over the Gott double disk: the
    graticule is the projection's own, meridians radiating from each pole and
    parallels as circles, and a hex grid stays inside the two disks."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    page.locator('#map-view-menu > summary').click()
    page.locator('#map-projection-select').select_option('gott')
    page.wait_for_function("""() => window.AtlasMapProjection.activeId() === 'gott'
        && document.querySelector('#active-map-img').getAttribute('src')?.includes('projection=gott')
        && document.querySelector('#active-map-img').complete""")
    atlas_page.wait_for_map_ready()
    page.wait_for_function("""() => {
      const svg = document.querySelector('#map-container .map-grid-overlay');
      return svg?.querySelector('.map-grid-lines')?.getAttribute('d')?.length > 1000
        && !svg.querySelector('pattern');
    }""")
    grid = page.evaluate(GRID_STATE)
    assert grid["curved"] and not grid["pattern"] and grid["d"] > 1000, grid
    page.locator("#map-container").screenshot(path=str(tmp_path / "gott-grid.png"))
    # Whatever sets the lens, the grid follows it at once, not at the next picture.
    before = grid["d"]
    page.evaluate("window.AtlasMapProjection.setActive('mollweide')")
    assert page.evaluate(GRID_STATE)["d"] != before
    page.evaluate("window.AtlasMapProjection.setActive('gott')")
    assert page.evaluate(GRID_STATE)["d"] == before
    # Hexes cannot lie true on the disks, but they stay inside them.
    page.evaluate("document.querySelector('#map-viewport .map-grid-mode').click()")
    clip = page.evaluate("document.querySelectorAll('#map-container .map-grid-overlay clipPath polygon').length")
    assert clip == 2


