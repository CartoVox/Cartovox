"""Map aids stay where they belong: the grid on the map, the dock off the
Time strip. Both from a Delta V1 tester round (2026-09-26)."""

import pytest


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


def _overlap(a, b):
    return not (a["right"] <= b["left"] or b["right"] <= a["left"]
                or a["bottom"] <= b["top"] or b["bottom"] <= a["top"])


def test_the_time_strip_is_not_covered_by_the_dock_or_the_readings(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.locator('#map-view-menu > summary').click()
    page.locator('#btn-map-timeline').click()
    page.locator('#map-view-menu > summary').click()
    page.locator("#map-viewport .map-timeline").wait_for(state="visible")
    page.wait_for_function("""() => {
      const strip = document.querySelector('#map-viewport .map-timeline');
      if (!strip?.getClientRects().length) return false;
      const a = strip.getBoundingClientRect();
      return ['.map-dock', '.map-dock-readout', '#map-mouse-coords'].every(selector => {
        const node = document.querySelector(selector);
        if (!node?.getClientRects().length) return true;
        const b = node.getBoundingClientRect();
        return a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
      });
    }""")
    boxes = _boxes(page, [".map-timeline", ".map-dock", ".map-dock-readout",
                          "#map-mouse-coords"])
    strip = boxes[".map-timeline"]
    assert strip
    for selector in (".map-dock", ".map-dock-readout", "#map-mouse-coords"):
        box = boxes[selector]
        if box is None:
            continue
        assert not _overlap(strip, box), f"{selector} covers the Time strip: {box} over {strip}"
    page.get_by_role('button', name='Close time strip', exact=True).click()
    page.locator("#map-viewport .map-timeline").wait_for(state="hidden")


def test_the_grid_covers_exactly_the_map_picture(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-grid').click()")
    page.locator("#map-container .map-grid-overlay").wait_for(state="visible")
    atlas_page.wait_for_map_ready()
    page.wait_for_function(f"() => {{ const fit = ({GRID_FIT})(); return fit && Math.max(...Object.values(fit)) <= 1.5; }}")
    fit = page.evaluate(GRID_FIT)
    assert max(fit.values()) <= 1.5, fit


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


def test_an_export_says_it_is_working_on_the_export_button(atlas_page):
    """The menu closes as soon as a format is chosen, so the Export button
    is what says the file is being made: a spinner, "Exporting…" and
    aria-busy while the request is held, its own label again once the
    file has saved."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    button = page.locator("#btn-export-dropdown")
    resting = button.inner_text()
    held = []
    def hold_export(route):
        held.append(route)
        page.evaluate("window.__testHeldVectorExport = true")
    page.route("**/export/vector-map/svg**", hold_export)
    with page.expect_request("**/export/vector-map/svg**"):
        page.evaluate("document.getElementById('btn-dl-svg').click()")
    button.locator(".busy-spinner").wait_for(state="attached")
    assert button.get_attribute("aria-busy") == "true"
    assert "Exporting…" in button.inner_text()
    assert button.is_disabled()
    page.wait_for_function("window.__testHeldVectorExport === true")
    assert len(held) == 1, "the busy export must hold exactly one request"
    with page.expect_download(timeout=120_000):
        held[0].continue_()
    page.unroute("**/export/vector-map/svg**")
    button.locator(".busy-spinner").wait_for(state="detached")
    assert button.get_attribute("aria-busy") is None
    assert button.inner_text() == resting
    assert button.is_enabled()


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
